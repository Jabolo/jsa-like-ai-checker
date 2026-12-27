"""Offline v3.1 overlay. No training, model dispatch or changes to v3 ranks."""

from hashlib import sha256
import json
from pathlib import Path

from . import budget, technical

LOCK = Path(__file__).with_name("results31.json")


def protocol(rule=None):
    raw = LOCK.read_bytes()
    spec = json.loads(raw)
    if rule is not None and rule != spec["rule"]:
        raise ValueError("Inna reguła niż w protokole v3.1.")
    for name, digest in spec["files"].items():
        if sha256((LOCK.parent.parent / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Zmieniono plik protokołu v3.1 ({name}).")
    return sha256(raw).hexdigest()


def enrich(plan, replay):
    fingerprint = protocol(plan["rule"])
    paragraphs = (p for p in replay["paragraphs"] if not p["excluded"])
    for row, p in zip(plan["rows"], paragraphs, strict=True):
        if row["id"] != p["id"]:
            raise ValueError("Niezgodna kolejność akapitów.")
        n = technical.measurement_count(p["text"])
        row.update(
            measurements=n,
            m=f"M{min(n, 2)}",
            peers=len((p.get("peer_group") or {}).get("key", [])),
        )
    plan.update(
        v31=True,
        protocol=fingerprint,
        validated=False,
        reviews=[
            review([r for r in plan["rows"] if not i or r["chapter"] == i])
            for i in range(len(plan["chapters"]) + 1)
        ],
    )


def review(rows):
    lengths = {r["id"]: r["n"] for r in rows}

    def workload(percent, version):
        ids = budget.replay(rows, percent, version)
        return dict(words=sum(lengths[i] for i in ids), paragraphs=len(ids))

    def breakdown(group):
        paired = [r for r in group if not r["gap"]]
        return dict(
            paragraphs=len(group),
            words=sum(r["n"] for r in group),
            paired=len(paired),
            paired_words=sum(r["n"] for r in paired),
            v2=sum(r["v2"] for r in paired),
            highlighted=sum(b - a for r in paired for a, b, _ in r["spans"]),
            opened=sum(r["n"] for r in paired if r["spans"]),
            fallback=sum(r["peers"] < 4 for r in paired),
        )

    return dict(
        strata={
            m: breakdown([r for r in rows if r["m"] == m]) for m in ("M0", "M1", "M2")
        },
        budgets={
            str(b): {v: workload(b, v) for v in ("v2", "v3")} for b in (5, 10, 20, 100)
        },
    )


def audit(cases):
    """Report label agreement on originals only, with one vote per labelled paragraph."""
    labels = ("M0", "M1", "M2")
    matrix = {g: dict.fromkeys(labels, 0) for g in labels}
    for case in cases:
        if case["arm"] == "H0":
            for row in case["rows"]:
                matrix[case["original_m"][row["id"]]][row["m"]] += 1
    f1 = []
    for group in labels:
        actual = sum(matrix[group].values())
        if actual:
            predicted = sum(row[group] for row in matrix.values())
            f1.append(2 * matrix[group][group] / (actual + predicted))
    return dict(matrix=matrix, macro_f1=sum(f1) / 3 if len(f1) == 3 else None)


def evaluate_file(args, root):
    """Aggregate only. Input provenance and family independence require separate review."""
    fingerprint = protocol()
    path = args.file
    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_size > 64 * 1024 * 1024
    ):
        raise ValueError("Oczekiwano lokalnego pliku JSON do 64 MiB.")
    try:
        data = json.loads(path.read_bytes())
        if data["protocol"] != fingerprint:
            raise ValueError("protocol")
        cases = data["cases"]
        results = [budget.evaluate(cases, b) for b in (10, 5, 20, 100)]
        accuracy = audit(cases)
        words = sum(r["n"] for c in cases for r in c["rows"])
        measured = sum(
            r["n"] for c in cases for r in c["rows"] if r["measured"] is True
        )
        paired = sum(r["n"] for c in cases for r in c["rows"] if not r["gap"])
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("Niezgodny protokół lub format danych v3.1.") from exc
    return dict(
        protocol=fingerprint,
        validated=False,
        analysis="descriptive",
        measured_fraction=measured / words,
        paired_fraction=paired / words,
        measurement_audit=accuracy,
        budgets=results,
    )
