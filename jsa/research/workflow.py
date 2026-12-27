"""Replay a predeclared study locally. No network, file acquisition or new grants."""

from pathlib import Path
from tempfile import TemporaryDirectory

from . import cohort, experiment as exp, measurements as ms, registry as reg, trial


def plan(root, arms, *, target_fpr, compare, with_second):
    if not arms or len(set(arms)) != len(arms) or not 0 < target_fpr < 1:
        raise ValueError("Sprawdź zestaw prób i docelową częstość błędów.")
    result = []
    matched = False
    for name, backend in arms:
        with reg.database(root) as db:
            manifest, _ = cohort.load(db, name)
            if set(manifest["partitions"]) != set(reg.SPLITS):
                raise ValueError(
                    "Ta próba nie ma trzech części. Użyj calibrate reference dla profilu opisowego."
                )
        special = backend == "bielik" and manifest["study"] == "smigiel-masked-v1"
        second = with_second and special
        matched = matched or second
        if second:
            from . import second as secondary

            folder = ms.directory(root, manifest, backend)
            for role in reg.SPLITS:
                data = exp._load(folder, manifest, "secondary-" + role)
                if data["signature"] != secondary.signature():
                    raise ValueError("Niezgodny drugi model.")
        check = ms.measure(root, name, backend=backend, dry_run=True)
        if any(s.get("neural", {}).get("blocked") for s in check["partitions"]):
            raise PermissionError(
                "Wymagane kompletne lokalne pomiary. Ta operacja nie uruchamia Colaba."
            )
        result.append(
            dict(
                dataset=name,
                backend=backend,
                scope=manifest["scope"],
                study=manifest["study"],
                partitions=manifest["partitions"],
                compare=compare or second,
                second=second,
            )
        )
    if with_second and not matched:
        raise ValueError("Brak maskowanej próby z pomiarem Bielika.")
    return result


def _fit(root, item, alpha):
    name, backend = item["dataset"], item["backend"]
    ms.measure(root, name, backend=backend, roles=reg.SPLITS[:2])
    exp.fit(root, name, backend, alpha)
    if item["compare"]:
        trial.fit(root, name, backend, with_second=item["second"])


def run(
    root,
    arms,
    output,
    *,
    execute=False,
    compare=False,
    with_second=False,
    target_fpr=0.01,
    case=None,
):
    """Fit ALL arms before measuring or evaluating a test. Repeat runs use only sealed data."""
    items = plan(root, arms, target_fpr=target_fpr, compare=compare, with_second=with_second)
    preview = dict(
        arms=items, target_fpr=target_fpr, remote=False, case=bool(case), dry_run=not execute
    )
    if case:
        from . import reader

        pending = (case["name"], case["backend"]) in arms
        expected = reader.view(root, **case, preflight=True, defer_profile=pending)
    if not execute:
        return preview
    if output.is_symlink() or output.exists() or not output.parent.is_dir():
        raise ValueError("Wskaż nowy katalog raportu w istniejącym folderze.")
    for item in items:
        _fit(root, item, target_fpr)
    protocol = trial.reserve(root, arms)
    scores = []
    for name, backend in arms:
        ms.measure(root, name, backend=backend, roles=("test",))
        scores.append(exp.evaluate(root, name, backend))
    snapshot = reg.report_snapshot(root)
    individual = reader.view(root, **case, expected=expected) if case else None
    from . import overview, dashboard

    with TemporaryDirectory(prefix=".study-", dir=output.parent) as tmp:
        bundle = reg.private(Path(tmp) / "reports")

        def backlink(html):
            link = '<a href="index.html" style="display:inline-block;padding:8px 3%;color:#086760;font-size:13px;font-weight:600">← Wróć do podsumowania</a>'
            return html.replace("<body>", "<body>" + link, 1)

        if individual:
            from .reader_ui import render_reader

            reg.publish(bundle / "v3.html", backlink(render_reader(individual)))
            reg.publish(
                bundle / "reference.html",
                backlink(dashboard.render_report(exp.panel(root, case["name"], case["backend"]))),
            )
        boards = []
        for i, (name, backend) in enumerate(arms, 1):
            link = f"study-{i}.html"
            view = exp.panel(root, name, backend)
            reg.publish(bundle / link, backlink(dashboard.render_report(view)))
            boards.append(dict(view, study=items[i - 1]["study"], link=link))
        reg.publish(
            bundle / "index.html", overview.render(boards, individual, protocol["fingerprint"])
        )
        reg.publish(
            bundle / "receipt.json",
            dict(
                protocol=protocol,
                files={p.name: reg.digest(p.read_bytes()) for p in bundle.glob("*.html")},
            ),
        )
        with reg.publish_report(root, snapshot):
            if output.exists() or output.is_symlink():
                raise FileExistsError("Katalog raportu już istnieje.")
            bundle.rename(output)
    return dict(
        preview,
        report=str(output / "index.html"),
        evaluations=scores,
        protocol=protocol["fingerprint"],
    )
