"""Self-contained HTML renderer for local analysis reports."""

import json
import math

from .review import with_review

HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Przegląd sygnałów modelu językowego</title>
<style>
  :root {
    --bg: #0f1117; --panel: #171a23; --panel-2: #1f2430; --border: #2a3040;
    --text: #e6e9ef; --muted: #9aa3b2; --accent: #5b8cff; --cyan: #22b8cf;
    --green: #2ecc71; --yellow: #f1c40f; --orange: #e67e22; --red: #e74c3c;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); height: 100vh; display: flex; flex-direction: column; overflow: hidden; }
  header { background: var(--panel); border-bottom: 1px solid var(--border); padding: 10px 16px; display: flex; flex-wrap: wrap; align-items: center; gap: 10px; justify-content: space-between; }
  header h1 { margin: 0; font-size: 15px; font-weight: 600; }
  .controls { display: flex; flex-wrap: wrap; gap: 7px; align-items: center; font-size: 12px; }
  select, button, input[type="text"] { background: var(--panel-2); color: var(--text); border: 1px solid var(--border); border-radius: 6px; padding: 5px 9px; font-size: 12px; cursor: pointer; }
  button:hover { border-color: var(--accent); }
  button.active { background: var(--accent); border-color: var(--accent); color: #fff; }
  #dna-wrap { background: var(--panel); border-bottom: 1px solid var(--border); padding: 6px 16px 8px; }
  .dna-label { font-size: 14px; color: var(--text); display: flex; flex-wrap: wrap; justify-content: space-between; gap: 6px 12px; margin-bottom: 10px; }
  .legend { display: flex; flex-wrap: wrap; gap: 8px 20px; padding-top: 11px; color: var(--text); font-size: 13px; line-height: 1.45; }
  .legend span { display: inline-flex; align-items: center; gap: 6px; }
  .swatch { display: inline-block; width: 13px; height: 13px; flex: none; border-radius: 3px; }
  .swatch.high, .dna-cell.high { background: #e67e73; }
  .swatch.mid, .dna-cell.mid { background: #e9bd57; }
  .swatch.low, .dna-cell.low { background: #6ab995; }
  .dna-cell.unknown, .swatch.unknown { background: #758095; }
  .dna-cell.q1, .swatch.q1 { background: #6ab995; }
  .dna-cell.q2, .swatch.q2 { background: #a4c67d; }
  .dna-cell.q3, .swatch.q3 { background: #e9bd57; }
  .dna-cell.q4, .swatch.q4 { background: #e99b64; }
  .dna-cell.q5, .swatch.q5 { background: #e67e73; }
  .dna-cell.series { box-shadow: inset 0 0 0 2px #fff; }
  .dna-cell.reviewed { position: relative; opacity: 1; }
  .dna-cell.reviewed::after { content: "✓"; color: #10131a; font-size: 15px; font-weight: 900; position: absolute; inset: 0; line-height: 22px; text-align: center; }
  .map-outline { width: 13px; height: 13px; border: 2px solid white; display: inline-block; }
  .share-highlight { color: #fff; font-weight: 700; font-size: 20px; }
  .dna-cell:focus-visible, button:focus-visible, select:focus-visible { outline: 3px solid #fff; outline-offset: 2px; }
  #dna-bar { overflow-x: auto; display: flex; height: 22px; width: 100%; gap: 1px; align-items: flex-end; }
  .dna-cell { flex: 1; min-width: 3px; height: 100%; padding: 0; border: 0; cursor: pointer; opacity: 0.85; transition: transform 0.1s; }
  .dna-cell:hover { opacity: 1; transform: scaleY(1.2); }
  .main { display: flex; flex: 1; overflow: hidden; }
  aside { width: 320px; background: var(--panel); border-right: 1px solid var(--border); display: flex; flex-direction: column; overflow: hidden; }
  .aside-top { padding: 10px; border-bottom: 1px solid var(--border); display: flex; flex-direction: column; gap: 6px; }
  #sec-list { flex: 1; overflow-y: auto; padding: 6px; }
  .sec-item { padding: 7px 9px; border-radius: 6px; cursor: pointer; margin-bottom: 3px; border: 1px solid transparent; display: flex; justify-content: space-between; align-items: center; gap: 8px; font-size: 12px; }
  .sec-item:hover { background: var(--panel-2); }
  .sec-item.active { background: var(--panel-2); border-color: var(--accent); }
  .sec-item.lvl-2 { padding-left: 18px; }
  .sec-item.lvl-3 { padding-left: 28px; font-size: 11.5px; color: var(--muted); }
  .badge { font-size: 11px; font-weight: 600; padding: 2px 6px; border-radius: 4px; white-space: nowrap; }
  .content { flex: 1; overflow-y: auto; padding: 20px 28px; min-width: 0; }
  .content h2 { margin: 0 0 12px; font-size: 25px; }
  .content.simple { max-width: 850px; width: 100%; margin: 0 auto; }
  #meta-line { overflow-wrap: anywhere; }
  #extraction-warning { padding: 8px 16px; }
  #extraction-warning summary { cursor: pointer; }
  .card-insight { margin: 0 0 12px; color: #d3dae7; font-size: 13px; line-height: 1.5; }
  .card-insight strong { color: #fff; }
  .p-details { margin: 10px 0; color: var(--muted); font-size: 12px; }
  .p-details summary { cursor: pointer; }
  .legend-note { width: 100%; color: #c9d1e0; }
  .lead { font-size: 15px; line-height: 1.5; margin: 0 0 8px; }
  .explanation strong { color: #fff; }
  .metric-help { color: var(--muted); margin: 8px 0 0; font-size: 13px; }
  #simple-map-help { margin: 8px 0 12px; line-height: 1.45; }
  .card-section { color: var(--muted); font-size: 12px; margin-bottom: 8px; }
  .pill.priority-label { font-weight: 600; padding: 5px 8px; }
  .priority-high .priority-label { background: #593531; color: #ffe4df; }
  .priority-mid .priority-label { background: #4a3e26; color: #fff1c8; }
  .priority-low .priority-label { background: #284638; color: #d8ffeb; }
  .summary-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(145px, 1fr)); gap: 10px; margin-bottom: 14px; }
  .stat-card { background: var(--panel); border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; }
  .stat-card .k { font-size: 11px; color: var(--muted); }
  .stat-card .v { font-size: 19px; font-weight: 700; margin-top: 2px; }
  .cluster-list { display: flex; flex-wrap: wrap; gap: 8px; }
  .cluster-chip { background: rgba(231,76,60,0.14); border: 1px solid rgba(231,76,60,0.45); color: var(--text); border-radius: 6px; padding: 6px 10px; font-size: 12px; cursor: pointer; }
  .cluster-chip:hover { background: rgba(231,76,60,0.26); }
  .p-card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 16px 18px; margin-bottom: 12px; }
  .p-card.status-ok { opacity: 0.5; }
  .priority-high { border-color: #ad645f; }
  .priority-mid { border-color: #8d763f; }
  .priority-low { border-color: #528b74; }
  .explanation { background: var(--panel); border: 1px solid var(--border); border-radius: 8px; padding: 12px 16px; margin: 12px 0; line-height: 1.55; }
  .p-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 10px; font-size: 12px; color: var(--muted); }
  .p-metrics { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .pill { background: var(--panel-2); border: 1px solid var(--border); padding: 2px 7px; border-radius: 4px; font-size: 11px; color: var(--text); }
  .pill-cluster { background: rgba(231,76,60,0.18); border-color: rgba(231,76,60,0.6); color: #ff9c94; font-weight: 600; }
  .p-text { font-size: 14.5px; line-height: 1.65; white-space: pre-wrap; }
  .p-hints { margin-top: 10px; padding-top: 8px; border-top: 1px dashed var(--border); font-size: 12px; color: var(--muted); }
  .p-hints ul { margin: 4px 0 0; padding-left: 18px; }
  .p-actions { display: flex; gap: 6px; }
  .p-actions button { padding: 3px 8px; font-size: 11px; }
  .tok { border-radius: 2px; padding: 1px 0; }
  #storage-notice { font-size: 12px; color: var(--muted); }
  .note { font-size: 13px; line-height: 1.5; color: var(--muted); }
  [hidden] { display: none !important; }
  .cluster-chip, .pill-cluster { background: var(--panel-2); border-color: var(--border); color: var(--text); }
  .cluster-chip:hover { background: var(--border); }
@media (max-width: 760px) {
  body { height: auto; min-height: 100vh; overflow: auto; }
  .main { display: block; overflow: visible; }
  aside { width: 100%; max-height: 180px; border-right: 0; border-bottom: 1px solid var(--border); }
  .aside-top select { min-width: 0; }
  .controls, .controls label, header > div { min-width: 0; max-width: 100%; }
  .controls select { max-width: 100%; }
  .dna-label { display: block; }
  .dna-label span, .dna-label label { display: block; margin-top: 8px; }
  #dna-bar { min-width: 0; height: auto; overflow: visible; flex-wrap: wrap; align-items: stretch; }
  .dna-cell { flex: 0 0 12px; min-width: 12px; height: 18px; }
  .dna-cell.reviewed::after { line-height: 18px; }
  .content { overflow: visible; padding: 12px; }
  header { gap: 8px; }
  .controls { flex-wrap: wrap; }
}
</style>
</head>
<body>
<header>
  <div>
    <h1 id="page-title">Przegląd pracy</h1>
    <div id="meta-line" style="font-size:11px;color:var(--muted);"></div><div id="storage-notice" role="status"></div>
    <details id="config-details" class="note"><summary>Konfiguracja analizy</summary><div id="config-line"></div></details>
  </div>
  <button id="btn-expert" aria-pressed="false">Widok ekspercki</button>
  <button id="btn-export-state">Eksportuj postęp</button>
  <div class="controls" id="expert-controls" hidden>
    <label>Metryka
      <select id="metric-mode">
        <option value="ppl">PPL</option>
        <option value="fast_detect_z">Krzywizna surowa</option>
        <option value="top10_rate">Top-10 (%)</option>
      </select>
    </label>
    <label>Podświetlenie
      <select id="view-mode">
        <option value="style">Zwykły tekst</option>
        <option value="heatmap">Podświetl przewidywalne słowa</option>
      </select>
    </label>
    <button id="btn-only-first" aria-pressed="false">Pokaż czerwone fragmenty</button>
    <button id="btn-hide-ok">Ukryj przejrzane</button>
    <button id="btn-hide-measurements">Ukryj dane / pomiary</button>
  </div>
</header>

<details id="extraction-warning" class="note" hidden><summary>Ograniczenia odczytu pliku</summary><p id="extraction-warning-text"></p></details>

<div id="dna-wrap">
  <div class="dna-label">
    <strong>Mapa ocenionych fragmentów</strong>
    <label id="simple-map-control">Widok mapy <select id="simple-map-mode" aria-describedby="simple-map-help"><option value="summary">Podsumowanie</option><option value="ppl">PPL</option><option value="top10_rate">Top-10</option><option value="fast_detect_z">Krzywizna</option></select></label>
    <span>Każdy prostokąt to akapit. Kliknij, aby go przeczytać.</span>
  </div>
  <p id="simple-map-help" class="metric-help"></p>
  <div id="dna-bar" aria-label="Mapa ocenionych akapitów w kolejności pracy"></div>
  <div id="simple-legend" class="legend" aria-label="Legenda mapy"></div>
  <div id="expert-legend" class="legend" aria-label="Legenda mapy">
    <span><i class="swatch high" aria-hidden="true"></i><b id="legend-high">Pierwsza grupa</b></span>
    <span><i class="swatch mid" aria-hidden="true"></i><b id="legend-mid">Środkowa grupa</b></span>
    <span><i class="swatch low" aria-hidden="true"></i><b id="legend-low">Ostatnia grupa</b></span>
    <span id="map-note" class="legend-note">Szary: pozostały akapit. Kolory wskazują plan przeglądu, nie autorstwo.</span>
  </div>
</div>

<div class="main">
  <aside id="expert-sidebar" hidden>
    <div class="aside-top">
      <div style="display:flex;gap:6px;">
        <select id="sort-sec" style="flex:1;">
          <option value="order">Kolejność w pracy</option>
          <option value="risk">Według wybranej metryki</option>
        </select>
        <button id="btn-all-sec">Cała praca</button>
      </div>
      <input type="text" id="sec-search" aria-label="Szukaj sekcji" placeholder="Szukaj sekcji…">
    </div>
    <div id="sec-list"></div>
  </aside>

  <section class="content" id="main-content"></section>
</div>

<script id="audit-json" type="application/json">__JSON_DATA__</script>
<script>

const DATA = JSON.parse(document.getElementById("audit-json").textContent);
const el = id => document.getElementById(id);
const full = DATA.meta.report_mode === "full";
const storageKey = DATA.meta.run_id ? "text-review-v4-" + DATA.meta.run_id : null;
const allowedStatuses = new Set(["todo", "reviewed"]);
const statuses = new Map();
const sectionMap = new Map(DATA.sections.map(s => [s.id, s]));
const metricNames = {ppl: "PPL", fast_detect_z: "krzywizna surowa", top10_rate: "Top-10"};
const state = {expert: false, selectedPid: null, section: null, metric: "ppl", view: "style", order: "order", search: "", hideReviewed: false, hideMeasurements: false, onlyFirst: false, mapMetric: "summary"};

function loadStatuses() {
  if (!full || !storageKey) return;
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey) || "{}");
    for (const [id, status] of Object.entries(saved || {})) {
      if (allowedStatuses.has(status)) statuses.set(id, status);
    }
  } catch {
    // Raport działa także bez pamięci przeglądarki.
  }
}

function saveStatuses() {
  if (!full || !storageKey) return;
  try {
    localStorage.setItem(storageKey, JSON.stringify(Object.fromEntries(statuses)));
  } catch {
    el("storage-notice").textContent = "Postęp jest dostępny w tej karcie. Możesz go wyeksportować.";
  }
}

function escapeHtml(text) {
  return String(text ?? "").replace(/[&<>"']/g, c =>
    ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[c]);
}

function isScored(p) {
  return !p.excluded && !p.short_paragraph && Number.isFinite(p.neural?.ppl);
}

function average(numbers) {
  const values = numbers.filter(Number.isFinite);
  return values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;
}

function pooledPpl(paragraphs) {
  if (!paragraphs.length || !paragraphs.every(p =>
    Number.isFinite(p.neural.nll_sum) && Number.isInteger(p.neural.token_count) && p.neural.token_count > 0
  )) return null;
  const nll = paragraphs.reduce((sum, p) => sum + p.neural.nll_sum, 0);
  const tokens = paragraphs.reduce((sum, p) => sum + p.neural.token_count, 0);
  return Math.exp(nll / tokens);
}

function fmt(x, digits = 2, suffix = "") {
  return Number.isFinite(x) ? x.toFixed(digits) + suffix : "—";
}

function findClusters(paragraphs, threshold) {
  if (!Number.isFinite(threshold)) return [];
  const clusters = [];
  let run = [];
  function flush() {
    if (run.length >= 3) clusters.push(run);
    run = [];
  }
  for (const p of paragraphs) {
    if (run.length && run[0].section_id !== p.section_id) flush();
    if (isScored(p) && p.neural.ppl < threshold) run.push(p);
    else flush();
  }
  flush();
  return clusters;
}

function rankValue(value) {
  if (!Number.isFinite(value)) return -Infinity;
  return state.metric === "ppl" ? -value : value;
}

function sortedByMetric(paragraphs) {
  return [...paragraphs].sort((a, b) => rankValue(b.neural[state.metric]) - rankValue(a.neural[state.metric]));
}

function metricExplanation() {
  return {
    ppl: "Przy PPL pierwsza grupa zawiera tekst najbardziej przewidywalny dla modelu. Najniższe PPL jest na początku listy.",
    top10_rate: "Przy Top-10 pierwsza grupa ma najwięcej słów lub fragmentów słów trafiających do pierwszej dziesiątki propozycji modelu.",
    fast_detect_z: "Przy krzywiźnie pierwsza grupa ma najwyższe wartości tego dodatkowego wskaźnika. Sam wynik nie wskazuje autorstwa."
  }[state.metric];
}

function groupLabels() {
  return {
    ppl: {high: "Czerwony: bardziej przewidywalne", mid: "Żółty: pośrodku", low: "Zielony: mniej przewidywalne"},
    top10_rate: {high: "Czerwony: wyższy Top-10", mid: "Żółty: pośrodku", low: "Zielony: niższy Top-10"},
    fast_detect_z: {high: "Czerwony: wyższa krzywizna", mid: "Żółty: pośrodku", low: "Zielony: niższa krzywizna"},
  }[state.metric];
}

function colorReason(level) {
  const descriptions = {
    ppl: {high: "Należy do grupy ocenionych akapitów z najniższym PPL, czyli najbardziej przewidywalnych dla modelu.", mid: "Jego PPL znajduje się w środkowej grupie wyników tej pracy.", low: "Należy do grupy akapitów z najwyższym PPL, czyli mniej przewidywalnych dla modelu."},
    top10_rate: {high: "Należy do grupy akapitów z najwyższym wynikiem Top-10 w tej pracy.", mid: "Jego wynik Top-10 znajduje się w środkowej grupie wyników tej pracy.", low: "Należy do grupy akapitów z najniższym wynikiem Top-10 w tej pracy."},
    fast_detect_z: {high: "Należy do grupy akapitów z najwyższą krzywizną w tej pracy.", mid: "Jego krzywizna znajduje się w środkowej grupie wyników tej pracy.", low: "Należy do grupy akapitów z najniższą krzywizną w tej pracy."},
  };
  return descriptions[state.metric]?.[level] || "Brak wyniku wybranej metryki.";
}

function documentRanking() {
  const rows = sortedByMetric(DATA.paragraphs.filter(p => isScored(p) && Number.isFinite(p.neural[state.metric])));
  const result = new Map();
  for (let i = 0; i < rows.length;) {
    let end = i + 1;
    while (end < rows.length && rows[end].neural[state.metric] === rows[i].neural[state.metric]) end++;
    const part = ((i + end - 1) / 2) / Math.max(1, rows.length);
    const level = part < 1/3 ? "high" : part < 2/3 ? "mid" : "low";
    for (let j = i; j < end; j++) {
      result.set(rows[j].id, {level, label: groupLabels()[level], rank: i + 1, total: rows.length});
    }
    i = end;
  }
  return result;
}

function heatmapText(p) {
  if (!p.tokens?.length) return escapeHtml(p.text);
  return p.tokens.map(([text, nll]) => {
    if (!Number.isFinite(nll)) return escapeHtml(text);
    const opacity = 0.1 + 0.45 / (1 + Math.max(0, nll));
    return `<span class="tok" style="background:rgba(91,140,255,${opacity})" title="NLL ${fmt(nll)}">${escapeHtml(text)}</span>`;
  }).join("");
}

function jump(sid, pid) {
  if (!state.expert) {
    state.selectedPid = pid; render();
    const cards = [...el("main-content").querySelectorAll("[data-review-pid]")];
    cards.find(card => card.dataset.reviewPid === pid && !card.closest("details:not([open])"))?.scrollIntoView({block: "center"}); return;
  }
  state.section = sid;
  if (state.hideReviewed && statuses.get(pid) === "reviewed") {
    state.hideReviewed = false;
    el("btn-hide-ok").setAttribute("aria-pressed", "false");
    el("btn-hide-ok").classList.remove("active");
  }
  if (state.onlyFirst && documentRanking().get(pid)?.level !== "high") {
    state.onlyFirst = false;
    el("btn-only-first").setAttribute("aria-pressed", "false");
    el("btn-only-first").classList.remove("active");
    el("btn-only-first").textContent = "Pokaż czerwone fragmenty";
  }
  if (state.hideMeasurements && DATA.paragraphs.some(p => p.id === pid && p.is_measurement)) {
    state.hideMeasurements = false;
    el("btn-hide-measurements").setAttribute("aria-pressed", "false");
    el("btn-hide-measurements").classList.remove("active");
  }
  render();
  el("card-" + pid)?.scrollIntoView({block: "center"});
}

function mapBands(metric) {
  const rows = DATA.paragraphs.filter(p => isScored(p) && Number.isFinite(p.neural[metric]));
  const ordered = [...rows].sort((a, b) => metric === "ppl" ? b.neural[metric] - a.neural[metric] : a.neural[metric] - b.neural[metric]);
  const ranks = new Map();
  for (let i = 0; i < ordered.length;) {
    let end = i + 1;
    while (end < ordered.length && ordered[end].neural[metric] === ordered[i].neural[metric]) end++;
    const level = Math.min(5, Math.floor(((i + end - 1) / 2) / ordered.length * 5) + 1);
    for (let j = i; j < end; j++) ranks.set(ordered[j].id, level);
    i = end;
  }
  return ranks;
}

function extraReadings(scored) {
  const bands = ["ppl", "top10_rate", "fast_detect_z"].map(mapBands);
  return scored.filter(p => p.review_series == null && !p.is_caption &&
    typeof p.text === "string" && bands.every(r => r.get(p.id) === 5));
}

function renderMap() {
  el("dna-wrap").hidden = !full;
  if (!full) return;
  el("simple-map-control").hidden = state.expert;
  el("simple-map-help").hidden = state.expert;
  el("simple-legend").hidden = state.expert;
  el("expert-legend").hidden = !state.expert;
  if (!state.expert) {
    const metric = state.mapMetric === "summary" ? "ppl" : state.mapMetric;
    const ranks = mapBands(metric);
    const explanations = {
      summary: "Kolor pokazuje, jak łatwo model przewidywał tekst na tle reszty tej pracy (PPL).",
      ppl: "Niższe PPL oznacza tekst bardziej przewidywalny dla modelu.",
      top10_rate: "Wyższy Top-10 oznacza więcej fragmentów słów w dziesięciu propozycjach modelu.",
      fast_detect_z: "Krzywizna to dodatkowy wskaźnik statystyczny, który sam nie wskazuje autorstwa."
    };
    const labels = metric === "ppl"
      ? ["Najmniej przewidywalne", "Mniej przewidywalne", "Pośrodku", "Bardziej przewidywalne", "Najbardziej przewidywalne"]
      : metric === "top10_rate"
        ? ["Najniższy Top-10", "Niższy Top-10", "Środkowy Top-10", "Wyższy Top-10", "Najwyższy Top-10"]
        : ["Najniższa krzywizna", "Niższa krzywizna", "Środkowa krzywizna", "Wyższa krzywizna", "Najwyższa krzywizna"];
    el("simple-map-help").textContent = explanations[state.mapMetric];
    el("simple-legend").innerHTML = labels.map((label, i) => `<span><i class="swatch q${i + 1}" aria-hidden="true"></i>${label}</span>`).join("") + '<span><i class="swatch unknown" aria-hidden="true"></i>Brak wyniku metryki</span><span><i class="map-outline" aria-hidden="true"></i>Seria do przeczytania</span><span>✓ Przejrzano</span><span class="legend-note">Czerwień obejmuje około 20% akapitów nawet w pracy napisanej samodzielnie. Obwódka zawsze wynika z PPL.</span>';
    el("dna-bar").innerHTML = DATA.paragraphs.filter(isScored).map(p => {
      const level = ranks.get(p.id), reviewed = statuses.get(p.id) === "reviewed", series = p.review_series != null;
      const label = `${p.id} · ${state.mapMetric === "summary" ? "" : `${metricNames[metric]} ${fmt(p.neural[metric])} · `}${level ? labels[level - 1] : "brak wyniku metryki"}${series ? " · seria do przeczytania" : ""}${reviewed ? " · przejrzano" : ""}`;
      return `<button type="button" class="dna-cell ${level ? `q${level}` : "unknown"}${series ? " series" : ""}${reviewed ? " reviewed" : ""}" title="${escapeHtml(label)}" aria-label="${escapeHtml(label)}" data-pid="${escapeHtml(p.id)}" data-sid="${escapeHtml(p.section_id)}"></button>`;
    }).join(""); return;
  }
  const scored = DATA.paragraphs.filter(isScored);
  const ranking = documentRanking();
  const groupCounts = {high: 0, mid: 0, low: 0};
  for (const rank of ranking.values()) groupCounts[rank.level]++;
  for (const level of ["high", "mid", "low"]) {
    const values = scored.filter(p => ranking.get(p.id)?.level === level).map(p => p.neural[state.metric]);
    const unit = state.metric === "top10_rate" ? "%" : "";
    const range = values.length ? `${fmt(Math.min(...values), 3)}–${fmt(Math.max(...values), 3)}${unit}` : "brak wyników";
    el("legend-" + level).textContent = `${groupLabels()[level]} · ${groupCounts[level]} · ${range}`;
  }
  el("dna-bar").innerHTML = scored.map(p => {
    const priority = ranking.get(p.id);
    const label = `${p.id} · ${priority?.label || "Brak wyniku wybranej metryki"} · ${metricNames[state.metric]} ${fmt(p.neural[state.metric])}`;
    return `<button type="button" class="dna-cell ${priority?.level || "unknown"}"
      title="${escapeHtml(label)}" aria-label="${escapeHtml(label)}"
      data-pid="${escapeHtml(p.id)}" data-sid="${escapeHtml(p.section_id)}"></button>`;
  }).join("");
}

function renderSections() {
  let sections = DATA.sections.filter(s => s.title.toLowerCase().includes(state.search));
  const values = new Map(sections.map(s => [s.id, []]));
  for (const p of DATA.paragraphs) {
    if (isScored(p)) values.get(p.section_id)?.push(p.neural[state.metric]);
  }
  const means = new Map(sections.map(s => [s.id, average(values.get(s.id))]));
  if (state.order === "risk") {
    sections = [...sections].sort((a, b) => rankValue(means.get(b.id)) - rankValue(means.get(a.id)));
  }
  el("sec-list").innerHTML = sections.map(s => `
    <button type="button" class="sec-item lvl-${Number(s.level)} ${s.id === state.section ? "active" : ""}" data-sid="${escapeHtml(s.id)}">
      <span>${escapeHtml(s.title)}</span><span class="badge">${fmt(means.get(s.id))}</span>
    </button>`).join("");
}

function styleDetails(style) {
  if (!style || !Number.isInteger(style.sent_count)) return "";
  const metrics = [
    ["Zdania", fmt(style.sent_count, 0)],
    ["Współczynnik zmienności długości zdań", fmt(style.sent_len_cv, 3)],
    ["MATTR", fmt(style.mattr, 3)],
    ["Lematy użyte w MATTR", fmt(style.mattr_lemma_count, 0)],
    ["Rozpoznane formy bezosobowe -no/-to", fmt(style.impersonal_no_to_count, 0)],
    ["Rozpoznane konstrukcje bierne", fmt(style.analytic_passive_count, 0)],
    ["Rozpoznane rzeczowniki odczasownikowe", fmt(style.verbal_noun_count, 0)],
  ];
  return `<details class="p-hints"><summary>Cechy językowe</summary>
    <ul>${metrics.map(([label, value]) => `<li>${label} · ${value}</li>`).join("")}</ul>
  </details>`;
}

function technicalContext(p) {
  const kinds = {caption: "podpis", measurement: "dane lub pomiary", prose: "tekst ciągły", excluded: "wyłączony", unscored: "bez wyniku"};
  const delta = Number.isFinite(p.local_ppl_delta) ? ` · Różnica PPL względem średniej bezpośrednio sąsiadujących ocenionych akapitów w tej samej sekcji: ${fmt(p.local_ppl_delta)}` : "";
  return delta + (kinds[p.paragraph_kind] ? ` · Rodzaj akapitu: ${kinds[p.paragraph_kind]}` : "");
}

function scoreCard(p, clustered, belowThreshold, priority) {
  const status = statuses.get(p.id);
  priority = priority || {level: "unknown", label: "Brak wybranej metryki", rank: "—", total: "—"};
  const text = state.view === "heatmap" ? heatmapText(p) : escapeHtml(p.text);
  const caption = /^(?:rysunek|rys\.?|zdjęcie|wykres|tabela)\s*\d/i.test(p.text || "");
  return `<article class="p-card priority-${priority.level} ${status === "reviewed" ? "status-ok" : ""}" id="card-${escapeHtml(p.id)}" data-review-pid="${escapeHtml(p.id)}">
    <div class="card-section">${escapeHtml(sectionMap.get(p.section_id)?.title || "Bez sekcji")}</div>
    <div class="p-head">
      <div class="p-metrics"><strong>${escapeHtml(p.id)}${Number.isInteger(p.source_line) ? ` · wiersz ${p.source_line}` : ""}</strong>
        <span class="pill priority-label">${escapeHtml(priority.label)} · ${priority.rank}/${priority.total} w całej pracy</span>
        <span class="pill">${escapeHtml(metricNames[state.metric])} <b>${fmt(p.neural[state.metric], state.metric === "top10_rate" ? 1 : 2, state.metric === "top10_rate" ? "%" : "")}</b></span>
        <span class="pill">${p.word_count} słów</span>
        ${p.is_measurement ? '<span class="pill" title="Oznaczenie według reguły opisanej w konfiguracji analizy">Dane / pomiary</span>' : ""}
        ${caption ? '<span class="pill">Możliwy podpis ilustracji lub tabeli</span>' : ""}
        ${belowThreshold ? '<span class="pill pill-cluster">Poniżej progu przeglądu</span>' : ""}
        ${clustered ? '<span class="pill pill-cluster">Seria poniżej progu</span>' : ""}
      </div>
      <div class="p-actions" data-pid="${escapeHtml(p.id)}">
        <button data-status="todo" aria-pressed="${status === "todo"}" class="${status === "todo" ? "active" : ""}">Do przejrzenia</button>
        <button data-status="reviewed" aria-pressed="${status === "reviewed"}" class="${status === "reviewed" ? "active" : ""}">Przejrzano</button>
      </div>
    </div>
    <p class="card-insight"><strong>Dlaczego ten kolor?</strong> ${escapeHtml(colorReason(priority.level))}</p>
    ${caption ? '<p class="card-insight">Podpisy często mają schematyczną formę. Sprawdź ich zgodność z ilustracją lub tabelą.</p>' : ""}
    <div class="p-text">${text}</div>
    <details class="p-details"><summary>Wszystkie wyniki tego akapitu</summary>
      <p>PPL ${fmt(p.neural.ppl)} · Top-10 ${fmt(p.neural.top10_rate, 1, "%")} · Krzywizna ${fmt(p.neural.fast_detect_z)} · Krzywizna dla 100 tokenów ${fmt(p.neural.fast_detect_z100)} · ${p.neural.token_count ?? "—"} tokenów${technicalContext(p)}</p>
    </details>
    ${styleDetails(p.style)}
  </article>`;
}

function summaryCard(label, value) {
  return `<div class="stat-card"><div class="k">${label}</div><div class="v">${value}</div></div>`;
}

function renderExpertMain() {
  const sec = sectionMap.get(state.section);
  const pars = sec ? DATA.paragraphs.filter(p => p.section_id === sec.id) : DATA.paragraphs;
  const eligible = pars.filter(p => !p.excluded);
  const scored = eligible.filter(isScored);
  const words = rows => rows.reduce((sum, p) => sum + p.word_count, 0);
  const eligibleWords = sec ? words(eligible) : (DATA.meta.total_words ?? words(eligible));
  const coverage = eligibleWords ? fmt(100 * words(scored) / eligibleWords, 1, "%") : "—";
  const excluded = new Map();
  for (const p of pars.filter(p => p.excluded)) {
    const reason = p.exclude_reason ?? "pozostałe";
    excluded.set(reason, (excluded.get(reason) ?? 0) + 1);
  }
  const short = eligible.filter(p => p.short_paragraph).length;
  const missing = eligible.length - short - scored.length;
  const exclusions = [...excluded].map(([reason, count]) => `${escapeHtml(reason)} · ${count}`).join(", ");
  const threshold = DATA.meta.ppl_review_threshold;
  const clusters = findClusters(pars, threshold);
  const clusterIds = new Set(clusters.flat().map(p => p.id));
  const measurements = scored.filter(p => p.is_measurement).length;
  const priorities = documentRanking();
  const visible = sortedByMetric(scored).filter(p => typeof p.text === "string" &&
    !(state.onlyFirst && priorities.get(p.id)?.level !== "high") &&
    !(state.hideMeasurements && p.is_measurement) &&
    !(state.hideReviewed && statuses.get(p.id) === "reviewed"));
  const cards = visible;
  const clusterLinks = full ? clusters.map(run => `
    <button class="cluster-chip" data-cluster-pid="${escapeHtml(run[0].id)}" data-sid="${escapeHtml(run[0].section_id)}">
      ${escapeHtml(run[0].id)}–${escapeHtml(run.at(-1).id)} · ${run.length} akapitów
    </button>`).join("") : "";
  const below = Number.isFinite(threshold) ? scored.filter(p => p.neural.ppl < threshold) : [];
  const thresholdText = Number.isFinite(threshold)
    ? `Ręcznie ustawiony próg przeglądu PPL &lt; ${escapeHtml(threshold)} (nie jest progiem wykrycia AI) · ${below.length} / ${scored.length} akapitów z wynikiem i ${words(below)} / ${words(scored)} słów z wynikiem poniżej progu.
       Liczba serii co najmniej 3 kolejnych akapitów poniżej progu w obrębie sekcji wynosi ${clusters.length}.`
    : "Próg PPL nie jest ustawiony; nie istnieje tu zwalidowana granica autorstwa.";
  el("main-content").innerHTML = `
    <h2>${escapeHtml(sec?.title || "Cały dokument")}</h2>
    <div class="explanation">
      <p class="lead"><strong>Ten raport pomaga wybrać fragmenty do przeczytania.</strong> Nie potrafi ustalić, czy tekst napisała osoba czy AI.</p>
      <p class="metric-help">${escapeHtml(metricExplanation())} Kolory porównują akapity całej pracy; jednakowe wyniki mają ten sam kolor. Czerwona grupa może pojawić się także w pracy napisanej samodzielnie. Kliknij prostokąt lub użyj przycisku „Pokaż czerwone fragmenty”, aby przeczytać wybrane akapity.</p>
      <p class="metric-help"><strong>Jak przejrzeć pracę:</strong> zacznij od czerwonych fragmentów, przeczytaj je w kontekście i sprawdź źródła, zgodność liczb oraz historię zmian, jeśli jest dostępna. Podpisy i opisy pomiarów bywają schematyczne. Sam kolor ani wynik nie uzasadnia zarzutu użycia AI.</p>
      <details><summary>Co oznaczają wyniki?</summary>
        <p>PPL pokazuje, jak przewidywalny był tekst dla tego modelu. Top-10 to udział fragmentów słów obecnych w dziesięciu najczęstszych propozycjach modelu. Krzywizna to dodatkowy wskaźnik statystyczny. Żaden z nich nie jest procentem użycia AI.</p>
        <p>Pokrycie dotyczy tylko tekstu uwzględnionego przez parser. Krótkie akapity nie dostają osobnej oceny, ale mogą tworzyć kontekst. Tabele i grafiki nie są oceniane. „Dane / pomiary” oznacza obecność wartości z jednostkami. Ranking zależy od badanego dokumentu, formatu, modelu i kontekstu, dlatego kolorów z różnych prac nie można bezpośrednio porównywać. Nie wiadomo, jak często narzędzie popełnia błędy.</p>
      </details>
    </div>
    <div class="summary-grid">
      ${summaryCard("Ocenione akapity", `${scored.length} / ${eligible.length}`)}
      ${summaryCard("Pokrycie uwzględnionych słów", coverage)}
      ${summaryCard("Akapity z danymi lub pomiarami", measurements)}
    </div>
    <details class="note"><summary>Więcej liczb</summary>
      <div class="summary-grid">
        ${summaryCard("Słowa z wynikiem / uwzględnione", `${words(scored)} / ${eligibleWords}`)}
        ${summaryCard("PPL po połączeniu wyników tokenów", fmt(pooledPpl(scored)))}
        ${summaryCard("Średnia PPL akapitów", fmt(average(scored.map(p => p.neural.ppl))))}
        ${summaryCard("Średnia krzywizna", fmt(average(scored.map(p => p.neural.fast_detect_z))))}
        ${summaryCard("Średni Top-10", fmt(average(scored.map(p => p.neural.top10_rate)), 1, "%"))}
      </div>
    </details>
    <p class="note">Pominięte bloki ${pars.length - eligible.length}${exclusions ? ` (${exclusions})` : ""} ·
      Akapity poniżej minimum ${short} · Pozostałe akapity bez wyniku ${missing}</p>
    <p class="note">${thresholdText}</p>
    ${clusterLinks ? `<div class="cluster-list">${clusterLinks}</div>` : ""}
    ${!scored.length ? '<p class="note">W tym zakresie brak akapitów z wynikiem modelu.</p>' : ""}
    ${full ? `<p class="note">Wyświetlono ${cards.length} z ${scored.length} ocenionych akapitów w tym zakresie. Kolory zawsze odnoszą się do całej pracy.</p>` +
      cards.map(p => scoreCard(p, clusterIds.has(p.id), Number.isFinite(threshold) && p.neural.ppl < threshold, priorities.get(p.id))).join("") : '<p class="note">Raport bez tekstu. Zawiera metryki poszczególnych akapitów.</p>'}
  `;
}

function reviewCard(p) {
  const status = statuses.get(p.id);
  return `<article class="p-card ${status === "reviewed" ? "status-ok" : ""}" data-review-pid="${escapeHtml(p.id)}">
    <div class="card-section">${escapeHtml(sectionMap.get(p.section_id)?.title || "Bez sekcji")} · ${escapeHtml(p.id)}</div>
    ${p.is_measurement ? '<p class="note">Dane / pomiary: czy liczby i jednostki zgadzają się ze źródłami? Taki fragment może mieć schematyczną formę.</p>' : ""}
    ${p.is_caption ? '<p class="note">Możliwy podpis ilustracji lub tabeli.</p>' : ""}
    <div class="p-text">${escapeHtml(p.text ?? "Tekst niedostępny")}</div>
    <div class="p-actions" data-pid="${escapeHtml(p.id)}">
      <button data-status="todo" aria-pressed="${status === "todo"}">Do przejrzenia</button>
      <button data-status="reviewed" aria-pressed="${status === "reviewed"}">Przejrzano</button>
    </div>
    <details class="p-details"><summary>Wyniki akapitu</summary><p>PPL ${fmt(p.neural?.ppl)} · Top-10 ${fmt(p.neural?.top10_rate, 1, "%")} · Krzywizna ${fmt(p.neural?.fast_detect_z)}${technicalContext(p)}</p></details>
  </article>`;
}
function renderReviewMain() {
  const groups = new Map();
  for (const p of DATA.paragraphs) if (Number.isInteger(p.review_series)) {
    if (!groups.has(p.review_series)) groups.set(p.review_series, []);
    groups.get(p.review_series).push(p);
  }
  const scored = DATA.paragraphs.filter(isScored), series = [...groups.values()];
  const words = rows => rows.reduce((sum, p) => sum + p.word_count, 0);
  const number = n => new Intl.NumberFormat("pl-PL").format(n);
  const extras = extraReadings(scored);
  const seriesWords = words(series.flat()), scoredWords = words(scored);
  const eligibleWords = words(DATA.paragraphs.filter(p => !p.excluded));
  const coverage = eligibleWords ? number(Math.round(1000 * scoredWords / eligibleWords) / 10) + "%" : "—";
  const share = scoredWords ? new Intl.NumberFormat("pl-PL", {minimumFractionDigits: 1, maximumFractionDigits: 1}).format(100 * seriesWords / scoredWords) + "%" : "—";
  const plural = new Intl.PluralRules("pl-PL");
  const paragraphWord = n => ({one: "akapit", few: "akapity", many: "akapitów", other: "akapitu"})[plural.select(n)];
  const count = series.length;
  const heading = count === 0 ? "Brak dłuższych serii" : `${number(count)} ${count === 1 ? "fragment" : count % 10 >= 2 && count % 10 <= 4 && (count % 100 < 12 || count % 100 > 14) ? "fragmenty" : "fragmentów"} do przeczytania`;
  const groupHtml = series.map((run, index) => {
    const start = DATA.paragraphs.indexOf(run[0]), end = DATA.paragraphs.indexOf(run.at(-1));
    const neighbors = [DATA.paragraphs[start - 1], DATA.paragraphs[end + 1]].filter(p => p && p.section_id === run[0].section_id && typeof p.text === "string");
    const open = state.selectedPid ? run.some(p => p.id === state.selectedPid) || neighbors.some(p => p.id === state.selectedPid) : index === 0;
    return `<details class="explanation" ${open ? "open" : ""}><summary>Seria ${escapeHtml(run[0].review_series)} · ${run.length} ${paragraphWord(run.length)} · ${escapeHtml(sectionMap.get(run[0].section_id)?.title || "Bez sekcji")}</summary>
      <p class="note">${run.some(p => p.is_measurement) ? "Czy liczby i jednostki zgadzają się z wynikami?" : "Czy twierdzenia zgadzają się ze źródłami?"}</p>
      ${run.map(reviewCard).join("")}
      ${neighbors.length ? `<details ${neighbors.some(p => p.id === state.selectedPid) ? "open" : ""}><summary>Sąsiedni kontekst</summary>${neighbors.map(reviewCard).join("")}</details>` : ""}
    </details>`;
  }).join("");
  const selectedOutside = state.selectedPid && !series.some(run => run.some(p => p.id === state.selectedPid) || [DATA.paragraphs[DATA.paragraphs.indexOf(run[0]) - 1], DATA.paragraphs[DATA.paragraphs.indexOf(run.at(-1)) + 1]].some(p => p?.id === state.selectedPid && p.section_id === run[0].section_id));
  el("main-content").innerHTML = `<h2>${heading}</h2>
    <p class="lead">Wynik pomaga zaplanować lekturę. Nie rozstrzyga, czy użyto AI.</p>
    <div class="summary-grid">
      ${summaryCard("Do lektury · udział ocenionych słów", share)}
      ${summaryCard("Akapity w seriach / ocenione", number(series.flat().length) + " / " + number(scored.length))}
      ${summaryCard("Pokrycie słów po wykluczeniach", coverage)}
    </div>
    <p class="note">Wybrano ${number(seriesWords)} z ${number(scoredWords)} ocenionych słów. Po wykluczeniach pozostało ${number(eligibleWords)} słów, w tym również krótkie akapity bez oceny.</p>
    <details class="note"><summary>Jak wybrano fragmenty?</summary>
      <p>Model porównuje akapity w obrębie pracy. Obwódka łączy co najmniej trzy kolejne akapity z najbardziej przewidywalnej jednej trzeciej według PPL. Dlatego w serii mogą znaleźć się też pomarańczowe pola. Podpis, brak oceny lub zmiana sekcji przerywają serię.</p>
      <p>Pojedynczy akapit może pozostać poza seriami. Zmiana koloru mapy nie zmienia listy do lektury.</p>
    </details>
    <details class="note" id="extra-readings"><summary>Poza seriami · czerwone we wszystkich trzech metrykach (${extras.length})</summary>
      <p>Te akapity są w czerwonej grupie PPL, Top-10 i krzywizny na mapie podstawowej. Pomijamy podpisy. Wszystkie miary pochodzą z jednego modelu. Ta dodatkowa lista nie wpływa na procent do lektury.</p>
      ${extras.map(reviewCard).join("")}
    </details>
    ${series.length ? groupHtml : '<p class="note">Brak dłuższych serii. Możesz przejrzeć pojedyncze akapity poniżej.</p>'}
    <details ${selectedOutside || !series.length ? "open" : ""}><summary>Wszystkie ocenione akapity</summary>${DATA.paragraphs.filter(p => isScored(p) && typeof p.text === "string").map(reviewCard).join("")}</details>
    <p class="note">Kontekst obejmuje tylko sąsiednie akapity z tekstem dostępnym w raporcie.</p>`;
}
function renderMain() { el("main-content").classList.toggle("simple", !state.expert && full); if (state.expert || !full) renderExpertMain(); else renderReviewMain(); }
function render() { renderMap(); if (state.expert) renderSections(); renderMain(); }


loadStatuses();
el("page-title").textContent = "Przegląd pracy";
const modelDescription = DATA.meta.cached_groups ? DATA.meta.model_id + " · wyniki z cache: " + DATA.meta.cached_groups : DATA.meta.model_ran === false ? "Przebieg bez modelu" : DATA.meta.model_id;
const context = {sekcja:"Kontekst sekcji", akapit:"Kontekst akapitu"}[DATA.meta.context_mode];
const length = DATA.meta.min_words ? `Minimum ${DATA.meta.min_words} słów w akapicie` : null;
const expertMeta = [DATA.meta.source_file, modelDescription, DATA.meta.model_revision, context, length, DATA.meta.precision, DATA.meta.analysis_at || DATA.meta.generated_at].filter(Boolean).join(" · ");
el("meta-line").textContent = full ? (DATA.meta.source_file || "") : expertMeta;
el("config-details").hidden = full;
const extraction = DATA.meta.extraction;
if (Array.isArray(extraction?.warnings) && extraction.warnings.length) {
  const warningBox = el("extraction-warning");
  el("extraction-warning-text").textContent = extraction.warnings.join(" ");
  warningBox.hidden = false;
}
const measurementRule = DATA.meta.measurement_rule;
const measurementRuleLabel = typeof measurementRule === "string" ? measurementRule
  : measurementRule?.description || measurementRule?.label || (measurementRule ? JSON.stringify(measurementRule) : null);
const configuration = [
  ["Wersja checkera", DATA.meta.analyst_release],
  ["Reguła oznaczania danych i pomiarów", measurementRuleLabel],
  ["Tokenizer", DATA.meta.tokenizer], ["Rewizja tokenizera", DATA.meta.tokenizer_revision],
  ["Limit okna", DATA.meta.max_tokens], ["Krok okna", DATA.meta.stride],
  ["Minimum ocenionych tokenów", DATA.meta.min_scored_tokens], ["GPU", DATA.meta.gpu],
  ["Model stylu", DATA.meta.style_model], ["Schemat", DATA.meta.schema_version],
  ["Kalibracja", DATA.meta.calibrated === false ? "brak" : null],
  ...Object.entries(DATA.meta.runtime || {}),
];
el("config-line").textContent = configuration.filter(([, value]) => value != null)
  .map(([label, value]) => `${label} ${value}`).join(" · ");
el("config-details").hidden = full || !el("config-line").textContent;
el("btn-expert").hidden = !full;
if (!full) { state.expert = true; el("expert-controls").hidden = false; el("expert-sidebar").hidden = false; }
el("btn-expert").onclick = e => {
  state.expert = !state.expert; state.section = null;
  e.currentTarget.setAttribute("aria-pressed", String(state.expert));
  e.currentTarget.textContent = state.expert ? "Widok prosty" : "Widok ekspercki";
  el("expert-controls").hidden = !state.expert;
  el("meta-line").textContent = state.expert ? expertMeta : (DATA.meta.source_file || "");
  el("config-details").hidden = !state.expert || !el("config-line").textContent;
  el("expert-sidebar").hidden = !state.expert;
  el("map-note").textContent = state.expert ? "Widok ekspercki dzieli akapity na trzy grupy, a podstawowy na pięć. Liczby pokazują zakresy w tej pracy. To nie są progi AI." : "Szary: pozostały akapit. Kolory wskazują plan przeglądu, nie autorstwo.";
  render();
};
el("view-mode").parentElement.hidden = !full;
el("btn-only-first").hidden = !full;
el("btn-hide-ok").hidden = !full;
el("btn-hide-measurements").hidden = !full || !DATA.paragraphs.some(p => isScored(p) && p.is_measurement);
el("btn-export-state").hidden = !full;
el("btn-hide-ok").setAttribute("aria-pressed", "false");
el("btn-hide-measurements").setAttribute("aria-pressed", "false");
el("simple-map-mode").onchange = e => { state.mapMetric = e.target.value; renderMap(); };
el("metric-mode").onchange = e => { state.metric = e.target.value; render(); };
el("view-mode").onchange = e => { state.view = e.target.value; renderMain(); };
el("sort-sec").onchange = e => { state.order = e.target.value; renderSections(); };
el("sec-search").oninput = e => { state.search = e.target.value.toLowerCase(); renderSections(); };
el("btn-all-sec").onclick = () => { state.section = null; render(); };
el("btn-only-first").onclick = e => {
  state.onlyFirst = !state.onlyFirst;
  e.currentTarget.setAttribute("aria-pressed", String(state.onlyFirst));
  e.currentTarget.classList.toggle("active", state.onlyFirst);
  e.currentTarget.textContent = state.onlyFirst ? "Pokaż wszystkie fragmenty" : "Pokaż czerwone fragmenty";
  renderMain();
};
el("btn-hide-ok").onclick = e => {
  state.hideReviewed = !state.hideReviewed;
  e.currentTarget.setAttribute("aria-pressed", String(state.hideReviewed));
  e.currentTarget.classList.toggle("active", state.hideReviewed);
  renderMain();
};
el("btn-hide-measurements").onclick = e => {
  state.hideMeasurements = !state.hideMeasurements;
  e.currentTarget.setAttribute("aria-pressed", String(state.hideMeasurements));
  e.currentTarget.classList.toggle("active", state.hideMeasurements);
  renderMain();
};
el("sec-list").onclick = e => {
  const target = e.target.closest("[data-sid]");
  if (target) { state.section = target.dataset.sid; render(); }
};
el("dna-bar").onclick = e => {
  const target = e.target.closest("[data-pid]");
  if (target) jump(target.dataset.sid, target.dataset.pid);
};
el("main-content").onclick = e => {
  const cluster = e.target.closest("[data-cluster-pid]");
  if (cluster) {
    jump(cluster.dataset.sid, cluster.dataset.clusterPid);
    return;
  }
  const button = e.target.closest("[data-status]");
  if (!button) return;
  const pid = button.closest("[data-pid]").dataset.pid;
  const status = button.dataset.status;
  if (!allowedStatuses.has(status)) return;
  if (statuses.get(pid) === status) statuses.delete(pid);
  else statuses.set(pid, status);
  saveStatuses();
  if (state.expert) render();
  else {
    for (const card of el("main-content").querySelectorAll("[data-review-pid]")) {
      if (card.dataset.reviewPid !== pid) continue;
      card.classList.toggle("status-ok", statuses.get(pid) === "reviewed");
      for (const action of card.querySelectorAll("[data-status]"))
        action.setAttribute("aria-pressed", String(action.dataset.status === statuses.get(pid)));
    }
    renderMap();
  }
};
el("btn-export-state").onclick = () => {
  const blob = new Blob([JSON.stringify(Object.fromEntries(statuses), null, 2)], {type:"application/json"});
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "postep_przegladu.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 0);
};

render();
</script>
</body>
</html>
"""



from .review_tools import REVIEW_TOOLS

HTML_TEMPLATE = HTML_TEMPLATE.replace("</body>", REVIEW_TOOLS + "</body>")


def render_report(audit_data):
    """Render a standalone report and minimize the data embedded in its HTML."""
    audit_data = with_review(audit_data)
    meta = audit_data["meta"]
    mode = meta.get("report_mode", "aggregate")
    if mode not in {"aggregate", "full"}:
        raise ValueError(f"Nieobsługiwany tryb raportu: {mode}")
    paragraphs = []
    for p in audit_data["paragraphs"]:
        item = {key: p[key] for key in ("id", "section_id", "word_count", "excluded", "short_paragraph")}
        item["word_count"] = p["word_count"] if type(p["word_count"]) is int and p["word_count"] >= 0 else 0
        item["exclude_reason"] = p.get("exclude_reason")
        item["is_measurement"] = p.get("is_measurement") is True
        item["is_caption"] = p.get("is_caption") is True
        item["caption_known"] = p.get("caption_known") is True
        item["review_series"] = p.get("review_series")
        item["review_reason"] = p.get("review_reason")
        neural = p.get("neural")
        ppl = neural.get("ppl") if neural else None
        if not item["excluded"] and not item["short_paragraph"] and isinstance(ppl, (int, float)) and math.isfinite(ppl):
            item["neural"] = {key: neural.get(key) for key in (
                "token_count", "nll_sum", "nll_mean", "ppl", "top10_rate",
                "fast_detect_z", "fast_detect_z100", "nll_smooth_std",
            )}
            token_count = item["neural"].get("token_count")
            item["neural"]["token_count"] = token_count if type(token_count) is int and token_count >= 0 else None
            if mode == "full":
                delta = p.get("local_ppl_delta")
                if type(delta) in (int, float) and math.isfinite(delta):
                    item["local_ppl_delta"] = delta
                if isinstance(p.get("paragraph_kind"), str):
                    item["paragraph_kind"] = p["paragraph_kind"]
                for key in ("text", "tokens", "style", "source_line"):
                    if key in p:
                        item[key] = p[key]
        paragraphs.append(item)
    sections = [{
        "id": section["id"],
        "level": section["level"],
        "title": section["title"] if mode == "full" else f"Sekcja {index}",
    } for index, section in enumerate(audit_data["sections"], 1)]
    safe_meta = {key: meta.get(key) for key in (
        "run_id", "model_id", "model_revision", "ppl_review_threshold", "total_words",
        "model_ran", "cached_groups", "computed_groups", "context_mode", "min_words", "precision", "generated_at", "tokenizer",
        "tokenizer_revision", "max_tokens", "stride", "runtime", "gpu", "style_model",
        "min_scored_tokens", "schema_version", "calibrated", "scored_words", "analysis_at", "measurement_rule",
        "analyst_release", "input_format", "review_rule",
    )}
    extraction = meta.get("extraction")
    if isinstance(extraction, dict):
        # Only known, non-document text can be retained in aggregate reports.
        allowed_warnings = {
            'Wykryto śledzone zmiany. Zapisz kopię po zaakceptowaniu zmian i sprawdź ją ponownie; część tekstu może zostać pominięta.',
            'Wykryto przypisy: ich treść nie jest analizowana; sprawdź, czy nie zawierają istotnego tekstu.',
            'Wykryto pola tekstowe lub równania; ich zawartość może zostać pominięta.',
            'Wykryto kontrolki zawartości Worda (np. spis treści lub pola formularza); ich tekst może zostać pominięty.',
            'Wykryto grafikę lub wykresy: obraz i tekst wewnątrz grafiki nie są analizowane.',
            'Nagłówki i stopki stron nie są analizowane.',
            'Co najmniej jedna lista ma nierozpoznany rodzaj; jej elementy wyłączono z oceny.',
            'Nie rozpoznano nagłówków. Sprawdź, czy w Wordzie użyto stylów nagłówków.',
        }
        safe_meta["extraction"] = {"warnings": [w for w in extraction.get("warnings", []) if w in allowed_warnings]}
    if mode == "full":
        safe_meta["source_file"] = meta.get("source_file")
    safe_meta["report_mode"] = mode
    data = {"meta": safe_meta, "sections": sections, "paragraphs": paragraphs}
    encoded = json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    return HTML_TEMPLATE.replace("__JSON_DATA__", encoded, 1)
