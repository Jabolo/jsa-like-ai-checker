"""Declare all comparisons before a shared held-out population is opened."""

from collections import defaultdict
import json
from pathlib import Path

from . import cohort, experiment as exp, measurements as ms, registry as reg, statistics as stats


def _population(manifest):
    keys = cohort.effective_links(manifest, "test")
    if not keys:
        raise ValueError("Brak niezależnej części testowej.")
    return keys


def _code(module):
    return reg.digest(Path(module.__file__).read_bytes())


def identity(manifest, backend, model, contrasts=None):
    methods = (
        {} if contrasts is None else {k: m["fingerprint"] for k, m in contrasts["models"].items()}
    )
    return reg.digest(
        dict(
            study=manifest["fingerprint"],
            backend=backend,
            rule=model["fingerprint"],
            contrasts=methods,
            target=model["target_fpr"],
            implementation=model["training"]["implementation"],
        )
    )


def _locked(db, key):
    row = db.execute("SELECT model_sha FROM evaluations WHERE population=?", (key,)).fetchone()
    return set(json.loads(row[0])) if row else set()


def _register(db, key, arms, names):
    db.execute(
        "INSERT INTO evaluations VALUES (?,?,?,?)",
        (key, json.dumps(sorted(arms)), names, reg.now()),
    )


def reserve(root, arms):
    """Atomically register all arms per shared test link. Append-only and idempotent."""
    if not arms or len(set(arms)) != len(arms):
        raise ValueError("Lista porównań jest pusta lub zawiera powtórzenia.")
    with reg.database(root, write=True) as db:
        assignments = defaultdict(set)
        protocol = {}
        for name, backend in arms:
            manifest, _ = cohort.load(db, name)
            folder = ms.directory(root, manifest, backend)
            model, extras = load_rules(folder, manifest, backend)
            proof = identity(manifest, backend, model, extras)
            protocol[f"{name}/{backend}"] = proof
            for token in _population(manifest):
                assignments[token].add(proof)
        for key, allowed in assignments.items():
            previous = _locked(db, key)
            if previous and allowed != previous:
                raise ValueError("Nie można zmienić listy porównań dla zamkniętego testu.")
            if not previous:
                _register(db, key, allowed, ",".join(sorted(protocol)))
        reg.log(db, "protocol", "reserve", protocol)
        return dict(arms=protocol, fingerprint=reg.digest(protocol))


def lock(db, manifest, proof):
    for key in _population(manifest):
        seen = _locked(db, key)
        if seen and proof not in seen:
            raise ValueError(
                "Zbiór testowy był już zarezerwowany dla innej reguły. Wymagana nowa próba."
            )
        if not seen:
            _register(db, key, {proof}, manifest["name"])


def load_rules(folder, manifest, backend):
    model = exp._load(folder, manifest, "model")
    if model["training"]["implementation"] != _code(stats) or model[
        "measurements"
    ] != exp._check_backend(folder, manifest, backend, reg.SPLITS[:2]):
        raise ValueError("Zmiana pomiarów lub metody po dopasowaniu modelu.")
    extras = exp._load(folder, manifest, "contrasts", optional=True)
    if extras:
        from . import boost

        if extras["primary"] != model["fingerprint"] or extras["boost_sha"] != _code(boost):
            raise ValueError("Niezgodna metoda porównawcza.")
        for k, r in extras["models"].items():
            (boost if k == "boost" else stats).validate_model(r)
            if r["target_fpr"] != model["target_fpr"]:
                raise ValueError("Różne docelowe poziomy błędów.")
    return model, extras


def _single(record, values):
    return dict(
        record,
        units=[
            dict(
                start=0,
                end=record["word_count"],
                values=values,
                chapter_type="abstract",
                opening=True,
            )
        ],
    )


def auxiliary_measure(root, name, model_path):
    """Optional offline radlab inference. Only the masked public trial can enter."""
    from . import pilot, second

    with reg.database(root) as db:
        manifest, rows = cohort.load(db, name)
        if manifest["scope"] != "benchmark" or manifest["study"] != pilot.PROTOCOL:
            raise PermissionError(
                "Dodatkowy model jest dostępny tylko dla maskowanej próby Śmigiel."
            )
        folder = ms.directory(root, manifest, "bielik")
        reg.private(folder)
        completed = []
        for role in reg.SPLITS:
            part = [m for m in rows if m["partition"] == role]
            key = "secondary-" + role
            data = exp._load(folder, manifest, key, optional=True)
            if not data:
                texts = [cohort.doc(db, m)["paragraphs"][0]["text"] for m in part]
                if not all(
                    reg.digest(t.encode()) == m["sha256"] for t, m in zip(texts, part, strict=True)
                ):
                    raise ValueError("Niezgodna próbka drugiego modelu.")
                values = list(second.measure(texts, model_path))
                data = dict(signature=second.signature(), values=values)
                if len(values) != len(part):
                    raise ValueError("Niezgodna liczba pomiarów.")
                exp.save_current(root, folder, manifest, key, data)
            if data["signature"] != second.signature() or len(data["values"]) != len(part):
                raise ValueError("Niezgodny drugi model.")
            completed.append(dict(partition=role, documents=len(part)))
        return dict(dataset=name, partitions=completed, signature=second.signature())


def _samples(root, db, folder, manifest, rows, records, role, methods):
    """Like-for-like whole-fragment contrasts, with an independent document context."""
    data = {"boost": records}
    if set(methods) == {"boost"}:
        return data
    from . import batch, pilot

    if manifest["scope"] != "benchmark" or manifest["study"] != pilot.PROTOCOL:
        raise ValueError("Dodatkowe porównania wymagają maskowanej próby.")
    docs = [cohort.doc(db, m) for m in rows if m["partition"] == role]
    result = batch.score(docs, root / "checkpoints", execute=True, cache_only=True)
    if result["mixed_runtime"]:
        raise ValueError("Niespójne środowiska pomiaru.")
    bielik = []
    for doc, r in zip(docs, records, strict=True):
        if len(doc["paragraphs"]) != 1 or doc["id"] != r["id"]:
            raise ValueError("Porównanie wymaga pojedynczych fragmentów.")
        n = doc["paragraphs"][0]["neural"]
        bielik.append(
            {k: n[k] for k in ("nll_mean", "top10_rate", "fast_detect_z100", "nll_smooth_std")}
        )
    data["bielik_nll"] = [
        _single(r, {"nll_mean": n["nll_mean"]}) for r, n in zip(records, bielik, strict=True)
    ]
    data["bielik_signals"] = [_single(r, n) for r, n in zip(records, bielik, strict=True)]
    if "gpt2_nll" in methods:
        from . import second

        aux = exp._load(folder, manifest, "secondary-" + role)
        if aux["signature"] != second.signature():
            raise ValueError("Niezgodna wersja dodatkowego modelu.")
        data["gpt2_nll"] = [
            _single(r, {"nll_mean": s["nll_mean"]})
            for r, s in zip(records, aux["values"], strict=True)
        ]
        data["dual_nll"] = [
            _single(r, {"nll_mean": s["nll_mean"], "bielik_nll": b["nll_mean"]})
            for r, s, b in zip(records, aux["values"], bielik, strict=True)
        ]
    return data


def fit(root, name, backend, *, with_second=False):
    from . import boost, pilot

    with reg.database(root, write=True) as db:
        manifest, rows = cohort.load(db, name)
        folder = ms.directory(root, manifest, backend)
        primary, existing = load_rules(folder, manifest, backend)
        methods = ["boost"]
        if manifest["study"] == pilot.PROTOCOL and backend == "bielik":
            methods += ["bielik_nll", "bielik_signals"]
            if with_second:
                methods += ["gpt2_nll", "dual_nll"]
        elif with_second:
            raise ValueError("Dodatkowy model wymaga próby maskowanej i pomiarów Bielika.")
        if existing and set(existing["models"]) != set(methods):
            raise ValueError("Wcześniej zamrożono inny zestaw porównań.")
        if not existing:
            test = cohort.effective_links(manifest, "test")
            if any(_locked(db, key) for key in test):
                raise ValueError("Nie dodawaj metod po zamknięciu planu oceny.")

            def part(role):
                return _samples(
                    root,
                    db,
                    folder,
                    manifest,
                    rows,
                    ms.read(root, manifest, rows, backend, role),
                    role,
                    methods,
                )

            dev, cal = part("development"), part("calibration")
            models = {
                key: (boost if key == "boost" else stats).fit(
                    dev[key], cal[key], target_fpr=primary["target_fpr"]
                )
                for key in methods
            }
            existing = dict(primary=primary["fingerprint"], boost_sha=_code(boost), models=models)
            exp._save(folder, manifest, "contrasts", existing)
        return {
            key: dict(fingerprint=m["fingerprint"], threshold=m["threshold"])
            for key, m in existing["models"].items()
        }


def evaluate(root, db, folder, manifest, rows, records, extras):
    if not extras:
        return {}
    from . import boost

    data = _samples(root, db, folder, manifest, rows, records, "test", extras["models"])
    return {
        key: (boost if key == "boost" else stats).evaluate(m, data[key])
        for key, m in extras["models"].items()
    }
