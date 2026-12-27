"""Structural inventory. Never send the original display layer to inference."""

import re
from . import engine
from .parser import WORD_RE, parse_docx_thesis

# A prose reference ("Wykres 2 przedstawia ...") is not a caption.
_LABEL = re.compile(
    r"^(?:rysunek|rys\.?|zdjęcie|wykres|tabela|fig(?:ure)?\.?|table)\s*"
    r"\d+(?:\.\d+)*(?:\s*[:.\-–—]|\s*$)",
    re.I,
)
_KINDS = {
    "tabela": ("table", "Tabela poza oceną prozy"),
    "lista": ("list", "Element listy"),
    "brak_prozy": ("graphic", "Grafika lub brak prozy"),
    "bibliografia": ("bibliography", "Bibliografia"),
    "cytat_blokowy": ("quote", "Cytat blokowy"),
}


def chapter_ids(sections):
    """Treat the synthetic preamble separately even for outlines starting at H2."""
    stack = []
    chapters = {}
    for section in sections:
        if section["id"] == "sec_0":
            chapters["sec_0"] = "sec_0"
            continue
        while stack and stack[-1]["level"] >= section["level"]:
            stack.pop()
        stack.append(section)
        chapters[section["id"]] = stack[0]["id"]
    return chapters


def extract(raw, suffix, min_words=45):
    if suffix == ".docx":
        sections, rows, info = parse_docx_thesis(raw, min_words, inventory=True)
    else:
        sections, rows, info = engine.extract_document(raw, suffix, min_words)
    by_id = chapter_ids(sections)
    apparatus = {
        s["id"]
        for s in sections
        if re.match(
            r"^(?:spis (?:treści|rysunków|tabel|wykresów|zdjęć|załączników)|skróty|"
            r"wykaz skrótów|oświadczenie|załączniki|table of contents|list of (?:tables|figures))\b",
            s["title"],
            re.I,
        )
    }
    # Avoid including administrative pages in the model's narrative baseline.
    for s in sections:
        block = [
            p
            for p in rows
            if p["section_id"] == s["id"]
            and not p["excluded"]
            and not p.get("caption_style")
            and not _LABEL.match(p["text"])
        ]
        if (
            s["id"] == "sec_0"
            and len(sections) > 1
            and any(re.search(r"^(promotor|opiekun|autor)\s*:", p["text"], re.I) for p in block)
        ):
            apparatus.add(s["id"])
        if any(re.match(r"^oświadczenie(?:\s|$)", p["text"], re.I) for p in block[:5]) or {
            "oświadczenie",
            "numer albumu",
        } <= {p["text"].strip().lower() for p in block}:
            apparatus.add(s["id"])
    for p in rows:
        p.setdefault("original", p["text"])
        p.setdefault("citations", 0)
        p["chapter_id"] = by_id[p["section_id"]]
        if p["excluded"]:
            kind, why = _KINDS.get(
                p["exclude_reason"], ("other", "Poza prozą · " + p["exclude_reason"])
            )
        elif p.get("caption_style") or _LABEL.match(p["text"]):
            kind, why = "caption", "Podpis ilustracji lub tabeli"
        elif p["chapter_id"] in apparatus or p["section_id"] in apparatus:
            kind, why = "other", "Strona formalna, spis lub załączniki"
        elif not WORD_RE.search(p["text"]):
            kind, why = "other", "Brak słów"
        else:
            kind = "measurement" if engine.is_measurement_paragraph(p["text"]) else "prose"
            why = None
        p.update(
            kind=kind,
            reason=why,
            excluded=why is not None,
            is_caption=kind == "caption",
            is_measurement=kind == "measurement",
            neural=None,
        )
    return sections, rows, info


def measure(root, sections, rows, refresh=False):
    from . import cache

    # Short paragraphs contribute token evidence to passages, never standalone alerts.
    targets = [dict(p, short_paragraph=False, evidence=True) for p in rows if not p["excluded"]]
    if not targets:
        raise ValueError("Brak prozy do analizy.")
    meta = cache.measure(root, sections, targets, "sekcja", "NF4", 0, refresh)
    by_id = {p["id"]: p for p in targets}
    for p in rows:
        if not p["excluded"]:
            scored = by_id[p["id"]]
            p["neural"] = scored["neural"]
            if p["neural"]:
                p["evidence"] = p["neural"].pop("evidence")
            else:
                p["reason"] = "Za mało tokenów do pomiaru"
    return meta
