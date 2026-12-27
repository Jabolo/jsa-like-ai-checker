"""Family-aware calibration of a reading priority, with held-out validation.

A score is a signed linear margin on the training scale. It is never a probability of
authorship. An operating point is fixed on control families in calibration.
"""

from __future__ import annotations

from collections import defaultdict
from math import floor, isfinite
from numbers import Integral, Real
import warnings

import numpy as np
from scipy.stats import beta
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score

from ..passages import merge, length

CONFIDENCE = 0.95


def _fraction(value, name):
    if isinstance(value, bool) or not isinstance(value, Real) or not 0 < value < 1:
        raise ValueError(f"{name} must be strictly between zero and one")
    return float(value)


def _counts(events, total):
    if (
        any(isinstance(v, bool) or not isinstance(v, Integral) for v in (events, total))
        or not 0 <= events <= total
    ):
        raise ValueError("Invalid binomial counts")


def upper_bound(events: int, total: int, confidence: float = CONFIDENCE) -> float | None:
    """One-sided exact binomial bound. No controls means no estimate."""
    _counts(events, total)
    confidence = _fraction(confidence, "confidence")
    if total == 0:
        return None
    if events == total:
        return 1.0
    return float(beta.ppf(confidence, events + 1, total - events))


def _interval(events, total):
    """Two-sided exact binomial interval on independent, predefined trials."""
    _counts(events, total)
    if not total:
        return None
    tail = (1 - CONFIDENCE) / 2
    return [
        float(beta.ppf(tail, events, total - events + 1)) if events else 0.0,
        float(beta.isf(tail, events + 1, total - events)) if total > events else 1.0,
    ]


def _ratio(n, d):
    return n / d if d else None


def _intersection(left, right):
    """Word count of the intersection of two sorted unions of half-open spans."""
    i = j = count = 0
    while i < len(left) and j < len(right):
        a, b = left[i]
        c, d = right[j]
        count += max(0, min(b, d) - max(a, c))
        if b <= d:
            i += 1
        else:
            j += 1
    return count


# The keys below are part of the persisted operating point. Metadata and
# presentation data added by the caller do not alter how decisions are made.
_VERSION = "jsa-research-logit-1"
_CORE = (
    "version",
    "features",
    "coefficients",
    "center",
    "scale",
    "intercept",
    "threshold",
    "target_fpr",
    "partition_keys",
    "independence",
    "baseline",
)
_CONTROLS = {"historical", "human"}
_INTERVENED = {"machine", "mixed"}
_IDENTIFIERS = ("id", "family_id", "author_id", "sha256")


def _digest(obj):
    import hashlib
    import json

    return hashlib.sha256(
        json.dumps(
            obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def _fingerprint(model):
    return _digest({key: model[key] for key in _CORE})


def _finite(value):
    return isinstance(value, Real) and not isinstance(value, bool) and isfinite(value)


def validate_model(model):
    """Reject incompatible, corrupted or partially edited JSON before scoring."""
    if not isinstance(model, dict) or model.get("version") != _VERSION:
        raise ValueError("Unsupported calibration model version")
    if any(key not in model for key in _CORE) or model.get("fingerprint") != _fingerprint(model):
        raise ValueError("Calibration operating point changed or incomplete")
    _fraction(model["target_fpr"], "target_fpr")
    names = model["features"]
    if (
        not isinstance(names, list)
        or not names
        or not all(isinstance(k, str) and k for k in names)
        or sorted(set(names)) != names
    ):
        raise ValueError("Invalid feature vector")
    if not isinstance(model["independence"], bool) or not isinstance(model["partition_keys"], list):
        raise ValueError("Missing partition integrity data")
    for submodel in [model, model.get("baseline")]:
        if submodel is None:
            continue
        if not isinstance(submodel, dict) or not all(
            _finite(submodel.get(k)) for k in ("intercept", "threshold")
        ):
            raise ValueError("Invalid operating point")
        if submodel is not model and (
            not isinstance(submodel.get("features"), list)
            or len(submodel["features"]) != 1
            or submodel["features"][0] not in names
        ):
            raise ValueError("Unknown baseline feature")
        for key in ("coefficients", "center", "scale"):
            values = submodel.get(key)
            if (
                not isinstance(values, list)
                or len(values) != len(submodel["features"])
                or not all(_finite(x) and (key != "scale" or x > 0) for x in values)
            ):
                raise ValueError("Invalid model vector")


def _partition(records, name, forbidden=()):
    """Close connected families transitively, and refuse any cross-split reuse."""
    denied = set(forbidden)
    roots = list(range(len(records)))
    seen = {}

    def find(i):
        while roots[i] != i:
            roots[i] = roots[roots[i]]
            i = roots[i]
        return i

    for i, record in enumerate(records):
        if record.get("partition") != name:
            raise ValueError(f"Expected {name} partition only")
        if record.get("label") not in _CONTROLS | _INTERVENED | {"unknown"}:
            raise ValueError("Unknown authorship label")
        if not isinstance(record.get("independence", False), bool):
            raise ValueError("independence must be a boolean")
        keys = _IDENTIFIERS
        if record.get("normalized_sha256"):
            keys += ("normalized_sha256",)
        for key in keys:
            raw = record.get(key)
            if not isinstance(raw, str) or not raw.strip():
                raise ValueError(f"Missing partition key {key}")
            token = _digest([key, raw.strip().casefold()])
            if token in denied:
                raise ValueError(f"Cross-partition leakage: {key}")
            if token in seen:
                if key == "id":
                    raise ValueError("Duplicate record ID")
                roots[find(i)] = find(seen[token])
            seen[token] = i
    return [find(i) for i in range(len(records))], sorted(seen)


def _independent(records):
    # A proxy author or a benchmark ID is insufficient for thesis-level inference.
    return all(r.get("scope") == "thesis" and r.get("independence", False) for r in records)


def _valid_span(start, end, size):
    return (
        all(isinstance(x, Integral) and not isinstance(x, bool) for x in (start, end))
        and 0 <= start < end <= size
    )


def _truth(record):
    """None denotes missing span annotation, distinct from a known control."""
    spans = record.get("spans") or []
    n = record["word_count"]
    if not isinstance(spans, (list, tuple)) or any(
        not isinstance(item, (list, tuple)) or len(item) != 2 or not _valid_span(*item, n)
        for item in spans
    ):
        raise ValueError("Invalid annotated word interval")
    if record["label"] in _CONTROLS:
        if spans:
            raise ValueError("Human control with intervention spans")
        return []
    if record["label"] == "machine":
        return [[0, n]] if n else []
    if record["label"] == "mixed" and spans:
        return merge(spans)
    return None


def _check_record(record, names=None):
    n = record.get("word_count")
    if not isinstance(n, Integral) or isinstance(n, bool) or n < 0:
        raise ValueError("Invalid word count")
    if not isinstance(record.get("units"), (list, tuple)):
        raise ValueError("Missing measurement units")
    for w in record["units"]:
        if not _valid_span(w.get("start"), w.get("end"), n):
            raise ValueError("Invalid word window")
        values = w.get("values")
        if not isinstance(values, dict) or not values:
            raise ValueError("Missing numeric features")
        if names is None:
            if not all(isinstance(k, str) and k for k in values):
                raise ValueError("Invalid feature name")
            names = sorted(values)
        if len(values) != len(names) or not all(_finite(values.get(k)) for k in names):
            raise ValueError("Different feature schemas or non-finite value")
    return names


def _weights(units):
    """Allocate each covered word equally to the windows containing it."""
    events = defaultdict(int)
    for w in units:
        events[w["start"]] += 1
        events[w["end"]] -= 1
    integrals = {}
    count = prev = 0
    integral = 0.0
    for pos, change in sorted(events.items()):
        if count:
            integral += (pos - prev) / count
        count += change
        prev = pos
        integrals[pos] = integral
    weights = np.array([integrals[w["end"]] - integrals[w["start"]] for w in units])
    return weights / weights.sum()


def _training(records, groups):
    """Every class gets equal total weight, every family the same within class."""
    by_class = {0: defaultdict(list), 1: defaultdict(list)}
    names = None
    skipped = 0
    for record, group in zip(records, groups, strict=True):
        if record["label"] == "unknown":
            continue
        names = _check_record(record, names)
        truth = _truth(record)
        units = record["units"]
        if record["label"] == "mixed":
            # Never assign a document-level mixed label to untouched prose.
            units = [
                w
                for w in units
                if truth and any(a <= w["start"] and w["end"] <= b for a, b in truth)
            ]
        if not units:
            skipped += 1
            continue
        label = int(record["label"] in _INTERVENED)
        by_class[label][group].append(units)
    if not all(by_class.values()):
        raise ValueError("Need labeled development windows in both classes")
    x, y, weight = [], [], []
    count = len(set(by_class[0]) | set(by_class[1]))
    for label, components in by_class.items():
        for documents in components.values():
            mass = count / (2 * len(components) * len(documents))
            for units in documents:
                x.extend([w["values"][k] for k in names] for w in units)
                y.extend([label] * len(units))
                weight.extend(_weights(units) * mass)
    return names, np.asarray(x, float), np.asarray(y, int), np.asarray(weight, float), skipped


def _train(names, x, y, weight):
    # The scaler sees development measurements only and uses the same
    # weighting as the regression. Constant coordinates have unit scale.
    center = np.average(x, axis=0, weights=weight)
    scale = np.sqrt(np.average((x - center) ** 2, axis=0, weights=weight))
    scale[scale < 1e-12] = 1
    classifier = LogisticRegression(solver="lbfgs", C=1.0, tol=1e-9, max_iter=1000)
    with warnings.catch_warnings():
        warnings.simplefilter("error", ConvergenceWarning)
        try:
            classifier.fit((x - center) / scale, y, sample_weight=weight)
        except ConvergenceWarning as exc:
            raise ValueError("Calibration fit did not converge") from exc
    return dict(
        features=names,
        center=center.tolist(),
        scale=scale.tolist(),
        coefficients=classifier.coef_[0].tolist(),
        intercept=float(classifier.intercept_[0]),
    )


def _scores(model, units):
    if not units:
        return []
    x = np.asarray([[w["values"][name] for name in model["features"]] for w in units], float)
    # Reduce over features along contiguous rows, avoiding different GEMM/GEMV
    # accumulation orders that could flip a strict tie when a window is scored alone.
    scores = (
        np.sum(((x - model["center"]) / model["scale"]) * model["coefficients"], axis=1)
        + model["intercept"]
    )
    if not np.isfinite(scores).all():
        raise ValueError("Non-finite score")
    return scores.tolist()


def _predict(model, record):
    units = record["units"]
    scores = _scores(model, units)
    spans = merge(
        (w["start"], w["end"])
        for w, score in zip(units, scores, strict=True)
        if score > model["threshold"]
    )
    return dict(
        score=max(scores, default=None),
        selected=bool(spans) if scores else None,
        abstained=not scores,
        unit_scores=scores,
        spans=spans,
        selected_words=length(spans),
        covered_words=length(merge((w["start"], w["end"]) for w in units)),
    )


def predict(model, record):
    """Apply the frozen rule to a record without reading its label or identity."""
    validate_model(model)
    _check_record(record, model["features"])
    return _predict(model, record)


def _control_scores(model, records, groups):
    family_maxima = {}
    for record, group in zip(records, groups, strict=True):
        if record["label"] not in _CONTROLS:
            continue
        scores = _scores(model, record["units"])
        if scores:
            best = max(scores)
            family_maxima[group] = max(family_maxima.get(group, best), best)
    if not family_maxima:
        raise ValueError("Need calibration controls with measurable windows")
    return sorted(family_maxima.values(), reverse=True)


def _threshold(maxima, target):
    """Lowest observed cut yielding at most floor(alpha*n) control alerts.

    Strict > excludes an entire tie at the cut. This controls the *empirical*
    calibration rate, not the population false-positive rate.
    """
    return maxima[min(len(maxima) - 1, floor(target * len(maxima)))]


def _outcomes(model, records, groups):
    outcomes = []
    for r, group in zip(records, groups, strict=True):
        target = _truth(r)
        prediction = _predict(model, r)
        outcomes.append(
            dict(
                record=r,
                group=group,
                control=r["label"] in _CONTROLS,
                positive=r["label"] in _INTERVENED,
                score=prediction["score"],
                selected=prediction["selected"],
                selected_words=prediction["selected_words"],
                covered_words=prediction["covered_words"],
                annotated=target is not None,
                truth_words=length(target or []),
                overlap=_intersection(target or [], prediction["spans"]),
            )
        )
    return outcomes


def _localization(rows):
    truth = picked = intersection = available = 0
    for row in rows:
        if row["annotated"]:
            truth += row["truth_words"]
            picked += row["selected_words"]
            intersection += row["overlap"]
            available += 1
    return dict(
        annotated_documents=available,
        truth_words=truth,
        selected_words=picked,
        overlap_words=intersection,
        precision=_ratio(intersection, picked),
        recall=_ratio(intersection, truth),
        iou=_ratio(intersection, truth + picked - intersection),
    )


def _rates(rows, cutoff):
    controls = defaultdict(list)
    cases = defaultdict(list)
    for row in rows:
        if row["score"] is None:
            continue
        if row["control"]:
            controls[row["group"]].append(row["score"] > cutoff)
        if row["positive"]:
            cases[row["group"]].append(row["score"] > cutoff)
    fp = sum(sum(values) for values in controls.values())
    tp = sum(sum(values) for values in cases.values())
    # Conservative family events, counted once even across many derivatives.
    fp_family = sum(any(values) for values in controls.values())
    tp_family = sum(all(values) for values in cases.values())
    n_controls = sum(map(len, controls.values()))
    n_positives = sum(map(len, cases.values()))
    return dict(
        human_documents=n_controls,
        positive_documents=n_positives,
        false_positives=fp,
        true_positives=tp,
        false_negatives=n_positives - tp,
        true_negatives=n_controls - fp,
        fpr=_ratio(fp, n_controls),
        tpr=_ratio(tp, n_positives),
        precision=_ratio(tp, tp + fp),
        control_families=len(controls),
        positive_families=len(cases),
        false_positive_families=fp_family,
        true_positive_families=tp_family,
        family_fpr=_ratio(fp_family, len(controls)),
        family_tpr=_ratio(tp_family, len(cases)),
    )


def _rank_metrics(rows, curves):
    known = [r for r in rows if r["score"] is not None and (r["positive"] or r["control"])]
    labels = [int(r["positive"]) for r in known]
    scores = [r["score"] for r in known]
    result = dict(roc_auc=None, average_precision=None)
    if curves:
        result.update(roc=[], pr=[])
    if len(set(labels)) < 2:
        return result
    result.update(
        roc_auc=float(roc_auc_score(labels, scores)),
        average_precision=float(average_precision_score(labels, scores)),
    )
    if curves:
        from sklearn.metrics import precision_recall_curve, roc_curve

        def sampled(xs, ys):
            indices = np.linspace(0, len(xs) - 1, min(len(xs), 50), dtype=int)
            return [[float(xs[i]), float(ys[i])] for i in indices]

        fpr, tpr, _ = roc_curve(labels, scores)
        precision, recall, _ = precision_recall_curve(labels, scores)
        result.update(roc=sampled(fpr, tpr), pr=sampled(recall[::-1], precision[::-1]))
    return result


def _summary(rows, stage, threshold, alpha, independence, *, detail=False):
    rates = _rates(rows, threshold)
    control_n, positive_n = rates["control_families"], rates["positive_families"]
    fp, tp = rates["false_positive_families"], rates["true_positive_families"]
    # A threshold optimized on controls does not yield an independent interval
    # on those same controls. Never show inferential bounds on training data.
    inference = stage == "test" and independence
    bound = upper_bound(fp, control_n) if inference else None
    abstained = sum(row["score"] is None for row in rows)
    unknown = sum(not row["control"] and not row["positive"] for row in rows)
    covered = sum(row["covered_words"] for row in rows)
    words = sum(row["record"]["word_count"] for row in rows)
    warnings_out = []
    if not independence:
        warnings_out.append("Brak potwierdzonej niezależności rodzin. Wyniki opisowe.")
    if not control_n:
        warnings_out.append("Brak ocenionych kontroli ludzkich.")
    if not positive_n:
        warnings_out.append("Brak ocenionych dokumentów z interwencją.")
    if abstained:
        warnings_out.append("Dokumenty bez okien pominięto przy obliczaniu częstości wskazań.")
    if unknown:
        warnings_out.append("Nieustalone pochodzenie wyłączono z miar trafności.")
    if any(row["positive"] and not row["annotated"] for row in rows):
        warnings_out.append("Część interwencji ma etykietę dokumentu bez zakresów słów.")
    if stage == "test" and (bound is None or bound > alpha):
        warnings_out.append("Nie wykazano docelowej górnej granicy fałszywych wskazań.")
    result = dict(
        partition=stage,
        documents=len(rows),
        families=len({r["group"] for r in rows}),
        unknown_documents=unknown,
        abstained=abstained,
        covered_words=covered,
        total_words=words,
        coverage=_ratio(covered, words),
        **rates,
        target_fpr=alpha,
        threshold=threshold,
        independence=independence,
        fpr_upper95=bound,
        fpr_ci95=_interval(fp, control_n) if inference else None,
        tpr_ci95=_interval(tp, positive_n) if inference else None,
        target_supported=bool(bound is not None and bound <= alpha and not abstained),
        localization=_localization(rows),
        warnings=warnings_out,
        **_rank_metrics(rows, curves=detail and stage == "calibration"),
    )
    if detail:
        by = {}
        for key in ("discipline", "institution", "generator", "intervention", "label"):
            grouped = defaultdict(list)
            for row in rows:
                grouped[str(row["record"].get(key) or "unknown")].append(row)
            by[key] = {
                k: _summary(v, stage, threshold, alpha, independence)
                for k, v in sorted(grouped.items())
            }
        result["subgroups"] = by
    return result


def fit(development, calibration, *, target_fpr=0.01):
    """Fit on development. Choose an operating point on calibration controls only.

    Input records contain non-sensitive IDs and finite numeric window features.
    There is deliberately no parameter accepting a test sample or test labels.
    """
    alpha = _fraction(target_fpr, "target_fpr")
    dev, cal = list(development), list(calibration)
    dev_groups, dev_keys = _partition(dev, "development")
    cal_groups, cal_keys = _partition(cal, "calibration", dev_keys)
    names, x, y, weights, skipped = _training(dev, dev_groups)
    for record in dev + cal:
        _check_record(record, names)
        _truth(record)
    independence = _independent(dev + cal)
    model = _train(names, x, y, weights)
    maxima = _control_scores(model, cal, cal_groups)
    threshold = _threshold(maxima, alpha)
    model.update(
        version=_VERSION,
        threshold=threshold,
        target_fpr=alpha,
        independence=independence,
        partition_keys=sorted(dev_keys + cal_keys),
        baseline=None,
    )
    dev_out = _outcomes(model, dev, dev_groups)
    cal_out = _outcomes(model, cal, cal_groups)
    model["development"] = _summary(dev_out, "development", threshold, alpha, independence)
    model["development"].update(training_windows=len(x), skipped_labeled_documents=skipped)
    model["calibration"] = _summary(
        cal_out, "calibration", threshold, alpha, independence, detail=True
    )
    model["calibration"]["warnings"].append(
        "Próg dobrano na tych kontrolach. Potwierdzenie wymaga odłożonego testu."
    )
    model["sensitivity"] = []
    for target in sorted({0.005, 0.01, 0.025, 0.05, 0.1, 0.2, alpha}):
        cut = _threshold(maxima, target)
        model["sensitivity"].append(dict(target_fpr=target, threshold=cut, **_rates(cal_out, cut)))
    # Baseline is preregistered by feature availability, never chosen by test accuracy.
    base = next((name for name in ("nll_mean", "sentence_length_cv") if name in names), None)
    if base and len(names) > 1:
        single = _train([base], x[:, [names.index(base)]], y, weights)
        single["threshold"] = _threshold(_control_scores(single, cal, cal_groups), alpha)
        model["baseline"] = single
        model["calibration"]["baseline"] = _summary(
            _outcomes(single, cal, cal_groups),
            "calibration",
            single["threshold"],
            alpha,
            independence,
        )
    model["fingerprint"] = _fingerprint(model)
    validate_model(model)
    return model


def evaluate(model, test):
    """Report one fixed operating point against separate test records."""
    validate_model(model)
    records = list(test)
    groups, _ = _partition(records, "test", model["partition_keys"])
    for record in records:
        _check_record(record, model["features"])
    independent = model["independence"] and _independent(records)
    metrics = _summary(
        _outcomes(model, records, groups),
        "test",
        model["threshold"],
        model["target_fpr"],
        independent,
        detail=True,
    )
    if model["baseline"]:
        base = model["baseline"]
        metrics["baseline"] = _summary(
            _outcomes(base, records, groups),
            "test",
            base["threshold"],
            model["target_fpr"],
            independent,
        )
    metrics["model_fingerprint"] = model["fingerprint"]
    return metrics
