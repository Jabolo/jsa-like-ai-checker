"""Offline reading workspace. Source prose enters only through explicit private excerpts."""

import json
from pathlib import Path

from . import priorities


def asset(suffix):
    return Path(__file__).with_suffix(suffix).read_text(encoding="utf-8")


def _inline(value):
    return (
        json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        .replace("&", r"\u0026")
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
    )


def _table_row(index, label, s):
    from .reader_ui import _num, _pct, _ratio

    name = f"{index:02} · {label}" if index else label
    values = "".join(
        f'<td class="band {k}">{_num(s[k]) if s["paired"] else "—"}</td>' for k in priorities.BANDS
    )
    queue = _num(s["queue"]) if s["paired"] else "—"
    return f"""<tr data-chapter="{index}">
    <th scope="row"><button type="button" class="link">{name}</button></th>
    <td>{_num(s["words"])}</td><td>{_num(s["measured"])}</td>
    <td>{_num(s["paired"])} <small>{_pct(_ratio(s["paired"], s["words"]))}</small></td>
    {values}<td><b>{queue}</b></td><td>{_num(s["outside"])}</td></tr>"""


def _evidence(row, v31=False):
    # Keep the text boundary explicit even if analysis rows gain new fields.
    fields = (
        "id",
        "chapter",
        "n",
        "measured",
        "heavy",
        "gap",
        "screened",
        "solo",
        "windows",
        "priority",
        "v2",
        "flag",
        "score",
        "spans",
        "runs",
    )
    if v31:
        fields += ("m", "measurements", "peers")
    record = {k: row[k] for k in fields if k in row}
    for k in ("values", "terms"):
        record[k] = {name: row[k][name] for name in priorities.SIGNALS} if row[k] else None
    return record


_TECHNICAL = """
<section id="r-technical31" class="card r-inset">
  <div class="between"><h2>Pomiary w tekście</h2>
    <small id="r-validation31">Oczekuje na niezależną walidację · trafność i odsetek fałszywych alarmów nieustalone</small>
  </div>
  <div class="r-scroll" tabindex="0" role="region" aria-label="Analiza według liczby wartości pomiarowych">
    <table id="r-strata">
      <thead><tr><th>Wartości w akapicie</th><th>Akapity do lektury</th><th>Porównane słowa</th>
        <th>Wskazania v2</th><th>Wskazania v3.1</th><th>Szersza grupa v2</th></tr></thead>
      <tbody></tbody>
    </table>
  </div>
  <small>Udziały liczymy wśród porównanych słów danego wiersza, przed filtrowaniem.
    Szersza grupa oznacza liczbę akapitów, dla których v2 pominął co najmniej typ tekstu przy wyborze odniesienia.
    Kategorie M0–M2 są orientacyjne i nie zmieniają priorytetów.</small>
</section>
"""

_BUDGET = """
<section id="r-plan" class="card r-inset">
  <div class="between">
    <h2>Plan lektury</h2>
    <div class="r-controls">
      <label>Limit słów <select id="r-budget">
        <option value="5">5%</option><option value="10">10%</option>
        <option value="20">20%</option><option value="100" selected>Bez limitu</option>
      </select></label>
      <label><input id="r-core" type="checkbox"> Pomiń akapity wyłącznie dodatkowe</label>
    </div>
  </div>
  <div id="r-cost" role="status"></div>
  <small>Liczymy całe akapity do pierwszego przekroczenia limitu, przed filtrami listy.
    v3.1 stosuje priorytety, v2 kolejność w pracy wraz ze wskazaniami poza porównaniem.
    Limit dotyczy wyłącznie list priorytetów.</small>
</section>
"""

_FILTERS = """
<div class="r-controls">
  <select id="r-stratum" aria-label="Wartości pomiarowe">
    <option value="any">Wszystkie grupy</option><option value="M0">M0 · bez wartości</option>
    <option value="M1">M1 · jedna</option><option value="M2">M2 · co najmniej dwie</option>
  </select>
  <select id="r-length" aria-label="Długość akapitu">
    <option value="any">Każda długość</option><option value="short">Poniżej 90 słów</option>
    <option value="mid">90–179 słów</option><option value="long">Od 180 słów</option>
  </select>
</div>
"""


def render(view, excerpts, blocked):
    from .reader_ui import _CHAPTER, _kind

    data = view["priorities"]
    v31 = data.get("v31") is True
    chapters = view["chapters"]
    labels = ["Cała praca"] + [_CHAPTER[_kind(c)] for c in chapters]
    for i, lang in enumerate(data["abstracts"], 1):
        if lang in ("pl", "en") and _kind(chapters[i - 1]) == "abstract":
            labels[i] += f" ({lang.upper()})"
    focus = next((i for i, c in enumerate(chapters, 1) if _kind(c) == "results"), 0)
    summary = [data["total"], *data["chapters"]]
    table = "".join(
        _table_row(i, label, s) for i, (label, s) in enumerate(zip(labels, summary, strict=True))
    )
    old = [c.get("v2_counts") or {} for c in chapters]
    legacy = [
        [d.get("old_possible"), d.get("old_measured")] if d.get("old_measured") else None
        for d in old
    ]
    fields = priorities.summarize([]).keys()
    payload = _inline(
        dict(
            labels=labels,
            focus=focus,
            summary=[{k: s[k] for k in fields} for s in summary],
            legacy=legacy,
            excerpts=excerpts,
            rows=[_evidence(r, v31) for r in data["rows"]],
            **({"v31": True} if v31 else {}),
            **{k: data[k] for k in ("threshold", "intercept", "cutoff", "rule")},
        )
    )
    access = "Prywatny · zawiera tekst" if excerpts is not None else "Lokalny · bez tekstu"
    state = "Ocena skalibrowana wstrzymana" if blocked else "Zobacz walidację"
    return f"""
<section id="reading" class="stack" aria-label="Priorytety lektury">
  <div class="between r-title">
    <div><small class="eyebrow" id="r-kicker">Priorytety lektury</small>
      <h1 id="r-title">{labels[focus]}</h1></div>
    <div class="r-controls">
      <select id="r-chapter" aria-label="Zakres lektury"></select>
      <button id="r-all">Cała praca</button>
      <a href="#r-compare">Porównaj rozdziały ↓</a>
    </div>
  </div>
  <noscript>Włącz JavaScript, aby przeglądać akapity. Tabela rozdziałów jest dostępna poniżej.</noscript>
  <div id="r-cards" aria-label="Filtruj według priorytetu"></div>
  <div id="r-coverage" class="card">
    <div class="between"><h2 id="r-map-label">Mapa narracji</h2><p id="r-scope"></p></div>
    <div id="r-map" aria-labelledby="r-map-label" role="group"></div>
    <div class="between r-key"><div id="r-scale"></div><p id="r-paired"></p></div>
    <p id="r-history"></p>
    <div class="r-gap" id="r-gap" hidden><span></span><button class="link" id="r-outside">Pokaż akapity →</button></div>
  </div>
  {_TECHNICAL if v31 else ""}
  <div id="r-warning"><span id="r-caution"></span><a id="r-why" href="#r-validation">{state} ↓</a></div>
  {_BUDGET if v31 else ""}
  <div id="r-work">
    <section class="card" id="r-list">
      <div class="r-inset">
        <div class="between"><h2>Lista lektury</h2><small id="r-progress" role="status"></small></div>
        <div class="r-controls">
          <select id="r-filter" aria-label="Filtr akapitów">
            <option value="queue">Trzy priorytety</option>
            <option value="high">Wysoki</option><option value="contextual">Kontekstowy</option>
            <option value="additional">Dodatkowy</option><option value="outside">v2 poza porównaniem</option>
            <option value="gap">Bez porównania</option><option value="all">Cała narracja</option>
          </select>
          <select id="r-order" aria-label="Kolejność akapitów">
            <option value="priority">Priorytet</option><option value="order">Kolejność w pracy</option>
          </select>
        </div>
        {_FILTERS if v31 else ""}
        <div class="r-mix" {"hidden" if v31 else ""} role="group" aria-label="Typ akapitu">
          <button data-kind="any">Wszystkie</button>
          <button data-kind="measurement">Z pomiarami</button>
          <button data-kind="prose">Pozostałe</button>
        </div>
      </div>
      <div id="r-items" role="group" aria-label="Wybierz akapit"></div>
    </section>
    <section class="card r-inset" id="r-detail" aria-label="Podgląd akapitu">
      <div class="between">
        <h2 id="r-pid" aria-live="polite"></h2>
        <div class="r-controls" id="r-step">
          <button id="r-prev" aria-label="Poprzedni akapit">←</button>
          <small id="r-index"></small><button id="r-next" aria-label="Następny akapit">→</button>
          <button id="r-done" aria-pressed="false">Oznacz jako przeczytany</button>
        </div>
      </div>
      <div id="r-evidence"></div>
    </section>
  </div>
  <section class="card r-inset" id="r-compare">
    <div class="between"><h2>Porównanie rozdziałów</h2><p>Wybierz wiersz, aby otworzyć listę. Liczby oznaczają słowa.</p></div>
    <div class="r-scroll" tabindex="0" role="region" aria-label="Liczby słów w rozdziałach">
      <table><thead><tr><th>Zakres</th><th>Narracja</th><th>Pomiar v2</th><th>Porównano</th>
        <th class="band high">Wysoki</th><th class="band contextual">Kontekstowy</th>
        <th class="band additional">Dodatkowy</th><th>Razem</th><th>v2 poza<br>porównaniem</th>
      </tr></thead><tbody>{table}</tbody></table>
    </div>
    <p>Razem obejmuje trzy rozłączne zakresy słów. Kreska oznacza brak wspólnego pomiaru.
    Ostatnia kolumna zachowuje osobno wskazania v2 bez drugiej oceny.</p>
  </section>
  <section class="card r-inset" id="r-method">
    <div class="between"><h2>Jak czytać ten wynik</h2><small>{access}</small></div>
    <p id="r-method-counts"></p><p id="r-technical"></p>
    <p>Obie reguły korzystają z tych samych pomiarów Bielika. Zgodność ułatwia wybór miejsca rozpoczęcia lektury.
    Nie jest niezależnym potwierdzeniem autorstwa. Udziały opisują zakres lektury, a nie udział AI.</p>
    <p>v2 łączy wskazania pojedynczych akapitów i okien 150, 300 lub 600 słów w sekcji.
    Druga reguła porównuje cały akapit z progiem ustalonym na maskowanych fragmentach abstraktów Śmigiel.
    Tutaj model mierzył oryginalny tekst w kontekście sekcji. Filtr pilotażu służy wyłącznie do sprawdzenia podobieństwa warunków.</p>
    <p>Porównujemy akapity rozpoznane jako polskie, mające od 45 do 500 słów, z pomiarem i odniesieniem akapitowym v2.
    Wspólny zakres ma priorytet wysoki, pozostałe wskazania v2 kontekstowy, a pozostałe słowa wskazane przez cztery sygnały dodatkowy.
    Akapit może zawierać różne priorytety. Na liście łącznej występuje raz.</p>
    <p id="r-rule"></p><p>Oznaczenia przeczytanych akapitów znikają po odświeżeniu strony.</p>
  </section>
</section>
<script id="reading-data" type="application/json">{payload}</script>
"""
