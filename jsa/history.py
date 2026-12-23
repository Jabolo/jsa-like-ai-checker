"""Private, local snapshots and ordered comparisons of measured paragraphs."""
from difflib import SequenceMatcher
from itertools import zip_longest
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

_METRICS = ("ppl", "top10_rate", "fast_detect_z", "fast_detect_z100")
_CONFIG = (
    "schema_version", "analyst_release", "model_id", "model_revision", "tokenizer",
    "tokenizer_revision", "precision", "max_tokens", "stride", "min_scored_tokens",
    "context_mode", "min_words", "runtime", "gpu",
)


def _path(root, run_id):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}", run_id):
        raise ValueError(f"Niepoprawny identyfikator analizy: {run_id!r}")
    path = root / "runs" / run_id
    if path.is_symlink():
        raise ValueError("Katalog analizy nie może być dowiązaniem")
    return path


def _summary(export, path):
    meta = export["meta"]
    total, scored = meta["total_words"], meta["scored_words"]
    return {
        **{k: meta.get(k) for k in (
            "run_id", "analysis_at", "source_file", "total_words", "scored_words",
            "model_revision", "precision", "context_mode",
        )},
        "coverage_pct": 100 * scored / total if total else None,
        "scored_paragraphs": sum(bool(p["neural"]) for p in export["paragraphs"]),
        "report": str(path / "report.html"),
    }


def save(root: Path, export: dict, html: str, aggregate=None) -> Path:
    """Publish a complete run atomically. The full export contains private text."""
    path = _path(root, export["meta"]["run_id"])
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if path.exists():
        raise FileExistsError(path)
    with TemporaryDirectory(dir=path.parent, prefix=".pending-") as tmp:
        for name, obj in (("full", export), ("summary", _summary(export, path))):
            with (Path(tmp) / f"{name}.json").open("w", encoding="utf-8") as file:
                json.dump(obj, file, ensure_ascii=False, allow_nan=False)
        if aggregate is not None:
            (Path(tmp) / "aggregate.json").write_text(json.dumps(aggregate, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        (Path(tmp) / "report.html").write_text(html, encoding="utf-8")
        Path(tmp).rename(path)
    return path


def history(root: Path) -> list[dict]:
    summaries = []
    for path in (root / "runs").glob("*/summary.json"):
        if path.parent.name.startswith(".") or path.parent.is_symlink():
            continue
        row = json.loads(path.read_text(encoding="utf-8"))
        row["report"] = str(path.parent / "report.html")
        summaries.append((row["analysis_at"], path.stat().st_mtime_ns, row))
    summaries.sort(key=lambda t: t[:2], reverse=True)
    return [t[2] for t in summaries]


def _pairs(old, new):
    # Anchor unchanged paragraphs by text, not their ordinal (which shifts on insertion).
    matcher = SequenceMatcher(None, [p["text"] for p in old], [p["text"] for p in new],
                              autojunk=False)
    for tag, i, j, k, l in matcher.get_opcodes():
        left, right = old[i:j], new[k:l]
        if tag == "replace" and len(left) != len(right) and len(left) * len(right) <= 1024:
            # Align edits mixed with insertions using shared words, preserving order.
            words = [set(p["text"].casefold().split()) for p in left + right]
            m, n = len(left), len(right)
            scores = [[0.0] * (n + 1) for _ in range(m + 1)]
            for a in range(m - 1, -1, -1):
                for b in range(n - 1, -1, -1):
                    x, y = words[a], words[m+b]
                    weight = 0.001 + len(x & y) / max(1, len(x | y))
                    scores[a][b] = max(scores[a+1][b], scores[a][b+1],
                                       scores[a+1][b+1] + weight)
            a = b = 0
            while a < m and b < n:
                if scores[a][b] == scores[a+1][b]:
                    yield left[a], None
                    a += 1
                elif scores[a][b] == scores[a][b+1]:
                    yield None, right[b]
                    b += 1
                else:
                    yield left[a], right[b]
                    a += 1
                    b += 1
            left, right = left[a:], right[b:]
        yield from zip_longest(left, right)


def _delta(new, old):
    return new - old if new is not None and old is not None else None


def diff(root: Path, before: str, after: str) -> dict:
    """Deltas are after minus before. Top-10 and coverage use percentage points."""
    paths = [_path(root, run_id) for run_id in (before, after)]
    old, new = [json.loads((p / "full.json").read_text(encoding="utf-8")) for p in paths]
    a, b = _summary(old, paths[0]), _summary(new, paths[1])
    changes = {key: [old["meta"].get(key), new["meta"].get(key)] for key in _CONFIG
               if old["meta"].get(key) != new["meta"].get(key)}
    warnings = []
    if any(item["meta"].get("mixed_runtime") for item in (old, new)):
        warnings.append("Połączono pomiary z różnych wersji bibliotek.")
    if changes:
        warnings.append("Różne ustawienia pomiaru: " + ", ".join(changes))
    if not (a["scored_paragraphs"] and b["scored_paragraphs"]):
        warnings.append("Brak pomiarów w co najmniej jednej analizie.")
    counts = dict.fromkeys(("added", "removed", "changed", "unchanged"), 0)
    rows = []
    measured = [[p for p in data["paragraphs"] if p["neural"]] for data in (old, new)]
    for left, right in _pairs(*measured):
        if left is None:
            status = "added"
        elif right is None:
            status = "removed"
        else:
            status = "unchanged" if left["text"] == right["text"] else "changed"
        counts[status] += 1
        x, y = [{k: p["neural"].get(k) for k in _METRICS} if p else None
                for p in (left, right)]
        rows.append({
            "status": status, "before_id": left and left["id"], "after_id": right and right["id"],
            "before": x, "after": y,
            "delta": {k: _delta(y[k], x[k]) for k in _METRICS} if x and y else None,
        })
    return {
        "before": a, "after": b, "coverage_delta_pp": _delta(b["coverage_pct"], a["coverage_pct"]),
        "comparable": not warnings, "config_changes": changes, "warnings": warnings,
        "scope": "scored_paragraphs", "counts": counts, "paragraphs": rows,
    }
