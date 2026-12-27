"""CLI surface. Keep statistical and accelerator dependencies lazy for v1/v2."""

import argparse
from pathlib import Path
import tempfile

from . import registry as reg


def _cmd(subs, verb, help_text, handler):
    p = subs.add_parser(verb, help=help_text)
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    p.set_defaults(handler=handler)
    return p


def _dataset(p, *, backend=True, required=True):
    p.add_argument("--dataset", required=required)
    if backend:
        p.add_argument("--backend", choices=("local", "bielik"), default="local")


def _arms(p):
    p.add_argument(
        "--arm",
        type=arm,
        action="append",
        required=True,
        metavar="ZBIÓR:METODA",
        help="zamrożony zbiór i metoda local lub bielik, opcja wielokrotna",
    )


def arm(text):
    name, _, backend = text.partition(":")
    if not reg.CODE.fullmatch(name) or backend not in ("local", "bielik"):
        raise argparse.ArgumentTypeError("Oczekiwano nazwa:local albo nazwa:bielik.")
    return name, backend


def evaluate_results(args, root):
    from . import results31

    return results31.evaluate_file(args, root)


def v4_action(args, root):
    from . import v4
    return v4.run(args, root)


def register(commands):
    v4 = commands.add_parser("v4", allow_abbrev=False, help="Analiza SI z kontekstem krótkich akapitów")
    v4.add_argument("file", type=Path)
    v4.add_argument("--reuse-v2", type=Path, required=True)
    v4.add_argument("--priorities-from", required=True)
    v4.add_argument("--output", type=Path, required=True)
    v4.add_argument("--confirm-t4", metavar="PLAN")
    v4.add_argument("--measure-only", action="store_true")
    v4.add_argument("--include-text", action="store_true")
    v4.set_defaults(handler=v4_action)

    bench = commands.add_parser("results31", help="Porównaj kolejki na opisanych rozdziałach Wyniki")
    bench.add_argument("file", type=Path)
    bench.set_defaults(handler=evaluate_results)
    from . import benchmark, discovery, interventions

    corpus = commands.add_parser("corpus", help="Rejestr badawczy, zgody i pomiary")
    c = corpus.add_subparsers(dest="action", required=True)
    discovery.register(c)
    benchmark.register(c)
    interventions.register(c)
    p = _cmd(c, "import", "Spis albo import na podstawie manifestu", corpus_action)
    p.add_argument("folder", type=Path)
    p.add_argument("--manifest", type=Path)
    p.add_argument("--template", type=Path)
    p.add_argument("--dry-run", action="store_true")
    p = _cmd(c, "prepare", "Odczytaj i sklasyfikuj nowe dokumenty lokalnie", corpus_action)
    p.add_argument("--id", dest="ids", action="append", default=[])
    p = _cmd(c, "audit", "Uprawnienia, jakość, duplikaty i stan przeglądu", corpus_action)
    p.add_argument("--scope", choices=reg.SCOPES, default="thesis")
    p.add_argument("--details", action="store_true")
    p = _cmd(
        c, "review", "Sprawdź odczyt i potwierdź dopuszczenie w granicach zgody", corpus_action
    )
    p.add_argument("--id", required=True)
    p.add_argument("--prepared-sha")
    p.add_argument("--evidence")
    p.add_argument("--confirm-privacy", action="store_true")
    p.add_argument("--private-preview", type=Path, help="prywatny podgląd tekstu i wyłączeń")
    p = _cmd(c, "withdraw", "Zablokuj rekord i jego pochodne w rejestrze", corpus_action)
    p.add_argument("--id", required=True)
    p.add_argument("--confirm-withdrawal", action="store_true", required=True)
    p = _cmd(c, "split", "Zamroź grupy autorów i rodzin prac", corpus_action)
    _dataset(p, backend=False)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--id", dest="ids", action="append")
    p.add_argument(
        "--holdout",
        action="append",
        default=[],
        help="kod uczelni, dyscypliny, roku albo generatora",
    )
    p.add_argument("--development-only", action="store_true")
    p = _cmd(c, "assemble", "Zamroź lokalną próbę abstraktów Śmigiel", corpus_action)
    _dataset(p, backend=False)
    p.add_argument("--paired", action="store_true")
    p.add_argument("--seed", type=int, default=42)
    p = _cmd(c, "score", "Zapisz pomiary liczbowe bez tekstu", corpus_action)
    _dataset(p)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--role", choices=reg.SPLITS, action="append")
    p.add_argument("--reuse-v2", metavar="ID=FULL.JSON", action="append", default=[])
    p.add_argument("--remote", action="store_true", help="zezwól na Colab dla zatwierdzonych prac")
    p.add_argument("--batch-size", type=int, default=4)
    p.add_argument("--max-words", type=int, default=60000)
    p.add_argument("--max-batches", type=int, default=1)
    p = _cmd(c, "pilot", "Oddzielny protokół T4 dla maskowanych abstraktów", corpus_action)
    _dataset(p, backend=False)
    p.add_argument("--source", required=True, help="nazwa zamrożonej głównej próby Śmigiel")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--freeze", action="store_true", help="zapisz lokalną próbę")
    g.add_argument("--plan", action="store_true", help="sprawdź plan sesji i lokalne punkty zapisu")
    g.add_argument(
        "--confirm-transfer-sha", help="zezwól na pojedynczą sesję T4 dla potwierdzonej sumy"
    )
    p = _cmd(c, "second", "Opcjonalny drugi model do próby maskowanej", corpus_action)
    p.add_argument("--model-path", type=Path, required=True)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--fetch", action="store_true", help="pobierz przypięte wagi i tokenizer")
    g.add_argument("--dataset", help="zmierz lokalnie maskowane abstrakty")
    cal = commands.add_parser("calibrate", help="Rozkłady referencyjne i zamknięta ocena")
    a = cal.add_subparsers(dest="action", required=True)
    for action, help_text in (
        ("reference", "Profil ludzkich kontroli ze zbioru rozwojowego"),
        ("fit", "Ustal regułę i zamroź próg na próbie kalibracyjnej"),
        ("evaluate", "Zastosuj zamrożony protokół do testu"),
        ("report", "Zbuduj prywatny pulpit HTML"),
        ("reserve", "Zarejestruj metody przed otwarciem wspólnych prób testowych"),
        ("run", "Odtwórz badanie z lokalnych danych i zapisanych pomiarów"),
    ):
        p = _cmd(a, action, help_text, calibrate_action)
        if action in ("reserve", "run"):
            _arms(p)
        else:
            _dataset(p, required=action != "report")
        if action in ("fit", "run"):
            p.add_argument("--target-fpr", type=float, default=0.01)
            p.add_argument(
                "--compare", action="store_true", help="dodaj regułę drzew i porównania pilota"
            )
            p.add_argument(
                "--with-second",
                action="store_true",
                help="dodaj wcześniej zmierzony drugi model w pilocie",
            )
        if action in ("report", "run"):
            p.add_argument("--output", type=Path, required=action == "run")
        if action == "run":
            p.add_argument(
                "--execute",
                action="store_true",
                help="wykonaj cały plan łącznie z zamkniętym testem",
            )
            p.add_argument("--case", type=Path, help="opcjonalna praca do oddzielnego raportu v3")
            p.add_argument("--case-dataset")
            p.add_argument("--case-previous", type=Path)
            p.add_argument(
                "--case-priorities-from",
                metavar="PILOT",
                help="oceniona próba czterech sygnałów do raportu v3",
            )
            p.add_argument("--case-v1", type=Path)
            p.add_argument("--case-discipline")
            p.add_argument("--case-author-id")
            p.add_argument("--case-family-id")
    p = commands.add_parser(
        "v3", allow_abbrev=False, help="Lokalny raport indywidualny z kontrolą zakresu walidacji"
    )
    p.add_argument("--technical", action="store_true", help="v3.1 · profil pomiarów i budżet lektury")
    p.set_defaults(handler=read_action)
    _dataset(p)
    p.add_argument("file", type=Path)
    p.add_argument("--reuse-v2", type=Path)
    p.add_argument("--baseline-v1", type=Path)
    p.add_argument(
        "--priorities-from",
        metavar="PILOT",
        help="porównaj v2 z czterema sygnałami z ocenionej próby Śmigiel",
    )
    p.add_argument(
        "--include-text",
        action="store_true",
        help="umieść wybrane akapity w prywatnym HTML z priorytetami",
    )
    p.add_argument("--discipline")
    p.add_argument("--author-id")
    p.add_argument("--family-id")
    p.add_argument("--output", required=True, type=Path)


def _mapping(pairs):
    reuse = {}
    for pair in pairs:
        key, _, path = pair.partition("=")
        if not path or reg.code(key) in reuse:
            raise ValueError("Oczekiwano unikatowych par ID=FULL.JSON.")
        reuse[key] = Path(path)
    return reuse


def _review(args, root):
    marking = args.confirm_privacy or args.evidence is not None or args.prepared_sha is not None
    if marking and (not args.confirm_privacy or args.private_preview):
        raise ValueError(
            "Podgląd i zatwierdzenie to oddzielne czynności. Użyj --confirm-privacy przy zatwierdzeniu."
        )
    with reg.database(root, write=bool(marking or args.private_preview)) as db:
        if marking:
            return reg.approve(db, args.id, args.prepared_sha, args.evidence)
        doc = reg.get(db, args.id, full=True)
        result = reg.review_item(doc)
        result.update(
            discipline_guess=doc.get("discipline_guess"),
            language_guess=doc.get("language_guess"),
            warnings=doc.get("info", {}).get("warnings", []),
        )
        if args.private_preview:
            content = dict(
                sections=doc["sections"],
                paragraphs=doc["paragraphs"],
                info=doc["info"],
                experiment_trace=doc.get("experiment_trace"),
            )
            result["private_preview"] = reg.publish(args.private_preview, content)
        return result


def corpus_action(args, root):
    from . import cohort

    if args.action == "import":
        return reg.ingest(
            root, args.folder, args.manifest, dry_run=args.dry_run, template=args.template
        )
    if args.action == "prepare":
        return reg.prepare_pending(root, args.ids)
    if args.action == "audit":
        return cohort.audit(root, args.scope, detailed=args.details)
    if args.action == "review":
        return _review(args, root)
    if args.action == "withdraw":
        with reg.database(root, write=True) as db:
            return reg.withdraw(db, args.id)
    if args.action == "split":
        return cohort.split(args, root)
    if args.action == "assemble":
        from . import auxiliary

        return auxiliary.prepare_split(root, args.dataset, paired=args.paired, seed=args.seed)
    if args.action == "pilot":
        from . import pilot

        if args.plan or args.confirm_transfer_sha is not None:
            return pilot.execute(
                root, args.dataset, args.source, confirm_sha=args.confirm_transfer_sha
            )
        return pilot.stage(root, args.dataset, args.source, freeze=args.freeze)
    if args.action == "second":
        if args.fetch:
            from . import second

            second.fetch(args.model_path)
            return dict(downloaded=True, signature=second.signature())
        from . import trial

        return trial.auxiliary_measure(root, args.dataset, args.model_path)
    if args.action == "score":
        from . import measurements

        return measurements.measure(
            root,
            args.dataset,
            backend=args.backend,
            dry_run=args.dry_run,
            roles=args.role or reg.SPLITS,
            reuse=_mapping(args.reuse_v2),
            remote=args.remote,
            batch_size=args.batch_size,
            max_words=args.max_words,
            max_batches=args.max_batches,
        )
    raise ValueError("Nieznana czynność.")


def calibrate_action(args, root):
    from . import experiment as exp, trial

    if args.action == "reserve":
        return trial.reserve(root, args.arm)
    if args.action == "run":
        from . import workflow

        case = None
        if any(
            (
                args.case,
                args.case_dataset,
                args.case_previous,
                args.case_priorities_from,
                args.case_discipline,
                args.case_v1,
                args.case_author_id,
                args.case_family_id,
            )
        ):
            if not args.case or not args.case_dataset:
                raise ValueError("Wymagane --case oraz --case-dataset.")
            case = dict(
                name=args.case_dataset,
                backend="bielik" if args.case_previous else "local",
                source=args.case,
                previous=args.case_previous,
                priorities_from=args.case_priorities_from,
                discipline=args.case_discipline,
                legacy=args.case_v1,
                author=args.case_author_id,
                family=args.case_family_id,
            )
        return workflow.run(
            root,
            args.arm,
            args.output,
            execute=args.execute,
            compare=args.compare,
            case=case,
            with_second=args.with_second,
            target_fpr=args.target_fpr,
        )
    if args.action == "reference":
        return exp.reference(root, args.dataset, args.backend)
    if args.action == "fit":
        result = exp.fit(root, args.dataset, args.backend, args.target_fpr)
        if args.compare or args.with_second:
            result["comparisons"] = trial.fit(
                root, args.dataset, args.backend, with_second=args.with_second
            )
        return result
    if args.action == "evaluate":
        return exp.evaluate(root, args.dataset, args.backend)
    if args.action == "report":
        if not args.output:
            base = reg.private(root / "reports")
            folder = Path(tempfile.mkdtemp(prefix="report-", dir=base))
            args.output = folder / "index.html"
        return exp.report(root, args.dataset, args.backend, args.output)
    raise ValueError("Nieznana czynność.")


def read_action(args, root):
    from . import reader

    return reader.run(
        root,
        args.dataset,
        args.backend,
        args.file,
        args.output,
        previous=args.reuse_v2,
        discipline=args.discipline,
        author=args.author_id,
        family=args.family_id,
        legacy=args.baseline_v1,
        priorities_from=args.priorities_from,
        technical=args.technical,
        include_text=args.include_text,
    )
