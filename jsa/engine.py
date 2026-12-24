"""Document processing and export independent of the inference backend."""

import re
from datetime import datetime, timezone
from math import isfinite
from uuid import uuid4

from .parser import analyze_paragraph_style, parse_docx_thesis, parse_markdown_thesis
from .review import with_review

PIPELINE_RELEASE = "2026-12-24-google-headings-v3"
INPUT_SUFFIXES = {".md", ".markdown", ".docx"}
MEASUREMENT_RULE = (
    "Co najmniej dwie wartości z rozpoznaną jednostką (np. mg/L, °C, %) lub zapisy wartości p. "
    "Etykieta orientacyjna, bez wpływu na ocenę modelu lub klaster."
)
NUMBER = r"[+−-]?\d+(?:[.,]\d+)?"
MEASUREMENT_PATTERNS = (
    re.compile(
        rf"(?<![\w.,])(?P<value>{NUMBER})\s*"
        r"(?:(?:[µμumnk]?(?-i:g)|[µμumn]?mol)(?:\s*/\s*m?l)?|[µμm]?l|°\s*c|rpm|%|"
        r"(?-i:[nµμum]?s)|min|h|k?hz|mbps|gbps|[kmgt]i?b|"
        r"op\.?/s|req\.?/s|żąd\.?/s|usd|pln|eur)(?![\w/])",
        re.IGNORECASE,
    ),
    re.compile(rf"(?<!\w)p\s*(?:<=|>=|[=<>≤≥])\s*(?P<value>{NUMBER})(?!\w|[.,]\d)", re.IGNORECASE),
)


def is_measurement_paragraph(text):
    values = {match.span("value") for pattern in MEASUREMENT_PATTERNS for match in pattern.finditer(text)}
    return len(values) >= 2


def parse_ppl_threshold(value):
    clean = value.strip().replace(",", ".")
    if not clean:
        return None
    try:
        threshold = float(clean)
    except ValueError as exc:
        raise ValueError("Podaj liczbę w polu PROG_PPL albo pozostaw je puste.") from exc
    if not isfinite(threshold) or threshold <= 1:
        raise ValueError("Próg PPL musi być skończoną liczbą większą od 1.")
    return threshold


def extract_document(raw, suffix, min_words):
    if suffix == '.docx':
        return parse_docx_thesis(raw, min_words)
    sections, paragraphs = parse_markdown_thesis(raw.decode('utf-8-sig'), min_words)
    return sections, paragraphs, {'tables': None, 'images': None, 'warnings': []}


def assemble(sections, paragraphs, input_info, model_metadata, context, min_words, suffix, source_name):
    """Finalize scored records in place and attach the original notebook metadata."""
    for p in paragraphs:
        p.setdefault("neural", None)
        p["is_measurement"] = p["neural"] is not None and is_measurement_paragraph(p["text"])
    return {
        "source_name": source_name,
        "sections": sections,
        "paragraphs": paragraphs,
        "meta": {
            **model_metadata,
            "schema_version": 3,
            "analyst_release": PIPELINE_RELEASE,
            "run_id": uuid4().hex,
            "analysis_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "context_mode": context,
            "min_words": min_words,
            "measurement_rule": MEASUREMENT_RULE,
            "input_format": suffix.lstrip("."),
            "extraction": input_info,
            "total_words": sum(p["word_count"] for p in paragraphs if not p["excluded"]),
            "scored_words": sum(p["word_count"] for p in paragraphs if p["neural"]),
            "calibrated": False,
        },
    }


def with_style(analysis):
    if not any(p["neural"] for p in analysis["paragraphs"]):
        return analysis
    if analysis.get("style_model"):
        return analysis
    try:
        import spacy
        nlp_style = spacy.load("pl_core_news_md")
    except (ImportError, OSError) as exc:
        raise RuntimeError("Profil stylu wymaga uruchomienia opcjonalnej instalacji spaCy w sekcji 1.") from exc
    paragraphs = [
        {**p, "style": analyze_paragraph_style(p["text"], nlp_style)} if p["neural"] else p
        for p in analysis["paragraphs"]
    ]
    return {**analysis, "style_model": f"pl_core_news_md {nlp_style.meta['version']}", "paragraphs": paragraphs}


def make_export(analysis, mode, threshold, style_enabled=False):
    analysis = with_review(analysis)
    include_text = mode == "full"
    meta = {
        **analysis["meta"],
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ppl_review_threshold": threshold,
        "report_mode": mode,
    }
    if include_text:
        meta["source_file"] = analysis["source_name"]
        if style_enabled and analysis.get("style_model"):
            meta["style_model"] = analysis["style_model"]
    records = []
    for p in analysis["paragraphs"]:
        keys = (
            "id", "section_id", "word_count", "excluded", "exclude_reason",
            "short_paragraph", "neural", "is_measurement", "is_caption",
            "caption_known", "review_series", "review_reason", "paragraph_kind", "local_ppl_delta",
        )
        record = {key: p[key] for key in keys}
        if include_text and p["neural"]:
            record.update(text=p["text"], tokens=p["tokens"], source_line=p.get("source_line"))
            if style_enabled and "style" in p:
                record["style"] = p["style"]
        records.append(record)
    return {
        "meta": meta,
        "sections": [
            {
                "id": s["id"], "level": s["level"],
                "title": s["title"] if include_text else f"Sekcja {i}",
            }
            for i, s in enumerate(analysis["sections"], 1)
        ],
        "paragraphs": records,
    }
