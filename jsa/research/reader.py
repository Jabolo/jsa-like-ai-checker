"""Local-only Checker v3 reader. Always explain missing evidence."""

from collections import Counter
import json
import math
from statistics import median

from .. import passages
from . import batch, cohort, diagnostics, experiment as exp, features, measurements as ms
from . import prepare, reader_ui, registry as reg, statistics as stats


def _private_run(doc, previous, legacy, docx=None):
    """Reuse exact existing evidence without writing a new checkpoint or starting Colab."""
    inputs = batch._inputs(doc)
    job = batch._Job(*inputs, doc["word_count"], previous)
    old = job.reuse(previous, doc["sha256"])
    for row, pair in zip(job.rows, job.scores, strict=True):
        if pair:
            row.update(pair)
    summary = replay = None
    # Rebuild v2 priority from verified numeric evidence. Never trust a saved count.
    if not old["meta"].get("reference_ids") and old["meta"]["min_words"] == 45:
        from copy import deepcopy

        replay = dict(
            sections=doc["sections"],
            paragraphs=deepcopy(doc["paragraphs"]),
            meta=dict(min_words=45),
        )
        passages.analyze(replay)
        summary = replay["summary"]
        if any(
            summary[k] != old["summary"][k]
            for k in ("total_words", "scored_words", "selected_words")
        ):
            raise ValueError("Nie udało się odtworzyć podsumowania v2 z zapisanych pomiarów.")
        summary["chapters"] = {r["id"]: r["selected_words"] for r in replay["chapters"]}
        old_v1 = None
        if legacy:
            from .. import v2

            old_v1 = json.loads(legacy.read_bytes())
            baseline = v2.legacy(old_v1, doc["sha256"], doc["paragraphs"], doc["sections"])
            if (
                "on_narrative" not in baseline
                or old.get("baseline")
                and baseline != old["baseline"]
            ):
                raise ValueError("Brak zgodności pomiaru v1 z zakresem narracji v2.")
            summary["legacy"] = baseline["on_narrative"]
            summary["legacy_chapters"] = {r["id"]: r["on_narrative"] for r in baseline["chapters"]}
        summary["diagnostics"] = diagnostics.chapter_counts(replay, old_v1)
        if docx:
            summary["layout"] = diagnostics.layout_probe(docx, replay)
    elif legacy:
        raise ValueError("Porównanie v1 wymaga domyślnego pomiaru v2 bez dodatkowych odniesień.")
    return summary, job, replay


def _related(db, rows, doc, author, family, manifest):
    potential = {
        reg.digest([field, value.casefold()])
        for field, value in (
            ("author_id", author),
            ("family_id", family),
            ("sha256", doc["sha256"]),
            ("normalized_sha256", doc["normalized_sha256"]),
        )
        if value
    }
    if potential.intersection(cohort.effective_links(manifest)):
        return True
    if any(
        (author and m["author_id"].casefold() == author.casefold())
        or (family and m["family_id"].casefold() == family.casefold())
        or m["sha256"] == doc["sha256"]
        or m["normalized_sha256"] == doc["normalized_sha256"]
        for m in rows
    ):
        return True
    extra = [reg.get(db, key) for key in manifest.get("related_ids", [])]
    sketch = set(cohort.fingerprint(doc))
    for m in [*rows, *extra]:
        other = set(cohort._sketch(db, m))
        union = set(sorted(sketch | other)[:128])
        if union and len(union & sketch & other) / len(union) >= 0.75:
            return True
    return False


def _descriptions(doc, units, neural):
    output = []

    def add(label, value, unit, detail):
        output.append(dict(label=label, value=value, unit=unit, detail=detail))

    if units:
        for field, label, unit in (
            ("sentence_length_mean", "Długość zdań", "słów"),
            ("numeric_rate", "Słowa z cyframi", "%"),
            ("lexical_diversity", "Różnorodność słów", "%"),
        ):
            values = [w["values"][field] for w in units]
            add(
                label,
                round(median(values) * (100 if unit == "%" else 1), 2),
                unit,
                "Mediana z okien. Okna mogą się nakładać.",
            )
    if neural:
        measured = [p["neural"] for p in doc["paragraphs"] if not p["excluded"] and p.get("neural")]
        if measured:
            tokens = sum(p["token_count"] for p in measured)
            loss = math.fsum(p["nll_sum"] for p in measured) / tokens
            top10 = math.fsum(p["token_count"] * p["top10_rate"] for p in measured) / tokens
            add(
                "Perpleksja",
                round(math.exp(loss), 2),
                "PPL",
                "Z łącznej straty tokenów w ocenionej narracji.",
            )
            add(
                "Trafienia w pierwszej dziesiątce",
                round(top10, 2),
                "%",
                "Odsetek tokenów wśród 10 najczęstszych przewidywań.",
            )
            add(
                "Krzywizna dla 100 tokenów",
                round(median(m["fast_detect_z100"] for m in measured), 3),
                "",
                "Mediana z akapitów. Wskaźnik opisowy modelu językowego.",
            )
    return output


def _chapter_table(doc, units, matched, selection, old):
    """Only public category names and ordinals leave the local analysis."""
    from .paragraphs import describe

    chapters = {}
    offset = 0
    for p in doc["paragraphs"]:
        if p["excluded"]:
            continue
        key = p.get("chapter_id") or p["section_id"]
        row = chapters.setdefault(key, dict(start=offset, types=Counter(), words=0, rows=[]))
        n = p["word_count"]
        if row["start"] + row["words"] != offset:
            raise ValueError("Niespójna kolejność rozdziałów.")
        row["rows"].append(p)
        row["words"] += n
        row["types"][p["chapter_type"]] += n
        offset += n
    output = []
    for i, (ident, c) in enumerate(chapters.items(), 1):
        a, b = c["start"], c["start"] + c["words"]
        inside = [
            (w, k) for w, k in zip(units, matched, strict=True) if a <= w["start"] and w["end"] <= b
        ]
        output.append(
            dict(
                title=f"Rozdział {i}",
                chapter_type=c["types"].most_common(1)[0][0],
                words=c["words"],
                windows=len(inside),
                matched=sum(k for _, k in inside),
                signals=describe(c["rows"]),
                ranges=[]
                if selection is None
                else [[max(a, x) - a + 1, min(b, y) - a] for x, y in selection if x < b and y > a],
                v2_selected=old["chapters"][ident] if old else None,
                v2_counts=old["diagnostics"][ident] if old else None,
                legacy=old.get("legacy_chapters", {}).get(ident) if old else None,
                covered=passages.length(passages.merge((w["start"], w["end"]) for w, _ in inside)),
                selected=None
                if selection is None
                else sum(max(0, min(b, y) - max(a, x)) for x, y in selection),
            )
        )
    if sum(c["windows"] for c in output) != len(units) or offset != doc["word_count"]:
        raise ValueError("Okna przekraczają granice rozdziału.")
    return output


def view(
    root,
    name,
    backend,
    source,
    *,
    previous=None,
    discipline=None,
    author=None,
    family=None,
    legacy=None,
    preflight=False,
    defer_profile=False,
    expected=None,
    priorities_from=None,
    technical=False,
    _excerpts=None,
):
    if technical and not priorities_from:
        raise ValueError("--technical wymaga --priorities-from.")
    if priorities_from is not None and (backend != "bielik" or not previous):
        raise ValueError("Priorytety wymagają --backend bielik i pomiaru --reuse-v2.")
    if legacy and (not previous or legacy.is_symlink() or not legacy.is_file()):
        raise ValueError("Wymagany poprawny pomiar v1 oraz odpowiadający mu pomiar v2.")
    if source.is_symlink() or source.stat().st_size > reg.MAX_FILE:
        raise ValueError("Nieobsługiwane źródło dokumentu.")
    if backend == "bielik" and not previous:
        raise ValueError("Podaj --reuse-v2 FULL.JSON. Raport v3 nie uruchamia zdalnych sesji.")
    if previous and (previous.is_symlink() or not previous.is_file()):
        raise ValueError("Nieprawidłowa ścieżka pomiaru v2.")
    for key in (author, family, discipline):
        if key is not None:
            reg.code(key)
    with reg.database(root) as db:
        manifest, rows = cohort.load(db, name)
        if manifest["scope"] != "thesis":
            raise ValueError("Abstrakty i demonstracje nie są odniesieniem dla pracy dyplomowej.")
        folder = ms.directory(root, manifest, backend)
        if not (preflight and defer_profile):
            profile = exp.validate_profile(folder, manifest, backend)
        raw = source.read_bytes()
        sha = reg.digest(raw)
        reg.check_revoked(db, sha)
        doc = prepare.prepare(raw, source.suffix.lower())
        if not doc["word_count"] or set(doc["quality_flags"]) & reg.CRITICAL:
            raise ValueError("Brak wiarygodnego odczytu narracji.")
        reg.check_revoked(db, sha, doc["normalized_sha256"])
        if priorities_from is not None:
            from . import priorities

            reviewed = priorities.reviewed_sources(db, sha, doc)
        doc["sha256"] = sha
        doc["discipline"] = discipline or doc["discipline_guess"]
        docx = raw if source.suffix.lower() == ".docx" and not preflight else None
        summary, job, replay = (
            _private_run(doc, previous, legacy, docx) if previous else (None, None, None)
        )
        runtime = job.runtime if job else None
        plan = None
        if priorities_from is not None:
            if not replay:
                raise ValueError("Priorytety wymagają domyślnego v2 bez dodatkowych odniesień.")
            for key in reviewed:
                job.compare_cached(root / "checkpoints", key, sha)
            rule = priorities.load(root, db, priorities_from, runtime)
            plan = priorities.build(replay, rule, excerpts=_excerpts)
            if technical:
                from . import results31

                results31.enrich(plan, replay)
        # Layout probes run once when rendering. They never affect the selected rule.
        counts = {k: v for k, v in (summary or {}).items() if k != "layout"}
        state = reg.digest([manifest["fingerprint"], sha, counts, runtime, doc["paragraphs"], plan])
        if preflight:
            return state
        if expected and expected != state:
            raise ValueError("Zmiana pracy lub wcześniejszych pomiarów po kontroli planu.")
        neural = backend == "bielik"
        doc["units"] = features.extract(doc, neural=neural)
        related = _related(db, rows, doc, author, family, manifest)
        model, metrics = exp.validated(db, manifest, folder, backend, rows)
        reasons = []
        if related:
            reasons.append(
                "Praca lub powiązana wersja należy do badania. Nie może być własnym odniesieniem."
            )
        elif not reg.known(author) or not reg.known(family):
            reasons.append(
                "Do wykluczenia wspólnego autorstwa potrzebne są kody autora i rodziny pracy."
            )
        if profile["family_count"] < features.MIN_FAMILIES:
            reasons.append(
                f"Liczba grup kontrolnych w profilu wynosi {profile['family_count']}. Minimum do obliczeń opisowych to {features.MIN_FAMILIES}."
            )
        if neural and profile["runtime"] != runtime:
            reasons.append("Środowisko pomiarów Bielika różni się od środowiska próby odniesienia.")
        if not metrics:
            reasons.append("Brak niezależnego testu ustalonego progu na pracach dyplomowych.")
        elif not model:
            reasons.append(
                "Test prac dyplomowych nie spełnia wszystkich warunków stosowania reguły."
            )
        if doc["language_guess"] != "pl":
            reasons.append("Nie potwierdzono dominującego języka polskiego.")
        if not reg.known(discipline):
            reasons.append("Do porównania potrzebna jest potwierdzona dyscyplina pracy.")
        matches = features.compare(doc, profile)
        # A fallback to length alone is useful for exploration, never for a reading decision.
        matched = [
            not related and m["level"] in ("exact", "chapter_discipline") and bool(m["z"])
            for m in matches["units"]
        ]
        covered = matches["measured_words"]
        if covered / doc["word_count"] < 0.99:
            reasons.append("Pomiary obejmują mniej niż 99% słów narracji.")
        if not related and (not matched or not all(matched)):
            reasons.append(
                "Nie każdy fragment ma odniesienie dla tej długości, dyscypliny i typu rozdziału."
            )
        if "partial_pdf" in doc["quality_flags"]:
            reasons.append(
                "Nie wszystkie strony dokumentu PDF mają wystarczającą warstwę tekstową."
            )
        chosen = None if reasons else stats.predict(model, doc)
        metrics = metrics or dict(
            control_families=0,
            false_positives=None,
            target_fpr=0.01,
            target_supported=False,
            fpr_upper95=None,
        )
        view_data = dict(
            dataset="Próba " + manifest["fingerprint"][:10],
            backend=backend,
            words=doc["word_count"],
            covered=covered,
            windows=len(doc["units"]),
            matched=sum(matched),
            reference_families=profile["family_count"],
            selected=chosen["selected_words"] if chosen else None,
            reasons=reasons,
            validation={
                k: metrics[k]
                for k in (
                    "control_families",
                    "false_positives",
                    "fpr_upper95",
                    "target_fpr",
                    "target_supported",
                )
            },
            v2_selected=summary["selected_words"] if summary else None,
            layout_probe=summary.get("layout") if summary else None,
            v2_covered=summary["scored_words"] if summary else None,
            legacy=summary.get("legacy") if summary else None,
            chapters=_chapter_table(
                doc, doc["units"], matched, chosen["spans"] if chosen else None, summary
            ),
            metrics=_descriptions(doc, doc["units"], neural),
        )
        if plan:
            view_data["priorities"] = plan
        return view_data


def run(root, name, backend, source, output, *, include_text=False, **kwargs):
    if include_text and not kwargs.get("priorities_from"):
        raise ValueError("--include-text wymaga --priorities-from.")
    snapshot = reg.report_snapshot(root)
    excerpts = {} if include_text else None
    data = view(root, name, backend, source, _excerpts=excerpts, **kwargs)
    html = reader_ui.render_reader(data, excerpts=excerpts)
    with reg.publish_report(root, snapshot):
        path = reg.publish(output, html)
    result = dict(
        report=path,
        abstained=bool(data["reasons"]),
        **{
            k: data[k]
            for k in (
                "words",
                "covered",
                "windows",
                "matched",
                "selected",
                "v2_selected",
                "v2_covered",
                "layout_probe",
                "chapters",
                "reasons",
            )
        },
    )
    if "priorities" in data:
        result["priorities"] = {k: v for k, v in data["priorities"].items() if k != "rows"}
        result["includes_text"] = include_text
    return result
