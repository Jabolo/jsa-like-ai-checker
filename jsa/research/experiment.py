"""Fit and independently evaluate a frozen, versioned reading rule."""

from collections import Counter
import json
from pathlib import Path
import platform
from importlib.metadata import version

from . import cohort, features, measurements as ms, registry as reg, statistics as stats

RELEASE = "checker-research-1"


def _file(folder, key):
    if key not in (
        "profile",
        "model",
        "evaluation",
        "contrasts",
        *("secondary-" + r for r in reg.SPLITS),
    ):
        raise ValueError("Nieznany artefakt.")
    return folder / (key + ".json")


def _save(folder, manifest, key, body):
    target = _file(folder, key)
    payload = dict(version=RELEASE, study=manifest["fingerprint"], data=body)
    if target.exists():
        if reg.encode(payload["data"]) != reg.encode(_load(folder, manifest, key)):
            raise ValueError("Zamrożono już inny wynik. Nie można nadpisać artefaktu.")
        return
    reg.publish(target, dict(payload, checksum=reg.digest(payload)))


def _load(folder, manifest, key, *, optional=False):
    target = _file(folder, key)
    if optional and not target.exists():
        return None
    if not target.is_file() or target.is_symlink():
        raise ValueError(f"Brak pliku {target.name}.")
    payload = json.loads(target.read_bytes())
    if (
        payload.pop("checksum") != reg.digest(payload)
        or payload["version"] != RELEASE
        or payload["study"] != manifest["fingerprint"]
    ):
        raise ValueError(f"Zmiana lub niezgodność pliku {target.name}.")
    if key == "model":
        stats.validate_model(payload["data"])
    return payload["data"]


def _check_backend(folder, manifest, backend, roles):
    receipts = [ms.receipt(folder, manifest, k, backend) for k in roles]
    if len({r["runtime"] for r in receipts}) != 1:
        raise ValueError("Nie łącz różnych środowisk pomiaru.")
    return dict(
        config=receipts[0]["config"],
        runtime=receipts[0]["runtime"],
        inputs={r["role"]: r["parquet_sha"] for r in receipts},
    )


def save_current(root, folder, manifest, key, body):
    # Re-open after lengthy fitting. A stale read handle cannot authorize
    # publication. Only the short validation/write is serialized.
    with reg.database(root, write=True) as db:
        active, _ = cohort.load(db, manifest["name"])
        if active["fingerprint"] != manifest["fingerprint"]:
            raise PermissionError("Zmiana próby w czasie obliczeń.")
        _save(folder, manifest, key, body)


def reference(root, name, backend="local"):
    with reg.database(root) as db:
        manifest, rows = cohort.load(db, name)
        folder = ms.directory(root, manifest, backend)
        dev = ms.read(root, manifest, rows, backend, "development")
        profile = features.fit_reference(dev)
        profile.update(_check_backend(folder, manifest, backend, ["development"]))
        save_current(root, folder, manifest, "profile", profile)
    return dict(
        controls=profile["document_count"],
        groups=len(profile["groups"]),
        support=profile["family_count"],
        profile=str(folder / "profile.json"),
    )


def fit(root, name, backend="local", target_fpr=0.01):
    ref = reference(root, name, backend)
    with reg.database(root) as db:
        manifest, rows = cohort.load(db, name)
        folder = ms.directory(root, manifest, backend)
        evidence = _check_backend(folder, manifest, backend, ["development", "calibration"])
        model = _load(folder, manifest, "model", optional=True)
        if model is not None:
            if model["target_fpr"] != target_fpr or model["measurements"] != evidence:
                raise ValueError("Niezgodne ustawienia zamrożonego modelu.")
        else:
            dev = ms.read(root, manifest, rows, backend, "development")
            cal = ms.read(root, manifest, rows, backend, "calibration")
            model = stats.fit(dev, cal, target_fpr=target_fpr)
            model.update(
                measurements=evidence,
                training=dict(
                    python=platform.python_version(),
                    packages={k: version(k) for k in ("numpy", "scipy", "scikit-learn", "duckdb")},
                    implementation=reg.digest(Path(stats.__file__).read_bytes()),
                ),
            )
            save_current(root, folder, manifest, "model", model)
        return dict(
            ref,
            model=str(folder / "model.json"),
            fingerprint=model["fingerprint"],
            development=model["development"]["documents"],
            calibration=model["calibration"]["documents"],
            empirical_fpr=model["calibration"]["fpr"],
            threshold=model["threshold"],
            target_fpr=target_fpr,
            validated=False,
        )


def evaluate(root, name, backend="local"):
    from . import quality, trial

    # Reserve durably before reading test features. Failures cannot unlock tuning.
    with reg.database(root, write=True) as db:
        manifest, _ = cohort.load(db, name)
        folder = ms.directory(root, manifest, backend)
        model, extras = trial.load_rules(folder, manifest, backend)
        proof = trial.identity(manifest, backend, model, extras)
        _check_backend(folder, manifest, backend, reg.SPLITS)
        trial.lock(db, manifest, proof)
    with reg.database(root, write=True) as db:
        manifest, rows = cohort.load(db, name)
        model, extras = trial.load_rules(folder, manifest, backend)
        if proof != trial.identity(manifest, backend, model, extras):
            raise ValueError("Zmiana protokołu testu.")
        evidence = _check_backend(folder, manifest, backend, reg.SPLITS)
        if model["measurements"] != {
            **evidence,
            "inputs": {k: v for k, v in evidence["inputs"].items() if k != "test"},
        }:
            raise ValueError("Zmiana danych po dopasowaniu modelu.")
        result = _load(folder, manifest, "evaluation", optional=True)
        if result is None:
            test = ms.read(root, manifest, rows, backend, "test")
            metrics = stats.evaluate(model, test)
            if manifest["scope"] == "benchmark":
                metrics["source_splits"] = {
                    k: stats.evaluate(model, [r for r in test if r["source_split"] == k])
                    for k in sorted({r["source_split"] for r in test})
                }
            stress = []
            if manifest["study"] == "smigiel-beta" and backend == "local":
                from .auxiliary import paired_stress

                stress = paired_stress(
                    model, [cohort.doc(db, m) for m in rows if m["partition"] == "test"]
                )
            layout = quality.layout_probe(
                db, [m for m in rows if m["partition"] == "test"], backend, root
            )
            comparisons = trial.evaluate(root, db, folder, manifest, rows, test, extras)
            result = dict(
                metrics=metrics,
                measurements=evidence,
                stress=stress,
                contrasts=comparisons,
                layout=layout,
                gates=quality.gates(manifest, rows, metrics, layout),
                holdouts=quality.holdouts(rows),
                protocol=proof,
            )
            _save(folder, manifest, "evaluation", result)
            reg.log(db, name, "evaluation", reg.digest(result))
        else:
            metrics = result["metrics"]
            if (
                result["protocol"] != proof
                or metrics["model_fingerprint"] != model["fingerprint"]
                or result["measurements"] != evidence
            ):
                raise ValueError("Zmiana konfiguracji po zapisaniu testu.")
    return dict(
        dataset=name,
        scope=manifest["scope"],
        evaluation=str(folder / "evaluation.json"),
        reader_ready=all(
            row["passed"] for row in quality.gates(manifest, rows, metrics, result["layout"])
        ),
        layout=result["layout"],
        **{
            k: metrics[k]
            for k in (
                "documents",
                "control_families",
                "positive_families",
                "false_positives",
                "true_positives",
                "fpr",
                "tpr",
                "roc_auc",
                "average_precision",
                "fpr_upper95",
                "target_supported",
                "independence",
            )
        },
    )


def validate_profile(folder, manifest, backend):
    profile = _load(folder, manifest, "profile")
    evidence = _check_backend(folder, manifest, backend, ["development"])
    if any(profile[k] != v for k, v in evidence.items()):
        raise ValueError("Niezgodny profil odniesienia.")
    return profile


def validated(db, manifest, folder, backend, rows):
    from . import quality, trial

    result = _load(folder, manifest, "evaluation", optional=True)
    if not result:
        return None, None
    model, extras = trial.load_rules(folder, manifest, backend)
    proof = trial.identity(manifest, backend, model, extras)
    if (
        result["protocol"] != proof
        or result["metrics"]["model_fingerprint"] != model["fingerprint"]
        or result["measurements"] != _check_backend(folder, manifest, backend, reg.SPLITS)
        or any(proof not in trial._locked(db, k) for k in trial._population(manifest))
    ):
        raise ValueError("Niezgodność z protokołem oceny.")
    checks = quality.gates(manifest, rows, result["metrics"], result["layout"])
    return (model if all(g["passed"] for g in checks) else None), result["metrics"]


def discovered(root):
    path = root / "sources" / "theses.jsonl"
    if not path.is_file() or path.is_symlink():
        return 0, {}
    items = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return len(items), {
        f"by_{k}": dict(Counter(str(row.get(k) or "unknown") for row in items))
        for k in ("year", "license", "source", "discipline", "institution")
    }


def panel(root, name=None, backend="local"):
    discovered_count, discovery = (0, {}) if name else discovered(root)
    with reg.database(root) as db:
        manifest, rows = cohort.load(db, name) if name else (None, reg.all_meta(db, "thesis"))
        scope = manifest["scope"] if manifest else "thesis"
        profile = model = result = None
        if manifest:
            folder = ms.directory(root, manifest, backend)
            profile = _load(folder, manifest, "profile", optional=True)
            model = _load(folder, manifest, "model", optional=True)
            result = _load(folder, manifest, "evaluation", optional=True)
            if profile:
                validate_profile(folder, manifest, backend)
                if backend == "bielik":
                    from . import paragraphs

                    profile["paragraphs"] = paragraphs.reference(root, db, rows, profile["runtime"])
            if result:
                validated(db, manifest, folder, backend, rows)
        metrics = result["metrics"] if result else None
        if result and (not model or model["fingerprint"] != metrics["model_fingerprint"]):
            raise ValueError("Niezgodny raport i model.")
        status = "Inwentaryzacja"
        if profile:
            status = "Profil opisowy"
        if model:
            status = "Reguła zamrożona"
        if metrics:
            status = "Test zakończony"
        warnings = []
        if scope == "benchmark":
            warnings += [
                "Fragmenty abstraktów naukowych. Nie oszacowano trafności na pracach dyplomowych.",
                "Brak pełnych identyfikatorów autorów. Wyniki opisują wyłącznie badany podzbiór.",
                "Próby główna i beta częściowo się pokrywają. Nie sumuj ich liczebności.",
            ]
        if scope == "demo":
            warnings.append("Dane demonstracyjne. Wyniki nie stanowią dowodu skuteczności.")
        if scope == "thesis":
            warnings.append("Rekord bibliograficzny nie jest zatwierdzonym tekstem pracy.")
            if not metrics or not metrics.get("target_supported"):
                warnings.append("Brak potwierdzenia docelowej częstości fałszywych wskazań.")
        robust = []
        if manifest:
            robust.append(
                dict(
                    label="Rozdzielenie podzbiorów",
                    passed=True,
                    detail=f"Grupy po powiązaniu rekordów · {manifest['groups']}. Pary podobnych tekstów · {len(manifest['near_pairs'])}.",
                )
            )
        if model:
            robust.append(
                dict(
                    label="Zamrożony próg",
                    passed=True,
                    detail="Próg dobrano na kontrolach kalibracyjnych.",
                )
            )
        if metrics:
            from . import quality

            robust.extend(quality.gates(manifest, rows, metrics, result["layout"]))
            if manifest["study"] == "smigiel-masked-v1":
                warnings.append(
                    "Maskowana podpróba próby głównej. Obydwie metody otrzymały identyczne fragmenty."
                )
        display_name = (
            ("Próba " + manifest["fingerprint"][:10]) if scope == "thesis" and manifest else name
        )
        return dict(
            dataset=display_name or "inwentarz",
            scope=scope,
            backend=backend,
            status=status,
            warnings=warnings,
            discovered=discovered_count if scope == "thesis" else 0,
            discovery=discovery if scope == "thesis" else {},
            inventory=reg.inventory_stats(rows),
            reference=profile,
            model=model,
            evaluation=metrics,
            robustness=robust,
            contrasts=result["contrasts"] if result else {},
            stress=result["stress"] if result else [],
        )


def report(root, name, backend, output):
    from .dashboard import render_report

    snapshot = reg.report_snapshot(root)
    view = panel(root, name, backend)
    html = render_report(view)
    with reg.publish_report(root, snapshot):
        path = reg.publish(output, html)
    return dict(
        report=path,
        dataset=view["dataset"],
        scope=view["scope"],
        status=view["status"],
    )
