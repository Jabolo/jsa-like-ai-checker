"""Pure, document-relative review annotations for exported paragraphs."""

from math import isfinite
import re

CAPTION = re.compile(r"^(?:rysunek|rys\.?|zdjęcie|wykres|tabela)\s*[0-9]", re.IGNORECASE)
REVIEW_RULE = (
    "Seria obejmuje co najmniej trzy kolejne ocenione akapity w jednej sekcji "
    "z najniższej tercji PPL w całym dokumencie; remisy dzielą rangę środkową. "
    "Podpisy, nieznany status podpisu i akapity bez wyniku przerywają serię. "
    "Podpisy z wynikiem uczestniczą w rankingu. Przy mniej niż trzech wynikach "
    "lub identycznych wynikach serie nie są wyznaczane. To wskazówka do przeglądu, nie ocena autorstwa."
)
REVIEW_REASON = "Co najmniej trzy kolejne akapity w tej sekcji należą do najniższej tercji PPL dokumentu."


def _ppl(paragraph):
    neural = paragraph.get("neural")
    value = neural.get("ppl") if isinstance(neural, dict) else None
    if (paragraph.get("excluded") or paragraph.get("short_paragraph") or
            isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value)):
        return None
    return value


def with_review(data):
    """Return copied top-level, metadata, and paragraph dictionaries.

    Nested values are shared and must be treated as read-only by callers.
    Text-free legacy records with no caption flag have unknown caption status and
    therefore cannot participate in a series. Their PPL still affects the ranking.
    """
    result = {**data, "meta": {**data.get("meta", {})},
              "paragraphs": [dict(p) for p in data["paragraphs"]]}
    paragraphs = result["paragraphs"]
    for p in paragraphs:
        flag = p.get("is_caption")
        if p.get("caption_known") is False:
            caption = False
            caption_known = False
        elif isinstance(flag, bool):
            caption = flag
            caption_known = True
        elif isinstance(p.get("text"), str):
            caption = bool(CAPTION.match(p["text"]))
            caption_known = True
        else:
            caption = False
            caption_known = False
        p.update(is_caption=caption, caption_known=caption_known, review_series=None, review_reason=None)
        value = _ppl(p)
        p['paragraph_kind'] = ('excluded' if p.get('excluded') else
                               'unscored' if value is None else
                               'caption' if caption else
                               'measurement' if p.get('is_measurement') else 'prose')
        p['local_ppl_delta'] = None
    result.setdefault("meta", {})["review_rule"] = REVIEW_RULE

    # Only directly adjacent scored records in the same section are neighbors.
    for i, p in enumerate(paragraphs):
        value = _ppl(p)
        if value is None:
            continue
        neighbors = [_ppl(paragraphs[j]) for j in (i - 1, i + 1)
                     if 0 <= j < len(paragraphs)
                     and paragraphs[j].get('section_id') == p.get('section_id')]
        neighbors = [v for v in neighbors if v is not None]
        if neighbors:
            p['local_ppl_delta'] = value - sum(neighbors) / len(neighbors)

    rows = []
    for i, p in enumerate(paragraphs):
        value = _ppl(p)
        if value is not None:
            rows.append((value, i))
    rows.sort()
    if len(rows) < 3 or rows[0][0] == rows[-1][0]:
        return result
    first_group = set()
    i = 0
    while i < len(rows):
        end = i + 1
        while end < len(rows) and rows[end][0] == rows[i][0]:
            end += 1
        if ((i + end - 1) / 2) / len(rows) < 1 / 3:
            first_group.update(index for _, index in rows[i:end])
        i = end

    run = []
    series = 0

    def flush():
        nonlocal series
        if len(run) >= 3:
            series += 1
            for index in run:
                paragraphs[index]["review_series"] = series
                paragraphs[index]["review_reason"] = REVIEW_REASON
        run.clear()

    for index, p in enumerate(paragraphs):
        if run and paragraphs[run[0]].get("section_id") != p.get("section_id"):
            flush()
        if index in first_group and p["caption_known"] and not p["is_caption"]:
            run.append(index)
        else:
            flush()
    flush()
    return result
