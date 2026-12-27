"""Plan private, paired edits. Commit a complete batch only after revalidating its source."""

import argparse
import json
from pathlib import Path

from ..parser import WORD_RE
from . import cohort, registry as reg, variants
from .prepare import _guesses

_VERSION = "interventions-1"
_FREEZE = "predeclare-variants"
_EXECUTE = "generate-variants"
_KEYS = {
    "intervention",
    "percent",
    "placement",
    "seed",
    "generator",
    "revision",
    "provider",
    "responses",
    "inputs",
}


def register(subparsers):
    parser = subparsers.add_parser("variants", help="Kontrolowane podmiany na zamrożonym zbiorze")
    parser.add_argument("--plan", type=Path, required=True, help="Prywatny plan YAML")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true", help="Wykonaj i zapisz po weryfikacji")
    mode.add_argument("--dry-run", action="store_true", help="Tylko sprawdź plan (domyślnie)")
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--freeze-recipe", action="store_true", help="Zarejestruj protokół przed podziałem"
    )
    action.add_argument(
        "--export-prompts", action="store_true", help="Prywatny eksport z części rozwojowej"
    )
    parser.add_argument(
        "--ollama-offline", action="store_true", help="Potwierdzam lokalny serwer bez chmury"
    )
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    parser.set_defaults(handler=handler)


def _mapping(pairs):
    out = {}
    for key, value in pairs:
        if not isinstance(key, str) or key in out:
            raise ValueError("Powtórzony lub nieprawidłowy klucz danych.")
        out[key] = value
    return out


def _read(path, *, recipe=False):
    try:
        import yaml
    except ImportError:
        raise RuntimeError("Brak PyYAML. Odśwież zależności pakietu jsa-checker.") from None

    class _Loader(yaml.SafeLoader):
        def compose_node(self, parent, index):
            if self.check_event(yaml.AliasEvent):
                raise ValueError("Aliasy YAML są wyłączone.")
            return super().compose_node(parent, index)

        def construct_mapping(self, node, deep=False):
            return _mapping(self.construct_pairs(node, deep))

    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_size > (1_000_000 if recipe else reg.MAX_FILE)
    ):
        raise ValueError("Brak zwykłego pliku lub przekroczenie limitu rozmiaru.")
    try:
        text = path.read_text(encoding="utf-8-sig")
        obj = (
            yaml.load(text, Loader=_Loader)
            if recipe
            else json.loads(text, object_pairs_hook=_mapping)
        )
    except (ValueError, TypeError, yaml.YAMLError, RecursionError):
        # PyYAML includes excerpts of the source file in diagnostic messages.
        raise ValueError("Niepoprawny plan lub zasób. Sprawdź typy i powtórzone klucze.") from None
    if not isinstance(obj, dict):
        raise ValueError("Wymagana mapa danych.")
    return obj


def _attachment(base, name):
    if not isinstance(name, str):
        raise ValueError("Wymagana względna ścieżka do JSON.")
    part = Path(name)
    if (
        part.is_absolute()
        or ".." in part.parts
        or part.suffix.lower() != ".json"
        or not (base / part).resolve().is_relative_to(base)
    ):
        raise ValueError("Załącznik JSON musi pozostać w katalogu planu.")
    return _read(base / part)


def _recipe(path):
    data = _read(path, recipe=True)
    if (
        set(data) != {"dataset", "base_id", "variants"}
        or not isinstance(data["variants"], list)
        or not data["variants"]
    ):
        raise ValueError("Wymagany plan z dataset, base_id i niepustą listą variants.")
    reg.code(data["dataset"])
    reg.code(data["base_id"])
    for item in data["variants"]:
        if (
            not isinstance(item, dict)
            or set(item) - _KEYS
            or not {"intervention", "percent"} <= item.keys()
        ):
            raise ValueError("Niepełny wariant lub nieznane pole wariantu.")
        item.setdefault("placement", "contiguous")
        item.setdefault("seed", 42)
        if item["intervention"] == "H0":
            item.setdefault("provider", "control")
            item.setdefault("generator", "control")
            item.setdefault("revision", variants.PROTOCOL)
            if item["provider"] != "control" or "responses" in item or "inputs" in item:
                raise ValueError("H0 musi pozostać bez zmian.")
        else:
            item.setdefault("provider", "supplied")
            if item["provider"] not in ("supplied", "ollama"):
                raise ValueError("Wymagane odpowiedzi z pliku lub lokalny model.")
        if item["provider"] == "ollama" and (
            "responses" in item or item["intervention"] in ("H1", "A6")
        ):
            raise ValueError("Niedozwolony sposób wykonania wariantu.")
        if any(
            not isinstance(item.get(k), str) or not item[k].strip() or len(item[k]) > 256
            for k in ("generator", "revision", "intervention", "placement")
        ):
            raise ValueError("Podaj generator, wersję, interwencję i rozmieszczenie.")
        if item["provider"] != "ollama":
            reg.code(item["generator"])
    return data


def _proof(db, key, action):
    row = db.execute(
        "SELECT proof FROM audit WHERE id=? AND action=? LIMIT 1", (key, action)
    ).fetchone()
    return row[0] if row else None


def _links(record):
    return {
        reg.digest([k, record[k].casefold()])
        for k in ("id", "family_id", "author_id", "sha256", "normalized_sha256")
    }


def _assignments(db, scope):
    for saved, sha in db.execute("SELECT manifest,sha FROM datasets"):
        if reg.digest(saved) != sha:
            raise ValueError("Uszkodzony podział dokumentów.")
        dataset = json.loads(saved)
        if dataset["scope"] == scope:
            yield from dataset["items"]


def _source(db, recipe, freeze):
    key, name = recipe["base_id"], recipe["dataset"]
    original = reg.get(db, key)
    if original.get("parent_id"):
        raise ValueError("Wybierz pierwotne źródło, nie pochodną eksperymentu.")
    if (
        not reg.permits(db, original, "ai_transformation")
        or original["quality"] != "approved"
        or original["privacy"] != "cleared"
        or any(
            original["permissions"].get(k) is not True
            for k in ("local_analysis", "ai_transformation")
        )
    ):
        raise PermissionError("Brak zgody na transformację lub brak zatwierdzonego odczytu.")
    if freeze:
        if db.execute("SELECT 1 FROM datasets WHERE name=?", (name,)).fetchone():
            raise ValueError("Protokół rejestruje się przed utworzeniem zbioru.")
        if cohort.assigned(db, original["id"]):
            raise ValueError("Źródło lub jego rodzina mają już ustalony przydział.")
        return original, None
    manifest, records = cohort.load(db, name)
    match = next((m for m in records if m["id"] == key), None)
    if not match:
        raise ValueError("Źródło nie należy do wskazanego zbioru.")
    if match["partition"] != "development":
        locked = {t[0] for t in db.execute("SELECT population FROM evaluations")}
        if locked.intersection(cohort.effective_links(manifest)):
            raise PermissionError("Test tej populacji został już otwarty.")
    return original, match["partition"]


def _prepare(db, args, recipe, *, root=None):
    original, partition = _source(db, recipe, args.freeze_recipe)
    # A second dataset name must not create another shot at a held-out source.
    lock = reg.digest([_FREEZE, original["scope"], original["id"]])
    registered = _proof(db, lock, _FREEZE)
    frozen = args.freeze_recipe or partition != "development" or bool(registered)
    if frozen and not args.freeze_recipe and not registered:
        raise PermissionError("Część kalibracyjna lub testowa wymaga protokołu sprzed podziału.")
    if args.export_prompts and partition != "development":
        raise PermissionError("Eksport treści jest dostępny wyłącznie w części rozwojowej.")
    doc = reg.get(db, original["id"], full=True)
    # A masked pre-split copy validates feasibility. Never store this provisional role.
    doc["partition"] = partition or "development"
    actions = []
    proof = dict(
        version=_VERSION,
        protocol=variants.PROTOCOL,
        implementation_sha=reg.digest(Path(variants.__file__).read_bytes()),
        dataset=recipe["dataset"],
        base_id=original["id"],
        source=reg.digest(original),
        conditions=[],
    )
    folder = args.plan.resolve().parent
    seen = set()
    for spec in recipe["variants"]:
        config = {k: spec[k] for k in ("intervention", "percent", "placement", "seed")}
        proposal = variants.plan(doc, **config)
        identity = {k: spec[k] for k in ("generator", "revision")}
        method = spec["provider"]
        fingerprint = reg.digest([config, identity, method])
        if fingerprint in seen:
            raise ValueError("Podwójna definicja tej samej próby.")
        seen.add(fingerprint)
        inputs = _attachment(folder, spec["inputs"]) if "inputs" in spec else None
        payload = _attachment(folder, spec["responses"]) if "responses" in spec else None
        condition = dict(
            **config,
            **identity,
            provider=method,
            inputs=reg.digest(inputs),
            responses=reg.digest(payload),
            # Protect the selection independently of the as-yet unknown role.
            segments_sha=reg.digest(proposal["segments"]),
        )
        proof["conditions"].append(condition)
        transform = None
        if method == "supplied":
            if payload is not None:
                # A pre-split response file is committed by hash before roles exist.
                if args.freeze_recipe and "plan_id" in payload:
                    raise ValueError("Przed podziałem podaj tylko replacements.")
                if frozen and "plan_id" not in payload:
                    payload = dict(payload, plan_id=proposal["plan_id"])
                if set(payload) != {"plan_id", "replacements"}:
                    raise ValueError("Oczekiwano plan_id i replacements w pliku podmian.")
                transform = variants.supplied(proposal, payload)
                if any(
                    not isinstance(text, str)
                    or not WORD_RE.search(text)
                    or "\x00" in text
                    or len(text) > variants.MAX_CHARS
                    for text in payload["replacements"].values()
                ):
                    raise ValueError("Nieprawidłowy tekst podmiany.")
            elif args.execute and not args.export_prompts:
                raise ValueError("Podaj plik responses dla każdego wariantu z podmianami.")
        elif method == "ollama":
            if args.execute and not args.export_prompts:

                def recheck():
                    # Each segment is a separate disclosure, even over loopback.
                    with reg.database(root) as live:
                        current, role = _source(live, recipe, False)
                        if current != original or role != partition:
                            raise PermissionError("Zmiana warunków przed generowaniem fragmentu.")

                transform = variants.ollama(
                    doc,
                    proposal,
                    **identity,
                    offline_confirmed=args.ollama_offline,
                    inputs=inputs,
                    before_generate=recheck,
                )
        if inputs is not None or (args.execute and spec["intervention"] in ("A4", "A5", "A6")):
            variants.prompt_requests(doc, proposal, inputs=inputs)
        actions.append((proposal, identity, transform, inputs))
    if frozen and registered and registered != reg.digest(proof):
        raise PermissionError("Warunki lub podmiany różnią się od protokołu sprzed podziału.")
    if frozen and _proof(db, lock, _EXECUTE):
        raise ValueError("Zarejestrowany eksperyment już wykonano.")
    return doc, actions, proof, lock


def _reject_cross_partition(db, records):
    """Match exact links even after withdrawal and screen active near-copies once per batch."""
    scope = records[0]["scope"]
    partition = records[0]["partition"]
    ids, links = set(), set()
    for ref in _assignments(db, scope):
        if ref["partition"] != partition:
            ids.add(ref["id"])
            links.update(ref["links"])
    opposite = []
    for row in reg.all_meta(db, scope):
        if row.get("prepared_sha") and (
            row["id"] in ids or row.get("partition") not in (None, partition)
        ):
            links.update(_links(row))
            # Pending records have not yet cleared the read gate.
            if row["privacy"] == "cleared" and row["quality"] == "approved":
                opposite.append(row)
    if any(links.intersection(_links(record)) for record in records):
        raise ValueError("Pochodna koliduje z inną częścią zbioru.")
    if not opposite:
        return
    sketches = {m["id"]: cohort.fingerprint(reg.get(db, m["id"], full=True)) for m in opposite}
    sketches.update({m["id"]: cohort.fingerprint(m) for m in records})
    new_ids = {m["id"] for m in records}
    _, near = cohort.groups(opposite + records, sketches)
    if any((left in new_ids) != (right in new_ids) for left, right, _ in near):
        raise ValueError("Pochodna jest niemal kopią tekstu z innej części zbioru.")


def _save(db, doc, derivative, proof, condition):
    trace = derivative["provenance"]
    trace.update(
        recipe_sha=reg.digest(proof),
        condition=condition,
        dataset=proof["dataset"],
        source_prepared_sha=doc["prepared_sha"],
    )
    # The registry uses pseudonymous codes for generator families.
    generator = derivative["generator"]
    if not reg.CODE.fullmatch(generator):
        generator = "model-" + reg.digest(generator)[:20]
    metadata = reg._metadata(
        dict(
            **{
                k: v
                for k, v in derivative.items()
                if k
                not in (
                    "provenance",
                    "permissions",
                    "development_only",
                    "generator",
                    "source",
                    "license",
                )
            },
            generator=generator,
            source="variant:" + doc["id"],
            license=doc["license"],
            provenance="trace:" + reg.digest(trace),
            development_only=doc["partition"] == "development",
            permissions={"local_analysis": True},
        ),
        scope=doc["scope"],
    )
    prepared = {
        k: derivative[k]
        for k in (
            "sections",
            "paragraphs",
            "word_count",
            "normalized_sha256",
            "changed_spans",
            "quality_flags",
            "pii_counts",
        )
    }
    text = "\n".join(p["text"] for p in prepared["paragraphs"] if not p["excluded"])
    titles = "\n".join(s["title"] for s in prepared["sections"] if s["id"] != "sec_0")
    language, discipline = _guesses(text, titles)
    prepared.update(
        experiment_trace=trace,
        info=dict(format="variant", warnings=doc.get("info", {}).get("warnings", [])),
        language_guess=language,
        discipline_guess=discipline,
    )
    flags = set(prepared["quality_flags"])
    flags.update(
        set(doc.get("quality_flags", [])) & {"no_headings", "partial_pdf", "extraction_warnings"}
    )
    if prepared["word_count"] < 300:
        flags.add("short_document")
    if language != "pl":
        flags.add("language_uncertain" if language == "unknown" else "non_polish")
    prepared["quality_flags"] = sorted(flags)
    reg.insert(db, metadata)
    reg.attach(db, metadata, prepared)
    return reg.review_item(metadata)


def handler(args, root):
    recipe = _recipe(args.plan)
    with reg.database(root) as db:
        doc, actions, proof, lock = _prepare(db, args, recipe, root=root)
    result = dict(
        dataset=recipe["dataset"],
        base_id=doc["id"],
        dry_run=not args.execute,
        partition=None if args.freeze_recipe else doc["partition"],
        recipe_sha=reg.digest(proof),
        plans=[
            dict(
                plan_id=p["plan_id"] if not args.freeze_recipe else None,
                intervention=p["intervention"],
                treated_source_words=p["treated_source_words"],
                segments=[s["id"] for s in p["segments"]],
            )
            for p, _, _, _ in actions
        ],
    )
    if not args.execute:
        return result
    if args.freeze_recipe:
        with reg.database(root, write=True) as db:
            if _prepare(db, args, _recipe(args.plan))[2] != proof:
                raise ValueError("Zmiana warunków rejestracji.")
            if not _proof(db, lock, _FREEZE):
                reg.log(db, lock, _FREEZE, proof)
        return dict(result, predeclared=True)
    if args.export_prompts:
        requests = [variants.prompt_requests(doc, p, inputs=inputs) for p, _, _, inputs in actions]
        with reg.database(root, write=True) as db:
            if _prepare(db, args, _recipe(args.plan))[2] != proof:
                raise ValueError("Zmiana warunków eksportu.")
            path = reg.private(root / "requests") / (reg.digest(proof) + ".json")
            reg.publish(path, requests)
            reg.log(db, lock, "export-variant-prompts", proof)
        return dict(result, requests=str(path))
    results = [
        variants.run(doc, p, transform=transform, **identity)
        for p, identity, transform, _ in actions
    ]
    with reg.database(root, write=True) as db:
        if _prepare(db, args, _recipe(args.plan))[2] != proof:
            raise ValueError("Zmiana warunków eksperymentu.")
        _reject_cross_partition(db, results)
        saved = [
            _save(db, doc, item, proof, condition)
            for item, condition in zip(results, proof["conditions"], strict=True)
        ]
        reg.log(db, lock, _EXECUTE, proof)
    return dict(result, created=len(saved), items=saved)
