"""Atomic numerical partitions, reusable for research without loading source prose."""

import json
from contextlib import contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

from . import batch, cohort, features, registry as reg
from ..passages import merge, length

BACKENDS = ("local", "bielik")
PROTOCOL = "research-features-1"


def directory(root, manifest, backend):
    if backend not in BACKENDS:
        raise ValueError("Nieobsługiwany pomiar.")
    return root / "studies" / reg.code(manifest["name"]) / backend


def config(backend):
    from .. import engine, parser, passages
    from . import prepare

    modules = [features, engine, parser, passages, prepare]
    return dict(
        release=PROTOCOL,
        backend=backend,
        implementation=reg.digest([reg.digest(Path(m.__file__).read_bytes()) for m in modules]),
        model_signature=batch.signature() if backend == "bielik" else None,
    )


def _write_partition(folder, manifest, role, backend, blocks, runtime):
    import duckdb
    import csv

    folder = reg.private(folder)
    destination = folder / role
    names = list(features.LOCAL_FEATURES)
    if backend == "bielik":
        names += list(features.NEURAL_FEATURES)
    with TemporaryDirectory(prefix=".measure-", dir=folder) as tmp:
        tmp = Path(tmp)
        queue, parquet = tmp / "numeric.csv", tmp / "windows.parquet"
        count = covered = 0
        with queue.open("w", encoding="utf-8", newline="") as stream:
            out = csv.writer(stream)
            for position, units in enumerate(blocks):
                covered += length(merge((w["start"], w["end"]) for w in units))
                for w in units:
                    out.writerow(
                        [
                            position,
                            w["start"],
                            w["end"],
                            w["opening"],
                            w["chapter_type"],
                            *(w["values"][name] for name in names),
                        ]
                    )
                    count += 1
        db = duckdb.connect(":memory:", config={"threads": 1, "allow_unsigned_extensions": False})
        try:
            schema = dict(
                doc_idx="INTEGER",
                start_word="INTEGER",
                end_word="INTEGER",
                opening="BOOLEAN",
                chapter_type="VARCHAR",
                **dict.fromkeys(names, "DOUBLE"),
            )
            if count:
                data = db.read_csv(str(queue), columns=schema, header=False, strict_mode=True)
            else:
                db.execute(
                    "CREATE TABLE empty (" + ",".join(k + " " + t for k, t in schema.items()) + ")"
                )
                data = db.table("empty")
            data.write_parquet(str(parquet), compression="zstd")
        finally:
            db.close()
        parquet.chmod(0o600)
        queue.unlink()
        receipt = dict(
            dataset_sha=manifest["fingerprint"],
            role=role,
            config=config(backend),
            fields=names,
            documents=len(blocks),
            windows=count,
            covered_words=covered,
            parquet_sha=reg.digest(parquet.read_bytes()),
            runtime=runtime,
        )
        reg.publish(tmp / "receipt.json", receipt)
        tmp.rename(destination)
    return receipt


def receipt(folder, manifest, role, backend):
    sub = folder / role
    if not sub.exists():
        raise ValueError(f"Brak pomiaru {role}. Uruchom corpus score.")
    if sub.is_symlink() or any((sub / k).is_symlink() for k in ("receipt.json", "windows.parquet")):
        raise ValueError("Nieprawidłowa ścieżka pomiaru.")
    details = json.loads((sub / "receipt.json").read_bytes())
    if (
        details["role"] != role
        or details["dataset_sha"] != manifest["fingerprint"]
        or details["config"] != config(backend)
        or details["parquet_sha"] != reg.digest((sub / "windows.parquet").read_bytes())
    ):
        raise ValueError("Niezgodna wersja, konfiguracja lub suma kontrolna pomiarów.")
    return details


def read(root, manifest, rows, backend, role):
    """Match ordinals in immutable, role-specific Parquet files to the registry."""
    import duckdb

    if role not in reg.SPLITS:
        raise ValueError("Nieprawidłowy podział.")
    folder = directory(root, manifest, backend)
    details = receipt(folder, manifest, role, backend)
    records = [
        {
            k: m[k]
            for k in (
                "id",
                "sha256",
                "normalized_sha256",
                "author_id",
                "family_id",
                "partition",
                "scope",
                "label",
                "intervention",
                "generator",
                "year",
                "institution",
                "discipline",
                "independence",
                "word_count",
                "spans",
                "source_split",
                "group",
            )
            if k in m
        }
        for m in rows
        if m["partition"] == role
    ]
    if len(records) != details["documents"]:
        raise ValueError("Nieprawidłowa liczba rekordów.")
    for m in records:
        m.update(units=[], family_id=m["group"])
    db = duckdb.connect(":memory:", config={"threads": 1})
    n = 0
    try:
        # Keep insertion order, including windows of different lengths.
        table = db.read_parquet(str(folder / role / "windows.parquet"))
        if table.columns != [
            "doc_idx",
            "start_word",
            "end_word",
            "opening",
            "chapter_type",
            *details["fields"],
        ]:
            raise ValueError("Nieoczekiwany schemat danych.")
        for i, a, b, opening, chapter, *values in table.fetchall():
            if not (0 <= i < len(records) and 0 <= a < b <= records[i]["word_count"]):
                raise ValueError("Nieprawidłowy przedział pomiarowy.")
            records[i]["units"].append(
                dict(
                    start=a,
                    end=b,
                    opening=opening,
                    chapter_type=chapter,
                    values=dict(zip(details["fields"], values, strict=True)),
                )
            )
            n += 1
    finally:
        db.close()
    if n != details["windows"]:
        raise ValueError("Niezgodna liczba pomiarów.")
    return records


def measure(
    root,
    name,
    *,
    backend="local",
    dry_run=False,
    remote=False,
    reuse=None,
    batch_size=4,
    max_words=60000,
    max_batches=1,
    roles=reg.SPLITS,
):
    if backend == "local" and (remote or reuse):
        raise ValueError("Wybierz --backend bielik dla istniejących lub zdalnych pomiarów.")
    if max_batches < 1 or batch_size < 1 or max_words < 1:
        raise ValueError("Limity partii muszą być dodatnie.")
    if not roles or not set(roles) <= set(reg.SPLITS):
        raise ValueError("Nieznany podział.")
    reuse = reuse or {}
    with reg.database(root) as db:
        manifest, rows = cohort.load(db, name)
        folder = directory(root, manifest, backend)
        if set(reuse) - {m["id"] for m in rows if m["partition"] in roles}:
            raise ValueError("Nieznane ID dla pomiaru v2.")
        if remote and manifest["scope"] != "thesis":
            raise PermissionError("Benchmark i demonstracja działają lokalnie.")
        plans = []
        steps = []
        for role in reg.SPLITS:
            part = [m for m in rows if m["partition"] == role]
            if role not in roles or not part:
                continue
            if (folder / role).exists():
                result = receipt(folder, manifest, role, backend)
                if backend == "bielik" and any(m["id"] in reuse for m in part):
                    cached = _neural(
                        db, root, part, reuse, batch_size, max_words, False, execute=False
                    )
                    if cached["blocked"] or cached["reused"]:
                        raise ValueError(
                            "Brak zgodnych punktów zapisu do weryfikacji istniejącej części."
                        )
                plans.append(
                    dict(
                        role=role,
                        status="cached",
                        documents=len(part),
                        windows=result["windows"],
                        covered_words=result["covered_words"],
                    )
                )
                continue
            state = dict(
                role=role,
                status="planned",
                documents=len(part),
                words=sum(m["word_count"] for m in part),
            )
            plans.append(state)
            steps.append((part, state))
            if backend == "bielik":
                # Validate inputs for ALL batches before starting the first T4.
                stage = _neural(db, root, part, reuse, batch_size, max_words, remote, execute=False)
                state["neural"] = stage
        if dry_run:
            return dict(dataset=name, backend=backend, partitions=plans, dry_run=True)
        if sum(plan.get("neural", {}).get("batches", 0) for plan in plans) > max_batches:
            raise ValueError("Plan przekracza --max-batches. Sprawdź najpierw --dry-run.")
        if any(plan.get("neural", {}).get("blocked") for plan in plans):
            raise PermissionError(
                "Brak pomiarów lub zgody. Sprawdź --dry-run. Nie rozpoczęto sesji."
            )

        @contextmanager
        def current():
            # Serialize the short publication boundary with revocations.
            # Do not lock the database while a T4 job is in flight.
            with reg.database(root, write=True) as live:
                snapshot, _ = cohort.load(live, name)
                if snapshot["fingerprint"] != manifest["fingerprint"]:
                    raise PermissionError("Stan badania zmienił się w czasie pomiaru.")
                yield

        for part, state in steps:
            runtime = None
            if backend == "bielik":
                result, blocks = _neural(
                    db,
                    root,
                    part,
                    reuse,
                    batch_size,
                    max_words,
                    remote,
                    execute=True,
                    expected=state["neural"],
                    publication=current,
                )
                if result["mixed_runtime"]:
                    raise ValueError("Różne środowiska pomiaru. Rozdziel kohorty.")
                runtime = result["runtime_signatures"][0]
                state["neural"] = result
            else:
                blocks = [features.extract(cohort.doc(db, m)) for m in part]
            with current():
                result = _write_partition(folder, manifest, state["role"], backend, blocks, runtime)
            state.update(
                status="measured", windows=result["windows"], covered_words=result["covered_words"]
            )
        return dict(dataset=name, backend=backend, partitions=plans, folder=str(folder))


def _neural(
    db,
    root,
    part,
    reuse,
    batch_size,
    max_words,
    remote,
    *,
    execute,
    expected=None,
    publication=nullcontext,
):
    documents = [cohort.doc(db, m) for m in part]
    if remote:
        from .prepare import pii_counts

        allowed = reg.permitted_ids(db, "remote_inference")
        for doc in documents:
            if doc["id"] not in allowed or pii_counts(
                " ".join(p["text"] for p in doc["paragraphs"] if not p["excluded"])
            ):
                doc["permissions"] = dict(doc["permissions"], remote_inference=False)
    mapped = {m["id"]: reuse[m["id"]] for m in part if m["id"] in reuse}

    account = None

    @contextmanager
    def transfer_guard():
        from .pilot import verify_account

        nonlocal account
        active = verify_account()
        if account is not None and active != account:
            raise PermissionError("Zmiana konta Colab w czasie pomiaru.")
        account = active
        with publication():
            allowed = reg.permitted_ids(db, "remote_inference")
            for doc in documents:
                if doc["permissions"]["remote_inference"] and doc["id"] not in allowed:
                    raise PermissionError("Zmiana zgody przed przekazaniem tekstu.")
            yield

    report = batch.score(
        documents,
        root / "checkpoints",
        execute=execute,
        cache_only=not remote,
        batch_size=batch_size,
        max_words=max_words,
        reuse=mapped,
        expected_plan=expected,
        transfer_guard=transfer_guard,
        publication=publication,
    )
    if execute:
        return report, [features.extract(doc, neural=True) for doc in documents]
    return report
