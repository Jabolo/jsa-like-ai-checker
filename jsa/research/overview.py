"""An offline, aggregate-only entry point for a sealed study bundle."""

from html import escape

from . import benchmark

_TITLES = {
    "smigiel-main": "Śmigiel · główny test A i B",
    "smigiel-masked-v1": "Te same maskowane fragmenty",
    "smigiel-beta": "Śmigiel · surowe pary beta",
    "thesis": "Prace dyplomowe",
    "demo": "Przykład techniczny",
}
_METHODS = {
    "boost": "Drzewa wzmacniane",
    "gpt2_nll": "Polski GPT-2 · NLL",
    "bielik_nll": "Bielik · NLL",
    "bielik_signals": "Bielik · 4 sygnały",
    "dual_nll": "Oba modele · NLL",
}


def _n(x):
    return f"{x:,}".replace(",", "\u00a0") if type(x) is int else "—"


def _p(x):
    return "—" if x is None else f"{100 * x:.2f}%".replace(".", ",")


def _decimal(x):
    return "—" if x is None else f"{x:.3f}".replace(".", ",")


def _ratio(x, n):
    return _p(x / n) if n and x is not None else "—"


def _fraction(m, key, num, den):
    return f"<b>{_p(m.get(key))}</b><small>{_n(m.get(num))} / {_n(m.get(den))}</small>"


def _scope(view, results):
    """Report each denominator separately. Unmeasured words never disappear."""
    chapters = view["chapters"]
    if not chapters or not all(r.get("v2_counts") for r in chapters):
        return ""

    def n(rows, key):
        return sum(r["v2_counts"][key] for r in rows)

    notes = ""
    if results and all(r["v2_counts"].get("old_measured") is not None for r in results):
        before = n(results, "old_measured")
        after = n(results, "measured")
        if before:
            notes = f"""<p>W rozdziale z wynikami reguła serii v1 dopuszczała
            <b>{_n(n(results, "old_possible"))} z {_n(before)} zmierzonych akapitów</b>
            ({_ratio(n(results, "old_possible"), before)}). Wersja v2 objęła
            <b>{_n(after)} z {_n(n(results, "narrative"))} akapitów narracji</b>.</p>
            <p>Poza narracją v2 · {_n(n(results, "removed"))} (podpisy · {_n(n(results, "removed_captions"))}).
            Dodatkowe pomiary · {_n(n(results, "added"))} (krótkie akapity · {_n(n(results, "added_short"))}).
            Bez ponownego pomiaru w narracji · {_n(n(results, "lost"))}.</p>
            <p>Unikalne słowa do lektury w wynikach · {_n(n(results, "individual"))} z akapitów
            + {_n(n(results, "passages"))} z okien − {_n(n(results, "overlap"))} wspólnych = <b>{_n(n(results, "default"))}</b>.</p>"""

    lines = []
    for label, rows in (("Cała narracja", chapters), ("Wyniki", results)):
        if not rows:
            continue
        total = sum(c["words"] for c in rows)
        cells = "".join(
            f'<td data-label="{caption}">{_n(n(rows, k))}<small>{_ratio(n(rows, k), total)}</small></td>'
            for k, caption in (
                ("eligible_words", "Możliwy wybór v2"),
                ("loose", "Próg 1,0"),
                ("default", "Próg 1,5"),
                ("strict", "Próg 2,0"),
            )
        )
        lines.append(
            f'<tr><th scope="row">{label}</th><td data-label="Słowa">{_n(total)}</td>{cells}</tr>'
        )
    probe = view.get("layout_probe")
    layout = ""
    if probe:
        from .reader_ui import _layout

        layout = _layout(view)
    return f"""<details id="scope"><summary>Skąd różnica w liczbie akapitów i jak próg wpływa na wybór?</summary>{notes}
      <div class="scroll" tabindex="0" role="region" aria-label="Zakres i wybór słów w v2"><table>
      <thead><tr><th>Narracja</th><th>Słowa</th><th>Możliwy wybór v2</th><th>Próg 1,0</th>
      <th>Próg 1,5</th><th>Próg 2,0</th></tr></thead><tbody>{"".join(lines)}</tbody></table></div>
      <p>Możliwy wybór obejmuje słowa z wyznaczonym priorytetem. Trzy progi pokazują liczbę słów do lektury
      na tych samych pomiarach. Próg roboczy v2 pozostaje równy 1,5. Odsetki dotyczą całej narracji w danym wierszu.</p>{layout}</details>"""


def _reader(view):
    results = [row for row in view["chapters"] if row["chapter_type"] == "results"]
    total = sum(r["words"] for r in results)
    scored = sum(r["covered"] for r in results)
    old = view.get("v2_selected")
    disposition = (
        "Wybór wstrzymany" if view["reasons"] else f"{_n(view['selected'])} słów do lektury"
    )
    detail = " ".join(escape(s) for s in view["reasons"])
    results_note = ""
    if results and all(r.get("legacy") and r.get("v2_selected") is not None for r in results):
        before = sum(r["legacy"]["eligible_words"] for r in results)
        after = sum(r["v2_selected"] for r in results)
        paragraphs = ""
        if all((r.get("v2_counts") or {}).get("old_measured") is not None for r in results):
            possible = sum(r["v2_counts"]["old_possible"] for r in results)
            measured = sum(r["v2_counts"]["old_measured"] for r in results)
            if measured:
                paragraphs = f"Układ tekstu pozwalał uwzględnić w serii {_n(possible)} z {_n(measured)} zmierzonych akapitów. "
        results_note = f"""<p><b>Wyniki badań.</b> {paragraphs}Do serii w v1 mogło wejść {_n(before)} z {_n(total)} słów narracji
           ({_ratio(before, total)}). Obecna analiza objęła {_n(scored)} słów. Metoda v2 wybrała {_n(after)} do lektury
           ({_ratio(after, total)} narracji).</p>"""
    if view.get("priorities"):
        s = view["priorities"]["total"]
        disposition = "Wybór skalibrowany wstrzymany" if view["reasons"] else disposition
        totals = (
            f"Wysoki · {_n(s['high'])}, kontekstowy · {_n(s['contextual'])}, "
            f"dodatkowy · {_n(s['additional'])}. Łącznie {_n(s['queue'])} słów."
            if s["paired"]
            else "Brak akapitów do porównania."
        )
        results_note += f"""<p><b>Priorytety lektury w całej pracy</b> · {totals}
            Wskazania v2 poza porównaniem · {_n(s["outside"])} słów.
            Kolejność lektury jest eksperymentalna. <a href="v3.html#r-compare">Porównaj rozdziały →</a></p>"""
    old_label = (
        f"<span>v2 · do lektury</span><strong>{_n(old)}</strong><small>{_ratio(old, view['words'])} narracji · próg roboczy</small>"
        if old is not None
        else f"<span>Okna pomiarowe</span><strong>{_n(view['windows'])}</strong><small>Okna mogą się nakładać</small>"
    )
    return f"""<section class="case">
    <div class="row"><h2>Praca indywidualna</h2><a href="v3.html">Otwórz raport v3 →</a></div>
    <div class="cards">
    <div><span>Pokrycie całej pracy</span><strong>{_ratio(view["covered"], view["words"])}</strong>
      <small>{_n(view["covered"])} z {_n(view["words"])} słów narracji</small></div>
    <div><span>Pokrycie wyników</span><strong>{_ratio(scored, total)}</strong>
      <small>{_n(scored)} z {_n(total)} słów</small></div>
    <div>{old_label}</div>
    <div><span>Grupy kontrolne w profilu</span><strong>{_n(view["reference_families"])}</strong>
      <a href="reference.html">Profil prac →</a></div>
    </div>
    <div class="decision"><b>v3 · {disposition}</b><p>{detail}</p></div>{results_note}{_scope(view, results)}</section>"""


def _line(label, values, primary=False):
    fp = _fraction(values, "fpr", "false_positives", "human_documents")
    tp = _fraction(values, "tpr", "true_positives", "positive_documents")
    width = 100 * (values.get("tpr") or 0)
    return f"""<tr class="{"main" if primary else ""}"><th scope="row">{escape(label)}</th>
    <td>{fp}</td><td>{tp}<i aria-hidden="true"><em style="width:{width:.2f}%"></em></i></td>
    <td>{_decimal(values.get("roc_auc"))}</td><td>{_decimal(values.get("average_precision"))}</td>
    <td>{_p(values.get("coverage"))}</td></tr>"""


def _strata(boards):
    if boards[0]["study"] != "smigiel-masked-v1":
        return ""
    methods = {}
    for b in boards:
        methods["Tekst + Bielik" if b["backend"] == "bielik" else "Sam tekst"] = b["evaluation"]
        if "bielik_signals" in b["contrasts"]:
            methods["Bielik · 4 sygnały"] = b["contrasts"]["bielik_signals"]
    panels = [m["subgroups"]["generator"] for m in methods.values()]
    generators = [name for name, m in panels[0].items() if m["positive_documents"]]
    generators.sort(key=lambda k: -panels[0][k]["positive_documents"])
    lines = []
    for name in generators:
        n = panels[0][name]["positive_documents"]
        row = "".join(
            f"<td>{_n(panel[name]['true_positives'])} / {_n(n)} <small>{_p(panel[name]['tpr'])}</small></td>"
            for panel in panels
        )
        lines.append(f'<tr><th scope="row">{escape(name)}</th>{row}</tr>')
    heads = "".join(f"<th>{label}</th>" for label in methods)
    detail = ""
    if "Bielik · 4 sygnały" in methods:
        detail = """<p><b>Cztery sygnały Bielika.</b> Reguła porównawcza korzysta ze straty NLL, odsetka trafień Top-10,
          krzywizny przeliczonej na 100 tokenów i odchylenia wygładzonej straty. Działa na całych fragmentach.
          Nie testowano lokalizacji zmian w długim dokumencie tą metodą.</p>"""
    return f"""{detail}<details open><summary>Czułość według generatora</summary>
    <p>Małe grupy dają niestabilne wyniki. Różne rozmiary modelu mogą należeć do tej samej rodziny.</p>
    <div class="scroll" tabindex="0" role="region" aria-label="Czułość według generatora">
    <table><thead><tr><th>Źródło tekstu</th>{heads}</tr></thead><tbody>{"".join(lines)}</tbody></table>
    </div></details>"""


def _panel(boards):
    b = boards[0]
    study = b["study"]
    results = b["evaluation"]
    lines = []
    links = []
    for board in boards:
        neural = board["backend"] == "bielik"
        label = "Tekst + Bielik" if neural else "Cechy tekstowe"
        links.append(f'<a href="{escape(board["link"], quote=True)}">{label} →</a>')
        values = board["evaluation"]
        lines.append(_line(f"Regresja · {label.lower()}", values, True))
        if values.get("baseline"):
            lines.append(
                _line(
                    "Bielik · NLL w oknach" if neural else "Zmienność długości zdań",
                    values["baseline"],
                )
            )
        for key in _METHODS:
            if key in board["contrasts"]:
                name = _METHODS[key]
                if key == "boost":
                    name += " · " + label.lower()
                lines.append(_line(name, board["contrasts"][key]))
    notes = {
        "smigiel-main": "Oryginalny podział autorów. Odłożone części A i B oceniono łącznie oraz osobno.",
        "smigiel-beta": "Każda para łączy tekst ludzki z kontynuacją modelu. Część próbek nakłada się na test główny.",
        "smigiel-masked-v1": "Podpróba testu głównego po dodatkowym filtrowaniu i maskowaniu. Metody porównujemy wyłącznie w obrębie tej tabeli.",
    }
    note = notes.get(study, "Dane z zamkniętego testu.")
    splits = results.get("source_splits", {})
    split_details = ""
    if len(splits) > 1:
        labels = dict(test_a="Test A", test_b="Test B")
        detail = "".join(_line(labels.get(k, "Podzbiór"), v) for k, v in sorted(splits.items()))
        split_details = (
            f"<details><summary>Podział wyniku pierwszej reguły</summary>{_table(detail)}</details>"
        )
    return f"""<section><div class="row"><h2>{escape(_TITLES.get(study, "Próba badawcza"))}</h2><div class="row links">{"".join(links)}</div></div>
    <p>{note}</p><small>Test · {_n(results["human_documents"])} kontroli i {_n(results["positive_documents"])} przykładów z interwencją · docelowa częstość błędów {_p(results["target_fpr"])}</small>
    {_table("".join(lines))}
    {_strata(boards)}{split_details}</section>"""


def _table(rows):
    return f"""<div class="scroll" tabindex="0" role="region" aria-label="Wyniki testu"><table>
    <thead><tr><th>Metoda</th><th>Błędne wskazania</th><th>Czułość</th><th>ROC AUC</th><th>AP</th><th>Pokrycie</th></tr></thead>
    <tbody>{rows}</tbody></table></div>"""


def _stress(stress):
    lines = []
    for r in stress:
        lines.append(f"""<tr><th>{_n(r["percent"])}%</th><td>{_n(r["flagged"])} / {_n(r["pairs"])}</td>
          <td>{_ratio(r["flagged"], r["pairs"])}</td><td>{_ratio(r["overlap"], r["exposed"])}</td>
          <td>{_ratio(r["overlap"], r["selected"])}</td></tr>""")
    return f"""<section><h2>Podmiany o znanym zakresie</h2>
      <p>W każdej parze zastąpiono środkowy fragment tekstu ludzkiego słowami z maszynowej kontynuacji.
      Te same pary powtarzają się przy każdym udziale. To sztuczne podmiany o ustalonej długości.
      Ocenę lokalizacji ogranicza rozmiar okna pomiarowego.</p>
      <div class="scroll" tabindex="0" role="region" aria-label="Podmiany"><table>
      <thead><tr><th>Plan podmiany</th><th>Wskazania</th><th>Odsetek wskazań</th>
      <th>Wykryte słowa podmiany</th><th>Trafność wskazanych słów</th></tr></thead>
      <tbody>{"".join(lines)}</tbody></table></div></section>"""


def render(boards, individual, proof):
    groups = {}
    for board in boards:
        groups.setdefault(board["dataset"], []).append(board)
    sections = _reader(individual) if individual else ""
    joint = any(board["scope"] == "benchmark" for board in boards)
    if joint:
        sections += """<aside><b>Osobny test na polskich abstraktach</b>
          <p>Brakuje identyfikatorów wszystkich autorów. Wyniki opisują tę próbkę i nie pozwalają ocenić trafności na pracach dyplomowych.
          Liczebności prób nie wolno sumować. Każdy próg ustalono przed otwarciem testu.</p></aside>"""
    for sub in groups.values():
        sections += _panel(sub)
        for b in sub:
            if b["stress"]:
                sections += _stress(b["stress"])
    attribution = ""
    if joint:
        attribution = f"""<p>Źródło · <a href="{benchmark.SOURCE}">{escape(benchmark.ATTRIBUTION)}</a>
            · <a href="{benchmark.LICENSE}">CC BY 4.0</a>. Wybrano podzbiory PLSC.
            W dodatkowych próbach zastosowano maskowanie lub kontrolowane podmiany.</p>"""
    if any("gpt2_nll" in board["contrasts"] for board in boards):
        attribution += '<p>Drugi model · <a href="https://huggingface.co/radlab/polish-gpt2-small-v2">radlab/polish-gpt2-small-v2</a> · CC BY 4.0.</p>'
    return (
        _PAGE.replace("{{PROOF}}", escape(proof[:12]))
        .replace("{{PANELS}}", sections)
        .replace("{{SOURCES}}", attribution)
    )


_PAGE = """<!doctype html><html lang="pl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Checker · Raport z kalibracji</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f2f6f5;color:#182f39;font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}
main,header>div{max-width:1180px;padding:0 clamp(14px,3vw,34px);margin:auto}header{background:#142f38;color:white}
header>div{min-height:60px}.brand{font-size:17px;font-weight:650;letter-spacing:-.3px}.brand span{color:#a7ddd4;font-weight:500;margin-left:10px}
.row{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
h1,h2,p{margin:0}h1{font-size:clamp(27px,3.8vw,40px);letter-spacing:-.045em;line-height:1.13}
h2{font-size:20px;letter-spacing:-.03em}p{color:#46606a;margin-top:6px;max-width:95ch}
.lead{padding:30px 0 6px}.lead p{font-size:16px}
section,aside{border:1px solid #d6e3e1;border-radius:14px;background:white;margin:18px 0;padding:clamp(15px,2.1vw,25px)}
aside{background:#e5efee;border-color:#c4dad7;color:#135e5b}small,.cards span{font-size:13px;color:#516c74;display:block;margin-top:4px}
a{color:#00665d;text-underline-offset:3px;font-weight:600;line-height:1.8}
summary{cursor:pointer;color:#00665d;font-weight:600;padding:14px 0 0}.links{font-size:14px}
.cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:18px;margin:17px 0}
.cards div{border-top:2px solid #8cc8be;padding-top:7px}.cards strong{display:block;color:#07695e;font-size:clamp(25px,3vw,35px);letter-spacing:-.04em}
.cards a{font-size:13px}.decision{padding:13px 17px;border-radius:10px;background:#fff3dc;color:#814800}
.decision p{color:#71440f;margin-top:2px;max-width:none}.decision p:empty{display:none}
.scroll{overflow-x:auto;margin-top:17px}table{width:100%;border-collapse:collapse;min-width:715px;font-size:14px}
td,th{padding:10px 12px;border-bottom:1px solid #e0eae8;text-align:right;font-weight:400}
th:first-child{text-align:left;max-width:290px;font-weight:550}thead th{background:#f1f5f4;color:#44616a;font-size:13px}
td small{font-size:12px;margin:0}tr.main th{color:#00665d;font-weight:710}tr.main{background:#edf8f5}
i{display:block;position:relative;background:#dfe9e7;width:80px;margin:4px 0 0 auto;height:5px;border-radius:10px}
em{display:block;background:#188478;height:100%;border-radius:10px}code{font-size:12px;color:#bad7d4}
footer{padding:10px 2px 38px;font-size:13px}footer p{max-width:none}a:focus-visible,summary:focus-visible,.scroll:focus-visible{outline:3px solid #007872}
@media(max-width:780px){.cards{grid-template-columns:1fr 1fr}.brand span{display:none}header code{font-size:10px}}
@media(max-width:490px){.cards{grid-template-columns:1fr}.cards strong{font-size:27px}.cards{gap:9px}h2{font-size:18px}}
@media screen and (max-width:780px){
#scope table,#scope tbody,#scope tr,#scope th{display:block;width:100%;min-width:0;max-width:none}
#scope thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
#scope tbody th{background:#edf8f5;color:#05665e}
#scope td{padding:7px;display:grid;grid-template-columns:1fr auto auto;gap:8px;align-items:baseline}
#scope td:before{content:attr(data-label);text-align:left;color:#46606a;font-size:13px}
#scope td small{min-width:52px}
}
@media print{body{background:white}section{break-inside:avoid}.scroll{overflow:visible}table{min-width:auto;font-size:10px}td,th{padding:4px}}
</style></head>
<body><header><div class="row"><div class="brand">Checker <span>Badania nad kalibracją</span></div>
<code>Protokół {{PROOF}}</code></div></header>
<main><div class="lead"><h1>Jak sprawdza się metoda?</h1>
<p>Pokrycie mówi, ile tekstu zmierzono. Trafność oceniamy na osobnych przykładach o znanym pochodzeniu.</p></div>
{{PANELS}}
<footer><h2>Jak czytać liczby</h2><p>Błędne wskazania to odsetek kontroli ludzkich skierowanych do lektury.
Czułość to odsetek wskazanych przykładów z interwencją. ROC AUC mierzy jakość porządkowania, AP to średnia precyzja.
NLL oznacza średnią ujemną logarytmiczną wiarygodność tokenów. Kreska oznacza brak podstaw do obliczenia wskaźnika.</p>
<p>Wartości w tabelach dotyczą dokumentów albo fragmentów. W pulpitach badawczych dostępne są też miary na poziomie grup.</p>
{{SOURCES}}</footer></main></body></html>"""
