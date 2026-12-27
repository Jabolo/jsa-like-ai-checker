"""Extract DOCX and Markdown records without running the language model."""

import re
from statistics import mean, pstdev
from zipfile import ZipFile

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from markdown_it import MarkdownIt


SECTION_TYPE_RE = re.compile(r"<!--\s*type\s*:\s*([a-zA-Z0-9_-]+)\s*-->", re.I)
FOOTNOTE_REFERENCE_RE = re.compile(r"\[\^[^\]\n]+\]")
FOOTNOTE_DEFINITION_RE = re.compile(r"^\[\^[^\]\n]+\]:")
MATH_RE = re.compile(r"\$\$[\s\S]*?\$\$|\$(?![\s$])[^$\n]+?(?<!\s)\$(?![\d$])")
WORD_RE = re.compile(r"\b\w+\b")
BIBLIOGRAPHY_RE = re.compile(
    r"(?:(?:\d+(?:\.\d+)*\.?|[IVXLCDM]+\.?)\s+)?"
    r"(?:bibliografia|piśmiennictwo|literatura(?: cytowana)?|"
    r"wykaz literatury|spis (?:literatury|źródeł)|bibliography|references)\s*:?",
    re.I,
)

MARKDOWN_OMISSIONS = {
    "table_open": "tabela",
    "code_block": "kod",
    "fence": "kod",
    "hr": "separator",
}


def extract_inline_text(inline_token):
    """Odtwórz prozę i kod inline, pomijając obrazy, przypisy i wzory."""
    parts = []
    for child in inline_token.children or []:
        if child.type == "text":
            parts.append(MATH_RE.sub(" ", FOOTNOTE_REFERENCE_RE.sub("", child.content)))
        elif child.type in {"softbreak", "hardbreak"}:
            parts.append("\n")
        elif child.type == "code_inline":
            parts.append(child.content)
        elif child.type == "image":
            parts.append(" ")
    return " ".join("".join(parts).split())


def parse_markdown_thesis(md_text, min_words_for_ppl=45):
    """Zachowaj kolejność akapitów i bloków pominiętych w analizie."""
    parser = MarkdownIt("commonmark").enable(["table", "strikethrough"])
    tokens = parser.parse(md_text)
    source_lines = md_text.splitlines()

    sections = []
    paragraphs = []
    pending_type = "ogolny"
    bibliography_level = None

    def add_section(title, level, section_type):
        section = {
            "id": f"sec_{len(sections)}",
            "level": level,
            "title": title,
            "type": section_type,
            "bullet_list_items": 0,
            "paragraph_count": 0,
        }
        sections.append(section)
        return section

    section = add_section("Przed pierwszym nagłówkiem", 1, pending_type)

    def add_record(token, text, reason=None):
        word_count = len(WORD_RE.findall(text))
        paragraphs.append({
            "id": f"p_{len(paragraphs) + 1}",
            "section_id": section["id"],
            "section_type": section["type"],
            "source_line": token.map[0] + 1 if token.map else None,
            "text": text,
            "word_count": word_count,
            "short_paragraph": word_count < min_words_for_ppl,
            "excluded": reason is not None,
            "exclude_reason": reason,
        })
        section["paragraph_count"] += 1

    quote_depth = 0
    list_depth = 0
    for index, token in enumerate(tokens):
        kind = token.type
        if kind == "blockquote_open":
            quote_depth += 1
        elif kind == "blockquote_close":
            quote_depth -= 1
        elif kind in {"bullet_list_open", "ordered_list_open"}:
            list_depth += 1
        elif kind in {"bullet_list_close", "ordered_list_close"}:
            list_depth -= 1
        elif kind == "list_item_open" and token.markup in {"-", "*", "+"}:
            section["bullet_list_items"] += 1
        elif kind == "html_block":
            content = token.content.strip()
            metadata = SECTION_TYPE_RE.fullmatch(content) if token.level == 0 else None
            if metadata:
                pending_type = metadata.group(1).lower()
                if not section["paragraph_count"] and bibliography_level is None:
                    section["type"] = pending_type
            elif not re.fullmatch(r"<!--(?:(?!-->)[\s\S])*-->", content):
                add_record(token, "", "html")
        elif kind == "heading_open":
            title = re.sub(r"\s*\{#[^{}]+\}\s*$", "", extract_inline_text(tokens[index + 1])).strip()
            if not title:
                continue  # Empty export anchors do not define a meaningful section.
            # Google Docs/Pandoc exports numbered outline headings as one-item lists.
            line = source_lines[token.map[0]] if token.map else ""
            exported_heading = bool(re.fullmatch(r"\s*\d+[.)]\s+#{1,6}\s+.*\{#[^{}]+\}\s*", line))
            if quote_depth or (list_depth and not exported_heading):
                add_record(token, title, "cytat_blokowy" if quote_depth else "lista")
                continue
            level = int(token.tag[1:])
            if bibliography_level is not None and level <= bibliography_level:
                bibliography_level = None
            # "Odwołania" can mean references or something else: require a
            # nearby numbered reference list before classifying it.
            following = source_lines[token.map[1]:token.map[1] + 30] if token.map else []
            reference_list = (title.casefold() == "odwołania" and
                sum(bool(re.match(r"^\s*\d+\\?[.)]\s+", line)) for line in following) >= 3)
            if BIBLIOGRAPHY_RE.fullmatch(title) or reference_list:
                bibliography_level = level
            section = add_section(
                title or f"Sekcja {len(sections)}",
                level,
                "bibliografia" if bibliography_level is not None else pending_type,
            )
        elif kind == "paragraph_open":
            inline = tokens[index + 1]
            if FOOTNOTE_DEFINITION_RE.match(inline.content):
                add_record(token, "", "przypis")
                continue
            text = extract_inline_text(inline)
            reason = None
            if quote_depth:
                reason = "cytat_blokowy"
            elif list_depth:
                reason = "lista"
            elif bibliography_level is not None:
                reason = "bibliografia"
            elif not text or not WORD_RE.search(text):
                reason = "brak_prozy"
            add_record(token, text, reason)
        elif kind in MARKDOWN_OMISSIONS:
            add_record(token, "", MARKDOWN_OMISSIONS[kind])

    if len(sections) > 1 and not sections[0]["paragraph_count"]:
        sections = sections[1:]
    return sections, paragraphs


def _sentence_spans(doc):
    spans = []
    for span in doc.sents:
        if spans and span.text.startswith(",") and not spans[-1].text.endswith((".", "!", "?")):
            spans[-1] = doc[spans[-1].start:span.end]
        else:
            spans.append(span)
    return [span for span in spans if any(token.is_alpha for token in span)]


def analyze_paragraph_style(text, nlp):
    """Oblicz opisowe miary językowe opcjonalnym polskim modelem spaCy."""
    doc = nlp(text)
    sentence_lengths = [
        sum(token.is_alpha for token in sentence)
        for sentence in _sentence_spans(doc)
    ]
    sentence_cv = None
    if len(sentence_lengths) >= 3:
        sentence_cv = round(pstdev(sentence_lengths) / mean(sentence_lengths), 3)

    lemmas = [
        token.lemma_.lower()
        for token in doc
        if token.pos_ in {"NOUN", "VERB", "ADJ", "ADV"}
        and token.is_alpha
        and not token.is_stop
        and token.lemma_
    ]
    mattr = None
    window = 30
    if len(lemmas) >= window:
        mattr = round(mean(
            len(set(lemmas[index:index + window])) / window
            for index in range(len(lemmas) - window + 1)
        ), 3)

    return {
        "sent_count": len(sentence_lengths),
        "sentence_lengths": sentence_lengths,
        "sent_len_cv": sentence_cv,
        "mattr": mattr,
        "mattr_lemma_count": len(lemmas),
        "impersonal_no_to_count": sum(
            token.pos_ == "VERB" and token.tag_ == "IMPS" for token in doc
        ),
        "analytic_passive_count": sum(
            token.tag_ == "PPAS" and any(
                child.dep_ == "aux:pass" and child.lemma_ in {"być", "bywać", "zostać", "zostawać"}
                for child in token.children
            )
            for token in doc
        ),
        "verbal_noun_count": sum(
            token.pos_ == "NOUN" and "Vnoun" in token.morph.get("VerbForm")
            for token in doc
        ),
    }


# DOCX jest odczytywany bez zmiany pliku źródłowego.
def _docx_style_chain(paragraph):
    style = paragraph.style
    seen = set()
    while style is not None and style.style_id not in seen:
        seen.add(style.style_id)
        yield style
        style = style.base_style

def _docx_heading_level(paragraph):
    # Bezpośrednie ustawienie akapitu ma pierwszeństwo przed stylem.
    candidates = [paragraph._p.pPr] + [style.element.pPr for style in _docx_style_chain(paragraph)]
    for ppr in candidates:
        outline = ppr.find(qn('w:outlineLvl')) if ppr is not None else None
        if outline is not None:
            value = outline.get(qn('w:val'))
            if value is not None and value.isdigit():
                level = int(value)
                return level + 1 if 0 <= level < 9 else None
    for style in _docx_style_chain(paragraph):
        match = re.fullmatch(r'Heading([1-9])', style.style_id or '', re.I)
        if match:
            return int(match.group(1))
    return None

def _docx_list_kind(paragraph, document):
    # Numeracja może być określona na akapicie lub odziedziczona ze stylu.
    candidates = [paragraph._p.pPr] + [s.element.pPr for s in _docx_style_chain(paragraph)]
    for ppr in candidates:
        if ppr is None:
            continue
        numpr = ppr.find(qn('w:numPr'))
        if numpr is None:
            continue
        num_id_el = numpr.find(qn('w:numId'))
        if num_id_el is None:
            continue
        num_id = num_id_el.get(qn('w:val'))
        if num_id == '0':
            return None
        ilvl = numpr.find(qn('w:ilvl'))
        level = ilvl.get(qn('w:val')) if ilvl is not None else '0'
        try:
            numbering = document.part.numbering_part.element
        except (KeyError, NotImplementedError):
            return 'unknown'
        for num in numbering.findall(qn('w:num')):
            if num.get(qn('w:numId')) != num_id:
                continue
            for override in num.findall(qn('w:lvlOverride')):
                if override.get(qn('w:ilvl')) == level:
                    override_level = override.find(qn('w:lvl'))
                    fmt = override_level.find(qn('w:numFmt')) if override_level is not None else None
                    if fmt is not None:
                        return 'bullet' if fmt.get(qn('w:val')) == 'bullet' else 'ordered'
            abstract = num.find(qn('w:abstractNumId'))
            if abstract is None:
                break
            for definition in numbering.findall(qn('w:abstractNum')):
                if definition.get(qn('w:abstractNumId')) == abstract.get(qn('w:val')):
                    for lvl in definition.findall(qn('w:lvl')):
                        if lvl.get(qn('w:ilvl')) == level:
                            fmt = lvl.find(qn('w:numFmt'))
                            return 'bullet' if fmt is not None and fmt.get(qn('w:val')) == 'bullet' else 'ordered'
        return 'unknown'
    for style in _docx_style_chain(paragraph):
        name = (style.style_id or '').lower()
        if name.startswith('listbullet'):
            return 'bullet'
        if name.startswith('listnumber'):
            return 'ordered'
    return None

def _strip_hidden_runs(document):
    """Edit only the in-memory parse tree, before reading headings, text or tables."""
    from docx.enum.style import WD_STYLE_TYPE
    defaults = [document.styles.default(kind) for kind in (WD_STYLE_TYPE.PARAGRAPH, WD_STYLE_TYPE.CHARACTER)]
    default_ids = [[s.style_id] if s is not None else [] for s in defaults]
    hidden_styles = set()
    for style in document.styles:
        current = style
        seen = set()
        while current is not None and current.style_id not in seen:
            seen.add(current.style_id)
            rpr = current.element.find(qn('w:rPr'))
            flag = rpr.find(qn('w:vanish')) if rpr is not None else None
            if flag is not None:
                if flag.get(qn('w:val')) not in {'0', 'false', 'off'}:
                    hidden_styles.add(style.style_id)
                break
            current = getattr(current, 'base_style', None)
    removed = 0
    for run in document.element.xpath('.//w:r'):
        parent = run.getparent()
        flag = run.xpath('./w:rPr/w:vanish')
        if flag:
            hidden = flag[0].get(qn('w:val')) not in {'0', 'false', 'off'}
        else:
            p_style = run.xpath('ancestor::w:p[1]/w:pPr/w:pStyle/@w:val') or default_ids[0]
            r_style = run.xpath('./w:rPr/w:rStyle/@w:val') or default_ids[1]
            hidden = bool(hidden_styles.intersection(p_style + r_style))
        if hidden or run.xpath('ancestor::w:moveFrom | ancestor::w:del'):
            parent.remove(run)
            removed += 1
    return removed


def parse_docx_thesis(raw, min_words_for_ppl=45, *, inventory=False):
    """Zwraca sekcje, akapity i informacje o ograniczeniach ekstrakcji."""
    import io
    document = Document(io.BytesIO(raw))
    sections, paragraphs = [], []
    info = {'tables': 0, 'images': 0, 'warnings': []}
    if inventory and _strip_hidden_runs(document):
        info['warnings'].append('Pominięto ukryty, usunięty lub przeniesiony tekst Worda.')
    current = {'id': 'sec_0', 'level': 1, 'title': 'Przed pierwszym nagłówkiem',
               'type': 'ogolny', 'bullet_list_items': 0, 'paragraph_count': 0}
    sections.append(current)
    unknown_list = False
    bibliography_level = None
    def add_record(text, reason=None):
        count = len(WORD_RE.findall(text))
        current['paragraph_count'] += 1
        paragraphs.append({'id': f'p_{len(paragraphs)+1}', 'section_id': current['id'],
                           'section_type': current['type'], 'source_line': None, 'text': text,
                           'word_count': count, 'short_paragraph': count < min_words_for_ppl,
                           'excluded': reason is not None, 'exclude_reason': reason})
    for block in document.iter_inner_content():
        if isinstance(block, Table):
            info['tables'] += 1
            table_text = ''
            if inventory:
                table_text = '\n'.join(''.join(el.xpath('.//w:t/text()'))
                                       for el in block._tbl.xpath('.//w:p'))
            add_record(table_text, 'tabela')
            continue
        if not isinstance(block, Paragraph):
            continue
        text = re.sub(r'\s+', ' ', block.text).strip()
        if inventory:
            def visible(xpath):
                return ' '.join(''.join(
                    el.text if el.tag == qn('w:t') and el.text else ' '
                    for el in block._p.xpath(
                        '(' + xpath + ')[not(ancestor::w:drawing or ancestor::w:pict or ancestor::w:del)]')).split())
            original = visible('.//w:t | .//w:tab | .//w:br')
            citations = len(block._p.xpath('.//w:sdtPr/w:citation'))
            text = visible('.//w:t[not(ancestor::w:sdt[w:sdtPr/w:citation])] | .//w:tab | .//w:br')
            if not text and original:
                add_record('', 'pole')
                paragraphs[-1].update(original=original, citations=citations)
                continue
        has_image = bool(block._p.xpath('.//w:drawing') or block._p.xpath('.//w:pict'))
        if not text:
            if has_image:
                add_record('', 'brak_prozy')
            continue
        level = _docx_heading_level(block)
        if level is not None:
            if bibliography_level is not None and level <= bibliography_level:
                bibliography_level = None
            if BIBLIOGRAPHY_RE.fullmatch(text):
                bibliography_level = level
            current = {'id': f'sec_{len(sections)}', 'level': level, 'title': text,
                       'type': 'bibliografia' if bibliography_level is not None else 'ogolny',
                       'bullet_list_items': 0, 'paragraph_count': 0}
            sections.append(current)
            continue
        kind = _docx_list_kind(block, document)
        if kind == 'unknown':
            unknown_list = True
        if kind == 'bullet':
            current['bullet_list_items'] += 1
        style_ids = {(s.style_id or '').lower() for s in _docx_style_chain(block)}
        quote = bool(style_ids & {'quote', 'intensequote', 'blocktext'})
        reason = 'lista' if kind else ('cytat_blokowy' if quote else ('bibliografia' if bibliography_level is not None else None))
        add_record(text, reason)
        if inventory:
            paragraphs[-1].update(original=original, citations=citations,
                                  caption_style=bool(style_ids & {'caption', 'podpis'}))
    if len(sections) > 1 and sections[0]['paragraph_count'] == 0:
        sections = sections[1:]
    # Elementy wykraczające poza obsługiwany tekst mogą wymagać ręcznej kontroli.
    # Wyszukiwanie po kwalifikowanych nazwach XML nie zależy od prefiksów w pliku.
    root = document.element
    has = lambda *tags: any(next(root.iter(qn(tag)), None) is not None for tag in tags)
    with ZipFile(io.BytesIO(raw)) as archive:
        names = set(archive.namelist())
    info['images'] = len(document.inline_shapes)
    if has('w:ins', 'w:del', 'w:moveFrom', 'w:moveTo'):
        info['warnings'].append('Wykryto śledzone zmiany. Zapisz kopię po zaakceptowaniu zmian i sprawdź ją ponownie; część tekstu może zostać pominięta.')
    if has('w:footnoteReference', 'w:endnoteReference'):
        info['warnings'].append('Wykryto przypisy: ich treść nie jest analizowana; sprawdź, czy nie zawierają istotnego tekstu.')
    if has('w:txbxContent', 'm:oMath', 'm:oMathPara'):
        info['warnings'].append('Wykryto pola tekstowe lub równania; ich zawartość może zostać pominięta.')
    if has('w:sdt'):
        info['warnings'].append('Wykryto kontrolki zawartości Worda (np. spis treści lub pola formularza); ich tekst może zostać pominięty.')
    if has('w:drawing', 'w:pict') or any(n.startswith('word/charts/') and n.endswith('.xml') for n in names):
        info['warnings'].append('Wykryto grafikę lub wykresy: obraz i tekst wewnątrz grafiki nie są analizowane.')
    if any(n.startswith(('word/header', 'word/footer')) and n.endswith('.xml') for n in names):
        info['warnings'].append('Nagłówki i stopki stron nie są analizowane.')
    if unknown_list:
        info['warnings'].append('Co najmniej jedna lista ma nierozpoznany rodzaj; jej elementy wyłączono z oceny.')
    if len(sections) == 1 and sections[0]['id'] == 'sec_0':
        info['warnings'].append('Nie rozpoznano nagłówków. Sprawdź, czy w Wordzie użyto stylów nagłówków.')
    return sections, paragraphs, info
