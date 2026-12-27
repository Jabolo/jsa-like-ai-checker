"""Checker v2 command, versioned exports and matching legacy baseline."""

from collections import Counter, defaultdict
from datetime import datetime, timezone
from itertools import groupby
import json
from uuid import uuid4

from . import cache, dashboard_v2, engine, extract_v2, history, model, passages

RELEASE = "checker-v2.0-experimental"


def series_candidates(rows):
    # Structural upper bound, before the v1 low-PPL test.
    eligible = set()
    for sid, run in groupby(
        rows, lambda p: p["section_id"] if p["neural"] and not p["is_caption"] else None
    ):
        chunk = list(run)
        if sid and len(chunk) >= 3:
            eligible.update(p["id"] for p in chunk)
    return eligible


def legacy(data, sha, narrative=None, sections=None):
    meta = data["meta"]
    if (
        meta.get("source_sha256") != sha
        or meta.get("schema_version") != 3
        or meta.get("report_mode") != "full"
    ):
        raise ValueError("Wymagany pełny raport v1 tego samego pliku.")
    # Mirror the five map bands in report.py, including midpoint ties.
    rows = data["paragraphs"]
    if any("review_series" not in p or "is_caption" not in p for p in rows):
        raise ValueError(
            "Ten historyczny raport nie zawiera reguł wyboru v1. Użyj nowszego pomiaru."
        )
    scored = [p for p in rows if p["neural"]]
    extras = {p["id"] for p in scored if not p["is_caption"] and not p["review_series"]}
    for metric in ("ppl", "top10_rate", "fast_detect_z"):
        ordered = sorted(scored, key=lambda p: p["neural"][metric], reverse=metric == "ppl")
        red = set()
        start = 0
        for _, group in groupby(ordered, lambda p: p["neural"][metric]):
            chunk = list(group)
            if (start + (len(chunk) - 1) / 2) >= 0.8 * len(ordered):
                red.update(p["id"] for p in chunk)
            start += len(chunk)
        extras &= red
    eligible = series_candidates(rows)

    def totals(block):
        series = sum(p["word_count"] for p in block if p["review_series"])
        extra = sum(p["word_count"] for p in block if p["id"] in extras)
        return dict(
            total_words=sum(p["word_count"] for p in block if not p["excluded"]),
            scored_words=sum(p["word_count"] for p in block if p["neural"]),
            eligible_words=sum(p["word_count"] for p in block if p["id"] in eligible),
            series_words=series,
            extra_words=extra,
            selected_words=series + extra,
        )

    groups = defaultdict(list)
    by_section = extract_v2.chapter_ids(data["sections"])
    for p in rows:
        groups[by_section[p["section_id"]]].append(p)
    result = dict(
        run_id=meta["run_id"],
        **totals(rows),
        chapters=[dict(id=k, **totals(v)) for k, v in groups.items()],
    )
    if sections is not None:

        def outline(items):
            return [(s["id"], s["level"], s.get("title")) for s in items]

        if outline(data["sections"]) != outline(sections):
            result["chapters"] = []
            return result
    # Only show common-scope numbers when every scored v1 paragraph can be
    # mapped to a v2 record. V1 did not export the text of unscored paragraphs.
    if (
        narrative is not None
        and len(rows) == len(narrative)
        and all(
            a["id"] == b["id"]
            and a["section_id"] == b["section_id"]
            and (not a["neural"] or (a["text"] == b["text"] and a["word_count"] == b["word_count"]))
            for a, b in zip(rows, narrative)
        )
    ):
        ids = {p["id"] for p in narrative if not p["excluded"]}

        def matched(block):
            metrics = totals([p for p in block if p["id"] in ids])
            return {k: v for k, v in metrics.items() if k != "total_words"}

        result["on_narrative"] = matched(rows)
        for c in result["chapters"]:
            c["on_narrative"] = matched(groups[c["id"]])
    return result


def aggregate(data):
    """Whitelist fields. No file names, titles, display text, token offsets or losses."""
    meta = {
        k: data["meta"][k]
        for k in (
            "run_id",
            "analysis_at",
            "schema_version",
            "analyst_release",
            "model_id",
            "model_revision",
            "precision",
            "min_words",
            "context_mode",
            "calibrated",
        )
    }
    return dict(
        meta=dict(meta, report_mode="aggregate"),
        summary=data["summary"],
        chapters=[{k: v for k, v in c.items() if k != "title"} for c in data["chapters"]],
        sensitivity=data["sensitivity"],
        baseline=data["baseline"],
        windows=data["windows"],
        paragraphs=[
            {
                k: p[k]
                for k in (
                    "id",
                    "section_id",
                    "chapter_id",
                    "kind",
                    "citations",
                    "word_count",
                    "excluded",
                    "short_paragraph",
                    "neural",
                    "opening",
                    "individual",
                    "spans",
                    "selected_words",
                    "window_words",
                    "passage_words",
                    "eligible_words",
                )
            }
            for p in data["paragraphs"]
        ],
    )


def read_run(root, key):
    return json.loads((history._path(root, key) / "full.json").read_text(encoding="utf-8"))


def references(root, keys, sha, minimum):
    docs = []
    seen = {sha}
    for key in keys:
        d = read_run(root, key)
        meta = d["meta"]
        required = dict(
            analyst_release=RELEASE,
            schema_version=4,
            report_mode="full",
            context_mode="sekcja",
            precision="NF4",
            min_words=minimum,
            model_id=model.MODEL_ID,
            model_revision=model.MODEL_REVISION,
            tokenizer_revision=model.MODEL_REVISION,
            max_tokens=model.MAX_TOKENS,
            min_scored_tokens=model.MIN_SCORED_TOKENS,
            stride=model.WINDOW_STRIDE,
        )
        if (
            any(meta.get(k) != value for k, value in required.items())
            or not meta.get("source_sha256")
            or meta["source_sha256"] in seen
        ):
            raise ValueError("Niezgodny pomiar referencyjny, duplikat lub badany dokument.")
        seen.add(meta["source_sha256"])
        docs.append(d)
    return docs


def check(args, root):
    source = args.file
    suffix = source.suffix.lower()
    if suffix not in engine.INPUT_SUFFIXES or args.min_words < 1:
        raise ValueError("Wymagany DOCX lub Markdown oraz min-words >= 1")
    raw = source.read_bytes()
    sha = cache.digest(raw)
    sections, rows, info = extract_v2.extract(raw, suffix, args.min_words)
    baseline = legacy(read_run(root, args.baseline), sha, rows, sections) if args.baseline else None
    refs = references(root, args.reference, sha, args.min_words)
    if args.preview:
        return dict(
            source=source.name,
            records=len(rows),
            kinds=Counter(p["kind"] for p in rows),
            narrative_words=sum(p["word_count"] for p in rows if not p["excluded"]),
            citations=sum(p["citations"] for p in rows),
            warnings=info["warnings"],
            reference_count=len(refs),
            baseline=baseline,
        )
    measured = extract_v2.measure(root, sections, rows, args.refresh)
    meta = dict(
        measured,
        schema_version=4,
        analyst_release=RELEASE,
        calibrated=False,
        analysis_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        run_id=uuid4().hex,
        context_mode="sekcja",
        precision="NF4",
        min_words=args.min_words,
        input_format=suffix[1:],
        source_sha256=sha,
        source_file=source.name,
        extraction=info,
        reference_ids=args.reference,
        report_mode="full",
    )
    data = passages.analyze(
        dict(meta=meta, sections=sections, paragraphs=rows, baseline=baseline), refs
    )
    for k in ("total_words", "scored_words"):
        meta[k] = data["summary"][k]
    directory = history.save(root, data, dashboard_v2.render_report(data), aggregate(data))
    return dict(
        data["summary"],
        **{
            k: meta[k]
            for k in ("run_id", "model_ran", "computed_groups", "cached_groups", "mixed_runtime")
        },
        report=str(directory / "report.html"),
        metrics=str(directory / "aggregate.json"),
    )
