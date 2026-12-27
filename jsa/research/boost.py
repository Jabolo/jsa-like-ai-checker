"""Predeclared shallow-tree comparator. Inference uses only numeric JSON.

The development weights, calibration control rule, word union and held-out
evaluation are shared with the primary logistic regression. No hyperparameter
search, early stopping or model selection uses the calibration or test samples.
"""

from __future__ import annotations

import math
import re

import numpy as np
from sklearn.ensemble import GradientBoostingClassifier

from . import statistics as stats


VERSION = "jsa-research-boost-1"
PARAMETERS = dict(
    loss="log_loss",
    init="zero",
    learning_rate=0.05,
    n_estimators=64,
    max_depth=2,
    min_samples_leaf=5,
    min_weight_fraction_leaf=0.02,
    subsample=1.0,
    n_iter_no_change=None,
    random_state=20261227,
)
_CORE = (
    "version",
    "parameters",
    "trees",
    "features",
    "target_fpr",
    "threshold",
    "partition_keys",
    "independence",
)
# The shared decision functions consume linear scores, so pass each frozen
# ensemble margin through a one-dimensional identity map.
_IDENTITY = dict(features=["margin"], center=[0.0], scale=[1.0], coefficients=[1.0], intercept=0.0)


def _fingerprint(model):
    return stats._digest({k: model[k] for k in _CORE})


def _export(tree, index=0):
    """Nested lists cannot refer back to nodes or jump to arbitrary indices."""
    left, right = tree.children_left[index], tree.children_right[index]
    if left == right:
        return float(tree.value[index, 0, 0])
    return [
        int(tree.feature[index]),
        float(tree.threshold[index]),
        _export(tree, left),
        _export(tree, right),
    ]


def _number(value):
    return type(value) in (float, int) and -1e100 < value < 1e100 and math.isfinite(value)


def _validate_tree(tree, n_features, depth=0):
    if _number(tree):
        return
    if (
        depth >= PARAMETERS["max_depth"]
        or not isinstance(tree, list)
        or len(tree) != 4
        or type(tree[0]) is not int
        or not 0 <= tree[0] < n_features
        or not _number(tree[1])
    ):
        raise ValueError("Invalid tree split, leaf or depth")
    _validate_tree(tree[2], n_features, depth + 1)
    _validate_tree(tree[3], n_features, depth + 1)


def validate_model(model):
    if not isinstance(model, dict) or any(k not in model for k in _CORE):
        raise ValueError("Incomplete tree comparator")
    if (
        model["version"] != VERSION
        or model["parameters"] != PARAMETERS
        or not isinstance(model["independence"], bool)
        or not _number(model["threshold"])
    ):
        raise ValueError("Unexpected tree comparator version or parameters")
    stats._fraction(model["target_fpr"], "target_fpr")
    names = model["features"]
    if (
        not isinstance(names, list)
        or not names
        or not all(isinstance(k, str) and k for k in names)
        or names != sorted(set(names))
    ):
        raise ValueError("Invalid tree feature schema")
    keys = model["partition_keys"]
    if (
        not isinstance(keys, list)
        or not keys
        or not all(isinstance(key, str) and re.fullmatch(r"[a-f0-9]{64}", key) for key in keys)
        or sorted(set(keys)) != keys
    ):
        raise ValueError("Missing or invalid partition keys")
    trees = model["trees"]
    if not isinstance(trees, list) or len(trees) != PARAMETERS["n_estimators"]:
        raise ValueError("Invalid tree count")
    for tree in trees:
        _validate_tree(tree, len(names))
    if model.get("fingerprint") != _fingerprint(model):
        raise ValueError("Frozen tree comparator changed")


def _margin(model, values):
    # sklearn rounds input coordinates to float32 before comparing them to
    # float64 splits. Convert back to Python float for the actual comparison.
    with np.errstate(over="ignore"):
        row = np.asarray([values[k] for k in model["features"]], dtype=np.float32).tolist()
    if not all(math.isfinite(x) for x in row):
        raise ValueError("Measurement outside tree input range")
    score = 0.0
    for node in model["trees"]:
        while isinstance(node, list):
            feature, cut, left, right = node
            node = left if row[feature] <= cut else right
        score += model["parameters"]["learning_rate"] * node
    return score


def _project(model, record):
    """Preserve exact word offsets and group metadata for the shared protocol."""
    return dict(
        record,
        units=[
            dict(start=w["start"], end=w["end"], values={"margin": _margin(model, w["values"])})
            for w in record["units"]
        ],
    )


def _outcomes(model, records, groups):
    return stats._outcomes(
        dict(_IDENTITY, threshold=model["threshold"]), (_project(model, r) for r in records), groups
    )


def predict(model, record):
    validate_model(model)
    stats._check_record(record, model["features"])
    return stats._predict(dict(_IDENTITY, threshold=model["threshold"]), _project(model, record))


def fit(development, calibration, *, target_fpr=0.01):
    alpha = stats._fraction(target_fpr, "target_fpr")
    dev, cal = list(development), list(calibration)
    dev_groups, dev_keys = stats._partition(dev, "development")
    cal_groups, cal_keys = stats._partition(cal, "calibration", dev_keys)
    names, x, y, weights, skipped = stats._training(dev, dev_groups)
    for record in dev + cal:
        stats._check_record(record, names)
        stats._truth(record)
    trained = GradientBoostingClassifier(**PARAMETERS).fit(x, y, sample_weight=weights)
    independent = stats._independent(dev + cal)
    model = dict(
        version=VERSION,
        parameters=dict(PARAMETERS),
        features=names,
        trees=[_export(t.tree_) for t in trained.estimators_[:, 0]],
        target_fpr=alpha,
        partition_keys=sorted(dev_keys + cal_keys),
        independence=independent,
    )
    maxima = stats._control_scores(_IDENTITY, (_project(model, r) for r in cal), cal_groups)
    threshold = model["threshold"] = stats._threshold(maxima, alpha)
    model["fingerprint"] = _fingerprint(model)
    validate_model(model)
    model["development"] = stats._summary(
        _outcomes(model, dev, dev_groups), "development", threshold, alpha, independent
    )
    model["development"].update(training_windows=len(x), skipped_labeled_documents=skipped)
    cal_out = _outcomes(model, cal, cal_groups)
    model["calibration"] = stats._summary(
        cal_out, "calibration", threshold, alpha, independent, detail=True
    )
    model["calibration"]["warnings"].append(
        "Próg dobrano na tych kontrolach. Potwierdzenie wymaga odłożonego testu."
    )
    model["sensitivity"] = []
    for target in sorted({0.005, 0.01, 0.025, 0.05, 0.1, 0.2, alpha}):
        cut = stats._threshold(maxima, target)
        model["sensitivity"].append(
            dict(target_fpr=target, threshold=cut, **stats._rates(cal_out, cut))
        )
    return model


def evaluate(model, test):
    validate_model(model)
    records = list(test)
    groups, _ = stats._partition(records, "test", model["partition_keys"])
    for record in records:
        stats._check_record(record, model["features"])
    independent = model["independence"] and stats._independent(records)
    metrics = stats._summary(
        _outcomes(model, records, groups),
        "test",
        model["threshold"],
        model["target_fpr"],
        independent,
        detail=True,
    )
    metrics["model_fingerprint"] = model["fingerprint"]
    return metrics
