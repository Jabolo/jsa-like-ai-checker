"""Whole-paragraph comparisons, kept separate from the window classifier."""

from collections import defaultdict
from statistics import median
import math

from . import batch, cohort, features

SIGNALS = ("ppl", "nll_mean", "top10_rate", "fast_detect_z100", "nll_smooth_std")


def describe(rows):
    observed = [p["neural"] for p in rows if not p["excluded"] and p.get("neural")]
    if not observed:
        return None
    n = sum(p["token_count"] for p in observed)
    mean = math.fsum(p["nll_sum"] for p in observed) / n
    return dict(
        paragraphs=len(observed),
        tokens=n,
        ppl=math.exp(mean),
        nll_mean=mean,
        top10_rate=math.fsum(p["top10_rate"] * p["token_count"] for p in observed) / n,
        fast_detect_z100=median(p["fast_detect_z100"] for p in observed),
        nll_smooth_std=median(p["nll_smooth_std"] for p in observed),
    )


def reference(root, db, rows, expected_runtime):
    """Family-balanced medians from verified development evidence only."""
    strata = defaultdict(lambda: defaultdict(list))
    for m in rows:
        if m["label"] not in ("historical", "human") or m["partition"] != "development":
            continue
        doc = cohort.doc(db, m)
        run = batch.score([doc], root / "checkpoints", cache_only=True, execute=True)
        if run["runtime_signatures"] != [expected_runtime]:
            raise ValueError("Inne środowisko źródłowych pomiarów akapitów.")
        opening = True
        last = None
        for p in doc["paragraphs"]:
            if p["excluded"]:
                continue
            opening = last != p["section_id"]
            last = p["section_id"]
            if not p.get("neural"):
                continue
            n = p["word_count"]
            band = "1-44" if n < 45 else "45-89" if n < 90 else "90-149" if n < 150 else "150+"
            strata[band, p["chapter_type"], m["discipline"], opening][m["group"]].append(
                p["neural"]
            )
    groups = []
    for (band, chapter, discipline, opening), families in sorted(strata.items()):
        if len(families) < features.MIN_FAMILIES:
            continue
        summaries = {
            k: features._stats(median(n[k] for n in group) for group in families.values())
            for k in SIGNALS
        }
        groups.append(
            dict(
                size=band,
                chapter_type=chapter,
                discipline=discipline,
                opening=opening,
                families=len(families),
                units=sum(map(len, families.values())),
                stats=summaries,
            )
        )
    return groups
