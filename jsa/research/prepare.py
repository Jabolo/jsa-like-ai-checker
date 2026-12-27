"""Private corpus preparation. Heuristics are review hints, never a clearance."""

from collections import Counter
import hashlib
from io import BytesIO
import json
import re
import subprocess
import sys
import unicodedata
from zipfile import ZipFile

from .. import engine, extract_v2
from ..parser import BIBLIOGRAPHY_RE, WORD_RE


class PreparationError(ValueError):
    """Safe to display. Does not include text from the source document."""


MAX_BYTES = 64 * 1024**2
MAX_CHARS = 2_000_000
MAX_PAGES = 600
MAX_ROWS = 20_000
MAX_SECTIONS = 2_000
MAX_ARCHIVE_BYTES = 160 * 1024**2

# First matching explicit title wins. Unrecognised subheadings inherit their parent.
_PREFIX = re.compile(
    r"^(?:rozdział\s+|chapter\s+)?(?P<no>\d+(?:\.\d+)*|[ivxlcdm]+)(?:[.)])?(?:\s*[:–—-]\s*|\s+)",
    re.I,
)
_TYPES = (
    ("abstract", r"streszczeni[ae]|abstrakt|abstract"),
    (
        "aim",
        r"cel(?:e)?(?: i zakres)?(?: pracy| badań| projektu)?|założenia i cel|objective[s]?|aims?",
    ),
    (
        "literature",
        r"przegląd (?:literatury|piśmiennictwa|badań)|część teoretyczna|podstawy teoretyczne|literature review|stan wiedzy",
    ),
    (
        "methods",
        r"materiał(?:y)? i metod\w*|metod(?:a|y|yk\w*|olog\w*)|część (?:laboratoryjna|doświadczalna|eksperymentalna)|materials and methods|methods|methodology",
    ),
    ("results", r"wyniki|rezultaty|analiza wyników|prezentacja wyników|results"),
    ("discussion", r"dyskusja|omówienie wyników|podsumowanie i dyskusja|discussion"),
    ("conclusions", r"wnioski|podsumowanie|zakończenie|conclusions?|summary"),
    ("introduction", r"wstęp|wprowadzenie|introduction"),
)
_TYPES = tuple((name, re.compile(r"^(?:" + pattern + r")\b", re.I)) for name, pattern in _TYPES)
_APPARATUS = re.compile(
    r"^(?:spis (?:treści|rysunków|tabel|wykresów|zdjęć|załączników)|wykaz (?:skrótów|symboli)|"
    r"skróty|podziękowania|oświadczenie|załączniki|aneksy?|table of contents|list of (?:tables|figures)|appendix)\b",
    re.I,
)
_FORMAL = re.compile(
    r"^(?:(?:nr\.? albumu|numer albumu|imię i nazwisko|kierunek studiów)\b"
    r"|(?:promotor|opiekun|autor|autorka)\s*(?::|$)"
    r"|praca (?:magisterska|licencjacka|inżynierska|dyplomowa)\s*(?:$|:))",
    re.I,
)


def _classify(sections, rows):
    stack = []
    kinds = {}
    for section in sections:
        while stack and stack[-1]["level"] >= section["level"]:
            stack.pop()
        title = _PREFIX.sub("", section["title"].strip())
        parent = stack[-1]["chapter_type"] if stack else "other"
        kind = next((name for name, pattern in _TYPES if pattern.match(title)), parent)
        if _APPARATUS.match(title) or BIBLIOGRAPHY_RE.fullmatch(title):
            kind = "other"
        section["chapter_type"] = kinds[section["id"]] = kind
        if section["id"] != "sec_0":
            stack.append(section)
    for row in rows:
        row["chapter_type"] = kinds[row["section_id"]]


# Detection intentionally includes excluded records. The text of a thesis may contain
# names that do not match any of these patterns. Only counts leave this routine.
_PII = re.compile(
    r"(?P<email>(?<![\w.%+-])[\w.%+-]{1,80}@[\w.-]{1,180}\.[a-z]{2,24}\b)"
    r"|(?P<orcid>\b\d{4}-\d{4}-\d{4}-\d{3}[\dX]\b)"
    r"|(?P<iban>\b(?:PL\s?)?\d{2}(?:[ ]?\d{4}){6}\b)"
    r"|(?P<album>\b(?:nr\.?|numer)\s+(?:albumu|indeksu|legitymacji)\s*[:#-]?\s*[A-Z]?\d{3,12}\b)"
    r"|(?P<pesel>\b(?:PESEL\s*:?\s*)?\d{11}\b)"
    r"|(?P<nip>\bNIP\s*:?\s*\d{3}(?:[- ]?\d){7}\b)"
    r"|(?P<regon>\bREGON\s*:?\s*\d{9}(?:\d{5})?\b)"
    r"|(?P<phone>(?<![\w])(?:\+48[ .-]?)?\d{3}[ .-]?\d{3}[ .-]?\d{3}\b)"
    r"|(?P<person>\b(?:autor(?:ka)?|promotor(?:ka)?|opiekun|student(?:ka)?|imię i nazwisko(?: studenta)?)"
    r"[ \t]*:[ \t]*[^\n,;]{2,100})",
    re.I,
)


def pii_counts(text: str, *additional_views: str) -> dict[str, int]:
    """Take the maximum per type across display views to avoid double counting."""
    counts = Counter()
    for view in (text, *additional_views):
        counts |= Counter(m.lastgroup for m in _PII.finditer(view))
    return dict(counts)


def normalized_sha256(text: str) -> str:
    """Fingerprint normalized narrative tokens, ignoring layout and punctuation."""
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return hashlib.sha256(" ".join(WORD_RE.findall(normalized)).encode()).hexdigest()


def pseudonymize(text: str) -> str:
    """Mask common identifiers in a local preview. Does not anonymize a document."""
    return _PII.sub(lambda m: f"[{m.lastgroup.upper()}]", text)


_LANGUAGE = {
    "pl": set(
        "oraz jest się przez dla na które który która tego pracy tych badania wyniki zostały można również że jako po tym w do z".split()
    ),
    "en": set(
        "the and of for from this these are that is an with by was has on to into research results study".split()
    ),
}
_DISCIPLINES = {
    "computing": r"programowan|informaty|algorytm|oprogramowan|komputer|aplikacj|baz(?:a|y) danych|sieci neuronow",
    "engineering": r"inżynieri|mechaniczn|konstrukcj|maszyn|elektryczn|obciążeni|napęd|energety",
    "economics": r"finans|ekonomi|rachunkowo|przedsiębior|rynk|zarządzani|gospodarcz",
    "social": r"społeczn|socjolog|psycholog|pedagog|edukacj|ankiet",
    "humanities": r"językozn|filozof|historyczn|literack|kultur|filolog|tłumacze",
    "law": r"praw(?:a|em|n|o)|ustaw|kodeks|orzecznictw|sądow|konstytuc",
    "life_sciences": r"biotechnolog|biologi|mikrobiolog|genetyczn|organizm|komórk|ekolog",
    "chemistry": r"chemicz|chemii|cząsteczk|spektroskop|reagenta|polimer|kataliz",
}


def _guesses(text, titles):
    tokens = Counter(WORD_RE.findall(text.casefold()))
    pl, en = (sum(tokens[k] for k in words) for words in _LANGUAGE.values())
    language = "unknown"
    if pl >= 3 and pl > 1.5 * en:
        language = "pl"
    elif en >= 3 and en > 1.5 * pl:
        language = "en"
    source = (titles + "\n" + text).casefold()
    scores = Counter()
    for name, pattern in _DISCIPLINES.items():
        scores[name] = len(re.findall(r"\b(?:" + pattern + ")", source))
    (name, count), (_, other) = scores.most_common(2)
    return language, name if count >= 3 and count > other else "unknown"


def _check_docx(raw):
    with ZipFile(BytesIO(raw)) as archive:
        entries = archive.infolist()
        names = {e.filename for e in entries}
        if (
            len(entries) > 4096
            or len(names) != len(entries)
            or not {"word/document.xml", "[Content_Types].xml"} <= names
            or sum(e.file_size for e in entries) > MAX_ARCHIVE_BYTES
            or any(
                e.flag_bits & 1 or e.filename.lower().endswith("vbaproject.bin") for e in entries
            )
        ):
            raise PreparationError("Nieobsługiwane lub zbyt duże archiwum DOCX.")
        # python-docx loads related XML parts as well as the main document.
        for entry in entries:
            if entry.filename.lower().endswith((".xml", ".rels")):
                if entry.file_size > 32 * 1024**2:
                    raise PreparationError("Zbyt duży element XML w DOCX.")
                xml = archive.read(entry)
                if b"<!DOCTYPE" in xml.replace(b"\0", b""):
                    raise PreparationError("Niedozwolona deklaracja DTD w DOCX.")
                if (
                    entry.filename == "word/document.xml"
                    and len(re.findall(rb"<w:p(?:\s|>)", xml)) > MAX_ROWS
                ):
                    raise PreparationError("Zbyt wiele akapitów w DOCX.")


def _pdf_pages(raw):
    """Bound PDF processing separately. No PDF text in command lines or logs."""
    if b"%PDF-" not in raw[:1024]:
        raise PreparationError("Nieprawidłowy nagłówek PDF.")
    try:
        job = subprocess.run(
            [sys.executable, "-I", "-B", "-m", "jsa.research.prepare"],
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=90,
        )
    except subprocess.TimeoutExpired:
        raise PreparationError("Przekroczony czas ekstrakcji PDF.") from None
    if job.returncode == 2:
        raise PreparationError("Zaszyfrowany PDF wymaga jawnego tekstu źródłowego.")
    if job.returncode == 3:
        raise PreparationError("Przekroczony limit stron lub treści PDF.")
    if job.returncode:
        raise PreparationError("Błąd odczytu PDF.")
    return json.loads(job.stdout)


def _pdf_worker():
    # A parser error can contain source bytes: the parent suppresses stderr.
    import pypdf
    from pypdf import PdfReader

    if hasattr(pypdf, "overwrite_configuration"):
        limits = dict(
            page_tree_maximum_entries=MAX_PAGES * 4,
            page_tree_maximum_page_entries=MAX_PAGES,
            stream_decoding_work_maximum_length=96 * 1024**2,
            zlib_maximum_output_length=32 * 1024**2,
            jbig2dec_binary=None,
        )
        pypdf.overwrite_configuration(
            **{k: v for k, v in limits.items() if hasattr(pypdf.get_configuration(), k)}
        )
    reader = PdfReader(BytesIO(sys.stdin.buffer.read(MAX_BYTES + 1)))
    if reader.is_encrypted:
        return 2
    if len(reader.pages) > MAX_PAGES:
        return 3
    pages = []
    size = 0
    for page in reader.pages:
        text = page.extract_text()
        size += len(text)
        if size > MAX_CHARS:
            return 3
        pages.append(text)
    sys.stdout.buffer.write(json.dumps(pages, ensure_ascii=False).encode())
    return 0


_PAGE_NO = re.compile(
    r"^(?:(?:str(?:ona)?\.?|page)\s*)?[-–—]?\s*\d{1,4}(?:\s*[/z]\s*\d{1,4})?\s*[-–—]?$", re.I
)
_TOC = re.compile(r"[.·…_]{3,}\s*\d{1,4}$")


def _heading(line, *, bibliography=False):
    if len(line) > 140 or _TOC.search(line) or line.endswith(("?", "!", ",", ";")):
        return None
    match = _PREFIX.match(line)
    body = _PREFIX.sub("", line).strip()
    if not body or not body[0].isalpha():
        return None
    # Avoid headings made out of ordinary complete sentences.
    if len(body.split()) > 10 or body.endswith("."):
        return None
    if not (
        (match and not bibliography)
        or any(p.match(body) for _, p in _TYPES)
        or BIBLIOGRAPHY_RE.fullmatch(body)
        or _APPARATUS.match(body)
    ):
        return None
    if match and not (body[0].isupper() or any(p.match(body) for _, p in _TYPES)):
        return None
    return 1 + match["no"].count(".") if match else 1


def _plain(pages, *, pdf):
    """Treat TXT as literal text. Keep page/line hints without interpreting markup."""
    lines = [[line.strip() for line in page.splitlines()] for page in pages]
    edges = Counter()
    margins = []
    for page in lines:
        visible = [i for i, s in enumerate(page, 1) if s and not _PAGE_NO.fullmatch(s)]
        margin = set(visible[:1] + visible[-1:])
        margins.append(margin)
        edges.update(
            {
                page[i - 1]
                for i in margin
                if len(page[i - 1]) <= 80 and not page[i - 1].endswith((".", "!", "?", ","))
            }
        )
    repeated = {s for s, n in edges.items() if pdf and n >= 3 and n * 2 >= len(pages)}
    info = {"images": None, "tables": None, "warnings": []}
    if pdf:
        info.update(
            pages=len(pages),
            sparse_pages=sum(len(WORD_RE.findall(page)) < 20 for page in pages),
            removed_margins=0,
        )
        info["warnings"].append(
            "Układ PDF odtworzono heurystycznie. Sprawdź kolejność kolumn, tabele, podpisy i kompletność stron."
        )
    sections, rows, stack, buffer = [], [], [], []

    def section(title, level, sid):
        while stack and stack[-1]["level"] >= level:
            stack.pop()
        body = _PREFIX.sub("", title)
        kind = (
            "bibliografia"
            if BIBLIOGRAPHY_RE.fullmatch(body)
            else ("formal" if _APPARATUS.match(body) else stack[-1]["type"] if stack else "ogolny")
        )
        item = dict(
            id=sid, level=level, title=title, type=kind, paragraph_count=0, bullet_list_items=0
        )
        sections.append(item)
        if sid != "sec_0":
            stack.append(item)

    def flush():
        if not buffer:
            return
        current = sections[-1]
        text = " ".join(line for _, _, line in buffer)
        words = len(WORD_RE.findall(text))
        why, kind, reason = None, "prose", None
        if current["type"] == "bibliografia":
            why, kind, reason = "bibliografia", "bibliography", "Bibliografia"
        elif current["type"] == "formal" or _TOC.search(text) or _FORMAL.match(text):
            why, kind, reason = "formal", "other", "Dokument formalny lub spis"
        elif extract_v2._LABEL.match(text):
            why, kind, reason = "podpis", "caption", "Podpis ilustracji lub tabeli"
        elif re.match(r"^[-•●▪*]\s+", text):
            why, kind, reason = "lista", "list", "Element listy"
            current["bullet_list_items"] += 1
        elif not words or not any(c.isalpha() for c in text):
            why, kind, reason = "brak_prozy", "other", "Brak tekstu narracyjnego"
        elif engine.is_measurement_paragraph(text):
            kind = "measurement"
        current["paragraph_count"] += 1
        rows.append(
            dict(
                id=f"p_{len(rows) + 1}",
                section_id=current["id"],
                section_type=current["type"],
                source_page=buffer[0][0] if pdf else None,
                source_line=buffer[0][1],
                text=text,
                original=text,
                word_count=words,
                short_paragraph=words < 45,
                excluded=why is not None,
                exclude_reason=why,
                reason=reason,
                kind=kind,
                is_caption=kind == "caption",
                is_measurement=kind == "measurement",
                citations=0,
                neural=None,
            )
        )
        buffer.clear()

    section("Przed pierwszym nagłówkiem", 1, "sec_0")
    for number, page in enumerate(lines, 1):
        for lineno, line in enumerate(page, 1):
            if len(sections) > MAX_SECTIONS or len(rows) > MAX_ROWS:
                raise PreparationError("Przekroczony limit elementów tekstu.")
            if not line:
                flush()
                continue
            if pdf and (
                _PAGE_NO.fullmatch(line)
                or (lineno in margins[number - 1] and line in repeated and not _heading(line))
            ):
                info["removed_margins"] += 1
                continue
            level = _heading(line, bibliography=sections[-1]["type"] == "bibliografia")
            if level:
                flush()
                section(line, level, f"sec_{len(sections)}")
                continue
            isolated = (
                _FORMAL.match(line)
                or _TOC.search(line)
                or extract_v2._LABEL.match(line)
                or re.match(r"^[-•●▪*]\s+", line)
            )
            if isolated:
                flush()
            if pdf and buffer and buffer[-1][2].endswith("-") and line[0].islower():
                n, pos, previous = buffer[-1]
                buffer[-1] = (n, pos, previous[:-1] + line)
            else:
                buffer.append((number, lineno, line))
            if isolated:
                flush()
        flush()
    if len(sections) > 1 and not sections[0]["paragraph_count"]:
        sections.pop(0)
    chapters = extract_v2.chapter_ids(sections)
    formal = len(sections) > 1 and any(
        p["section_id"] == "sec_0" and _FORMAL.match(p["text"]) for p in rows
    )
    for p in rows:
        p["chapter_id"] = chapters[p["section_id"]]
        if formal and p["section_id"] == "sec_0":
            p.update(
                kind="other",
                reason="Strona formalna",
                exclude_reason="formal",
                excluded=True,
                is_caption=False,
                is_measurement=False,
            )
    return sections, rows, info


def _prepare(raw, suffix):
    flags = []
    if suffix == ".docx":
        _check_docx(raw)
        sections, rows, info = extract_v2.extract(raw, suffix)
        original = "\n".join([s["title"] for s in sections] + [p["original"] for p in rows])
    elif suffix == ".pdf":
        pages = _pdf_pages(raw)
        original = "\n".join(pages)
        sections, rows, info = _plain(pages, pdf=True)
        flags.append("pdf_layout")
        if (
            not pages
            or not original.strip()
            or (len(pages) >= 3 and info["sparse_pages"] * 2 >= len(pages))
        ):
            flags.append("likely_scan")
        if info["sparse_pages"]:
            flags.append("partial_pdf")
    else:
        original = raw.decode("utf-8-sig")
        if "\x00" in original:
            raise PreparationError("Plik zawiera dane binarne.")
        if len(original) > MAX_CHARS or original.count("\n") > 100_000:
            raise PreparationError("Przekroczony limit tekstu.")
        if suffix == ".txt":
            sections, rows, info = _plain([original], pdf=False)
        else:
            sections, rows, info = extract_v2.extract(raw, suffix)
    if len(original) > MAX_CHARS or len(rows) > MAX_ROWS or len(sections) > MAX_SECTIONS:
        raise PreparationError("Przekroczony limit treści dokumentu.")
    _classify(sections, rows)
    narrative = [p for p in rows if not p["excluded"]]
    text = "\n".join(p["text"] for p in narrative)
    count = sum(p["word_count"] for p in narrative)
    digest = normalized_sha256(text)
    titles = "\n".join(s["title"] for s in sections if s["id"] != "sec_0")
    language, discipline = _guesses(text, titles)
    # Entity decoding and markup removal can reveal additional identifiers.
    rendered = titles + "\n" + "\n".join(p["text"] for p in rows)
    pii = pii_counts(original, rendered)
    if pii:
        flags.append("pii_detected")
    if not count:
        flags.append("no_narrative")
    if count < 300:
        flags.append("short_document")
    if not titles:
        flags.append("no_headings")
    if language != "pl":
        flags.append("language_uncertain" if language == "unknown" else "non_polish")
    if info["warnings"]:
        flags.append("extraction_warnings")
    bad_chars = len(re.findall(r"[\ufffd\x00-\x08\x0b\x0e-\x1f\ue000-\uf8ff]", original))
    if bad_chars > max(1, len(original) * 0.001) or (
        text and sum(c.isalpha() for c in text) < len(text) * 0.25
    ):
        flags.append("extraction_garbled")
    return dict(
        sections=sections,
        paragraphs=rows,
        info=info,
        word_count=count,
        quality_flags=flags,
        pii_counts=pii,
        discipline_guess=discipline,
        language_guess=language,
        normalized_sha256=digest,
    )


def prepare(raw: bytes, suffix: str) -> dict:
    """Parse locally. Raw and normalized texts stay sensitive even with zero PII hits."""
    if not isinstance(raw, bytes) or not isinstance(suffix, str):
        raise PreparationError("Wymagany plik binarny i rozszerzenie.")
    suffix = "." + suffix.lower().lstrip(".")
    if suffix not in {".docx", ".md", ".markdown", ".txt", ".pdf"}:
        raise PreparationError("Nieobsługiwany format.")
    if not raw or len(raw) > MAX_BYTES:
        raise PreparationError("Pusty plik lub przekroczony limit rozmiaru.")
    try:
        return _prepare(raw, suffix)
    except UnicodeError:
        raise PreparationError("Nieprawidłowe kodowanie tekstu. Wymagany UTF-8.") from None
    except PreparationError:
        raise
    except Exception:
        # Parser messages can contain document data. Forward only known errors.
        raise PreparationError("Nie można poprawnie odczytać dokumentu.") from None


if __name__ == "__main__":
    raise SystemExit(_pdf_worker())
