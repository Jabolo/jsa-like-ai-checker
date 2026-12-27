"""Exploratory reading order. Never used to fit a rule or clear a validation gate."""

from collections import defaultdict
import math
import re
from statistics import mean, pstdev

from .. import passages
from ..parser import WORD_RE
from . import cohort, experiment as exp, measurements, pilot, prepare
from . import registry as reg, statistics as stats, trial

SIGNALS = ["fast_detect_z100", "nll_mean", "nll_smooth_std", "top10_rate"]
BANDS = ("high", "contextual", "additional")


def load(root, db, name, runtime):
    """Only reuse an evaluated contrast covered by the original test reservation."""
    manifest, meta = cohort.load(db, name)
    if manifest["scope"] != "benchmark" or manifest["study"] != pilot.PROTOCOL:
        raise ValueError("Priorytety wymagają maskowanej próby Śmigiel z pomiarem Bielika.")
    folder = measurements.directory(root, manifest, "bielik")
    _, metrics = exp.validated(db, manifest, folder, "bielik", meta)
    if not metrics:
        raise ValueError("Najpierw zakończ ocenę porównawczą na odłożonej próbie.")
    primary, extra = trial.load_rules(folder, manifest, "bielik")
    tested = exp._load(folder, manifest, "evaluation")
    rule = (extra or {}).get("models", {}).get("bielik_signals")
    contrast = tested.get("contrasts", {}).get("bielik_signals") or {}
    if (
        not rule
        or rule["features"] != SIGNALS
        or tested["protocol"] != trial.identity(manifest, "bielik", primary, extra)
        or contrast.get("model_fingerprint") != rule["fingerprint"]
        or contrast.get("threshold") != rule["threshold"]
    ):
        raise ValueError("Brak zgodnej, przetestowanej reguły czterech sygnałów Bielika.")
    if not runtime or tested["measurements"]["runtime"] != runtime:
        raise ValueError("Różne środowiska pomiaru pracy i czterech sygnałów Bielika.")
    return rule


def reviewed_sources(db, sha, prepared):
    """Match registered material before adding any runtime fields to the extraction."""
    known = [
        m
        for m in reg.all_meta(db, "thesis")
        if m["sha256"] == sha or m.get("normalized_sha256") == prepared["normalized_sha256"]
    ]
    if not known:
        return []
    # The same bytes can produce different narratives (e.g. Markdown vs plain text).
    # Normalized text alone also loses information such as capitalization.
    prepared_sha = reg.digest(prepared)
    allowed = reg.permitted_ids(db, "local_analysis")
    cleared = [
        m["id"]
        for m in known
        if m["sha256"] == sha
        and m.get("prepared_sha") == prepared_sha
        and m["id"] in allowed
        and m["privacy"] == "cleared"
        and m["quality"] == "approved"
    ]
    if not cleared:
        raise PermissionError("Brak zgody lub zatwierdzenia tego pliku i odczytu narracji.")
    return cleared


def _check_signals(p):
    # v2's own ranking only needs mean loss. The contrast also depends on local variation.
    z = p["neural"]
    losses = [t[2] for t in p["evidence"]]
    smooth = (
        [mean(losses[i : i + 16]) for i in range(0, len(losses) - 15, 8)]
        if len(losses) >= 24
        else losses
    )
    hits = z["top10_rate"] * len(losses) / 100
    if not math.isclose(pstdev(smooth), z["nll_smooth_std"], abs_tol=1e-10) or not math.isclose(
        hits, round(hits), rel_tol=0, abs_tol=1e-8
    ):
        raise ValueError("Niespójne sygnały Bielika w pomiarze v2.")


def _gap(p):
    if not p["neural"]:
        return "unmeasured"
    if p["word_count"] < 45:
        return "short"
    if p["word_count"] > 500:
        return "long"
    if prepare._guesses(p["text"], "")[0] != "pl":
        return "language"
    if p.get("priority") is None or p["eligible_words"] != p["word_count"]:
        return "reference"
    return None


def partition(n, spans, flag):
    """Split the union in paragraph word coordinates [a,b). None means unavailable."""
    output = []
    end = 0
    for a, b in spans:
        if not end <= a < b <= n:
            raise ValueError("Niespójne zakresy słów v2.")
        if flag and end < a:
            output.append([end, a, "additional"])
        label = "outside" if flag is None else "high" if flag else "contextual"
        output.append([a, b, label])
        end = b
    if flag and end < n:
        output.append([end, n, "additional"])
    return output


def _excerpt(text, spans):
    """Keep punctuation and Unicode offsets exactly as parsed, also on JS runtimes."""
    words = list(WORD_RE.finditer(text))
    parts = []
    cursor = 0
    for a, b, label in spans:
        start, end = words[a].start(), words[b - 1].end()
        if cursor < start:
            parts.append([None, text[cursor:start]])
        parts.append([label, text[start:end]])
        cursor = end
    if cursor < len(text):
        parts.append([None, text[cursor:]])
    return parts


def _row(p, index, rule):
    if not re.fullmatch(r"p_[0-9]+", p["id"]):
        raise ValueError("Nieznany identyfikator akapitu.")
    n, gap = p["word_count"], _gap(p)
    flag = score = values = terms = screened = None
    if not gap:
        _check_signals(p)
        values = {k: p["neural"][k] for k in SIGNALS}
        result = stats.predict(
            rule, dict(word_count=n, units=[dict(start=0, end=n, values=values)])
        )
        score, flag = result["score"], result["selected"]
        terms = {
            k: ((values[k] - u) / s) * b
            for k, u, s, b in zip(
                SIGNALS, rule["center"], rule["scale"], rule["coefficients"], strict=True
            )
        }
        # The transfer filter is a diagnostic only. Never replace or send the input.
        screened = pilot.screen(p["text"]) is not None
    return dict(
        id=p["id"],
        chapter=index,
        n=n,
        measured=bool(p["neural"]),
        heavy=p["kind"] == "measurement",
        gap=gap,
        screened=screened,
        solo=p["individual"],
        windows=p["passage_words"],
        priority=p.get("priority"),
        v2=p["selected_words"],
        flag=flag,
        score=score,
        values=values,
        terms=terms,
        spans=partition(n, p["spans"], flag),
    )


def summarize(rows):
    totals = {k: 0 for k in (*BANDS, "outside")}
    counts = dict.fromkeys(totals, 0)
    for r in rows:
        for a, b, key in r["spans"]:
            totals[key] += b - a
        for key in {t[2] for t in r["spans"]}:
            counts[key] += 1
    paired = [r for r in rows if not r["gap"]]
    measured = [r for r in rows if r["measured"]]
    queue = sum(totals[k] for k in BANDS)
    v2, four = sum(r["v2"] for r in rows), sum(r["n"] for r in paired if r["flag"])
    if (
        totals["high"] + totals["contextual"] + totals["outside"] != v2
        or totals["high"] + totals["additional"] != four
        or queue != v2 - totals["outside"] + four - totals["high"]
    ):
        raise ValueError("Niespójny bilans priorytetów.")
    return dict(
        **totals,
        words=sum(r["n"] for r in rows),
        paragraphs=len(rows),
        measured=sum(r["n"] for r in measured),
        measured_paragraphs=len(measured),
        paired=sum(r["n"] for r in paired),
        paired_paragraphs=len(paired),
        screened=sum(r["screened"] for r in paired),
        v2=v2,
        four=four,
        queue=queue,
        queue_paragraphs=sum(bool(r["spans"]) for r in paired),
        counts=counts,
        measurement_paragraphs=sum(r["heavy"] for r in paired),
        measurement_queue=sum(r["heavy"] and bool(r["spans"]) for r in paired),
    )


def _link_passages(paragraphs, rows):
    """Connect touching v2 spans in narrative order, stopping at section boundaries."""
    run = []
    last = None

    def close():
        if len(run) > 1:
            info = [run[0][0]["id"], run[-1][0]["id"], sum(n for _, n in run)]
            for row, _ in run:
                row.setdefault("runs", []).append(info)
        run.clear()

    for p, row in zip(paragraphs, rows, strict=True):
        if last != p["section_id"] or not p["spans"]:
            close()
        last = p["section_id"]
        for a, b in p["spans"]:
            if a:
                close()
            run.append((row, b - a))
            if b != row["n"]:
                close()
    close()


def build(replay, rule, *, excerpts=None):
    """Return only numeric evidence, controlled labels and parser ordinals."""
    groups = defaultdict(list)
    rows = []
    narrative = [p for p in replay["paragraphs"] if not p["excluded"]]
    for p in narrative:
        if p["chapter_id"] in groups and p["chapter_id"] != next(reversed(groups)):
            raise ValueError("Niespójna kolejność rozdziałów.")
        group = groups[p["chapter_id"]]
        row = _row(p, len(groups), rule)
        group.append(row)
        rows.append(row)
        if excerpts is not None and row["spans"]:
            excerpts[row["id"]] = _excerpt(p["text"], row["spans"])
    languages = defaultdict(list)
    for p in narrative:
        if p["chapter_type"] == "abstract":
            languages[p["chapter_id"]].append(p["text"])
    _link_passages(narrative, rows)
    total = summarize(rows)
    if (total["v2"], total["measured"], total["words"]) != tuple(
        replay["summary"][k] for k in ("selected_words", "scored_words", "total_words")
    ):
        raise ValueError("Niezgodność priorytetów z odtworzonym pomiarem v2.")
    return dict(
        rule=rule["fingerprint"],
        threshold=rule["threshold"],
        intercept=rule["intercept"],
        cutoff=passages.CUTOFF,
        total=total,
        chapters=[summarize(g) for g in groups.values()],
        abstracts=[
            prepare._guesses(" ".join(languages[k]), "")[0] if k in languages else None
            for k in groups
        ],
        rows=rows,
    )
