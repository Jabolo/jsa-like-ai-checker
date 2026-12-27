"""Private, local snapshots and ordered comparisons of measured paragraphs."""
from difflib import SequenceMatcher
from itertools import zip_longest
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from html import escape

from .review import with_review

_METRICS = ("ppl", "top10_rate", "fast_detect_z", "fast_detect_z100")
_CONFIG = (
    "schema_version", "analyst_release", "model_id", "model_revision", "tokenizer",
    "tokenizer_revision", "precision", "max_tokens", "stride", "min_scored_tokens",
    "context_mode", "min_words", "runtime", "gpu", "reference_ids",
)


def _path(root, run_id):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}", run_id):
        raise ValueError(f"Niepoprawny identyfikator analizy: {run_id!r}")
    path = root / "runs" / run_id
    if path.is_symlink():
        raise ValueError("Katalog analizy nie może być dowiązaniem")
    return path


def _summary(export, path):
    meta = export["meta"]
    total, scored = meta["total_words"], meta["scored_words"]
    if meta.get('schema_version') == 4:
        return {**{k:meta[k] for k in ('run_id','analysis_at','source_file','model_revision',
                                        'precision','context_mode','analyst_release')},
                **export['summary'], 'series_count': None,
                'coverage_pct': 100 * scored / total if total else None,
                'selected_share_pct': 100 * export['summary']['selected_words'] / scored if scored else None,
                'report': str(path / 'report.html')}
    reviewed = with_review(export)
    selected = [p for p in reviewed['paragraphs'] if p.get('review_series') is not None]
    words = sum(p.get('word_count', 0) for p in selected)
    return {
        **{k: meta.get(k) for k in (
            "run_id", "analysis_at", "source_file", "total_words", "scored_words",
            "model_revision", "precision", "context_mode",
        )},
        "coverage_pct": 100 * scored / total if total else None,
        "scored_paragraphs": sum(bool(p["neural"]) for p in export["paragraphs"]),
        "series_count": len({p['review_series'] for p in selected}),
        "selected_words": words,
        "selected_share_pct": 100 * words / scored if scored else None,
        "report": str(path / "report.html"),
    }


def save(root: Path, export: dict, html: str, aggregate=None) -> Path:
    """Publish a complete run atomically. The full export contains private text."""
    path = _path(root, export["meta"]["run_id"])
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if path.exists():
        raise FileExistsError(path)
    with TemporaryDirectory(dir=path.parent, prefix=".pending-") as tmp:
        for name, obj in (("full", export), ("summary", _summary(export, path))):
            with (Path(tmp) / f"{name}.json").open("w", encoding="utf-8") as file:
                json.dump(obj, file, ensure_ascii=False, allow_nan=False)
        if aggregate is not None:
            (Path(tmp) / "aggregate.json").write_text(json.dumps(aggregate, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        (Path(tmp) / "report.html").write_text(html, encoding="utf-8")
        Path(tmp).rename(path)
    return path


def history(root: Path) -> list[dict]:
    summaries = []
    for path in (root / "runs").glob("*/summary.json"):
        if path.parent.name.startswith(".") or path.parent.is_symlink():
            continue
        row = json.loads(path.read_text(encoding="utf-8"))
        review_keys = ('series_count', 'selected_words', 'selected_share_pct')
        missing = [key for key in review_keys if key not in row]
        if missing:
            try:
                full = json.loads((path.parent / 'full.json').read_text(encoding='utf-8'))
                enriched = _summary(full, path.parent)
            except (OSError, ValueError, UnicodeError, KeyError, TypeError):
                enriched = {}
            for key in missing:
                row[key] = enriched.get(key)
        row["report"] = str(path.parent / "report.html")
        summaries.append((row["analysis_at"], path.stat().st_mtime_ns, row))
    summaries.sort(key=lambda t: t[:2], reverse=True)
    return [t[2] for t in summaries]


def _pairs(old, new):
    # Anchor unchanged paragraphs by text, not their ordinal (which shifts on insertion).
    matcher = SequenceMatcher(None, [p["text"] for p in old], [p["text"] for p in new],
                              autojunk=False)
    for tag, i, j, k, l in matcher.get_opcodes():
        left, right = old[i:j], new[k:l]
        if tag == "replace" and len(left) * len(right) <= 250_000:
            # Align edits mixed with insertions using shared words, preserving order.
            words = [set(p["text"].casefold().split()) for p in left + right]
            m, n = len(left), len(right)
            scores = [[0.0] * (n + 1) for _ in range(m + 1)]
            for a in range(m - 1, -1, -1):
                for b in range(n - 1, -1, -1):
                    x, y = words[a], words[m+b]
                    similarity = len(x & y) / max(1, len(x | y))
                    weight = similarity if similarity >= 0.15 else 0.0
                    scores[a][b] = max(scores[a+1][b], scores[a][b+1],
                                       scores[a+1][b+1] + weight)
            a = b = 0
            while a < m and b < n:
                if scores[a][b] == scores[a+1][b]:
                    yield left[a], None
                    a += 1
                elif scores[a][b] == scores[a][b+1]:
                    yield None, right[b]
                    b += 1
                else:
                    yield left[a], right[b]
                    a += 1
                    b += 1
            left, right = left[a:], right[b:]
        yield from zip_longest(left, right)


def _delta(new, old):
    return new - old if new is not None and old is not None else None


def diff(root: Path, before: str, after: str) -> dict:
    """Deltas are after minus before. Top-10 and coverage use percentage points."""
    paths = [_path(root, run_id) for run_id in (before, after)]
    old, new = [json.loads((p / 'full.json').read_text(encoding='utf-8')) for p in paths]
    is_v2 = [item['meta'].get('schema_version') == 4 for item in (old,new)]
    if any(is_v2) and not all(is_v2):
        raise ValueError('Różne reguły wyboru. Użyj v2 --baseline ID_V1 dla tego samego pliku.')
    if not any(is_v2):
        old, new = with_review(old), with_review(new)
    a, b = _summary(old, paths[0]), _summary(new, paths[1])
    changes = {key: [old["meta"].get(key), new["meta"].get(key)] for key in _CONFIG
               if old["meta"].get(key) != new["meta"].get(key)}
    warnings = []
    if old['meta'].get('input_format') != new['meta'].get('input_format'):
        warnings.append('Zmieniono format pliku wejściowego; ekstrakcja i dopasowanie akapitów mogą się różnić.')
    if any(item["meta"].get("mixed_runtime") for item in (old, new)):
        warnings.append("Połączono pomiary z różnych wersji bibliotek.")
    if changes:
        warnings.append("Różne ustawienia pomiaru: " + ", ".join(changes))
    if not (a["scored_paragraphs"] and b["scored_paragraphs"]):
        warnings.append("Brak pomiarów w co najmniej jednej analizie.")
    counts = dict.fromkeys(("added", "removed", "changed", "unchanged"), 0)
    rows = []
    review_counts = dict.fromkeys(('gained', 'lost', 'retained', 'unselected'), 0)
    measured = [[p for p in data["paragraphs"] if p["neural"]] for data in (old, new)]
    for left, right in _pairs(*measured):
        if left is None:
            status = "added"
        elif right is None:
            status = "removed"
        else:
            status = "unchanged" if left["text"] == right["text"] else "changed"
        counts[status] += 1
        old_selected = bool(left and (left.get('review_series') is not None or left.get('selected_words')))
        new_selected = bool(right and (right.get('review_series') is not None or right.get('selected_words')))
        review_change = ('retained' if old_selected and new_selected else
                         'lost' if old_selected else 'gained' if new_selected else 'unselected')
        review_counts[review_change] += 1
        x, y = [{k: p["neural"].get(k) for k in _METRICS} if p else None
                for p in (left, right)]
        rows.append({
            "status": status, "before_id": left and left["id"], "after_id": right and right["id"],
            "before": x, "after": y,
            "review_change": review_change,
            "before_series": left.get('review_series') if left else None,
            "after_series": right.get('review_series') if right else None,
            "delta": {k: _delta(y[k], x[k]) for k in _METRICS} if x and y else None,
        })
    return {
        "before": a, "after": b, "coverage_delta_pp": _delta(b["coverage_pct"], a["coverage_pct"]),
        "comparable": not warnings, "config_changes": changes, "warnings": warnings,
        "scope": "scored_paragraphs", "counts": counts, "paragraphs": rows,
        "review_counts": review_counts,
        "series": [_series(item) for item in (old, new)],
    }


def _series(export):
    titles = {s['id']: s.get('title', '') for s in export.get('sections', [])}
    result = {}
    for p in export['paragraphs']:
        number = p.get('review_series')
        if number is not None:
            item = result.setdefault(number, {'id': number, 'section_id': p.get('section_id'),
                                               'title': titles.get(p.get('section_id'), ''),
                                               'paragraphs': 0})
            item['paragraphs'] += 1
    return list(result.values())


def render_diff(data):
    """Render a self-contained Polish comparison without embedding source text."""
    esc = lambda value: escape(str(value), quote=True)
    labels = {'gained': 'nowo wskazane', 'lost': 'już niewskazane',
              'retained': 'nadal wskazane', 'unselected': 'niewskazane'}
    statuses = {'added': 'tylko w analizie po', 'removed': 'tylko w analizie przed',
                'changed': 'różny odczyt tekstu', 'unchanged': 'bez zmian tekstu'}
    def number(value, suffix=''):
        return '—' if value is None else f'{value:.1f}'.replace('.', ',') + suffix

    parts = ['<!doctype html><html lang="pl"><head><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width, initial-scale=1">',
             """<title>Porównanie analiz</title><style>
             *{box-sizing:border-box}body{margin:0;background:#0f1117;color:#e6e9ef;
             font:16px/1.5 system-ui,sans-serif}main{max-width:70rem;margin:auto;padding:2rem 1rem}
             h1,h2,h3{line-height:1.2}h1{font-size:1.8rem}h2{margin-top:2rem;font-size:1.3rem}
             p{overflow-wrap:anywhere}.muted{color:#9aa3b2}.grid{display:grid;
             grid-template-columns:repeat(2,minmax(0,1fr));gap:1rem}.card,details,.notice{
             background:#171a23;border:1px solid #2a3040;border-radius:10px;padding:1rem}
             .card h3{margin:0 0 .4rem}.run{font-size:.8rem;color:#9aa3b2;overflow-wrap:anywhere}
             dl{display:grid;grid-template-columns:1fr auto;gap:.45rem;margin:1rem 0 0}
             dt{color:#c4cbd7}dd{margin:0;font-weight:600;text-align:right}ul{padding-left:1.3rem}
             .counts{display:flex;flex-wrap:wrap;gap:.75rem}.count{background:#1f2430;
             border:1px solid #2a3040;border-radius:8px;padding:.7rem 1rem;flex:1;min-width:9rem}
             .count strong{display:block;font-size:1.5rem}.notice{margin-top:1rem;border-color:#8d763f}
             summary{cursor:pointer;font-weight:600}.scroll{overflow-x:auto}table{border-collapse:collapse;
             width:100%;margin-top:1rem;font-size:.9rem}td,th{border-bottom:1px solid #2a3040;
             padding:.6rem;text-align:left;vertical-align:top}th{color:#c4cbd7}
             @media(max-width:600px){main{padding:1rem}.grid{grid-template-columns:1fr}}
             </style></head><body><main><h1>Porównanie analiz</h1>""",
             '<p class="muted">Serie wskazują fragmenty do przeglądu, nie stanowią oceny autorstwa.</p>',
             '<div class="grid">']
    for label, item in (('Przed', data['before']), ('Po', data['after'])):
        parts.extend([f'<section class="card"><h3>{label}: {esc(item.get("source_file") or "Nieznany plik")}</h3>',
                      f'<div class="run">Identyfikator analizy: {esc(item.get("run_id") or "—")}</div><dl>',
                      f'<dt>Ocenione akapity</dt><dd>{esc(item["scored_paragraphs"])}</dd>',
                      f'<dt>Pokrycie słów po wykluczeniach</dt><dd>{esc(number(item["coverage_pct"], "%"))}</dd>',
                      f'<dt>Serie</dt><dd>{esc(item["series_count"] if item["series_count"] is not None else "—")}</dd>',
                      f'<dt>Słowa wskazane do przeglądu</dt><dd>{esc(item["selected_words"])}</dd>',
                      f'<dt>Udział w ocenionych słowach</dt><dd>{esc(number(item["selected_share_pct"], "%"))}</dd>',
                      '</dl></section>'])
    parts.append('</div>')
    if data['warnings']:
        parts.append('<div class="notice"><strong>Ostrzeżenia</strong><ul>' + ''.join(f'<li>{esc(w)}</li>' for w in data['warnings']) + '</ul></div>')
    parts.append('<h2>Zmiany wskazań do przeglądu</h2><div class="counts">')
    for key in ('retained', 'lost', 'gained'):
        parts.append(f'<div class="count"><strong>{esc(data["review_counts"][key])}</strong>{esc(labels[key])}</div>')
    parts.append('</div><p class="muted">Liczby dotyczą dopasowanych ocenionych akapitów. Dopasowanie tekstu, zwłaszcza między różnymi formatami, jest przybliżone.</p>')
    parts.append('<h2>Serie</h2><div class="grid">')
    for label, series in zip(('Przed', 'Po'), data['series']):
        parts.append(f'<section class="card"><h3>{label}</h3><ul>')
        parts.extend(f"<li>Seria {esc(s['id'])}: {esc(s['title'])} (sekcja {esc(s['section_id'])}, akapity: {esc(s['paragraphs'])})</li>" for s in series)
        parts.append('</ul></section>' if series else '<li>Brak serii</li></ul></section>')
    counts = data["counts"]
    parts.append('</div><h2>Zgodność odczytu</h2>')
    parts.append(f'<p>Identyczny tekst ma {counts["unchanged"]} par akapitów. '
                 f'W {counts["changed"]} parach tekst różni się po odczycie. '
                 f'Bez dopasowania w pierwszym pliku pozostało {counts["removed"]} akapitów, '
                 f'w drugim {counts["added"]}.</p>')
    parts.append('<p class="muted">Różnica może wynikać z formatowania lub podziału tekstu. '
                 'Nawet identyczny akapit może mieć inny wynik, jeśli zmienił się kontekst sekcji.</p>')
    parts.append('<h2>Szczegóły</h2><details><summary>Porównanie akapitów</summary><div class="scroll"><table><thead><tr><th>Akapit przed</th><th>Akapit po</th><th>Status tekstu</th><th>Wskazanie</th><th>Seria przed → po</th></tr></thead><tbody>')
    # Show review decisions first, preserving document order within each group.
    for row in sorted(data['paragraphs'], key=lambda r: r['review_change'] == 'unselected'):
        parts.append(f"<tr><td>{esc(row['before_id'] if row['before_id'] is not None else '—')}</td><td>{esc(row['after_id'] if row['after_id'] is not None else '—')}</td><td>{esc(statuses[row['status']])}</td><td>{esc(labels[row['review_change']])}</td><td>{esc(row['before_series'] if row['before_series'] is not None else '—')} → {esc(row['after_series'] if row['after_series'] is not None else '—')}</td></tr>")
    return ''.join(parts) + '</tbody></table></div></details></main></body></html>'
