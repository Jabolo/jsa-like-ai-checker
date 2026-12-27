"""Acceptance checks for a reading aid. A passing FPR alone never enables v3."""

import re
from collections import Counter

from . import features, registry as reg


def model_family(code):
    # A new size/revision of the same model family does not count as unseen.
    code = code.lower()
    for family in ("llama", "bielik", "gemma", "mistral", "gpt", "claude", "qwen", "gemini"):
        if family in code:
            return family
    return re.split(r"[-_.]\d", code, maxsplit=1)[0]


def holdouts(rows):
    out = {}
    for field in ("institution", "discipline", "generator", "year", "degree"):

        def values(test):
            v = {
                str(m[field]).casefold()
                for m in rows
                if (m["partition"] == "test") == test
                and m.get(field)
                and reg.known(str(m[field]))
                and str(m[field]).casefold() != "human"
                and (field != "generator" or m["label"] in ("machine", "mixed"))
            }
            return v

        relevant = [m for m in rows if field != "generator" or m["label"] in ("machine", "mixed")]
        complete = bool(values(False)) and all(
            m.get(field)
            and reg.known(str(m[field]))
            and (field != "generator" or m[field].casefold() != "human")
            for m in relevant
        )
        out[field] = sorted(values(True) - values(False)) if complete else []
        if field == "generator":
            out["generator_family"] = (
                sorted(
                    {model_family(x) for x in values(True)}
                    - {model_family(x) for x in values(False)}
                )
                if complete
                else []
            )
    return out


def _check(out, label, passed, detail):
    out.append(dict(label=label, passed=bool(passed), detail=detail))


def gates(manifest, rows, metrics, layout=None):
    """Report each decision as an observable check. Missing evidence fails closed."""
    out = []
    _check(
        out,
        "Zakres badania",
        manifest["scope"] == "thesis",
        "Prace dyplomowe" if manifest["scope"] == "thesis" else "Materiał pomocniczy",
    )
    _check(
        out,
        "Niezależność grup",
        metrics.get("independence"),
        "Wymagane potwierdzenie pochodzenia i niezależności.",
    )
    _check(
        out,
        "Pokrycie słów ≥ 99%",
        (metrics.get("coverage") or 0) >= 0.99,
        f"{metrics.get('covered_words', 0)} / {metrics.get('total_words', 0)}",
    )
    bound = metrics.get("fpr_upper95")
    _check(
        out,
        "Górna granica błędu ≤ 1%",
        metrics.get("target_supported")
        and bound is not None
        and bound <= 0.01
        and metrics["target_fpr"] <= 0.01,
        f"Jednostronny przedział 95% do {100 * bound:.2f}%"
        if bound is not None
        else "Brak niezależnych kontroli do wyznaczenia granicy.",
    )
    generated = metrics.get("subgroups", {}).get("label", {}).get("machine", {})
    _check(
        out,
        "Czułość dla pełnej generacji ≥ 80%",
        (generated.get("family_tpr") or 0) >= 0.80,
        f"{generated.get('true_positive_families', 0)} / {generated.get('positive_families', 0)} grup z pełną generacją.",
    )
    _check(
        out,
        "Kompletne etykiety i pomiary",
        not metrics.get("abstained")
        and not metrics.get("unknown_documents")
        and all(m["label"] != "unknown" for m in rows),
        "Kontrole, warianty i wyniki muszą mieć udokumentowane pochodzenie.",
    )
    _check(
        out,
        "Zakres językowy",
        all(
            str(m.get("language", "")).casefold() == "pl"
            and "non_polish" not in m.get("quality_flags", [])
            for m in rows
        ),
        "Wymagany potwierdzony polski materiał w każdej części badania.",
    )
    novel = holdouts(rows)
    for field, label in (
        ("generator_family", "Nowa rodzina generatora"),
        ("institution", "Niezależna uczelnia"),
    ):
        eligible = [
            m
            for m in rows
            if m["partition"] == "test"
            and (
                (
                    field == "generator_family"
                    and m["label"] == "machine"
                    and model_family(m["generator"]) in novel[field]
                )
                or (
                    field == "institution"
                    and m["institution"].casefold() in novel[field]
                    and m["label"] in ("human", "historical")
                )
            )
        ]
        _check(out, label, eligible, f"Liczba odpowiednich rekordów w teście · {len(eligible)}")
    _check(
        out,
        "Stałość przy zmianie układu",
        layout and layout["documents"] and not layout["changed"],
        f"Zmienione wektory pomiarów · {layout['changed']} / {layout['documents']}"
        if layout
        else "Brak pomiaru.",
    )
    return out


def layout_probe(db, rows, backend, root):
    """Insert excluded layout markers, leaving inference inputs and context unchanged."""
    from . import cohort, batch

    results = Counter()
    for meta in rows:
        doc = cohort.doc(db, meta)
        if backend == "bielik":
            batch.score([doc], root / "checkpoints", execute=True, cache_only=True)
        layout = []
        for p in doc["paragraphs"]:
            layout.append(dict(excluded=True, kind="caption", text="Rycina 1.", word_count=2))
            layout.append(p)
        copy = dict(doc, paragraphs=layout)
        if batch._inputs(doc)[1] != batch._inputs(copy)[1]:
            raise ValueError("Próba zmieniła kontekst modelu.")
        a = features.extract(doc, neural=backend == "bielik")
        b = features.extract(copy, neural=backend == "bielik")
        results.update(documents=1, markers=len(doc["paragraphs"]), changed=int(a != b))
    return dict(results)
