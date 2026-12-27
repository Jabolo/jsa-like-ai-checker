"""Offline laboratory dashboard. Embed only public, aggregate fields.

The caller supplies anonymised group names and short Polish status messages.
In particular, a fitted model may contain private training fingerprints and the
evaluation may contain per-document decisions. Neither belongs in a browser.
"""

import json


_GROUPS = (
    "label",
    "partition",
    "discipline",
    "year",
    "institution",
    "intervention",
    "generator",
    "quality",
    "permission",
    "degree",
    "source_format",
    "language",
)
_COUNTS = ("documents", "approved", "families", "words")
_METRICS = (
    "documents",
    "families",
    "abstained",
    "covered_words",
    "total_words",
    "coverage",
    "false_negatives",
    "true_negatives",
    "precision",
    "unknown_documents",
    "human_documents",
    "positive_documents",
    "control_families",
    "positive_families",
    "false_positives",
    "true_positives",
    "fpr",
    "tpr",
    "family_fpr",
    "family_tpr",
    "fpr_upper95",
    "roc_auc",
    "average_precision",
    "target_fpr",
    "threshold",
    "target_supported",
    "independence",
)


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _array(value):
    return value if isinstance(value, (tuple, list)) else ()


def _values(source, keys, types=(int, float)):
    raw = _mapping(source)
    return {k: raw[k] for k in keys if k in raw and type(raw[k]) in types}


def _strings(raw):
    return [v for v in _array(raw) if isinstance(v, str)]


def _pairs(raw):
    return [
        p for p in _array(raw) if len(_array(p)) == 2 and all(type(v) in (int, float) for v in p)
    ]


def _metrics(source, *, test=False):
    if not source:
        return None
    data = _mapping(source)
    out = _values(data, _METRICS, (int, float, bool))
    for k in ("fpr_ci95", "tpr_ci95"):
        values = _pairs([data.get(k)])
        if values:
            out[k] = values[0]
    out["localization"] = _values(
        data.get("localization"),
        (
            "annotated_documents",
            "truth_words",
            "selected_words",
            "overlap_words",
            "precision",
            "recall",
            "iou",
        ),
    )
    out["warnings"] = _strings(data.get("warnings"))
    if test:
        if data.get("baseline"):
            out["baseline"] = _values(data["baseline"], _METRICS)
        groups = _mapping(data.get("subgroups"))
        out["subgroups"] = {
            k: {
                name: _values(m, _METRICS, (int, float, bool))
                for name, m in _mapping(groups.get(k)).items()
                if isinstance(name, str)
            }
            for k in ("intervention", "generator", "discipline", "institution", "label")
        }
    else:
        for k in ("roc", "pr"):
            out[k] = _pairs(data.get(k))
    return out


def _model(source):
    if not source:
        return None
    src = _mapping(source)
    return {
        **_values(src, ("threshold", "target_fpr")),
        "features": _strings(src.get("features")),
        "calibration": _metrics(src.get("calibration")),
        "sensitivity": [_values(row, _METRICS) for row in _array(src.get("sensitivity"))],
    }


def _reference(source):
    if not source:
        return None
    src = _mapping(source)
    features = _strings(src.get("features"))
    groups = []
    for row in _array(src.get("groups")):
        fields = _values(
            row, ("size", "chapter_type", "discipline", "opening"), (int, str, bool, type(None))
        )
        fields.update(_values(row, ("units", "families")))
        stats = _mapping(_mapping(row).get("stats"))
        fields["stats"] = {
            name: _values(stats[name], ("median", "mad", "q05", "q95"))
            for name in features
            if name in stats
        }
        groups.append(fields)
    return {
        **_values(src, ("family_count", "document_count", "min_families")),
        "features": features,
        "groups": groups,
        "paragraphs": [
            dict(
                **_values(
                    r,
                    ("size", "chapter_type", "discipline", "opening", "families", "units"),
                    (str, int, bool),
                ),
                medians={
                    k: _mapping(_mapping(r.get("stats")).get(k)).get("median")
                    for k in ("ppl", "top10_rate", "fast_detect_z100", "nll_smooth_std")
                    if type(_mapping(_mapping(r.get("stats")).get(k)).get("median")) in (int, float)
                },
            )
            for r in _array(src.get("paragraphs"))
            if isinstance(r, dict)
        ],
    }


def _counts(source, dimensions):
    return {
        "by_" + field: {
            str(name): count
            for name, count in _mapping(source.get("by_" + field)).items()
            if type(count) is int and count >= 0
        }
        for field in dimensions
    }


def _summary(data):
    inv = _mapping(data.get("inventory"))
    inventory = _values(inv, _COUNTS)
    inventory.update(_counts(inv, _GROUPS))
    discovery = _counts(
        _mapping(data.get("discovery")), ("year", "license", "source", "discipline", "institution")
    )
    scope = data.get("scope")
    return {
        **_values(data, ("dataset", "status", "backend"), (str,)),
        "scope": scope if scope in ("thesis", "benchmark", "demo") else "unknown",
        **_values(data, ("discovered",), (int,)),
        "warnings": _strings(data.get("warnings")),
        "inventory": inventory,
        "discovery": discovery if scope == "thesis" else {},
        "stress": [
            _values(v, ("percent", "pairs", "flagged", "words", "exposed", "selected", "overlap"))
            for v in _array(data.get("stress"))
        ],
        "reference": _reference(data.get("reference")),
        "contrasts": {
            name: _values(_mapping(data.get("contrasts"))[name], _METRICS)
            for name in ("boost", "bielik_nll", "bielik_signals", "gpt2_nll", "dual_nll")
            if name in _mapping(data.get("contrasts"))
        },
        "model": _model(data.get("model")),
        "evaluation": _metrics(data.get("evaluation"), test=True),
        "robustness": [
            _values(v, ("label", "passed", "detail"), (str, bool))
            for v in _array(data.get("robustness"))
        ],
    }


def render_report(data):
    """Render a standalone, read-only report from anonymised aggregate data."""
    payload = json.dumps(_summary(data), ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return _PAGE.replace("__PAYLOAD__", payload.replace("<", r"\u003c"), 1)


_PAGE = r"""<!doctype html>
<html lang="pl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Checker · Kalibracja naukowa</title>
<style>
:root{
 --paper:#f3f6f5;--surface:#fff;--line:#dce5e3;--ink:#172e38;--muted:#506671;
 --teal:#086760;--teal2:#298a82;--foam:#e2f2ef;--sea:#95ccc4;
 --amber:#905306;--honey:#cb8322;--cream:#fff5e0;--blue:#48678b;--sky:#e5edf5;
 --neutral:#eaf0ef;--pale:#f8faf9;
}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:14px/1.48 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
h1,h2,h3,p,ul{margin:0}
h1{font-size:clamp(25px,2.4vw,34px);line-height:1.13;letter-spacing:-.043em;font-weight:650}
h2{font-size:17px;line-height:1.28;letter-spacing:-.018em;font-weight:620}
h3{font-size:14px;line-height:1.35;font-weight:610}
small,.small{font-size:12px;line-height:1.55;color:var(--muted)}
.muted{color:var(--muted)}
b,strong{font-weight:620}
svg{display:block;max-width:100%}
[hidden]{display:none!important}
:focus-visible{outline:3px solid #337db3;outline-offset:3px}
button,input,select{font:inherit;color:inherit}
button,summary,select,input[type=range]{cursor:pointer}
button{border:0;background:transparent;padding:0}
select{max-width:100%;padding:8px 26px 8px 10px;background:var(--surface);border:1px solid #bacbc9;border-radius:7px;min-width:0;font-size:13px}
label{font-size:12px;font-weight:570;color:var(--muted);display:grid;gap:4px;min-width:0}
label select{color:var(--ink)}
.wrap{max-width:1460px;margin:0 auto;padding-inline:clamp(16px,3vw,48px)}
.row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.between{justify-content:space-between}
header{background:var(--surface);border-bottom:1px solid var(--line)}
header>.wrap{min-height:64px;padding-block:12px}
.brand{font-size:19px;font-weight:650;letter-spacing:-.037em;gap:9px}
.brand span{border-left:1px solid var(--line);margin-left:7px;padding-left:16px;letter-spacing:0;font-weight:530;font-size:14px;color:var(--muted)}
.chip{display:inline-flex;align-items:center;gap:7px;font-size:12px;font-weight:570;line-height:1.4;background:var(--foam);color:var(--teal);border-radius:6px;padding:5px 10px}
.chip.warn{color:var(--amber);background:var(--cream)}
.chip.aux{color:var(--blue);background:var(--sky)}
.chip i,.legend i{width:7px;height:7px;background:currentColor;border-radius:50%;display:inline-block}
.layout{display:grid;grid-template-columns:198px minmax(0,1fr);gap:clamp(18px,2vw,34px);padding-block:26px 40px}
aside{min-width:0}
.side{position:sticky;top:20px;display:grid;gap:22px}
nav{display:grid;gap:4px}
nav button{display:flex;align-items:center;text-align:left;gap:11px;padding:11px 12px;border-radius:9px;font-weight:520;color:var(--muted)}
nav button:hover,.filter button:hover{background:#e8efee}
nav button[aria-current=page]{background:#dcefeb;color:#075e57;font-weight:640}
nav svg{flex:none}
.source{display:grid;gap:8px;border-top:1px solid #d6dfdd;padding:18px 12px 0}
.source code{font:12px/1.55 ui-monospace,Menlo,monospace;color:#31515b;word-break:break-all}
.tag{font-size:11px;letter-spacing:.085em;text-transform:uppercase;font-weight:650;color:var(--muted)}
main{display:grid;gap:18px;min-width:0;align-content:start}
.lead{display:grid;gap:7px}
.lead p{color:var(--muted);max-width:74ch}
.card{background:var(--surface);border:1px solid var(--line);border-radius:14px;min-width:0;padding:20px}
.stack{display:grid;align-content:start;gap:14px;min-width:0}
.cols,.stats,.pair,.controls{display:grid;align-items:start;gap:16px;grid-template-columns:repeat(2,minmax(0,1fr))}
.cols{grid-template-columns:minmax(0,1.42fr) minmax(300px,1fr)}
.pair,.stats{align-items:stretch}
.controls{grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:10px}
.stats{grid-template-columns:repeat(auto-fit,minmax(min(185px,100%),1fr));gap:12px}
.stat{padding:16px 18px;display:flex;flex-direction:column;gap:6px}
.stat .key{font-size:13px;font-weight:560}
.stat strong{font-size:clamp(24px,2.45vw,35px);letter-spacing:-.047em;line-height:1.15}
.stat.accent{background:var(--teal);color:white;border-color:var(--teal)}
.stat.accent small{color:#d8f0ed}
.stat.focus{background:var(--cream);border-color:#ecd8b7}
.stat.focus strong{color:var(--amber)}
.notice,.empty{display:flex;align-items:start;gap:12px;background:var(--foam);color:#144f49;border-radius:10px;padding:14px 16px;font-size:13px}
.notice svg,.empty svg{flex:none;margin-top:1px}
.notice strong,.empty strong{display:block;margin-bottom:3px}
.notice.warn{background:var(--cream);color:#744910}
.notice.aux{background:var(--sky);color:#304f75}
.empty{background:var(--pale);color:var(--muted);border:1px dashed #c5d5d2;padding:20px}
.empty strong{color:var(--ink)}
.smallbtn{padding:8px 12px;border:1px solid #b9cfcc;border-radius:7px;color:var(--teal);font-weight:580;font-size:13px;background:var(--surface)}
.smallbtn:hover{border-color:var(--teal);background:var(--foam)}
.filter{display:inline-flex;gap:2px;background:var(--paper);padding:3px;border-radius:8px;max-width:100%;flex-wrap:wrap}
.filter button{padding:6px 11px;font-size:12px;border-radius:6px;color:var(--muted)}
.filter button[aria-pressed=true]{background:white;color:var(--teal);box-shadow:0 1px 3px #1c423321;font-weight:630}
.list{display:grid;min-width:0}
.line{display:flex;gap:13px;justify-content:space-between;align-items:baseline;color:var(--muted);font-size:13px;padding:9px 0;border-bottom:1px solid var(--neutral)}
.line:last-child{border-bottom:0}
.line b{color:var(--ink);flex:none}
.bars{display:grid;gap:14px}
.bar{display:grid;align-items:center;grid-template-columns:minmax(95px,1fr) minmax(55px,1.4fr) minmax(30px,auto);gap:13px;font-size:13px}
.bar strong{text-align:right}
.track{height:10px;overflow:hidden;background:var(--neutral);border-radius:3px}
.fill{display:block;background:var(--teal2);height:100%;border-radius:inherit}
.amber{color:var(--amber)}.blue{color:var(--blue)}.teal{color:var(--teal)}
.amber.fill{background:var(--honey)}.blue.fill{background:var(--blue)}
.legend{display:flex;gap:14px;align-items:center;flex-wrap:wrap;font-size:12px;color:var(--muted)}
.legend span{display:inline-flex;align-items:center;gap:6px}
.timeline{display:flex;height:178px;align-items:stretch;gap:4px;padding-top:8px}
.year{display:flex;flex:1;align-items:center;flex-direction:column;min-width:0;gap:3px;font-size:11px;position:relative}
.year .column{display:flex;align-items:end;justify-content:center;flex:1;width:100%;border-bottom:1px solid var(--line)}
.year .column i{display:block;width:58%;max-width:42px;border-radius:4px 4px 0 0;background:var(--teal2)}
.year:focus-within i,.year:hover i{background:var(--teal)}
.year small,.year strong{font-size:11px}
.scroll{overflow:auto;max-width:100%;scrollbar-color:#b7c8c5 var(--pale)}
table{width:100%;border-collapse:collapse;font-size:13px;text-align:right}
th,td{font-variant-numeric:tabular-nums;border-bottom:1px solid var(--neutral);padding:10px 9px;white-space:nowrap;vertical-align:middle}
th{text-align:right;color:var(--muted);font-size:12px;background:var(--pale);font-weight:570}
th:first-child,td:first-child{text-align:left;white-space:normal;min-width:118px}
tr:last-child td{border-bottom:none}
tbody tr:hover{background:var(--pale)}
td em{display:block;font-size:12px;color:var(--muted);font-style:normal}
.range{height:20px;position:relative;min-width:100px}
.range i{height:6px;background:var(--sea);border-radius:4px;display:block;position:absolute;top:7px}
.range b{height:16px;width:3px;border-radius:2px;display:block;position:absolute;top:2px;background:var(--teal)}
.chart{width:100%;height:auto;max-height:295px}
.chart text{font:12px -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;fill:var(--muted)}
.slider{display:grid;gap:6px}
input[type=range]{width:100%;margin:7px 0;accent-color:var(--teal)}
details summary{font-weight:600}
details[open] summary{margin-bottom:12px}
li{margin:5px 0}
ul{padding-left:20px}
footer a{color:var(--teal)}footer{padding-top:15px;border-top:1px solid var(--line);font-size:12px;color:var(--muted)}
@media(max-width:1130px){
.layout{grid-template-columns:1fr;padding-top:12px}
.side{position:static;gap:10px}
.source{border:0;padding:0 4px;display:flex;align-items:center;flex-wrap:wrap}
nav{grid-template-columns:repeat(6,1fr)}
nav button{justify-content:center;font-size:13px;gap:7px}
.source .extra{display:none}
}
@media(max-width:860px){
nav{grid-template-columns:repeat(3,1fr)}
.cols,.pair{grid-template-columns:1fr}
.stats{grid-template-columns:repeat(2,minmax(0,1fr))}
}
@media(max-width:580px){
header .brand{font-size:17px}header .brand span{display:none}
.brand svg{width:25px;height:25px}
header>.wrap{gap:7px;min-height:54px}
.wrap{padding-inline:13px}
nav{grid-template-columns:repeat(3,minmax(0,1fr));gap:2px}
nav button{flex-direction:column;gap:4px;font-size:12px;padding:8px 2px}
nav svg{width:17px;height:17px}
main,.layout{gap:14px}
.card{padding:15px}
.stat{padding:13px 12px}
.stat strong{font-size:23px}
.stats{gap:8px}
.bar{grid-template-columns:minmax(72px,1fr) minmax(55px,1fr) auto;gap:8px}
.notice,.empty{padding:12px}
.controls{grid-template-columns:1fr}
.line{flex-wrap:wrap;gap:5px 10px}
}
@media print{
nav,.filter,.smallbtn,.slider,.source .extra{display:none}
.layout{display:block}.side{position:static;margin-bottom:12px}.scroll{overflow:visible}
body{background:white;color:black}.card{break-inside:avoid}
*{print-color-adjust:exact}
}
</style>
</head>
<body>
<header><div class="wrap row between">
  <div class="brand row">
    <svg aria-hidden="true" width="29" height="29" viewBox="0 0 28 28">
      <rect width="28" height="28" rx="8" fill="#086760"/>
      <path d="M7 8h14M7 14h8M7 20h11" stroke="white" stroke-width="2.4"/>
      <path d="M17 14h4" stroke="#f3b84e" stroke-width="2.4"/>
    </svg>
    Checker <span>Kalibracja naukowa</span>
  </div>
  <div id="scope"></div>
</div></header>
<div class="layout wrap">
  <aside><div class="side"><nav id="nav" aria-label="Widok raportu"></nav><div class="source" id="source"></div></div></aside>
  <main>
    <div class="lead">
      <h1 id="title" tabindex="-1"></h1><p id="subtitle"></p>
    </div>
    <div id="notice"></div>
    <div id="body" class="stack"></div>
    <div id="warnings" hidden></div>
    <footer><p id="credit"></p>Raport lokalny · Wyniki wspierają ocenę narzędzia. Nie określają autorstwa ani procentu użycia AI.</footer>
  </main>
</div>
<noscript>Raport wymaga włączonej obsługi JavaScript.</noscript>
<script id="data" type="application/json">__PAYLOAD__</script>
<script>
"use strict";
const $=id=>document.getElementById(id);
const data=JSON.parse($('data').textContent);
const {inventory:inv, reference:ref, model, evaluation:test, scope}=data;
const cal=model?.calibration;
const ok=Number.isFinite;
const esc=x=>String(x??'').replace(/[<>"'&]/g,c=>({'<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;','&':'&amp;'}[c]));
const num=(n,places=0)=>ok(n)?n.toLocaleString('pl-PL',{maximumFractionDigits:places,useGrouping:true}):'—';
function pct(n,places=1){
  if(!ok(n)||n<0||n>1)return '—';
  if(n>0&&n<0.00001)return '<0,001%';
  if(n<1&&n>0.99999)return '>99,999%';
  return num(n*100,(n<.01 || n>.99)?3:places)+'%';
}
const clamp=v=>ok(v)?Math.max(0,Math.min(1,v))*100:0;
const interval=ci=>ci?.length===2?`${pct(ci[0])} – ${pct(ci[1])}`:'—';
const named=(map,key)=>Object.hasOwn(map,key)?map[key]:String(key??'—');
const words={
  human:'Teksty autorskie',historical:'Kontrole historyczne',machine:'Wygenerowane przez AI',
  mixed:'Teksty mieszane',unknown:'Nieustalone',development:'Rozwój',calibration:'Kalibracja',
  test:'Test wydzielony',unassigned:'Bez przydziału',approved:'Dopuszczone',pending:'Do weryfikacji',
  rejected:'Odrzucone',local_analysis:'Analiza lokalna',remote_inference:'Obliczenia zdalne',
  ai_transformation:'Przekształcenia z AI',redistribution:'Redystrybucja',
  generated:'Generowanie',unmodified:'Bez przekształcenia',engineering:'Nauki inżynieryjne',computer_science:'Informatyka',biotechnology:'Biotechnologia',
  life_sciences:'Nauki przyrodnicze',computing:'Informatyka',social:'Nauki społeczne',master:'Praca magisterska',pl:'Polski',
  chemistry:'Chemia',economics:'Ekonomia',humanities:'Nauki humanistyczne',law:'Prawo',
  social_sciences:'Nauki społeczne',other:'Pozostałe',none:'Brak',abstract:'Streszczenie',
  introduction:'Wprowadzenie',literature:'Przegląd literatury',aim:'Cel pracy',methods:'Metody',
  results:'Wyniki',discussion:'Dyskusja',conclusions:'Wnioski',
  H0:'H0 · Tekst źródłowy',H1:'H1 · Redakcja człowieka',A1:'A1 · Korekta językowa',
  A2:'A2 · Redakcja stylistyczna',A3:'A3 · Parafraza',A4:'A4 · Rozwinięcie notatek',
  A5:'A5 · Generowanie tekstu',A6:'A6 · Redakcja po AI',A7:'A7 · Tłumaczenie',
};
const labels={
  label:'Pochodzenie',partition:'Podział',discipline:'Dyscyplina',year:'Rocznik',
  institution:'Instytucja',license:'Licencja',source:'Źródło',intervention:'Interwencja',generator:'Generator',quality:'Weryfikacja',
  permission:'Uprawnienia',degree:'Rodzaj pracy',source_format:'Format źródłowy',language:'Język',
};
const iconPaths={
  corpus:'M4 5h16v6H4z M4 14h16v6H4z M8 8h1 M8 17h1',
  reference:'M3 19h18 M4 15h4V9H4z M10 15h4V4h-4z M16 15h4V7h-4z',
  changes:'M3 6h3c6 0 6 12 12 12h3 M18 15l3 3-3 3 M18 3l3 3-3 3 M3 18h3q2 0 4-3 M14 9q2-3 4-3h3',
  quality:'M3 4v16h18 M6 16l5-6 4 2 6-7',
  threshold:'M3 7h3 M11 7h10 M3 17h10 M18 17h3 M6 7a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0 M13 17a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0',
  stability:'M12 3l8 3v6q0 6-8 9-8-3-8-9V6z M8 12l3 3 5-6',
  info:'M12 3a9 9 0 1 0 .01 0 M12 11v5 M12 8h.01',
};
const icon=k=>`<svg width="20" height="20" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${iconPaths[k]}"/></svg>`;
const tag=(label,cls='')=>`<span class="chip ${cls}"><i></i>${esc(label)}</span>`;
const card=(title,html,desc='')=>`<section class="card stack"><div><h2>${esc(title)}</h2>${desc?`<small>${esc(desc)}</small>`:''}</div>${html}</section>`;
const stat=(key,value,note,cls='')=>`<div class="card stat ${cls}"><div class="key">${esc(key)}</div><strong>${esc(value)}</strong><small>${esc(note)}</small></div>`;
const statRow=(...entries)=>`<div class="stats">${entries.join('')}</div>`;
const line=(label,value)=>`<div class="line"><span>${esc(label)}</span><b>${esc(value)}</b></div>`;
const info=(title,text,cls='')=>`<div class="notice ${cls}">${icon('info')}<div><strong>${esc(title)}</strong>${esc(text)}</div></div>`;
const empty=(title,text)=>`<div class="empty">${icon('info')}<div><strong>${esc(title)}</strong>${esc(text)}</div></div>`;
const more=(title,body)=>`<details><summary>${esc(title)}</summary>${body}</details>`;
const table=(cols,rows,title)=>`<div class="scroll" tabindex="0" role="region" aria-label="${esc(title)}"><table>
  <thead><tr>${cols.map(c=>`<th scope="col">${esc(c)}</th>`).join('')}</tr></thead>
  <tbody>${rows.map(r=>`<tr>${r.map(c=>`<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
function picker(id,label,entries){
  return `<label>${esc(label)}<select id="${id}">${entries.map(([key,title])=>`<option value="${esc(key)}">${esc(title)}</option>`).join('')}</select></label>`;
}
const entries=o=>Object.entries(o||{});
function tally(category,counts=inv){
  return entries(counts['by_'+category]).sort(([a,x],[b,y])=>y-x||a.localeCompare(b,'pl'));
}
function bars(values,color='',base){
  const max=base||Math.max(1,...values.map(v=>v[1]));
  return `<div class="bars">${values.map(([k,n,display])=>`<div class="bar"><span>${esc(k)}</span>
    <div class="track" aria-hidden="true"><i class="fill ${color}" style="width:${clamp(n/max)}%"></i></div>
    <strong>${esc(display??num(n))}</strong></div>`).join('')}</div>`;
}
function distribution(category,color='',counts=inv,total=inv.documents){
  const values=tally(category,counts).map(([k,n])=>[named(words,k),n]);
  if(!values.length)return '<p class="muted">Brak zestawienia.</p>';
  return bars(values.slice(0,8),color,total)+(values.length>8?more('Pozostałe grupy · '+num(values.length-8),bars(values.slice(8),color,total)):'');
}
function timeline(counts=inv){
  const years=tally('year',counts).sort(([a],[b])=>a.localeCompare(b));
  if(!years.length)return '<p class="muted">Brak roczników.</p>';
  const max=Math.max(1,...years.map(([_,n])=>n));
  return `<div class="scroll" tabindex="0" role="region" aria-label="Liczba dokumentów według rocznika"><div class="timeline" style="min-width:${years.length*50}px">
   ${years.map(([k,n])=>`<div class="year"><strong>${num(n)}</strong><span class="column"><i style="height:${clamp(n/max)}%"></i></span><small>${esc(k)}</small></div>`).join('')}
   </div></div>`;
}

const modes={
  thesis:['Prace dyplomowe','', 'Korpus prac dyplomowych'],
  benchmark:['Zewnętrzny zbiór porównawczy','aux','Polskie teksty porównawcze'],
  demo:['Dane syntetyczne','warn','Próba techniczna'],
  unknown:['Nieokreślony zakres','warn','Zakres danych'],
};
const mode=modes[scope];
const isThesis=scope==='thesis';
if(scope==='benchmark'){
  $('credit').innerHTML='Śmigiel · Jakub Strebeyko, Alina Wróblewska, Piotr Przybyła (2026) · '+
    '<a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0</a> · '+
    'filtrowany podzbiór PLSC · <a href="https://zenodo.org/records/18919631" target="_blank" rel="noreferrer">źródło w Zenodo</a>.';
}
if(data.contrasts.gpt2_nll){
  $('credit').innerHTML+=' Drugi model · <a href="https://huggingface.co/radlab/polish-gpt2-small-v2" target="_blank" rel="noreferrer">radlab/polish-gpt2-small-v2</a> · CC BY 4.0.';
}
function topNotice(){
  const warning={
    demo:'Wyniki opisują wyłącznie działanie procedury na danych syntetycznych. Nie potwierdzają skuteczności detektora.',
    benchmark:'Wynik dotyczy innego gatunku tekstu. Rodziny oznaczają grupy techniczne, identyfikatory autorów są niedostępne. Wyniki nie potwierdzają skuteczności na pracach dyplomowych.',
    unknown:'Brak potwierdzonego zakresu zbioru. Wynik nie pozwala wnioskować o skuteczności.',
  }[scope];
  if(warning)return info(data.status||mode[2],warning,mode[1]);
  if(!test)return info(data.status||'Brak wyniku niezależnej walidacji','Do oceny skuteczności potrzeba odłożonych prac i progu ustalonego przed testem.','warn');
  if(test.independence!==true)return info(data.status||'Brak potwierdzenia niezależności','Częstości błędów opisują wyłącznie badany zbiór. Nie można przenosić ich na kolejne prace.','warn');
  return info(data.status||'Ocena na wydzielonych pracach','Wyniki dotyczą wyłącznie badanego zakresu, progu i wariantu modelu.');
}
function discovery(){
  if(!isThesis)return '';
  const options=['year','license','source','discipline','institution'].filter(k=>tally(k,data.discovery).length);
  if(!options.length)return '';
  return `<section class="card stack"><div class="row between">
    <div><h2>Metadane z repozytoriów</h2><small>Opisy bibliograficzne · ${num(data.discovered)} rekordów</small></div>
    ${picker('metadata-view','Przekrój',options.map(k=>[k,labels[k]]))}</div>
    <div class="stack" id="metadata"></div>
    <p class="small">Informacje o źródłach nie potwierdzają zgody na przetwarzanie treści. Opisów nie wliczamy do pomiarów kontrolnych.</p>
  </section>`;
}
function inventory(){
  const fieldOptions=['discipline','institution','year','label','quality','generator','degree','source_format','language'].filter(k=>tally(k).length);
  $('body').innerHTML=statRow(
    isThesis?stat('Metadane prac',num(data.discovered),'Liczba opisów bibliograficznych'):
      stat('Teksty w teście',num(test?.documents),'Z wydzielonej próby'),
    stat(isThesis?'Dokumenty w rejestrze':'Teksty w zbiorze',num(inv.documents),num(inv.words)+' słów łącznie','accent'),
    stat('Dopuszczone do badań',num(inv.approved),'Spośród zarejestrowanych tekstów'),
    stat('Rodziny dokumentów',num(inv.families),'Wspólne źródło łączy warianty')
  )+discovery()+`<div class="cols"><div class="stack">
    <section class="card stack"><div class="row between"><h2>Struktura zbioru</h2>
      ${fieldOptions.length?picker('inventory-view','Podział według',fieldOptions.map(k=>[k,labels[k]])):''}</div>
      <div id="breakdown" class="stack"></div>
      <p class="small">Liczby dotyczą rekordów w zbiorze. Kolejne wersje jednej pracy mogą mieć wspólne źródło.</p>
    </section>
    ${card('Podział badawczy',distribution('partition','blue')+
      '<p class="small">Dopasowanie, ustalenie progu i test wymagają osobnych grup. Teksty pochodne powinny pozostać w grupie źródłowej.</p>')}
   </div><div class="stack">
    ${card('Stan badania',`<div class="list">
      ${line('Kontrole w profilu odniesienia',num(ref?.document_count))}
      ${line('Teksty do ustalenia progu',num(cal?.documents))}
      ${line('Teksty w ocenie końcowej',num(test?.documents))}
      ${line('Kontrolne rodziny w teście',num(test?.control_families))}
     </div><button class="smallbtn" data-go="quality">Otwórz ocenę skuteczności →</button>`)}
    ${card('Uprawnienia',distribution('permission')+
      '<p class="small">Każdy rodzaj zgody liczymy osobno. Uprawnienia mogą się nakładać.</p>')}
    ${fieldOptions.length&&tally('label').length?card('Pochodzenie tekstów',distribution('label','blue')):''}
   </div></div>`;
  function refresh(){
    const category=$('inventory-view')?.value;
    $('breakdown').innerHTML=!category?empty('Brak podziału danych','Po rejestracji dokumentów pojawi się tu ich rozkład.'):
      category==='year'?timeline():distribution(category);
  }
  if($('metadata-view')){
    const update=()=>{
      const k=$('metadata-view').value;
      $('metadata').innerHTML=k==='year'?timeline(data.discovery):distribution(k,'blue',data.discovery,data.discovered);
    };
    $('metadata-view').onchange=update;
    update();
  }
  $('inventory-view')?.addEventListener('change',refresh);
  refresh();
}

const featureLabels={
 word_length_mean:'Średnia długość słowa',word_length_cv:'Zmienność długości słów',
 sentence_length_mean:'Średnia długość zdania',sentence_length_cv:'Zmienność długości zdań',
 lexical_diversity:'Różnorodność leksykalna',repeated_trigram_rate:'Powtórzenia trójek słów',
 comma_rate:'Przecinki na słowo',numeric_rate:'Udział słów z cyframi',measurement_rate:'Pomiary na słowo',
 citation_rate:'Cytowania na słowo',function_word_rate:'Udział słów funkcyjnych',
 nll_mean:'Średnia strata tokenów',token_loss_sd:'Rozrzut straty tokenów',tokens_per_word:'Tokeny na słowo',
};
function reference(){
  const groups=ref?.groups||[];
  $('body').innerHTML=statRow(
    stat('Teksty kontrolne',num(ref?.document_count),'Tylko część rozwojowa'),
    stat('Rodziny źródłowe',num(ref?.family_count),'Jedna mediana na rodzinę','accent'),
    stat('Grupy porównawcze',ref?num(groups.length):'—','Liczebności grup mogą się nakładać')
  );
  if(!groups.length||!ref.features.length){
    $('body').insertAdjacentHTML('beforeend',empty('Brak profilu o dostatecznym pokryciu',
      ok(ref?.min_families)?'Potrzeba co najmniej '+num(ref.min_families)+' rodzin kontrolnych w każdej porównywanej grupie.':
      'Profil powstaje z dokumentów kontrolnych o znanym pochodzeniu, przeznaczonych do rozwoju metody.'));
    return;
  }
  const sizes=[...new Set(groups.map(g=>String(g.size)))].sort((a,b)=>parseInt(a)-parseInt(b));
  const options=ref.features.map(name=>[name,named(featureLabels,name)]);
  const levels=['Rozmiar okna','Rodzaj rozdziału','Rozdział i dyscyplina','Rozdział, dyscyplina i pozycja'];
  function level(g){return g.opening!=null?3:g.discipline!=null?2:g.chapter_type!=null?1:0}
  const available=[...new Set(groups.map(level))].sort();
  $('body').insertAdjacentHTML('beforeend',card('Rozkład median rodzinnych',
    `<div class="controls">
    ${picker('feature','Cecha',options)}
    ${picker('level','Grupowanie',available.map(i=>[i,levels[i]]))}
    ${picker('window','Długość fragmentu',[['','Wszystkie długości'],...sizes.map(s=>[s,s+' słów'])])}
    </div><div class="stack" id="reference-table"></div>
    <p class="small">Jasne pasmo obejmuje percentyle 5–95. Ciemna kreska pokazuje medianę. MAD to mediana bezwzględnych odchyleń od mediany. Zakres empiryczny nie jest przedziałem ufności.</p>`,
    'Każda rodzina wnosi jedną wartość do danej grupy. Grupę tworzy co najmniej '+num(ref.min_families)+' rodzin.'));
  function redraw(){
    const feature=$('feature').value;
    const series=groups.filter(g=>level(g)===+$('level').value&&(!$('window').value||String(g.size)===$('window').value))
      .filter(g=>ok(g.stats[feature]?.median)).sort((a,b)=>parseInt(a.size)-parseInt(b.size));
    if(!series.length){
      $('reference-table').innerHTML=empty('Brak grupy dla tych ustawień','Zmień długość lub wybierz szersze grupowanie.');
      return;
    }
    const extents=series.flatMap(g=>[g.stats[feature].q05,g.stats[feature].q95]).filter(ok);
    const low=Math.min(...extents),high=Math.max(...extents);
    const position=x=>high===low?50:Math.min(99,clamp((x-low)/(high-low)));
    const rows=series.map(g=>{
      const s=g.stats[feature];
      const title=[g.chapter_type?named(words,g.chapter_type):'',g.discipline?named(words,g.discipline):'',
        g.opening===true?'Początek sekcji':g.opening===false?'Wewnątrz sekcji':''].filter(Boolean).join(' · ');
      const graph=ok(s.q05)&&ok(s.q95)?`<div aria-hidden="true" class="range">
         <i style="left:${position(s.q05)}%;width:${Math.max(.5,position(s.q95)-position(s.q05))}%"></i>
         <b style="left:${position(s.median)}%"></b></div>`:'—';
      return [`<b>${esc(g.size)} słów</b>${title?`<em>${esc(title)}</em>`:''}`,num(g.families),num(g.units),num(s.q05,4),graph,
        `<b>${num(s.median,4)}</b>`,num(s.q95,4),num(s.mad,4)];
    });
    $('reference-table').innerHTML=table(['Grupa','Rodziny','Okna','P05','Zakres','Mediana','P95','MAD'],rows,'Profil odniesienia');
  }
  for(const key of ['feature','level','window'])$(key).onchange=redraw;
  if(ref.features.includes('sentence_length_mean'))$('feature').value='sentence_length_mean';
  redraw();
  if(ref.paragraphs?.length){
    const vals=ref.paragraphs.map(r=>[
      esc(named(words,r.chapter_type))+' · '+esc(named(words,r.discipline))+' · '+esc(r.size)+(r.opening?' · początek':' · dalej'),
      num(r.families),num(r.units),num(r.medians.ppl,2),num(r.medians.top10_rate,2),num(r.medians.fast_detect_z100,3),num(r.medians.nll_smooth_std,3)
    ]);
    $('body').insertAdjacentHTML('beforeend',card('Całe akapity · pomiary Bielika',
       table(['Warstwa','Grupy','Akapity','PPL','Top-10 (%)','Krzywizna / 100','Rozrzut NLL'],vals,'Podsumowanie akapitów')+
       '<p class="small">Mediany po grupach kontrolnych. Top-10 i krzywiznę obliczamy dla całych akapitów. Nie dzielimy ich proporcjonalnie pomiędzy okna.</p>'));
  }
}
function subgroup(key){
  const values=entries(test?.subgroups?.[key]);
  if(!values.length)return empty('Brak podziału w próbie testowej','Grupy pojawią się po ocenie dokumentów z uzupełnionymi metadanymi.');
  const rows=values.map(([k,m])=>[esc(named(words,k)),num(m.documents),num(m.families),num(m.human_documents),
    num(m.positive_documents),esc(pct(m.fpr)),esc(pct(m.tpr))]);
  return table([labels[key],'Teksty','Rodziny','Kontrole','Z interwencją','FPR','Czułość'],rows,labels[key])+
    '<p class="small">Częstości liczymy na ocenionych tekstach. Kreska oznacza brak podstaw do obliczenia wskaźnika. Małe grupy dają niestabilne oszacowania.</p>';
}
function localization(){
  const a=test?.localization;
  if(!ok(a?.truth_words)||!a.truth_words)return empty('Brak oznaczonych zakresów interwencji',
      'Do oceny lokalizacji potrzebne są informacje o konkretnych słowach objętych interwencją.');
  return card('Zgodność lokalizacji w teście',
   `<div class="pair"><div class="list">
     ${line('Słowa objęte interwencją',num(a.truth_words))}
     ${line('Słowa wskazane do lektury',num(a.selected_words))}
     ${line('Część wspólna',num(a.overlap_words))}
   </div><div class="list">
     ${line('Precyzja lokalizacji',pct(a.precision))}
     ${line('Czułość lokalizacji',pct(a.recall))}
     ${line('Część wspólna / suma zbiorów',pct(a.iou))}
   </div></div><p class="small">Każde słowo w dokumencie liczymy raz. Jeśli etykieta dotyczy całego tekstu, wynik opisuje jego pokrycie. Ocena granic edycji wymaga dokładnych oznaczeń.</p>`,
   'Dokumenty z oznaczeniami · '+num(a.annotated_documents));
}
function stress(){
  const trials=data.stress.filter(t=>ok(t.percent)&&t.pairs>0&&ok(t.flagged));
  if(!trials.length)return '';
  const rate=(a,b)=>b>0?esc(pct(a/b)):'—';
  const values=trials.map(t=>[num(t.percent)+'% podmiany',t.flagged/t.pairs,pct(t.flagged/t.pairs)]);
  const rows=trials.map(t=>[
    num(t.percent)+'%',num(t.pairs),num(t.flagged),num(t.words),num(t.exposed),
    num(t.selected),num(t.overlap),rate(t.overlap,t.selected),rate(t.overlap,t.exposed)
  ]);
  return card('Kontrolowane podmiany tekstu',
    info('Eksperyment syntetyczny ze stałym progiem',
      'W każdej parze podmieniamy środkową część tekstu autorskiego fragmentem wygenerowanym o tej samej liczbie słów. To sztuczne połączenia. Nie odtwarzają faktycznej redakcji z AI.','aux')+
    '<h3>Odsetek tekstów ze wskazaniem</h3>'+bars(values,'blue',1)+
    table(['Podmiana','Pary','Wskazania','Słowa','Zamienione','Wybrane','Wspólne','Precyzja','Czułość'],rows,'Wyniki kontrolowanych podmian')+
    '<p class="small">Pierwsze trzy kolumny dotyczą wariantu i liczby par. Precyzję i czułość obliczamy dla słów. Wspólne słowa są jednocześnie podmienione i wskazane. Te same pary powtarzają się w kolejnych wariantach.</p>',
    'Wariant 0% pokazuje częstość wskazań bez podmiany. Każdy wariant ma ten sam ustalony próg.');
}
function changes(){
  const options=['intervention','generator','label'].filter(k=>entries(test?.subgroups?.[k]).length);
  $('body').innerHTML=stress()+`<div class="pair">${card('Rodzaj interwencji',distribution('intervention','blue'),'Teksty w rejestrze')}
   ${card('Generator',distribution('generator'),'Teksty w rejestrze')}</div>`+
   (options.length?card('Wyniki według grupy',picker('compare','Wymiar',options.map(k=>[k,labels[k]]))+'<div id="groups" class="stack"></div>'):
     empty('Brak wyników według interwencji','Zarejestrowane warianty można porównać dopiero po teście z ustalonym progiem.'))+
   localization()+card('Zakres interwencji',more('Słownik wariantów kontrolowanych',
      '<div class="list">'+['H0','H1','A1','A2','A3','A4','A5','A6','A7'].map(k=>line(k,words[k].split(' · ')[1])).join('')+'</div>')+
      '<p class="small">Etykieta opisuje wykonaną czynność. Korekta językowa i wygenerowanie akapitu to odmienne interwencje.</p>');
  if(options.length){
    $('compare').onchange=()=>$('groups').innerHTML=subgroup($('compare').value);
    $('compare').onchange();
  }
}
function confirmation(){
  if(!test||test.independence!==true||!isThesis||!ok(test.fpr_upper95)||!ok(test.target_fpr)){
    return info('Brak podstaw do potwierdzenia docelowego FPR',
      'Potrzebna jest wydzielona grupa niezależnych rodzin prac kontrolnych. Zero zaobserwowanych błędów w małej próbie nie gwarantuje niskiego FPR.','warn');
  }
  const supported=test.target_supported===true && test.fpr_upper95<=test.target_fpr;
  return info(supported?'Cel dla rodzin kontrolnych potwierdzony w tym teście':'Cel dla rodzin kontrolnych pozostaje niepotwierdzony',
      'Górna jednostronna granica 95% wynosi '+pct(test.fpr_upper95,3)+'. Cel badania wynosi '+pct(test.target_fpr,3)+'. Wniosek zależy od niezależności rodzin i kompletności pomiaru.',
      supported?'':'warn');
}
function quality(){
  if(!test){
    $('body').innerHTML=empty('Brak oceny na wydzielonych tekstach','Wybierz próg na zbiorze kalibracyjnym, a następnie zastosuj go bez zmian w zablokowanym zbiorze testowym.')+
      confirmation()+'<button class="smallbtn" data-go="threshold">Przejdź do kalibracji progu →</button>';
    return;
  }
  const independent=isThesis&&test.independence===true;
  const rateRow=(label,m)=>[esc(label),esc(pct(m.fpr)),esc(pct(m.tpr)),num(m.roc_auc,3),num(m.average_precision,3)];
  const sets=[rateRow('Model główny',test)];
  if(test.baseline)sets.push(rateRow(data.backend==='bielik'?'Bielik · NLL w oknach':'Zmienność długości zdań',test.baseline));
  const names={boost:'Drzewa wzmacniane',bielik_nll:'Bielik · NLL',bielik_signals:'Bielik · 4 sygnały',gpt2_nll:'Polski GPT-2 · NLL',dual_nll:'Oba modele · NLL'};
  for(const [key,m] of Object.entries(data.contrasts))sets.push(rateRow(names[key],m));
  $('body').innerHTML=statRow(
    stat('Teksty w teście',num(test.documents),num(test.families)+(isThesis?' rodzin źródłowych':' grup technicznych'),'accent'),
    stat('Fałszywe wskazania',pct(test.fpr),num(test.false_positives)+' z '+num(test.human_documents)+' kontroli','focus'),
    stat('Czułość',pct(test.tpr),num(test.true_positives)+' z '+num(test.positive_documents)+' tekstów z interwencją'),
    stat('Pokrycie słów',pct(test.coverage),num(test.covered_words)+' z '+num(test.total_words))
  )+confirmation()+`<div class="pair">
    ${card('Wynik na dokumentach',
      table(['Źródło','Wskazanie','Brak wskazania'],[['Kontrole',num(test.false_positives),num(test.true_negatives)],
        ['Interwencje',num(test.true_positives),num(test.false_negatives)]],'Macierz pomyłek')+
      `<div class="list">${line('Próg modelu',num(test.threshold,5))}${line('Precyzja wskazań',pct(test.precision))}
       ${line('Bez pomiaru',num(test.abstained))}${line('Bez ustalonej etykiety',num(test.unknown_documents))}</div>`,
       'Wskazanie wymaga co najmniej jednego okna powyżej ustalonego progu.')}
    ${card('Wynik na rodzinach',`<div class="list">
       ${line('Rodziny kontrolne',num(test.control_families))}
       ${line('Rodziny z fałszywym wskazaniem',pct(test.family_fpr))}
       ${independent?line('Przedział ufności 95%',interval(test.fpr_ci95)):''}
       ${line('Rodziny z interwencjami',num(test.positive_families))}
       ${line('Czułość na poziomie rodzin',pct(test.family_tpr))}
       ${independent?line('Przedział ufności 95%',interval(test.tpr_ci95)):''}
      </div><p class="small">Fałszywe wskazanie w dowolnej kontroli obciąża całą rodzinę. Trafienie wymaga wykrycia wszystkich wariantów z interwencją w rodzinie.</p>`)}
  </div>`+card('Porównanie metod',table(['Wariant','FPR','Czułość','ROC AUC','Średnia precyzja'],sets,'Porównanie metod')+
    `<p class="small">FPR to odsetek kontroli błędnie wskazanych do lektury. Czułość określa odsetek wykrytych interwencji wśród oznaczonych tekstów.
    ROC AUC i średnia precyzja opisują uporządkowanie wyników. Nie są prawdopodobieństwem autorstwa.${test.baseline?' Wariant z jedną cechą używa zmienności długości zdań lub straty tokenów zależnie od dostępnych pomiarów.':''}</p>`);
}

function curve(key){
  const roc=key==='roc';
  const title=roc?'Krzywa ROC':'Precyzja i czułość';
  const x=roc?'Fałszywe wskazania':'Czułość',y=roc?'Czułość':'Precyzja';
  const points=(cal?.[key]||[]).filter(pair=>pair.every(v=>v>=0&&v<=1));
  if(!points.length)return empty(title,'Do wyznaczenia krzywej potrzebne są obie grupy w zbiorze kalibracyjnym.');
  const xy=([u,v])=>`${46+298*u},${196-169*v}`;
  const titles=['0','25','50','75','100'];
  const grid=titles.map((t,i)=>`<path d="M46 ${196-169*i/4}H344M${46+298*i/4} 27V196" stroke="#e1e9e7"/>
   <text x="39" y="${200-169*i/4}" text-anchor="end">${t}%</text>
   <text x="${46+298*i/4}" y="215" text-anchor="middle">${t}%</text>`).join('');
  return card(title,`<svg role="img" class="chart" viewBox="0 0 370 245" aria-label="${esc(y)} w zależności od osi ${esc(x)}">
    ${grid}<text x="46" y="15">${esc(y)}</text><text x="195" y="238" text-anchor="middle">${esc(x)}</text>
    ${roc?'<path d="M46 196L344 27" stroke="#9eacb3" stroke-dasharray="4 4"/>':''}
    <polyline fill="none" stroke="#117e73" stroke-width="2.8" stroke-linejoin="round" points="${points.map(xy).join(' ')}"/>
    <g id="dot-${key}"></g></svg>`,
    'Kalibracja · '+(roc?'AUC '+num(cal.roc_auc,3):'średnia precyzja '+num(cal.average_precision,3)));
}
function threshold(){
  const cuts=(model?.sensitivity||[]).filter(c=>ok(c.threshold)&&ok(c.target_fpr));
  if(!cal||!cuts.length){
    $('body').innerHTML=empty('Brak pomiarów do symulacji','Symulator wymaga wyników z wydzielonej próby kalibracyjnej. Wyniki testowe nie służą do strojenia progu.');
    return;
  }
  const index=Math.max(0,cuts.findIndex(c=>c.target_fpr===model.target_fpr));
  $('body').innerHTML=card('Badanie wrażliwości',
    `<div class="row between"><p id="choice"></p><button id="reset" class="smallbtn">Przywróć ustawienie modelu</button></div>
    <div class="slider"><label for="cut">Docelowy odsetek fałszywych wskazań w rodzinach kontrolnych</label>
      <input type="range" min="0" max="${cuts.length-1}" step="1" value="${index}" id="cut">
      <div class="row between small"><span>${esc(pct(cuts[0].target_fpr))}</span><span>${esc(pct(cuts.at(-1).target_fpr))}</span></div>
    </div><div id="sim" aria-live="polite"></div>
    <p class="small">Przesunięcie suwaka zmienia wyłącznie podgląd próby kalibracyjnej. Próg zapisany w modelu i wynik testu pozostają bez zmian. Przy małej próbie kilka wartości celu może dać ten sam próg.</p>`,
    'Zbiór kalibracyjny · '+num(cal.documents)+' tekstów · '+num(cal.control_families)+' rodzin kontrolnych')+
    `<div class="pair">${curve('roc')}${curve('pr')}</div>`+
    card('Punkty pracy na próbie kalibracyjnej',
      table(['Cel dla rodzin','Próg','FPR rodzin','FPR tekstów','Czułość tekstów'],
        cuts.map(c=>[esc(pct(c.target_fpr)),num(c.threshold,5),esc(pct(c.family_fpr)),esc(pct(c.fpr)),esc(pct(c.tpr))]),'Punkty pracy')+
      '<p class="small">Linie na wykresach łączą dostępne punkty. Bursztynowy znacznik pokazuje wybrany wariant, jeśli obie współrzędne można obliczyć.</p>');
  function simulate(){
    const c=cuts[+$('cut').value];
    $('cut').setAttribute('aria-valuetext',pct(c.target_fpr));
    $('choice').textContent='Cel '+pct(c.target_fpr)+' · próg '+num(c.threshold,5);
    $('sim').innerHTML=statRow(stat('FPR dla rodzin',pct(c.family_fpr),'Odsetek rodzin z błędem','focus'),
      stat('FPR dla tekstów',pct(c.fpr),num(c.false_positives)+' z '+num(c.human_documents)+' kontroli'),
      stat('Czułość dla tekstów',pct(c.tpr),num(c.true_positives)+' z '+num(c.positive_documents)+' tekstów','accent'));
    const precision=c.true_positives+c.false_positives>0?c.true_positives/(c.true_positives+c.false_positives):null;
    for(const [key,x,y] of [['roc',c.fpr,c.tpr],['pr',c.tpr,precision]]){
      const dot=$('dot-'+key);
      if(dot)dot.innerHTML=ok(x)&&ok(y)?`<circle cx="${46+298*x}" cy="${196-169*y}" r="5.5" stroke="white" fill="#b27015" stroke-width="2"/>`:'';
    }
  }
  $('cut').oninput=simulate;
  $('reset').onclick=()=>{$('cut').value=index;simulate()};
  simulate();
}
function stability(){
  const checks=data.robustness;
  const dimensions=['discipline','institution','generator'].filter(k=>entries(test?.subgroups?.[k]).length);
  $('body').innerHTML=(checks.length?card('Kontrole techniczne',
    `<div class="stack">${checks.map(v=>`<div><div class="row between"><h3>${esc(v.label)}</h3>
      ${tag(v.passed===true?'Zaliczono':v.passed===false?'Wymaga uwagi':'Brak danych',v.passed===true?'':'warn')}</div>
      <p class="small">${esc(v.detail)}</p></div>`).join('')}</div>`,
    'Weryfikacja procedury jest oddzielna od oceny trafności.')
    :empty('Brak wyników kontroli technicznych','Weryfikacja powinna obejmować powtórzenie analizy, zmiany układu i rozłączność próbek.'))+
    (dimensions.length?card('Wyniki w podgrupach',
       picker('dimension','Grupowanie wyników testowych',dimensions.map(k=>[k,labels[k]]))+'<div class="stack" id="strata"></div>'+
       '<p class="small">Różnice między grupami wymagają interpretacji z uwzględnieniem liczebności. Sam podział nie potwierdza testu na nieznanej wcześniej uczelni czy generatorze.</p>'):
       empty('Brak oceny przenoszenia wyników','Do porównań potrzeba opisanych podgrup w próbie testowej.'))+
    confirmation();
  if(dimensions.length){
    $('dimension').onchange=()=>$('strata').innerHTML=subgroup($('dimension').value);
    $('dimension').onchange();
  }
}
const pages=[
 ['corpus','Korpus',mode[2],'Zakres źródeł i gotowość materiału do badań.',inventory],
 ['reference','Odniesienie','Profil tekstów kontrolnych','Porównuj długość i położenie fragmentów o podobnej funkcji w dokumencie.',reference],
 ['changes','Interwencje','Zakres interwencji','Zobacz, które rodzaje redakcji uwzględniono i jak dokładnie model lokalizuje zmienione słowa.',changes],
 ['quality','Walidacja','Wyniki testu','Tylko odłożone teksty i próg ustalony przed oceną.',quality],
 ['threshold','Próg','Symulator progu','Sprawdź zależność między czułością a częstością fałszywych wskazań na danych kalibracyjnych.',threshold],
 ['stability','Odporność','Odporność i ograniczenia','Sprawdź wyniki kontroli technicznych i zakres, do którego można odnosić obserwacje.',stability],
];
$('nav').innerHTML=pages.map(([id,label])=>`<button data-go="${id}">${icon(id)}${esc(label)}</button>`).join('');
$('scope').innerHTML=tag(mode[0],mode[1]);
$('source').innerHTML=`<div class="tag">Zbiór</div><code>${esc(data.dataset||'—')}</code>
  <div class="small">${esc(named({local:'Cechy tekstowe',bielik:'Cechy tekstowe i Bielik'},data.backend))}</div>
  <div class="small extra">Dane zbiorcze · Tryb offline</div>`;
$('notice').innerHTML=topNotice();
function show(id,focus){
  const page=pages.find(p=>p[0]===id)||pages[0];
  const [key,,title,description,render]=page;
  for(const button of $('nav').querySelectorAll('button')){
    if(button.dataset.go===key)button.setAttribute('aria-current','page');
    else button.removeAttribute('aria-current');
  }
  $('title').textContent=title;
  $('subtitle').textContent=description;
  render();
  const warnings=[...new Set([...data.warnings,...(key==='threshold'?cal?.warnings||[]:
    ['quality','changes','stability'].includes(key)?test?.warnings||[]:[])])];
  $('warnings').hidden=warnings.length===0;
  $('warnings').innerHTML=warnings.length?card('Ograniczenia i uwagi','<ul>'+warnings.map(w=>`<li>${esc(w)}</li>`).join('')+'</ul>'):'';
  if(focus){
    $('title').focus({preventScroll:true});
    window.scrollTo(0,0);
  }
}
document.addEventListener('click',event=>{
  const button=event.target.closest('button[data-go]');
  if(button)show(button.dataset.go,true);
});
show('corpus',false);
</script>
</body></html>"""
