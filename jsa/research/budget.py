"""Offline v3.1 reading workload and retrieval. No training or release authority."""

from collections import defaultdict
from random import Random
from statistics import fmean, quantiles

_RANK = {"high": 0, "contextual": 1, "additional": 2, "outside": 3}
_HUMAN = ("H0", "H1")
_ARMS = (*_HUMAN, *(f"A{i}" for i in range(1, 8)))
_STRATA = {"all": {"M0", "M1", "M2"}, "M2": {"M2"}, "other": {"M0", "M1"}}


def replay(rows, percent, version):
    """Charge each paragraph once. Stop before the first unaffordable paragraph."""
    if (
        type(percent) is not int
        or percent not in (5, 10, 20, 100)
        or version not in ("v2", "v3")
    ):
        raise ValueError("Unsupported budget or reader")
    queue = []
    seen = set()
    words = 0
    for row in rows:
        pid, n = row["id"], row["n"]
        if (
            not isinstance(pid, str)
            or not pid
            or pid in seen
            or type(n) is not int
            or n < 0
        ):
            raise ValueError("Invalid chapter row")
        seen.add(pid)
        words += n
        if type(row["v2"]) is not int or not 0 <= row["v2"] <= n:
            raise ValueError("Invalid v2 count")
        rank, end, baseline = 3, 0, 0
        for a, b, band in row["spans"]:
            if (
                type(a) is not int
                or type(b) is not int
                or not end <= a < b <= n
                or band not in _RANK
                or (band == "outside") != bool(row.get("gap"))
            ):
                raise ValueError("Invalid highlight")
            rank, end = min(rank, _RANK[band]), b
            if band != "additional":
                baseline += b - a
        if baseline != row["v2"]:
            raise ValueError("Inconsistent v2 highlights")
        if version == "v2" and row["v2"]:
            queue.append((0, pid, n))
        elif version == "v3" and rank < 3 and not row.get("gap"):
            queue.append((rank, pid, n))
    remaining = words * percent // 100
    opened = []
    for _, pid, n in sorted(queue, key=lambda x: x[0]):
        if n > remaining:
            break
        remaining -= n
        opened.append(pid)
    return opened


def _union(intervals, n):
    """Unique intervention words in a paragraph, in half-open word coordinates."""
    count = end = 0
    for a, b in sorted(intervals):
        if type(a) is not int or type(b) is not int or not 0 <= a < b <= n:
            raise ValueError("Invalid intervention range")
        count += max(0, b - max(a, end))
        end = max(b, end)
    return count


def _observations(case, percent):
    rows = case["rows"]
    groups, targets = case["original_m"], case["targets"]
    queues = [set(replay(rows, percent, version)) for version in ("v2", "v3")]
    sizes = {r["id"]: r["n"] for r in rows}
    if (
        not sum(sizes.values())
        or sizes.keys() != groups.keys()
        or not targets.keys() <= sizes.keys()
    ):
        raise ValueError("Missing or unexpected paragraph")
    if not set(groups.values()) <= _STRATA["all"]:
        raise ValueError("Unknown original stratum")
    weights = {p: _union(intervals, sizes[p]) for p, intervals in targets.items()}
    human = case["arm"] in _HUMAN
    if human == bool(sum(weights.values())):
        raise ValueError(
            "Interventions require targets and human controls must have none"
        )
    if human:
        weights = sizes
    for group, allowed in _STRATA.items():
        w = {p: n for p, n in weights.items() if groups[p] in allowed}
        if total := sum(w.values()):
            yield group, tuple(sum(w.get(p, 0) for p in q) / total for q in queues)


def _estimate(families, draws, seed):
    # Average chapters/variants within each family, then weight families equally.
    pairs = [tuple(map(fmean, zip(*families[key]))) for key in sorted(families)]
    n = len(pairs)
    v2, v3 = map(fmean, zip(*pairs))
    delta = [b - a for a, b in pairs]
    ci = None
    if n >= 2:
        rng = Random(seed)
        boot = [fmean(rng.choices(delta, k=n)) for _ in range(draws)]
        cuts = quantiles(boot, n=40, method="inclusive")
        ci = [cuts[0], cuts[-1]]
    return dict(families=n, v2=v2, v3=v3, delta=fmean(delta), ci95=ci)


def evaluate(cases, percent=10, *, draws=10000, seed=31):
    """Estimate paired changes in fractions reached, grouped by original stratum.

    Each case is a complete chapter with keys family (independent cluster ID),
    arm (H0/H1 control or A1..A7 intervention), rows (dashboard data),
    original_m (paragraph ID to original M0/M1/M2), targets (paragraph ID to
    [start, end) intervention intervals, empty for controls). Include ineligible
    paragraphs. Strata with no denominator are omitted, never imputed as zero.
    Report descriptive percentile intervals even in small pilots. Individual
    criteria do not establish adequate power, provenance, or validation.
    """
    if type(draws) is not int or draws < 1000 or type(seed) is not int:
        raise ValueError("Use at least 1000 draws and an integer seed")
    buckets = defaultdict(lambda: defaultdict(list))
    for case in cases:
        family, arm = case["family"], case["arm"]
        if not isinstance(family, str) or not family.strip() or arm not in _ARMS:
            raise ValueError("Invalid family or arm")
        metric = "human_workload" if arm in _HUMAN else "recall"
        for group, pair in _observations(case, percent):
            for key in (metric, arm):
                buckets[key, group][family].append(pair)
    if not buckets:
        raise ValueError("No cases")
    pooled, by_arm = {}, {}
    for (key, group), families in buckets.items():
        container = by_arm if key in _ARMS else pooled
        container.setdefault(key, {})[group] = _estimate(families, draws, seed)
    gates = {}
    for group in _STRATA:
        stat = pooled.get("recall", {}).get(group)
        result = None
        if percent == 10 and stat and stat["ci95"]:
            lower = stat["ci95"][0]
            result = (
                (stat["delta"] >= 0.05 and lower > 0)
                if group == "all"
                else lower > -0.02
            )
        gates[group] = result
    return dict(
        percent=percent,
        draws=draws,
        seed=seed,
        pooled=pooled,
        by_arm=by_arm,
        proposed_gates=gates,
    )
