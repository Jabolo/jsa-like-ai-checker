"""Descriptive v1/v2 checks. No extra inference or test-set threshold tuning."""

from collections import defaultdict
from io import BytesIO

from .. import passages, v2
from . import prepare


def chapter_counts(replay, legacy=None):
    """Count in the original v1 universe and again on the v2 narrative."""
    old = {r["id"]: r for r in legacy["paragraphs"]} if legacy else {}
    eligible = v2.series_candidates(legacy["paragraphs"]) if legacy else set()
    blocks = defaultdict(list)
    windows = defaultdict(list)
    for row in replay["paragraphs"]:
        blocks[row["chapter_id"]].append(row)
    for window in replay["windows"]:
        windows[window["chapter_id"]].append(window)
    checks = {}
    for key, block in blocks.items():
        stats = passages.summarize(block)
        if not stats["total_words"]:
            continue
        selected = [
            passages.select(block, windows[key], cutoff=c) for c in (1.0, passages.CUTOFF, 2.0)
        ]
        if selected[1] != stats["selected_words"]:
            raise ValueError("Nie udało się potwierdzić wyboru słów w rozdziale.")
        checks[key] = dict(
            narrative=stats["paragraphs"],
            measured=stats["scored_paragraphs"],
            eligible_words=stats["eligible_words"],
            individual=stats["individual_words"],
            passages=stats["passage_words"],
            overlap=stats["individual_words"] + stats["passage_words"] - selected[1],
            loose=selected[0],
            default=selected[1],
            strict=selected[2],
        )
        if legacy:
            measured = {p["id"] for p in block if old[p["id"]]["neural"]}
            narrative = {p["id"] for p in block if not p["excluded"]}
            now = {p["id"] for p in block if p["neural"] and not p["excluded"]}
            added = now - measured
            checks[key].update(
                old_measured=len(measured),
                old_possible=len(measured & eligible),
                removed=len(measured - narrative),
                removed_captions=sum(p["id"] in measured and p["kind"] == "caption" for p in block),
                lost=len((measured & narrative) - now),
                added=len(added),
                added_short=sum(p["id"] in added and p["short_paragraph"] for p in block),
            )
    return checks


def _reformat(raw):
    """Touch only an ephemeral, in-memory copy, with no change to the original file."""
    from docx import Document
    from docx.shared import Pt

    doc = Document(BytesIO(raw))
    count = 0
    for i, p in enumerate(doc.paragraphs, 1):
        p.paragraph_format.space_after = Pt(11)
        if i % 3 == 0:
            p.insert_paragraph_before(f"Rys. {i}.")
            count += 1
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue(), count


def layout_probe(raw, replay):
    """Compare exact section inputs, then replay unchanged evidence with new row IDs."""

    def rows(doc):
        return [r for r in doc["paragraphs"] if not r["excluded"]]

    def inputs(doc):
        return [
            (r["text"], r["section_id"], r["chapter_id"], r["kind"], r["short_paragraph"])
            for r in rows(doc)
        ]

    try:
        changed, markers = _reformat(raw)
        altered = prepare.prepare(changed, ".docx")
    except (prepare.PreparationError, KeyError, ValueError, OSError):
        return dict(status="unavailable")
    if inputs(altered) != inputs(replay):
        return dict(status="input_changed", markers=markers)
    original, after = rows(replay), rows(altered)
    for src, dst in zip(original, after, strict=True):
        if src["neural"]:
            dst["neural"] = src["neural"]
            dst["evidence"] = src["evidence"]
    altered["meta"] = dict(min_words=45)
    passages.analyze(altered)
    changed_spans = sum(a["spans"] != b["spans"] for a, b in zip(original, after, strict=True))
    return dict(status="same_inputs", markers=markers, rows=len(after), changed_spans=changed_spans)
