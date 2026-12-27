"""Local v3 report. The optional reading workspace receives excerpts separately.

No chapter titles, corpus identifiers, file paths or model weights are needed.
"""

from html import escape
from math import isfinite
import re


_CHAPTER = {
    "abstract": "Streszczenie",
    "introduction": "Wprowadzenie",
    "literature": "Literatura",
    "aim": "Cel pracy",
    "methods": "Metody",
    "results": "Wyniki",
    "discussion": "Dyskusja",
    "conclusions": "Wnioski",
    "other": "Pozostałe",
}
_BACKEND = {"local": "Cechy tekstowe", "bielik": "Cechy tekstowe i Bielik"}
_PATH = re.compile(
    r"(?:[a-z]:[\\/]|file:|(?:^|\s)(?:\.\.?|~)?[\\/]\S+|"
    r"\S+\.(?:docx?|pdf|jsonl?|md|txt|rtf|odt|html?)\b|\S+@\S+)",
    re.I,
)


def _text(value, fallback="—"):
    if not isinstance(value, str) or not value.strip() or _PATH.search(value):
        return fallback
    return escape(value.strip())


def _count(v):
    return type(v) is int and v >= 0


def _num(v):
    return f"{v:,}".replace(",", " ") if _count(v) else "—"


def _ratio(n, d):
    return n / d if _count(n) and _count(d) and d > 0 and n <= d else None


def _pct(v, precision=1):
    if type(v) not in (int, float) or not 0 <= v <= 1:
        return "—"
    if 0 < v < 0.00001:
        return "&lt;0,001%"
    if 0.99999 < v < 1:
        return "&gt;99,999%"
    if 0 < v < 0.001 or 0.999 < v < 1:
        precision = max(precision, 3 if v > 0.9999 or v < 0.0001 else 2)
    rendered = f"{v * 100:.{precision}f}"
    if precision > 1:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered.replace(".", ",") + "%"


def _line(label, value):
    return f'<div class="line"><dt>{label}</dt><dd>{value}</dd></div>'


def _metric(row):
    value = row.get("value")
    if type(value) is int:
        number = f"{value:,}".replace(",", " ")
    elif type(value) is float and isfinite(value):
        number = f"{value:.5g}".replace(".", ",")
    else:
        number = _text(value)
    unit = _text(row.get("unit"), "")
    detail = _text(row.get("detail"), "")
    label = _text(row.get("label"))
    return f"""<div class="metric">
        <div class="between"><b>{label}</b><strong>{number} <small>{unit}</small></strong></div>
        <p>{detail}</p></div>"""


def _stat(label, value, note, cls=""):
    return f"""<div class="card stat {cls}"><h2>{label}</h2>
      <strong>{value}</strong><p>{note}</p></div>"""


def _bar(fraction):
    if fraction is None:
        return '<span class="meter" aria-hidden="true"></span>'
    return (
        f'<span class="meter" aria-hidden="true"><i style="width:{100 * fraction:.4f}%"></i></span>'
    )


def _kind(row):
    kind = row.get("chapter_type")
    return kind if kind in _CHAPTER else "other"


def _scope(row):
    d = row.get("v2_counts")
    if not d:
        return ""
    result = ""
    if d.get("old_measured"):
        result = f"""<p>v1 · do serii mogło wejść {_num(d["old_possible"])} z {_num(d["old_measured"])} zmierzonych akapitów.
        Poza narracją v2 znalazło się {_num(d["removed"])} z nich, w tym podpisów {_num(d["removed_captions"])}.
        Dodatkowo zmierzono {_num(d["added"])}. Utracone pomiary w narracji · {_num(d["lost"])}.</p>"""
    return (
        result
        + f"""<p>v2 · pomiar akapitów narracji {_num(d["measured"])} / {_num(d["narrative"])}.
       Słowa z możliwym wyborem · {_num(d["eligible_words"])}.</p>
       <p>Wybór v2 w słowach · akapity {_num(d["individual"])} + okna {_num(d["passages"])}
        − część wspólna {_num(d["overlap"])} = <b>{_num(d["default"])}</b>.</p>
       <p>Przy progu 1,0 wybrano {_num(d["loose"])} słów, przy 1,5 wybrano {_num(d["default"])},
       a przy 2,0 wybrano {_num(d["strict"])}.</p>"""
    )


def _layout(view):
    probe = view.get("layout_probe")
    if not probe:
        return ""
    if probe.get("status") == "same_inputs":
        text = f"""W pamięci zmieniono odstępy w pliku DOCX i dodano podpisy testowe
        ({_num(probe["markers"])}). Zachowano identyczne wejścia modelu.
        Po ponownym użyciu pomiarów v2 liczba akapitów ze zmianą zakresu wskazań
        wyniosła {_num(probe["changed_spans"])} z {_num(probe["rows"])}.
        Próba dotyczy tylko tej zmiany układu."""
    elif probe.get("status") == "input_changed":
        text = "Zmiana układu zmieniła wejścia modelu. Nie przeniesiono pomiarów i nie porównano wskazań."
    else:
        text = "Nie udało się potwierdzić zgodności odczytu po zmianie układu."
    return f"<h3>Próba zmiany układu DOCX</h3><p>{text}</p>"


def _chapter(row, index, blocked, held):
    chapter = _kind(row)
    title = _text(row.get("title"), f"Rozdział {index}")
    words, covered = row.get("words"), row.get("covered")
    windows, matched = row.get("windows"), row.get("matched")
    valid = _ratio(covered, words)
    reference = _ratio(matched, windows)
    selected = None if blocked else row.get("selected")
    missed = _num(words - covered) if valid is not None else "—"
    if blocked:
        selection = f'<p class="muted">{held} dla całej pracy.</p>'
    else:
        selection = (
            "<dl>"
            + _line("Wybrane słowa", _num(selected))
            + _line("Udział w słowach z pomiarem", _pct(_ratio(selected, covered)))
            + "</dl>"
        )
    if not blocked and row.get("ranges"):
        positions = ", ".join(_num(x) + "–" + _num(y) for x, y in row["ranges"])
        selection += f"<p>Słowa do lektury w rozdziale · {positions}</p>"
    old = row.get("legacy") or {}
    if _count(row.get("v2_selected")):
        selection += f"<p>v2 · do lektury {_num(row['v2_selected'])} słów z {_num(words)}.</p>"
    if old:
        selection += f"<p>v1 · do serii kwalifikowało się {_num(old['eligible_words'])} słów. Do lektury wybrano {_num(old['selected_words'])}.</p>"
    selection += _scope(row)
    signals = row.get("signals")
    if signals:

        def score(key):
            v = signals.get(key)
            return f"{v:.2f}".replace(".", ",") if type(v) in (float, int) and isfinite(v) else "—"

        selection += f"<p>PPL · {score('ppl')}   Top-10 · {score('top10_rate')}%   Mediana krzywizny · {score('fast_detect_z100')}</p>"
    gap = valid is None or valid < 1
    unmatched = reference is None or reference < 1
    return f"""<details class="chapter" data-kind="{chapter}" data-gap="{int(gap)}"
       data-missing="{int(unmatched)}" data-selected="{int(_count(selected) and selected > 0)}">
      <summary><span class="chaptername"><small>{index:02} · {_CHAPTER[chapter]}</small>{title}</span>
        <span class="track"><small>Pokrycie słów</small>{_bar(valid)}<b>{_pct(valid)}</b></span>
        <span class="count"><small>Okna z profilem</small>{_num(matched)} / {_num(windows)}</span>
        <span class="count"><small>Słowa do lektury</small>{_num(selected)}</span>
        <span class="chevron" aria-hidden="true">›</span>
      </summary>
      <div class="detail">
        <dl>{_line("Słowa narracji", _num(words))}{_line("Z pomiarem", _num(covered))}
          {_line("Bez pomiaru", missed)}</dl>
        <dl>{_line("Wszystkie okna", _num(windows))}{_line("Z odniesieniem", _num(matched))}
          {_line("Udział dopasowanych", _pct(reference))}</dl>
        {selection}
      </div>
    </details>"""


def _validation(view):
    val = view.get("validation") or {}
    target = _pct(val.get("target_fpr"), 3)
    bound = _pct(val.get("fpr_upper95"), 3)
    supported = (
        val.get("target_supported") is True
        and bound != "—"
        and target != "—"
        and val["fpr_upper95"] <= val["target_fpr"]
    )
    note = "Cel potwierdzony w teście" if supported else "Brak potwierdzenia celu"
    cls = "success" if supported else "warning"
    return f"""<section class="card pad stack" id="validation">
      <h2>Walidacja metody</h2>
      <div><span class="pill {cls}">{note}</span></div>
      <dl>
        {_line("Rodziny kontrolne w teście", _num(val.get("control_families")))}
        {_line("Błędnie wskazane dokumenty", _num(val.get("false_positives")))}
        {_line("Limit fałszywych wskazań", target)}
        {_line("Górna granica 95%", bound)}
      </dl>
      <p>Granica dotyczy częstości fałszywych wskazań dla rodzin kontrolnych w odłożonym teście. Kreska oznacza niedostępny wynik.</p>
    </section>"""


def _previous(view):
    if not _count(view.get("v2_selected")):
        return ""
    legacy = view.get("legacy")
    common = ""
    if legacy:
        common = f"""<h3>Wersja v1 w zakresie narracji v2</h3>
        <dl>{_line("Słowa z pomiarem", _num(legacy["scored_words"]))}
        {_line("Mogły wejść w serię", _num(legacy["eligible_words"]))}
        {_line("Słowa do lektury", _num(legacy["selected_words"]))}</dl>
        <p>Możliwość wejścia w serię zależała od układu sąsiednich akapitów.
        Reguła v1 wybierała również pojedyncze akapity poza seriami.</p>"""
    return f"""<section class="card pad stack" id="previous">
      <h2>Wcześniejszy przegląd v2</h2>
      <dl>{_line("Słowa do lektury", _num(view["v2_selected"]))}
      {_line("Słowa z pomiarem", _num(view.get("v2_covered")))}</dl>
      <p>Wersja v2 wybierała fragmenty według reguły eksperymentalnej. Te wskazania nie zastępują wyniku walidacji v3.</p>{common}{_layout(view)}
    </section>"""


def _status(reasons, held):
    if reasons:
        items = "".join(
            f"<li>{_text(reason, 'Brak wystarczających danych.')}</li>" for reason in reasons
        )
        return f"""<section class="banner warning" id="status">
          <div class="badge" aria-hidden="true">Ⅱ</div>
          <div class="stack"><h2>{held}</h2><ul>{items}</ul>
          <p>Pomiar pokrycia pozostaje dostępny. Kreska w kolumnie lektury oznacza brak oceny.</p></div>
        </section>"""
    return """<section class="banner success" id="status">
      <div class="badge" aria-hidden="true">✓</div>
      <div><h2>Przegląd z ustalonym progiem</h2>
      <p>Wskazania pomagają ustalić kolejność lektury. Wymagają sprawdzenia kontekstu i źródeł.</p></div></section>"""


def render_reader(view: dict, *, excerpts=None) -> str:
    """Render a compact, standalone Polish reading dashboard for a single thesis."""
    reasons = list(view.get("reasons") or [])
    if not reasons and not _count(view.get("selected")):
        reasons.append("Brak wyniku wyboru dla tego dokumentu.")
    blocked = bool(reasons)
    reading = bool(view.get("priorities"))
    held = "Wybór skalibrowany wstrzymany" if reading else "Wybór fragmentów wstrzymany"
    words, covered = view.get("words"), view.get("covered")
    windows, matched = view.get("windows"), view.get("matched")
    chapters = view.get("chapters") or []
    selected = None if blocked else view.get("selected")
    dataset = _text(view.get("dataset"))
    backend = _BACKEND.get(view.get("backend"), "Nieustalony tryb pomiaru")
    summary = _stat(
        "Pokrycie narracji",
        _pct(_ratio(covered, words)),
        f"Słowa z pomiarem · {_num(covered)} z {_num(words)}",
        "accent",
    )
    summary += _stat(
        "Okna z odniesieniem",
        _pct(_ratio(matched, windows)),
        f"Dopasowane okna · {_num(matched)} z {_num(windows)}",
    )
    if blocked:
        summary += _stat(
            "Wybór skalibrowany" if reading else "Do lektury w v3",
            "—",
            "Wybór wstrzymany",
            "pending",
        )
    else:
        summary += _stat(
            "Wybór skalibrowany" if reading else "Słowa do lektury w v3",
            _num(selected),
            _pct(_ratio(selected, covered)) + " słów z pomiarem",
        )
    rows = "".join(_chapter(c, i, blocked, held) for i, c in enumerate(chapters, 1))
    kinds = {_kind(c) for c in chapters}
    options = "".join(
        f'<option value="{k}">{v}</option>' for k, v in _CHAPTER.items() if k in kinds
    )
    with_choice = "" if blocked else '<option value="selected">Wybrane do lektury</option>'
    inputs = (
        f"""<div class="filters">
        <label>Typ rozdziału<select id="type"><option value="">Wszystkie typy</option>{options}</select></label>
        <label>Zakres<select id="filter"><option value="">Wszystkie rozdziały</option>
          <option value="gap">Brak pełnego pomiaru</option>
          <option value="missing">Brak pełnego odniesienia</option>{with_choice}</select></label>
        <button id="reset">Wyczyść</button>
       </div>
       <div class="between"><small id="results" role="status">Rozdziały · {len(chapters)}</small>
        <button id="toggle" class="link">Rozwiń wszystkie</button></div>"""
        if chapters
        else ""
    )
    caption = "Brak rozdziałów dla tego filtra." if chapters else "Brak danych o rozdziałach."
    hidden = "hidden" if chapters else ""
    metrics = "".join(_metric(m) for m in view.get("metrics") or [])
    signals = (
        f"""<section class="card pad stack" id="signals"><h2>Pomiary opisowe</h2>
      <p>Charakterystyka języka badanej pracy. Wartości zależą od rodzaju tekstu i kontekstu.</p>
      <div class="measures">{metrics}</div></section>"""
        if metrics
        else ""
    )
    workspace = css = script = end = ""
    badge, title = "Raport lokalny", "Przegląd pracy"
    heading = "h1"
    footer = "Widok zbiorczy · Bez treści akapitów i danych autora. Filtry zmieniają wyłącznie listę rozdziałów."
    if reading:
        from . import priority_ui

        css, script = priority_ui.asset(".css"), priority_ui.asset(".js")
        workspace = priority_ui.render(view, excerpts, blocked)
        heading = "h2"
        title = "Walidacja i pokrycie pomiarów"
        badge = (
            "Raport prywatny · z tekstem" if excerpts is not None else "Raport lokalny · bez tekstu"
        )
        footer = "Raport działa lokalnie. " + (
            "Zawiera fragmenty pracy. Zachowaj go w prywatnym katalogu."
            if excerpts is not None
            else "Nie zawiera treści akapitów."
        )
        workspace += '<div id="r-validation" class="stack">'
        end = "</div>"
    version = "v3.1" if (view.get("priorities") or {}).get("v31") else "v3"
    return f"""<!doctype html>
<html lang="pl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Checker {version} · Przegląd pracy</title>
<style>{_STYLE}{css}</style></head>
<body>
<header><div class="wrap between">
  <div class="brand">
    <svg aria-hidden="true" width="27" height="27" viewBox="0 0 28 28">
      <rect width="28" height="28" rx="8" fill="#086760"/>
      <path d="M7 8h14M7 14h8M7 20h11" stroke="white" stroke-width="2.4"/>
      <path d="M17 14h4" stroke="#f3b84e" stroke-width="2.4"/>
    </svg>
    Checker <small>{version}</small>
  </div>
  <span class="pill">{badge}</span>
</div></header>
<main class="wrap stack">{workspace}
  <div class="intro between">
   <div><{heading}>{title}</{heading}>
   <p>Model nie wyznacza prawdopodobieństwa autorstwa ani udziału AI w pracy.</p></div>
   <div class="source"><b>{backend}</b><p>Zbiór · <code>{dataset}</code></p></div>
  </div>
  {_status(reasons, held)}
  <div class="stats">{summary}</div>
  <div class="content">
    <div class="stack">
      <section id="chapters" class="card">
        <div class="pad stack">
          <h2>Rozdziały</h2>
          <p>Rozwiń wiersz, aby sprawdzić liczbę słów i dopasowanie okien do profilu kontrolnego.</p>
          {inputs}
        </div>
        <div class="heading" aria-hidden="true"><span>Rozdział</span><span>Pokrycie słów</span>
          <span>Okna z odniesieniem<br>/ wszystkie</span><span>Słowa do<br>lektury</span><span></span></div>
        {rows}
        <p id="empty" class="pad" {hidden}>{caption}</p>
      </section>
      {signals}
    </div>
    <div class="stack">
      {_validation(view)}
      <section class="card pad stack">
        <h2>Zakres odniesienia</h2>
        <dl>{_line("Rodziny w profilu", _num(view.get("reference_families")))}
        {_line("Dopasowane okna", _num(matched))}</dl>
        <p>Profil powstaje z tekstów kontrolnych w części rozwojowej. Rodzina łączy wersje o wspólnym źródle.</p>
        <p>Okna mogą się nakładać. W pokryciu narracji każde słowo liczymy najwyżej raz. Dopasowanie oznacza dostępność porównania.</p>
      </section>
      {_previous(view)}
    </div>
  </div>
  {end}<footer>{footer}</footer>
</main>
<script>{_SCRIPT}{script}</script>
</body></html>"""


_STYLE = r"""
:root{
 --paper:#f3f6f5;--ink:#172e38;--muted:#506671;--teal:#086760;--wave:#2b8a81;--light:#e2f2ef;
 --line:#dae4e2;--pale:#f7faf9;--cream:#fff5e0;--amber:#754809;--sand:#edd7af;
}
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:0;background:var(--paper);color:var(--ink);font:14px/1.48 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
h1,h2,p,ul,dl,dd{margin:0}
h1{font-size:clamp(25px,3vw,34px);line-height:1.13;letter-spacing:-.043em;font-weight:650;margin-bottom:6px}
h2{font-size:17px;line-height:1.28;letter-spacing:-.018em;font-weight:620}
p{font-size:13px;color:var(--muted)}
small,footer{font-size:12px;line-height:1.45;color:var(--muted)}
b,strong{font-weight:620}
:focus-visible{outline:3px solid #337db3;outline-offset:3px}
button,select{font:inherit;color:inherit;max-width:100%;min-width:0;background:white;cursor:pointer}
.wrap{max-width:1320px;padding-inline:clamp(14px,3.8vw,52px);margin:auto}
header{background:white;border-bottom:1px solid var(--line)}
header>.wrap{min-height:60px;padding-block:12px}
.brand,.between{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.between{justify-content:space-between}
.brand{font-size:19px;font-weight:650;letter-spacing:-.037em;gap:9px}
.brand small{border-left:1px solid var(--line);margin-left:3px;padding-left:12px;letter-spacing:0;font-size:13px;color:var(--teal)}
.stack,.stats,.content,.measures{display:grid;align-content:start;gap:16px;min-width:0}
main.stack{padding-block:26px 36px}
.intro p{font-size:14px}
.source{font-size:13px;text-align:right}
.source code{font-size:12px;word-break:break-all}
.card{background:white;border:1px solid var(--line);border-radius:14px;min-width:0}
.pad{padding:20px}
.pill{display:inline-block;font-size:12px;font-weight:580;line-height:1.4;background:var(--pale);color:var(--muted);border-radius:6px;padding:5px 10px}
.banner{display:flex;align-items:start;gap:12px;padding:15px 20px;border:1px solid var(--line);border-radius:12px}
.banner .stack{gap:6px}
.badge{flex:none;padding:1px 5px;text-align:center;border-radius:6px;background:#ffffffa8;min-width:23px;font-weight:680}
.warning{color:var(--amber);background:var(--cream);border-color:var(--sand)}
.success{background:var(--light);color:var(--teal)}
.banner p{color:inherit}
.banner li{font-size:13px}
.banner ul{padding-left:17px;display:grid;gap:3px}
.stats{grid-template-columns:repeat(3,minmax(0,1fr))}
.stat{padding:16px 21px;display:grid;gap:5px}
.stat h2{font-size:14px;letter-spacing:0;font-weight:560}
.stat strong{font-size:clamp(26px,3vw,36px);line-height:1.16;letter-spacing:-.045em}
.stat p{font-size:12px}
.stat.accent{background:var(--teal);color:white;border-color:var(--teal)}
.stat.accent p{color:#d8f0ed}.pending strong{color:var(--muted)}
.content{grid-template-columns:minmax(0,2.1fr) minmax(295px,1fr);align-items:start}
.filters{display:grid;align-items:end;gap:12px;grid-template-columns:minmax(0,1fr) minmax(0,1fr) auto}
.filters label{font-size:12px;color:var(--muted);font-weight:530;display:grid;gap:5px}
.filters button,.filters select{padding:7px 10px;font-size:13px;border:1px solid #c2d2ce;border-radius:7px;color:var(--ink);min-height:37px}
.filters button{font-weight:570;color:var(--teal)}
.filters button:hover{background:var(--light)}
button.link{padding:0;border:none;color:var(--teal);font-size:13px;font-weight:580}
button.link:hover{text-decoration:underline}
.chapter,.heading{border-top:1px solid var(--line)}
.chapter:last-of-type{border-radius:0 0 14px 14px}
.chapter[open]{background:var(--pale)}
.chapter[open] .chevron{transform:rotate(90deg)}
.heading,summary{display:grid;gap:13px;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr) 116px 70px 10px;text-align:right;padding:10px 20px;align-items:center}
.heading{font-size:12px;color:var(--muted);background:var(--pale);line-height:1.3}
.heading span:first-child,summary span:first-child{text-align:left}
summary{cursor:pointer;list-style:none;font-size:13px}
summary:hover{background:#e8f4f1}
summary::-webkit-details-marker{display:none}
.chaptername{font-weight:590;display:grid;gap:2px}
.chaptername small{font-weight:450}
.track{display:flex;align-items:center;justify-content:end;gap:8px;font-size:12px}
.meter{flex:1;background:#e5eceb;border-radius:3px;height:9px;overflow:hidden}
.meter i{display:block;background:var(--wave);border-radius:inherit;height:100%}
.count small,.track small{position:absolute;overflow:hidden;height:1px;width:1px;clip-path:inset(50%)}
.chevron{font-size:20px;color:var(--muted);justify-self:center}
.detail{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(170px,100%),1fr));gap:22px;padding:0 20px 14px}
.detail .line,.detail .muted{font-size:12px}
.line{display:flex;justify-content:space-between;align-items:baseline;gap:12px;font-size:13px;padding:8px 0}
.line+.line{border-top:1px solid var(--line)}
dt{color:var(--muted)}dd{font-weight:610}
.measures{grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
.metric{padding:12px 14px;border:1px solid var(--line);border-radius:9px;background:var(--pale)}
.metric strong{color:var(--teal);font-size:16px}
.metric b{font-size:13px}
.metric p{margin-top:5px;font-size:12px}
footer{padding-top:16px;border-top:1px solid var(--line)}
@media(max-width:1010px){
.content{grid-template-columns:1fr}
.source{text-align:left}
}
@media(max-width:720px){
.stack{gap:12px}
main.stack{padding-block:18px 25px}
.banner,.pad{padding:15px}
.stats{grid-template-columns:1fr;gap:8px}
.stat{padding:12px 15px;align-items:center;grid-template-columns:1fr auto;gap:2px 6px}
.stat strong{grid-row:1/3;grid-column:2;font-size:23px}
.stat p{font-size:11px}
.filters{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}
.filters button{grid-column:1/3}
.heading{display:none}
summary{padding:12px 15px;grid-template-columns:minmax(0,1fr) minmax(0,1fr) 12px;gap:9px}
.chaptername{grid-column:1/3;grid-row:1}
.track{grid-column:1/3;grid-row:2}
.count{display:grid;grid-template-rows:1fr auto;gap:3px;align-self:stretch;text-align:left}
.count small,.track small{position:static;height:auto;width:auto;clip-path:none}
.chevron{grid-column:3;grid-row:1/4}
.detail{padding:0 15px 14px;gap:8px}
.measures{grid-template-columns:1fr}
}
@media(max-width:450px){
.filters{grid-template-columns:1fr;gap:8px}
.filters button{grid-column:1}
.banner{gap:8px}
.line{flex-wrap:wrap;gap:5px 10px}
}
@media print{
header,.filters,button{display:none}
body{background:white}
.card,.chapter{break-inside:avoid}
.content{grid-template-columns:1fr}
*{print-color-adjust:exact}
}
"""

_SCRIPT = r"""
"use strict";
const rows=Array.from(document.querySelectorAll('.chapter'));
const el=id=>document.getElementById(id);
if(rows.length){
 const visible=()=>rows.filter(r=>!r.hidden);
 function label(){
   const list=visible();
   el('toggle').hidden=!list.length;
   el('toggle').textContent=list.every(r=>r.open)?'Zwiń wszystkie':'Rozwiń wszystkie';
 }
 function filter(){
   const kind=el('type').value, key=el('filter').value;
   for(const row of rows){
      row.hidden=Boolean(kind&&row.dataset.kind!==kind||key&&row.dataset[key]!=='1');
   }
   const n=visible().length;
   el('empty').hidden=!!n;
   el('results').textContent='Rozdziały · '+n+' z '+rows.length;
   label();
 }
 el('reset').onclick=()=>{el('type').value=el('filter').value='';filter()};
 el('type').onchange=el('filter').onchange=filter;
 el('toggle').onclick=()=>{
   const list=visible(),expand=!list.every(r=>r.open);
   for(const row of list)row.open=expand;
   label();
 };
 for(const row of rows)row.ontoggle=label;
 filter();
}
"""
