"""Noninteractive document analysis. JSON stdout is reserved for agent results."""
import argparse
import contextlib
import json
import os
import sys
from pathlib import Path

from . import cache, engine, history, report


def check(args, root):
    source = args.file
    suffix = source.suffix.lower()
    if suffix not in engine.INPUT_SUFFIXES or args.min_words < 1:
        raise ValueError("Wymagany DOCX lub Markdown oraz min-words >= 1")
    raw = source.read_bytes()
    sections, rows, info = engine.extract_document(raw, suffix, args.min_words)
    summary = dict(source=source.name, sections=len(sections), records=len(rows),
                   eligible=sum(not p["excluded"] and not p["short_paragraph"] for p in rows),
                   warnings=info["warnings"])
    if args.preview:
        return summary
    if not summary["eligible"]:
        raise ValueError("Brak akapitów do oceny. Sprawdź --preview i --min-words.")
    threshold = engine.parse_ppl_threshold(args.threshold)
    meta = cache.measure(root, sections, rows, args.context, 'NF4', args.min_words, args.refresh)
    meta["source_sha256"] = cache.digest(raw)
    analysis = engine.assemble(sections, rows, info, meta, args.context,
                               args.min_words, suffix, source.name)
    full = engine.make_export(analysis, "full", threshold)
    aggregate = engine.make_export(analysis, "aggregate", threshold)
    directory = history.save(root, full, report.render_report(full), aggregate)
    metrics = directory / "aggregate.json"
    keys = ("run_id", "total_words", "scored_words", "model_revision", "model_ran",
            "computed_groups", "cached_groups", "mixed_runtime", "gpu")
    return dict(summary, **{k:full["meta"].get(k) for k in keys},
                report=str(directory / "report.html"), metrics=str(metrics))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="jsa")
    commands = parser.add_subparsers(dest='command', required=True)
    c = commands.add_parser("check", help="DOCX/Markdown → Colab T4 → lokalny HTML i JSON")
    c.add_argument("file", type=Path)
    c.add_argument("--preview", action="store_true", help="tylko lokalna ekstrakcja")
    c.add_argument("--refresh", action="store_true", help="oblicz ponownie z pominięciem cache")
    c.add_argument("--context", choices=["sekcja","akapit"], default="sekcja")
    c.add_argument("--min-words", type=int, default=45)
    c.add_argument("--threshold", default="", help="własny próg przeglądu PPL; nie oznacza wykrycia AI")
    commands.add_parser("history", help="lokalna historia pomiarów")
    d = commands.add_parser("diff", help="porównaj dwa identyfikatory z historii")
    d.add_argument("before")
    d.add_argument("after")
    for sub in commands.choices.values():
        sub.add_argument("--json", action="store_true", help="jeden dokument JSON na stdout")
    args = parser.parse_args(argv)
    mask = os.umask(0o077)
    try:
        root = Path(os.environ.get("JSA_HOME", "~/.local/share/jsa")).expanduser().resolve()
        with contextlib.redirect_stdout(sys.stderr):
            if args.command == "check":
                if not args.preview:
                    root.mkdir(parents=True, exist_ok=True, mode=0o700)
                result = check(args, root)
            elif args.command == "diff":
                result = history.diff(root, args.before, args.after)
            else:
                result = history.history(root)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=None if args.json else 2))
        return 0
    except Exception as exc:
        error = dict(error=type(exc).__name__, message=str(exc))
        if args.json:
            print(json.dumps(error, ensure_ascii=False))
        else:
            print(f"jsa: {exc}", file=sys.stderr)
        return 1
    finally:
        os.umask(mask)
