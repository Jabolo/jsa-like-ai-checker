"""Private, offline reader for full Checker v2 exports."""

import json


def render_report(data):
    """Keep the original locally reviewable, even for excluded records."""
    if data["meta"].get("report_mode", "full") != "full":
        raise ValueError("Panel v2 wymaga pełnego raportu.")
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return _PAGE.replace("__DATA__", payload.replace("<", r"\u003c"), 1)


_PAGE = r"""<!doctype html>
<html lang="pl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Checker v2 · Przegląd dokumentu</title>
<style>
:root{--ink:#172e38;--muted:#516770;--paper:#f4f6f5;--rule:#dce4e4;--teal:#086760;--sea:#4d9d97;--light:#e3f3ef;--gold:#ab6b0e;--amber:#e5a331;--sand:#fff1ce;--ash:#e5eaea}
*{box-sizing:border-box}
body{margin:0;color:var(--ink);background:var(--paper);font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}
[hidden]{display:none!important}
h1,h2,h3,p{margin:0}h1{font-size:clamp(23px,3vw,32px);letter-spacing:-.04em;line-height:1.2}
h2{font-size:18px;line-height:1.35;letter-spacing:-.025em}h3{font-size:15px}
small,.small{font-size:12px;color:var(--muted)}
.muted{color:var(--muted)}.good{color:var(--teal)}.gold{color:#925703}
.wrap{max-width:1280px;padding-inline:clamp(16px,3vw,40px);margin:auto}
header{background:white;border-bottom:1px solid var(--rule)}
.row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.between{justify-content:space-between}
.brand{font-size:18px;letter-spacing:-.03em;gap:8px}.brand span{color:var(--teal);font-size:12px;letter-spacing:0;border-left:1px solid var(--rule);padding-left:9px}
nav{display:flex;gap:24px;margin-left:28px}
button,input,textarea,select{font:inherit;color:inherit}
button,select,input[type=checkbox],summary{cursor:pointer}
button{border:none;background:none;padding:0}
.btn,input[type=search],select,textarea{border-radius:8px;border:1px solid #c8d4d5;padding:9px 13px;background:white;max-width:100%;min-width:0}
.btn{font-weight:550;font-size:13px}
.btn:hover,.item:hover,.chapter:hover{background:#edf5f2}
.btn.primary{background:var(--teal);border-color:var(--teal);color:white}.primary:hover{background:#064d49}
nav button{color:var(--muted);padding:19px 0 16px;border-bottom:3px solid transparent;font-weight:550}
nav button[aria-current=page]{border-color:var(--teal);color:var(--teal)}
:focus-visible{outline:3px solid #2981be;outline-offset:2px}
main{padding-block:26px 40px}
.stack{display:grid;gap:16px;align-content:start;min-width:0}
.box{background:white;border:1px solid var(--rule);border-radius:14px;min-width:0}
.pad{padding:20px}.space{margin-top:12px}
.file{font-size:13px;color:var(--muted);margin:0 0 6px;overflow-wrap:anywhere}
.intro{margin-bottom:20px}.intro p:last-child{margin-top:6px}
.stats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin-bottom:16px}
.stat{padding:18px 22px}.stat b{display:block;letter-spacing:-.045em;font-size:clamp(28px,3vw,38px);font-weight:600;line-height:1.15;margin:6px 0}
.stat:last-child{background:#fffbf2;border-color:#ecdab5}.stat:last-child b{color:#8e5607}
.columns{display:grid;grid-template-columns:minmax(0,2.1fr) minmax(295px,1fr);gap:16px;align-items:start}
.legend{gap:15px;font-size:12px;color:var(--muted)}.dot{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px}
.track{display:flex;align-items:stretch;background:var(--ash);height:12px;border-radius:3px;overflow:hidden}
.measure{background:var(--sea)}.chosen{background:var(--amber)}.missing{background:var(--ash)}
.chapter,.heading{width:100%;display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,.95fr) 78px 80px 10px;align-items:center;gap:12px;text-align:right;padding:8px 20px;border-top:1px solid #e8eded}
.heading{background:#f9fbfa;color:var(--muted);font-size:12px}
.chapter{font-size:13px}.chapter:last-child{border-radius:0 0 14px 14px}
.chapter>:first-child,.heading>:first-child{text-align:left;overflow-wrap:anywhere}
.chapter strong{font-weight:550}.chapter i{font-style:normal;color:var(--muted);font-size:19px}
.chapter .gold{font-weight:600}
.line{display:flex;justify-content:space-between;align-items:baseline;gap:10px;padding-block:6px}
.line b{white-space:nowrap}.strata{font-size:13px}.strata .line{border-top:1px solid var(--rule)}
.strata .line:first-child{border-top:none}
summary{font-weight:550}details[open]>summary{margin-bottom:12px}
.notice{background:var(--light);color:#205854;border-radius:9px;padding:12px 14px;font-size:13px}
.controls{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,.75fr) minmax(0,1fr);gap:10px}
.reader{display:grid;grid-template-columns:30% minmax(0,1fr);gap:16px;align-items:start}
#index{position:sticky;top:10px;overflow:auto;max-height:76vh}
.item{width:100%;text-align:left;padding:13px 15px;border-bottom:1px solid var(--rule);display:block;overflow-wrap:anywhere}
.item:last-child{border:none}
.item[aria-pressed=true]{background:var(--light);box-shadow:inset 4px 0 var(--teal)}
.item span{display:block;margin-top:3px;font-size:13px}
.item b{font-size:12px}
.pill{display:inline-block;font-size:12px;padding:4px 8px;border-radius:5px;background:var(--ash);color:#395257;font-weight:550}
.pill.on{background:var(--sand);color:#754500}
.writing{font:17px/1.75 Georgia,serif;overflow-wrap:anywhere;white-space:pre-wrap}
mark{background:#ffe5a7;color:inherit}
article{overflow-wrap:anywhere}
article details,.review{padding-top:14px;border-top:1px solid var(--rule)}
input[type=checkbox]{accent-color:var(--teal);width:16px;height:16px;vertical-align:middle}
textarea{width:100%;resize:vertical;display:block;margin-top:10px}
table{width:100%;border-collapse:collapse;font-size:13px;text-align:right}th{font-weight:550;color:var(--muted)}
th,td{padding:7px 0 7px 7px;border-bottom:1px solid var(--rule)}
th:first-child,td:first-child{padding-left:0;text-align:left}
.link{color:var(--teal);text-decoration:underline;text-underline-offset:3px}
#method{overflow-wrap:anywhere}#method ul{padding-left:20px;margin-block:0}
#method li+li{margin-top:7px}
#message{font-size:13px;color:var(--teal);min-height:1.5em}
footer{margin-top:16px}
@media(max-width:970px){
.columns{grid-template-columns:1fr}.stats{gap:8px}.stat{padding:14px}
nav{margin-left:8px;gap:16px}
}
@media(max-width:720px){
header .wrap{padding-top:12px;gap:4px}nav{width:100%;order:3;justify-content:space-around;margin:0}nav button{padding:11px 0 9px}
header .wrap>.row{display:contents}header small{display:none}
main{padding-top:18px}.intro{margin-bottom:14px}.pad{padding:16px}
.stats{grid-template-columns:1fr}.stat{display:grid;grid-template-columns:1fr auto;align-items:center;gap:1px 5px;padding:12px 15px}
.stat b{grid-column:2;grid-row:1/3;font-size:25px;margin:0}.stat small{font-size:11px}
.chapter,.heading{grid-template-columns:minmax(0,1fr) 54px 60px 8px;gap:6px;padding:10px 14px}
.chapter .track{grid-column:1/4;grid-row:2;height:7px}.heading>:nth-child(2){display:none}
.controls,.reader{grid-template-columns:1fr}#index{position:static;max-height:200px}.writing{font-size:16px}
}
@media print{header,button,footer,#index,.controls,textarea{display:none!important}body{background:white}
.columns,.reader{display:block}.chapter{display:grid}.box{break-inside:avoid}*{print-color-adjust:exact}}
</style>
</head>
<body>
<header>
<div class="wrap row between">
  <div class="row">
    <strong class="row brand">
      <svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true">
        <rect width="26" height="26" rx="7" fill="#086760"/>
        <path stroke="#fff" stroke-width="2.5" d="M6 7h14M6 13h8M6 19h11"/>
        <path stroke="#f3b84e" stroke-width="2.5" d="M16 13h4"/>
      </svg>Checker <span>v2</span>
    </strong>
    <nav aria-label="Widok raportu">
      <button data-tab="overview" aria-current="page">Przegląd</button>
      <button data-tab="reading">Lektura</button>
      <button data-tab="method">Metoda</button>
    </nav>
  </div>
  <div class="row"><small>Raport lokalny</small><button class="btn" id="notes">Notatki ↓</button></div>
</div>
</header>
<main class="wrap">
  <section id="overview"></section>
  <section id="reading" class="stack" hidden>
    <div><p class="file"></p><h1>Lektura</h1></div>
    <div class="controls">
      <select id="chapter" aria-label="Rozdział"></select>
      <select id="filter" aria-label="Zakres">
        <option value="all">Wszystkie rekordy</option><option value="selected">Do lektury</option>
        <option value="open">Do lektury bez przejrzanych</option><option value="scored">Z pomiarem</option>
        <option value="omitted">Bez pomiaru</option><option value="reviewed">Przejrzane</option>
        <option value="noted">Z notatką</option>
      </select>
      <input type="search" id="search" aria-label="Szukaj w raporcie" placeholder="Szukaj tekstu lub ID…">
    </div>
    <div class="row between"><p class="small" id="matches" aria-live="polite"></p>
      <button class="link" id="reset">Wyczyść filtry</button>
    </div>
    <div class="reader"><div id="index" class="box"></div><article id="detail" class="box pad stack"></article></div>
  </section>
  <section id="method" class="stack" hidden></section>
  <footer class="stack">
    <details class="box pad" id="progress"><summary>Postęp i notatki · <span id="count"></span></summary>
      <p class="small" id="persistence"></p>
      <div class="row space"><button class="btn" id="save">Eksportuj notatki</button>
      <button class="btn" id="load">Importuj notatki</button>
      <input id="upload" type="file" accept=".json,application/json" hidden></div>
      <p id="message" role="status"></p>
    </details>
    <small>Raport zawiera treść dokumentu. Przechowuj go i notatki w bezpiecznym miejscu.</small>
  </footer>
</main>
<script type="application/json" id="data">__DATA__</script>
<script>
"use strict";
const $ = id => document.getElementById(id);
const data = JSON.parse($('data').textContent);
const {meta, chapters, paragraphs, summary:sum, baseline:old} = data;
const sections = new Map(data.sections.map(s=>[s.id,s.title]));
const byId = new Map(paragraphs.map(p=>[p.id,p]));
const byWindow = new Map();
for (const w of data.windows) for (const [id] of w.parts) {
  if (!byWindow.has(id)) byWindow.set(id,[]);
  byWindow.get(id).push(w);
}
const e = x => String(x ?? '').replace(/[&<>"']/g, c => ({
  '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
})[c]);
const num = (x,places=0) => Number.isFinite(x)
  ? x.toLocaleString('pl-PL',{minimumFractionDigits:places,maximumFractionDigits:places,useGrouping:true}) : '—';
function pct(n,d){
  if(!(d>0) || !Number.isFinite(n))return '—';
  const value=100*n/d;
  if(n<d && value>=99.995)return '>99,99%';
  return num(value,n<d && value>=99.95?2:1)+'%';
}
const width = (n,d) => d > 0 && Number.isFinite(n) ? Math.min(100,Math.max(0,100*n/d)) : 0;
const line = (label,value) => `<div class="line"><span>${e(label)}</span><b>${e(value)}</b></div>`;
const cardinal = new Intl.PluralRules('pl');
const words = x => num(x)+' '+({one:'słowo',few:'słowa'}[cardinal.select(x)]||'słów');
const selected = p => p.selected_words>0;
const kinds = {prose:"Proza",measurement:"Pomiary",table:"Tabela",graphic:"Grafika",quote:"Cytat",
  caption:"Podpis",bibliography:"Bibliografia",other:"Inne",list:"Lista"};
const kind = p => kinds[p.kind] || "Inne";
const filename = e(meta.source_file);
const oldChapters = new Map((old?.chapters || []).map(c=>[c.id,c]));
function stat(name,value,caption){
  return `<div class="box stat"><h3>${e(name)}</h3><b>${e(value)}</b><small>${e(caption)}</small></div>`;
}
function chapterRow(c,i){
  const n = c.total_words, a = c.scored_words, b = c.selected_words;
  const left = width(b,n), right = width(a-b,n);
  const title = `${c.title} · Pomiar ${num(a)} z ${words(n)} · Do lektury ${words(b)}`;
  return `<button class="chapter" title="${e(title)}" data-chapter="${i}" aria-label="${e(title)}">
    <strong>${e(c.title)}<br><small>${words(n)}</small></strong>
    <span class="track" aria-hidden="true"><span class="chosen" style="width:${left}%"></span>
    <span class="measure" style="width:${right}%"></span></span>
    <span>${pct(a,n)}</span><span class="gold">${n?num(b):'—'}</span><i aria-hidden="true">›</i>
  </button>`;
}
function compare(before,after){
  if (!before) return '';
  const row = (label,key) => `<tr><td>${label}</td><td>${num(before[key])}</td><td>${num(after[key])}</td></tr>`;
  return `<table><thead><tr><th>Słowa</th><th>v1</th><th>v2</th></tr></thead><tbody>
    ${row('W zakresie','total_words') }${row('Ocenione','scored_words')}
    ${row('Możliwe do wyboru','eligible_words')}${row('Do lektury','selected_words')}</tbody></table>
    ${before.on_narrative && after.total_words ? `<div class="notice space"><b>Ta sama narracja · ${words(after.total_words)}</b>
    <div class="line"><span>Pokrycie</span><b>${pct(before.on_narrative.scored_words,after.total_words)} → ${pct(after.scored_words,after.total_words)}</b></div>
    <div class="line"><span>Zasięg wyboru</span><b>${pct(before.on_narrative.eligible_words,after.total_words)} → ${pct(after.eligible_words,after.total_words)}</b></div></div>` : ''}
    <p class="small space">W v1 serie obejmowały ${words(before.series_words)}, dodatkowe wskazania ${words(before.extra_words)}.
    Zasięg wyboru porównuje możliwe serie v1 z akapitami i oknami v2, dla których można wyznaczyć priorytet. Każde słowo liczymy raz.</p>`;
}
function sensitivity(){
  if(!data.sensitivity?.length) return '';
  return `<div class="box pad"><h2>Wrażliwość wyboru</h2>
    <p class="small space">Liczba słów do lektury w różnych wariantach.</p>
    <div class="strata space">${data.sensitivity.map(x=>line(x.label,num(x.selected_words))).join('')}</div>
  </div>`;
}
function overview(){
  const narrative=[],other=[];
  chapters.forEach((c,i)=>(c.total_words?narrative:other).push(chapterRow(c,i)));
  $('overview').innerHTML = `<div class="intro row between">
    <div><p class="file">${filename}</p><h1>Mapa dokumentu</h1>
    <p class="muted">Model mierzy przewidywalność tekstu. Wynik nie określa autorstwa ani udziału AI.</p></div>
    <button class="btn primary" id="start">Otwórz lekturę →</button></div>
    <div class="stats">
      ${stat('Pokrycie narracji',pct(sum.scored_words,sum.total_words),'Ocenione słowa · '+num(sum.scored_words)+' z '+num(sum.total_words))}
      ${stat('Zasięg okien',pct(sum.window_words,sum.scored_words),'Słowa w oknach · '+num(sum.window_words)+' z '+num(sum.scored_words))}
      ${stat('Do lektury',words(sum.selected_words),pct(sum.selected_words,sum.scored_words)+' ocenionych słów · akapity z wyborem · '+num(sum.selected_paragraphs))}
    </div>
    <div class="columns">
      <div class="box"><div class="pad">
        <h2>Rozdziały</h2><p class="small">Wybierz rozdział, aby zobaczyć jego tekst i pomiary. Paski pokazują udział w narracji rozdziału.</p>
        <div class="row legend space"><span><i class="dot chosen"></i>Do lektury</span>
        <span><i class="dot measure"></i>Pozostałe ocenione</span><span><i class="dot missing"></i>Bez pomiaru</span></div>
      </div>
      <div class="heading"><span>Rozdział</span><span>Narracja</span><span>Pokrycie</span><span>Do lektury</span><i></i></div>
      ${narrative.join('')}
      ${other.length?`<details id="appendix"><summary class="pad muted">Rozdziały bez narracji · ${num(other.length)}</summary>
        ${other.join('')}</details>`:''}</div>
      <aside class="stack">
        ${old?`<div class="box pad"><h2>Porównanie z v1</h2><div class="space">${compare(old,sum)}</div></div>`:''}
        <div class="box pad">
          <h2>Co wybrano?</h2>
          <div class="strata space">
            ${line('Możliwe do wyboru',pct(sum.eligible_words,sum.scored_words))}
            ${line('Pojedyncze akapity',words(sum.individual_words))}
            ${line('Fragmenty w oknach',words(sum.passage_words))}
            ${line('Część wspólna',words(sum.individual_words+sum.passage_words-sum.selected_words))}
          </div>
          <p class="small space">Oznaczenia wskazują miejsca do sprawdzenia. Zweryfikuj dane, źródła i kontekst wypowiedzi.</p>
          <button class="link space" data-tab="method">Zasady wyboru →</button>
        </div>
        ${sensitivity()}
        <div class="box pad"><h2>Poza narracją</h2>
          <div class="strata space">${line('Wyłączone słowa',num(sum.excluded_words))}
          ${line('Tabele',num(meta.extraction?.tables))}${line('Grafiki',num(meta.extraction?.images))}</div>
          <button id="omitted" class="link space">Rekordy bez pomiaru →</button></div>
      </aside>
    </div>`;
  $('start').onclick=()=>openReader('',sum.selected_words?'selected':'all');
  $('omitted').onclick=()=>openReader('','omitted');
  for(const button of document.querySelectorAll('[data-chapter]')){
    button.onclick=()=>openReader(button.dataset.chapter,'all');
  }
}
function method(){
  const totals = new Map();
  for(const p of paragraphs){
    const row=totals.get(p.kind)||{count:0,words:0,scored:0};
    row.count++;row.words+=p.word_count;if(p.neural)row.scored+=p.word_count;
    totals.set(p.kind,row);
  }
  $('method').innerHTML=`<div><p class="file">${filename}</p><h1>Metoda i zakres analizy</h1></div>
  <div class="columns"><div class="stack">
    <div class="box pad stack"><h2>Jak powstaje wybór?</h2>
      <p class="notice">Brak kalibracji autorstwa. Nie można z tego wyniku wnioskować, kto napisał tekst.</p>
      <p style="white-space:pre-line">${e(data.method)}</p>
      <p>PPL opisuje przewidywalność dla danego modelu. Niższa wartość oznacza większą przewidywalność.
      Terminologia, liczby i dostępny kontekst mogą zmieniać wynik. Wszystkie miary pochodzą z jednego modelu.</p>
      <p>Okna obejmują fragmenty narracji w obrębie sekcji. Każde wybrane słowo liczymy raz, nawet jeśli znalazło się w kilku oknach lub w wybranym akapicie.</p>
    </div>
    <div class="box pad stack"><h2>Zakres ekstrakcji</h2>
      <p>Narracja obejmuje prozę i opisy pomiarów. Pokrycie odnosi się do rozpoznanej narracji, a nie do wszystkich elementów pliku.</p>
      <table><thead><tr><th>Typ</th><th>Rekordy</th><th>Słowa</th><th>Ocenione</th></tr></thead><tbody>
      ${[...totals].map(([k,v])=>`<tr><td>${e(kind({kind:k}))}</td><td>${num(v.count)}</td><td>${num(v.words)}</td><td>${num(v.scored)}</td></tr>`).join('')}
      </tbody></table>
      <p>Rozpoznane odwołania w dokumencie · ${num(sum.citations)}</p>
      <ul>${(meta.extraction?.warnings||[]).map(w=>`<li>${e(w)}</li>`).join('')}</ul>
    </div>
  </div>
  <aside class="stack"><div class="box pad stack"><h2>Dane analizy</h2>
    ${[['Model',meta.model_id],['Rewizja',meta.model_revision],['Precyzja',meta.precision],['Kontekst',meta.context_mode],
       ['Minimum dla osobnego wskazania',words(meta.min_words)],['Czas analizy',meta.analysis_at],
       ['Identyfikator',meta.run_id],['Porównanie z v1',old?.run_id]].filter(([,v])=>v).map(([k,v])=>
       `<div><small>${k}</small><p>${e(v)}</p></div>`).join('')}
  </div>${sensitivity()}</aside></div>`;
}

const storageKey='checker-v2:'+meta.run_id;
let notes=new Map(), current=null, visible=[], activeChapter=null;
function noteFor(id){return notes.get(id)||{done:false,note:''}}
function decode(raw){
  const obj=JSON.parse(raw);
  if(!obj || obj.run_id!==meta.run_id || !Array.isArray(obj.records)) throw Error('format');
  const next=new Map();
  for(const entry of obj.records){
    if (!entry || !byId.has(entry.id) || next.has(entry.id) ||
        typeof entry.done!=='boolean' || typeof entry.note!=='string') throw Error('record');
    next.set(entry.id,{done:entry.done,note:entry.note});
  }
  return next;
}
function encode(){
  return JSON.stringify({run_id:meta.run_id,records:[...notes].map(([id,value])=>({id,...value}))});
}
function count(){
  const n=paragraphs.filter(p=>noteFor(p.id).done);
  $('count').textContent=`przejrzano ${n.length} rekordów, w tym ${n.filter(selected).length} z ${sum.selected_paragraphs} do lektury`;
}
function persist(){
  count();
  try{
    localStorage.setItem(storageKey,encode());
    $('persistence').textContent='Postęp zapisano w tej przeglądarce. Wyeksportuj kopię przed przeniesieniem raportu.';
  }catch{
    $('persistence').textContent='Zapis lokalny jest niedostępny. Wyeksportuj notatki przed zamknięciem raportu.';
    $('progress').open=true;
  }
}
function initNotes(){
  $('persistence').textContent='Postęp jest zapisywany w tej przeglądarce, gdy jest to możliwe. Eksport zawiera poufne notatki.';
  try{
    const previous=localStorage.getItem(storageKey);
    if(previous) notes=decode(previous);
  }catch{
    $('persistence').textContent='Nie odczytano poprzedniego postępu. Skorzystaj z importu i eksportu.';
  }
  count();
  $('notes').onclick=()=>{
    $('progress').open=true;
    $('progress').scrollIntoView();
    $('save').focus();
  };
  $('save').onclick=()=>{
    const a=document.createElement('a');
    a.href=URL.createObjectURL(new Blob([encode()],{type:'application/json'}));
    a.download='checker-v2-notatki.json';
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),3000);
  };
  $('load').onclick=()=>$('upload').click();
  $('upload').onchange=async event=>{
    const f=event.target.files[0];event.target.value='';
    if(!f)return;
    try{
      const next=decode(await f.text());
      if(notes.size&&!confirm('Zastąpić bieżące notatki i postęp dla tej analizy?'))return;
      notes=next;persist();filterRows();
      $('message').textContent='Wczytano notatki dla bieżącej analizy.';
    }catch{
      $('message').textContent='Nie udało się wczytać pliku. Wybierz eksport notatek z tej analizy.';
    }
  };
}
function highlight(text,spans){
  const words=[...text.matchAll(/[\p{L}\p{N}_]+/gu)];
  let html='',cursor=0;
  for(const [a,b] of spans){
    const first=words[a],last=words[b-1];
    if(!first||!last||first.index<cursor||a>=b)continue;
    const end=last.index+last[0].length;
    html+=e(text.slice(cursor,first.index))+'<mark>'+e(text.slice(first.index,end))+'</mark>';
    cursor=end;
  }
  return html+e(text.slice(cursor));
}
function priority(unit){
  const g=unit.peer_group;
  if(!g||!Number.isFinite(unit.priority))return '<p class="small">Za mało porównywalnych pomiarów lub brak zróżnicowania w grupie.</p>';
  const labels=[unit.size?words(unit.size):'Akapity'];
  if(g.key.length>1)labels.push(unit.opening?'początek sekcji':'dalszy tekst');
  if(g.key.length>2)labels.push({short:'poniżej 90 słów',mid:'90–179 słów',long:'od 180 słów'}[g.key[2]]);
  if(g.key.length>3)labels.push(kind(unit));
  return `<p class="small">Priorytet ${num(unit.priority,2)} · próg 1,5 · grupa (${num(g.n)}) · ${e(labels.join(', '))}</p>`;
}
function windowDetail(w){
  return `<details>
    <summary>${e(w.id)} · ${words(w.size)} · PPL ${num(w.ppl,2)}${w.selected?' · wybrano':''}</summary>
    ${priority(w)}
    ${w.parts.map(([id,a,b])=>{
      const p=byId.get(id);
      if(!p)return '';
      const tokens=[...p.text.matchAll(/[\p{L}\p{N}_]+/gu)];
      const left=tokens[a]?.index, last=tokens[b-1];
      return `<p class="space"><button class="link" data-jump="${e(id)}">${e(id)}</button>
        <small>słowa ${num(a+1)}–${num(b)}</small></p>
        <p>${e(last?p.text.slice(left,last.index+last[0].length):p.text)}</p>`;
    }).join('')}
  </details>`;
}
function why(p,windows){
  if(!p.neural)return p.reason||'Brak wyniku modelu';
  const reasons=[];
  if(p.individual)reasons.push('Indywidualne wskazanie akapitu.');
  if(windows.some(w=>w.selected))reasons.push('Fragment należy do wybranego okna.');
  if(p.short_paragraph)reasons.push('Krótki akapit nie jest wybierany samodzielnie.');
  if(!selected(p))reasons.push('Brak wskazania do lektury.');
  if(p.eligible_words===0)reasons.push('Brak podstaw do wyboru w bieżącym porównaniu.');
  if(!windows.length)reasons.push('Poza zakresem okien.');
  return reasons.join(' ');
}
function showDetail(){
  const p=byId.get(current);
  if(!p){
    $('detail').innerHTML='<p>Brak rekordów spełniających te warunki. Zmień zakres lub wyszukiwaną frazę.</p>';
    return;
  }
  const pos=visible.indexOf(p);
  const c=chapters.find(c=>c.id===p.chapter_id);
  const earlier=oldChapters.get(p.chapter_id);
  const windows=byWindow.get(current)||[], n=noteFor(current);
  const t=p.text||'',source=p.original??t;
  $('detail').innerHTML=`<div class="row between">
      <small>${e(p.id)} · ${e(kind(p))} · ${words(p.word_count)} · odwołania ${num(p.citations)}</small>
      <span class="pill ${selected(p)?'on':''}">${selected(p)?'Do lektury · '+words(p.selected_words):p.neural?'Oceniono':'Bez pomiaru'}</span>
    </div>
    <div><h2>${e(sections.get(p.section_id))}</h2><p class="muted">${e(why(p,windows))}</p></div>
    ${p.neural?`<div class="row small"><span>PPL <b>${num(p.neural.ppl,2)}</b></span>
      <span>Top-10 <b>${num(p.neural.top10_rate,1)}%</b></span>
      <span>Krzywizna <b>${num(p.neural.fast_detect_z,2)}</b></span></div>`:''}
    ${p.neural&&!p.short_paragraph?priority(p):''}
    ${t?`<div><small>${p.neural?'Tekst modelu':'Odczytany tekst'}${selected(p)?' · wyróżniono wybrane słowa':''}</small>
      <p class="writing">${highlight(t,p.spans||[])}</p></div>`:''}
    ${source!==t?`<details ${t?'':'open'}><summary>Oryginał z dokumentu · odwołania ${num(p.citations)}</summary>
      <p class="writing">${e(source)}</p></details>`:source?'<small>Oryginał i odczytany tekst są zgodne.</small>':''}
    <div class="review">
      <div class="row between">
        <label><input id="done" type="checkbox" ${n.done?'checked':''}> Przejrzano</label>
        <div class="row">
          <button class="btn" id="prev" ${pos<=0?'disabled':''}>← Poprzedni</button>
          <button class="btn" id="next" ${pos>=visible.length-1?'disabled':''}>Następny →</button>
        </div>
      </div>
      <textarea id="note" rows="2" placeholder="Notatka do akapitu…" aria-label="Notatka">${e(n.note)}</textarea>
    </div>
    ${windows.length?`<details><summary>Okna obejmujące akapit · ${num(windows.length)}</summary>
      ${windows.map(windowDetail).join('')}</details>`:''}
    ${c?`<details><summary>Rozdział · ${e(c.title)}</summary>
      <p>Okna obejmują ${num(c.window_words)} z ${words(c.scored_words)} ocenionych w tym rozdziale.</p>
      ${compare(earlier,c)}</details>`:''}`;
  $('prev').onclick=()=>selectRow(visible[pos-1].id);
  $('next').onclick=()=>selectRow(visible[pos+1].id);
  function update(){
    const state={done:$('done').checked,note:$('note').value};
    if(state.done||state.note)notes.set(p.id,state);
    else notes.delete(p.id);
    persist();
  }
  $('note').oninput=update;
  $('done').onchange=()=>{
    update();
    if(['open','reviewed'].includes($('filter').value))filterRows();
    else renderIndex();
  };
  for(const b of $('detail').querySelectorAll('[data-jump]')){
    b.onclick=()=>{
      const dest=paragraphs.find(p=>String(p.id)===b.dataset.jump);
      if(dest)openReader($('chapter').value,'all',dest.id);
    };
  }
}
function renderIndex(){
  $('index').innerHTML=visible.map((p,i)=>{
    const preview=(p.original||p.text||p.reason||kind(p)).trim();
    return `<button class="item" data-index="${i}" aria-pressed="${p.id===current}">
      <b class="${selected(p)?'gold':'muted'}">${noteFor(p.id).done?'✓ ':''}${e(p.id)} · ${e(kind(p))}
        ${selected(p)?' · wybrano':!p.neural?' · bez pomiaru':''}</b>
      <span>${e(preview.slice(0,84))}${preview.length>84?'…':''}</span></button>`;
  }).join('');
  const chosen=$('index').querySelector('[aria-pressed=true]');
  if(chosen){
    const box=$('index').getBoundingClientRect(),row=chosen.getBoundingClientRect();
    if(row.top<box.top||row.bottom>box.bottom)$('index').scrollTop+=row.top-box.top;
  }
}
function selectRow(id,scroll=true){
  current=id;renderIndex();showDetail();
  if(scroll)$('detail').scrollIntoView({block:'start'});
}
function filterRows(){
  const q=$('search').value.toLocaleLowerCase('pl').trim();
  const chapter=$('chapter').value;
  activeChapter=chapter===''?null:chapters[Number(chapter)];
  const filter=$('filter').value;
  visible=paragraphs.filter(p=>{
    if(activeChapter&&p.chapter_id!==activeChapter.id)return false;
    if(filter==='open'&&(!selected(p)||noteFor(p.id).done))return false;
    if(filter==='selected'&&!selected(p))return false;
    if(filter==='scored'&&!p.neural||filter==='omitted'&&p.neural)return false;
    if(filter==='reviewed'&&!noteFor(p.id).done||filter==='noted'&&!noteFor(p.id).note)return false;
    return !q||[p.id,p.original,p.text,p.reason,sections.get(p.section_id),kind(p)].some(
      text=>String(text??'').toLocaleLowerCase('pl').includes(q));
  });
  const selectedWords=visible.reduce((n,p)=>n+p.selected_words,0);
  $('matches').textContent=`Rekordy · ${num(visible.length)}   /   Do lektury · ${words(selectedWords)}`;
  selectRow(visible.some(p=>p.id===current)?current:visible[0]?.id,false);
}
function showTab(id){
  for(const tab of ['overview','reading','method'])$(tab).hidden=tab!==id;
  for(const b of document.querySelectorAll('nav button')){
    if(b.dataset.tab===id)b.setAttribute('aria-current','page');
    else b.removeAttribute('aria-current');
  }
  window.scrollTo(0,0);
}
function openReader(chapter,filter,id=null){
  $('chapter').value=chapter;$('filter').value=filter;$('search').value='';
  current=id;
  showTab('reading');filterRows();
}
function init(){
  overview();method();initNotes();
  $('reading').querySelector('.file').textContent=meta.source_file;
  $('chapter').innerHTML='<option value="">Wszystkie rozdziały</option>'+
    chapters.map((c,i)=>`<option value="${i}">${e(c.title)}</option>`).join('');
  $('index').onclick=ev=>{
    const b=ev.target.closest('[data-index]');
    if(b)selectRow(visible[b.dataset.index].id);
  };
  $('filter').onchange=$('chapter').onchange=$('search').oninput=filterRows;
  $('reset').onclick=()=>openReader('','all');
  for(const b of document.querySelectorAll('[data-tab]')){
    b.onclick=()=>{
      showTab(b.dataset.tab);
      if(b.dataset.tab==='reading')filterRows();
    };
  }
  $('filter').value=sum.selected_words?'selected':'all';
}
init();
</script>
</body>
</html>"""
