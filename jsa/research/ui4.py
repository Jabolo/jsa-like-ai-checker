"""Private, offline v4 reader. Narrative text is excluded unless explicitly enabled."""

from pathlib import Path

from .priority_ui import _inline


def render(data):
    private = data["private"] is True
    keys = "id n m old fresh context eligible measured short combined".split()
    chapters = []
    for chapter in data["chapters"]:
        rows = []
        for source in chapter["rows"]:
            row = {key: source[key] for key in keys}
            row["parts"] = source["parts"] if private else None
            rows.append(row)
        chapters.append(dict(label=chapter["label"], rows=rows))
    payload = _inline(dict(private=private, chapters=chapters, focus=data["focus"]))
    css = Path(__file__).with_suffix(".css").read_text(encoding="utf-8")
    js = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")
    mode = "Raport prywatny · z tekstem" if private else "Raport lokalny · bez tekstu"
    return f"""<!doctype html>
<html lang="pl">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Checker v4 · Analiza SI</title>
<style>{css}</style>
<header><div class="wrap line"><strong><i>≡</i> Checker <small>v4</small></strong><span>{mode}</span></div></header>
<main class="wrap">
<noscript>Włącz JavaScript, aby otworzyć raport lokalny.</noscript>
<section class="line"><div><b class="eyebrow">Analiza SI · zakres lektury</b>
<h1 id="title"></h1></div><div class="tools">
<select id="chapter" aria-label="Zakres raportu"></select>
<a href="#reading">Przejdź do akapitów ↓</a></div></section>
<div class="grid">
<section class="primary"><b>Do przeczytania · v4</b><strong id="total"></strong><small id="words"></small></section>
<section><b>Punkt wyjścia · v3.1</b><strong id="baseline"></strong><small>v3.1 wraz ze wskazaniami poza porównaniem</small></section>
<section><b>Ponowny pomiar</b><strong id="fresh"></strong><small>Nowe słowa poza v3.1</small></section>
<section class="accent"><b>Łączenie akapitów</b><strong id="added"></strong><small>Nowe słowa poza oboma pomiarami</small></section>
</div>
<section class="panel"><div class="line"><h2>Mapa tekstu</h2><span id="counts"></span></div>
<div id="map" role="group" aria-label="Przejdź do wskazanego akapitu"></div>
<div id="legend" class="tools"></div>
<hr><div class="line"><div>Pomiar Bielika <b id="measured"></b></div>
<div>Cztery sygnały <b id="coverage"></b></div></div>
<div class="line"><small id="short"></small><small id="separate"></small></div></section>
<p class="notice">Wynik eksperymentalny. Procent oznacza udział tekstu do lektury. Każde słowo liczymy raz.
Raport nie ustala autorstwa ani nie przewiduje wyniku JSA.</p>
<section class="panel">
<h2>Pomiary w tekście</h2>
<table id="strata"><thead><tr><th>Wartości w akapicie</th><th>Akapity do lektury</th><th>Słowa do lektury</th><th>Udział w grupie</th></tr></thead><tbody></tbody></table>
<small>Grupy M0–M2 opisują liczbę rozpoznanych wartości pomiarowych i statystycznych. Nie zmieniają wskazań.</small>
</section>
<details class="panel"><summary>Jak czytać wskazania?</summary>
<p>Wysoki priorytet oznacza zgodność dwóch reguł w danym przebiegu. Kontekstowy wskazuje niską
perpleksję według v2. Dodatkowy wynika z reguły czterech sygnałów. Szary oznacza wskazanie
v2 poza porównaniem akapitowym.</p>
<p>Podkreślenie wyróżnia cały wskazany fragment z krótkim akapitem.
Ocena dotyczy połączonego tekstu. Krótki akapit nie otrzymuje osobnej oceny.</p>
<p>Wynik v4 obejmuje wszystkie wskazania bazowe, także poza porównaniem, wskazania z nowego pomiaru
i zaznaczenia po połączeniu akapitów. Dwie ostatnie karty pokazują tylko przyrost. Pokrycie
czterech sygnałów uwzględnia także przeanalizowane fragmenty bez wskazań.</p></details>
<section id="reading" class="panel">
<nav class="line"><h2 id="readerTitle"></h2><div class="tools">
<label><input type="checkbox" id="only"> Tylko wskazania</label>
<button id="prev" aria-label="Poprzedni wskazany akapit">↑</button>
<span id="position" aria-live="polite"></span>
<button id="next" aria-label="Następny wskazany akapit">↓</button>
<a href="#title">↑ Raport</a></div></nav>
<div id="reader"></div>
</section></main>
<script type="application/json" id="data">{payload}</script>
<script>{js}</script>
</html>"""
