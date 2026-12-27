"""Private, local corpus inventory and provenance. Files confer no permissions."""

from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
import zlib

PERMISSIONS = ("local_analysis", "remote_inference", "ai_transformation", "redistribution")
LABELS = ("historical", "human", "machine", "mixed", "unknown")
SPLITS = ("development", "calibration", "test")
SCOPES = ("thesis", "benchmark", "demo")
CRITICAL = {"no_narrative", "likely_scan", "extraction_garbled"}
SUFFIXES = {".docx", ".txt", ".md", ".markdown", ".pdf"}
MAX_FILE = 64 * 1024**2
CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")
KEYS = (
    "id",
    "family_id",
    "author_id",
    "label",
    "year",
    "degree",
    "discipline",
    "institution",
    "intervention",
    "generator",
    "revision",
    "source",
    "license",
    "provenance",
    "permissions",
    "language",
    "sha256",
    "spans",
    "quality",
    "privacy",
    "scope",
    "independence",
    "development_only",
    "parent_id",
    "partition",
    "review_evidence",
    "normalized_sha256",
    "source_format",
    "word_count",
    "quality_flags",
    "pii_counts",
    "prepared_sha",
    "source_split",
    "study",
)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def encode(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode()


def digest(value):
    return sha256(value if isinstance(value, bytes) else encode(value)).hexdigest()


def code(s):
    if not isinstance(s, str) or not CODE.fullmatch(s):
        raise ValueError(
            "Identyfikator wymaga 1–96 znaków ASCII (litery, cyfry, kropka, myślnik, podkreślenie)."
        )
    return s


def private(path: Path):
    if path.is_symlink():
        raise ValueError("Katalog danych nie może być dowiązaniem.")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def publish(path: Path, payload):
    """Atomic no-overwrite publication, never follow destination symlinks."""
    if not path.parent.is_dir():
        raise ValueError("Katalog docelowy nie istnieje.")
    with TemporaryDirectory(prefix=".staging-", dir=path.parent) as tmp:
        staged = Path(tmp) / "new"
        data = payload.encode() if isinstance(payload, str) else payload
        if not isinstance(data, bytes):
            data = encode(data)
        with os.fdopen(os.open(staged, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.link(staged, path)
    return str(path)


@contextmanager
def database(root, *, write=False):
    path = root / "registry.sqlite"
    if path.is_symlink():
        raise ValueError("Niedozwolone dowiązanie bazy.")
    if write:
        private(root)
    if not write and not path.exists():
        db = sqlite3.connect(":memory:")
    else:
        db = sqlite3.connect(
            path.as_uri() + ("?mode=rwc" if write else "?mode=ro"), uri=True, timeout=20
        )
    try:
        if write or not path.exists():
            db.executescript("""
              CREATE TABLE IF NOT EXISTS documents(
                id TEXT PRIMARY KEY, sha TEXT NOT NULL, meta TEXT NOT NULL, source_path TEXT,
                payload BLOB, withdrawn INTEGER NOT NULL DEFAULT 0);
              CREATE INDEX IF NOT EXISTS by_hash ON documents(sha);
              CREATE TABLE IF NOT EXISTS audit(
                sequence INTEGER PRIMARY KEY, at TEXT NOT NULL, id TEXT NOT NULL, action TEXT NOT NULL,
                proof TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS datasets(
                name TEXT PRIMARY KEY, manifest TEXT NOT NULL, sha TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS evaluations(
                population TEXT PRIMARY KEY, model_sha TEXT NOT NULL, name TEXT NOT NULL, at TEXT NOT NULL);
            """)
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db
        if write:
            db.commit()
    finally:
        db.close()


def log(db, key, action, detail):
    db.execute(
        "INSERT INTO audit(at,id,action,proof) VALUES (?,?,?,?)",
        (now(), key, action, digest(detail)),
    )


def _material_revision(db):
    return db.execute(
        "SELECT coalesce(max(sequence),0) FROM audit "
        "WHERE action IN ('import','prepare','review','withdraw')"
    ).fetchone()[0]


def report_snapshot(root):
    """Cover both the study and newly discovered relatives during rendering."""
    with database(root) as db:
        return _material_revision(db)


@contextmanager
def publish_report(root, snapshot):
    """A concurrent material change invalidates the render, not earlier exports."""
    with database(root, write=True) as db:
        if _material_revision(db) != snapshot:
            raise PermissionError("Zmiana materiału w czasie tworzenia raportu. Ponów kontrolę.")
        yield


def all_meta(db, scope=None):
    rows = (
        json.loads(row[0])
        for row in db.execute("SELECT meta FROM documents WHERE NOT withdrawn ORDER BY id")
    )
    return [r for r in rows if scope is None or r["scope"] == scope]


def known(value):
    return isinstance(value, str) and value.strip().casefold() not in {
        "",
        "unknown",
        "pending",
        "none",
        "null",
        "na",
        "n-a",
        "other",
        "nieznany",
        "nieznana",
        "nieznane",
        "nieustalony",
        "brak",
    }


def check_revoked(db, sha, normalized=None):
    if db.execute("SELECT 1 FROM documents WHERE sha=? AND withdrawn", (sha,)).fetchone():
        raise PermissionError("W rejestrze wycofano ten dokument.")
    if normalized and any(
        json.loads(row[0]).get("normalized_sha256") == normalized
        for row in db.execute("SELECT meta FROM documents WHERE withdrawn")
    ):
        raise PermissionError("W rejestrze wycofano tę narrację.")


def linked_sets(relationships):
    """Build the transitive closure of overlapping key sets in one namespace."""
    index = {}
    for relationship in relationships:
        keys = set(relationship)
        if not keys:
            continue
        seen = {id(index[k]): index[k] for k in keys if k in index}
        largest = max(seen.values(), key=len, default=set())
        for component in seen.values():
            if component is not largest:
                keys.update(component)
        largest.update(keys)
        for k in keys:
            index[k] = largest
    return index


def permitted_ids(db, permission):
    """Combine the narrowest grants on exact files and exact narratives.

    Authors and family links constrain independence only. An author may
    legitimately grant different permissions for distinct texts.
    """
    sources = all_meta(db, "thesis")
    hashes = linked_sets(
        [(k, m[k]) for k in ("sha256", "normalized_sha256") if m.get(k)] for m in sources
    )
    denied = defaultdict(set)

    def component(m):
        return id(hashes[("sha256", m["sha256"])])

    for m in sources:
        if m["permissions"].get(permission) is not True:
            denied[component(m)].add(m.get("parent_id"))
    # H0 and other unchanged controls do not revoke the actual parent's
    # permission. Another ID for the same material gets no such exception.
    return {
        m["id"]
        for m in sources
        if m["permissions"].get(permission) is True and not denied[component(m)] - {m["id"]}
    }


def permits(db, record, permission):
    if record["scope"] != "thesis" or record["permissions"].get(permission) is not True:
        return False
    check_revoked(db, record["sha256"], record.get("normalized_sha256"))
    return record["id"] in permitted_ids(db, permission)


def get(db, key, *, full=False):
    cols = "meta,payload" if full else "meta"
    row = db.execute(
        f"SELECT {cols} FROM documents WHERE id=? AND NOT withdrawn", (code(key),)
    ).fetchone()
    if not row:
        raise ValueError(f"Brak aktywnego dokumentu {key}.")
    meta = json.loads(row[0])
    if not full:
        return meta
    if row[1] is None or not meta["permissions"]["local_analysis"]:
        raise ValueError(f"Nie przygotowano rekordu {key}.")
    payload = zlib.decompress(row[1])
    if digest(payload) != meta.get("prepared_sha"):
        raise ValueError("Niezgodność z zapisanym odczytem dokumentu.")
    return {**json.loads(payload), **meta}


def _metadata(record, *, scope="thesis"):
    key = code(record["id"])
    if scope not in SCOPES or record["label"] not in LABELS:
        raise ValueError("Nierozpoznana kategoria dokumentu.")
    permissions = record.get("permissions", {})
    if (
        not isinstance(permissions, dict)
        or set(permissions) - set(PERMISSIONS)
        or any(type(v) is not bool for v in permissions.values())
    ):
        raise ValueError("Uprawnienia muszą być wartościami logicznymi.")
    rights = {k: permissions.get(k, False) for k in PERMISSIONS}
    if not rights["local_analysis"]:
        raise PermissionError(
            "Brak jawnego uprawnienia do analizy lokalnej. Dostępny tylko spis --dry-run."
        )
    if not all(
        isinstance(record.get(k), str) and known(record[k])
        for k in ("source", "license", "provenance")
    ):
        raise ValueError(f"{key} wymaga źródła, podstawy korzystania i poświadczenia pochodzenia.")
    year = record.get("year")
    if year is not None and (type(year) is not int or not 1800 <= year <= datetime.now().year):
        raise ValueError("Niepoprawny rok.")
    if record["label"] == "historical" and (year is None or year > 2021):
        raise ValueError("Historyczna kontrola wymaga daty złożenia do 2021 roku.")
    if not re.fullmatch("[0-9a-f]{64}", record.get("sha256", "")):
        raise ValueError("Niepoprawna suma SHA-256.")
    for name in ("independence", "development_only"):
        if name in record and type(record[name]) is not bool:
            raise ValueError(f"{name} wymaga wartości logicznej.")
    if record.get("partition") not in (*SPLITS, None):
        raise ValueError("Nieprawidłowy podział.")
    meta = {k: record[k] for k in KEYS if k in record}
    for name in (
        "author_id",
        "family_id",
        "institution",
        "degree",
        "language",
        "discipline",
        "generator",
        "intervention",
    ):
        meta[name] = code(record.get(name, "unknown"))
    if not known(meta["family_id"]) or not known(meta["author_id"]):
        raise ValueError(f"{key} wymaga pseudonimu autora i rodziny.")
    meta.update(
        id=key,
        scope=scope,
        permissions=rights,
        privacy="pending",
        quality="pending",
        independence=scope == "thesis" and record.get("independence", False),
        development_only=record.get("development_only", False),
    )
    return meta


def insert(db, meta, source=None):
    check_revoked(db, meta["sha256"])
    if db.execute("SELECT 1 FROM documents WHERE id=?", (meta["id"],)).fetchone():
        raise ValueError(f"Identyfikator {meta['id']} jest już w rejestrze.")
    db.execute(
        "INSERT INTO documents(id,sha,meta,source_path) VALUES (?,?,?,?)",
        (meta["id"], meta["sha256"], encode(meta), str(source) if source else None),
    )
    log(db, meta["id"], "import", meta)


def validate_spans(spans, n):
    if not isinstance(spans, list):
        raise ValueError("Nieprawidłowy format przedziałów zmian.")
    last = 0
    for pair in spans:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or not all(type(v) is int for v in pair)
            or not last <= pair[0] < pair[1] <= n
        ):
            raise ValueError(
                "Zakresy zmian muszą być rozłączne i mieścić się w odczytanej narracji."
            )
        last = pair[1]


def attach(db, meta, prepared, *, trusted_fixture=False):
    check_revoked(db, meta["sha256"], prepared["normalized_sha256"])
    n = prepared["word_count"]
    if n != sum(p["word_count"] for p in prepared["paragraphs"] if not p["excluded"]):
        raise ValueError("Niezgodna liczba słów w przygotowanej narracji.")
    validate_spans(meta.get("spans", []), n)
    data = encode(prepared)
    meta.update(
        prepared_sha=digest(data),
        word_count=n,
        normalized_sha256=prepared["normalized_sha256"],
        quality_flags=prepared.get("quality_flags", []),
        pii_counts=prepared.get("pii_counts", {}),
    )
    if trusted_fixture:
        if meta["scope"] == "thesis":
            raise ValueError("Prace wymagają odrębnej kontroli.")
        if meta["permissions"]["remote_inference"] or meta["permissions"]["ai_transformation"]:
            raise ValueError("Automatyczna kwalifikacja tylko do lokalnego porównania.")
        meta.update(quality="approved", privacy="cleared", review_evidence=meta["provenance"])
    db.execute(
        "UPDATE documents SET meta=?,payload=? WHERE id=?",
        (encode(meta), zlib.compress(data, 3), meta["id"]),
    )
    log(db, meta["id"], "prepare", meta)


def safe_source(base, rel):
    part = Path(rel)
    if part.is_absolute() or ".." in part.parts or part.suffix.lower() not in SUFFIXES:
        raise ValueError("Użyj ścieżki względnej do obsługiwanego dokumentu.")
    candidate = base / part
    if (
        candidate.is_symlink()
        or not candidate.resolve().is_relative_to(base.resolve())
        or not candidate.is_file()
    ):
        raise ValueError("Niedozwolona ścieżka źródłowa.")
    if candidate.stat().st_size > MAX_FILE:
        raise ValueError("Plik przekracza limit 64 MiB.")
    return candidate.resolve()


def inventory(folder, template=None):
    base = Path(folder).resolve()
    if not base.is_dir():
        raise ValueError("Wymagany katalog źródłowy.")
    counts = Counter()
    records = []
    for f in sorted(base.rglob("*")):
        if f.is_symlink() or not f.is_file() or f.suffix.lower() not in SUFFIXES:
            continue
        rel = str(f.relative_to(base))
        key = "doc-" + digest(rel)[:16]
        counts[f.suffix.lower()] += 1
        records.append(
            dict(
                path=rel,
                id=key,
                family_id="unknown",
                author_id="unknown",
                label="unknown",
                year=None,
                degree="unknown",
                discipline="unknown",
                institution="unknown",
                language="pl",
                provenance="",
                license="",
                source="",
                independence=False,
                development_only=False,
                permissions=dict.fromkeys(PERMISSIONS, False),
            )
        )
    if template:
        publish(template, b"".join(encode(r) + b"\n" for r in records))
    return dict(
        records=len(records),
        formats=dict(counts),
        template=str(template) if template else None,
        contents_read=False,
    )


def _strict_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Powtórzony klucz w manifeście. Nie można ustalić uprawnień.")
        result[key] = value
    return result


def ingest(root, folder, manifest=None, *, dry_run=False, template=None):
    if not manifest:
        if not dry_run:
            raise ValueError("Wymagany --manifest. Zacznij od --dry-run --template PLIK.")
        return inventory(folder, template)
    if template:
        raise ValueError("Nie łącz --template i --manifest.")
    allowed = {
        "path",
        "id",
        "family_id",
        "author_id",
        "label",
        "year",
        "degree",
        "discipline",
        "institution",
        "intervention",
        "generator",
        "revision",
        "source",
        "license",
        "provenance",
        "permissions",
        "language",
        "sha256",
        "spans",
        "independence",
        "development_only",
    }
    results = []
    for i, line in enumerate(Path(manifest).read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        r = json.loads(line, object_pairs_hook=_strict_fields)
        if not isinstance(r, dict) or set(r) - allowed:
            raise ValueError(f"Nieznane pola w wierszu {i}.")
        if (
            not isinstance(r.get("permissions"), dict)
            or r["permissions"].get("local_analysis") is not True
        ):
            raise PermissionError(f"Wiersz {i} nie potwierdza lokalnej analizy.")
        source = safe_source(Path(folder), r["path"])
        sha = digest(source.read_bytes())
        if "sha256" in r and r["sha256"] != sha:
            raise ValueError(f"Wiersz {i} ma inną sumę pliku.")
        results.append(
            (_metadata({**r, "sha256": sha, "source_format": source.suffix.lower()[1:]}), source)
        )
    if not results:
        raise ValueError("Brak rekordów do importu.")
    if not dry_run:
        with database(root, write=True) as db:
            for meta, source in results:
                insert(db, meta, source)
    return dict(imported=0 if dry_run else len(results), validated=len(results), dry_run=dry_run)


def prepare_pending(root, ids=()):
    from .prepare import prepare

    with database(root) as db:
        records = [get(db, key) for key in ids] if ids else all_meta(db, "thesis")
        pending = [
            (
                m,
                Path(
                    db.execute(
                        "SELECT source_path FROM documents WHERE id=?", (m["id"],)
                    ).fetchone()[0]
                ),
            )
            for m in records
            if not m.get("prepared_sha")
        ]
    done = []
    for meta, path in pending:
        if (
            not meta["permissions"]["local_analysis"]
            or path.is_symlink()
            or path.stat().st_size > MAX_FILE
        ):
            raise PermissionError("Brak dostępu do pliku lub przekroczony limit.")
        with database(root, write=True) as db:
            if get(db, meta["id"]) != meta:
                raise ValueError("Rekord zmienił się przed odczytem.")
            raw = path.read_bytes()
        if digest(raw) != meta["sha256"]:
            raise ValueError(f"Zmiana źródła {meta['id']} po imporcie.")
        prepared = prepare(raw, path.suffix.lower())
        with database(root, write=True) as db:
            if get(db, meta["id"]) != meta:
                raise ValueError("Rekord zmienił się w czasie odczytu.")
            attach(db, meta, prepared)
        done.append(review_item(meta))
    return dict(prepared=len(done), items=done)


def review_item(meta):
    return {
        k: meta.get(k)
        for k in (
            "id",
            "sha256",
            "prepared_sha",
            "word_count",
            "quality",
            "privacy",
            "label",
            "quality_flags",
            "pii_counts",
            "permissions",
            "development_only",
        )
    }


def approve(db, key, prepared_sha, evidence):
    m = get(db, key)
    if not m.get("prepared_sha") or not prepared_sha or prepared_sha != m["prepared_sha"]:
        raise ValueError("Najpierw sprawdź odczyt i podaj jego zgodną sumę prepared_sha.")
    if not m["word_count"] or CRITICAL.intersection(m.get("quality_flags", [])):
        raise ValueError("Krytyczny problem z odczytem. Popraw dokument i zaimportuj ponownie.")
    if not isinstance(evidence, str) or not evidence.strip() or m["quality"] == "approved":
        raise ValueError("Wymagane potwierdzenie przeglądu niezatwierdzonego odczytu.")
    if m.get("parent_id"):
        get(db, m["parent_id"])
    m.update(quality="approved", privacy="cleared", review_evidence=evidence)
    db.execute("UPDATE documents SET meta=? WHERE id=?", (encode(m), key))
    log(db, key, "review", m)
    return review_item(m)


def withdraw(db, key):
    get(db, key)
    active = all_meta(db)
    affected = {key}
    # Revoke derived records too. Previously exported copies remain private artifacts.
    while True:
        raw = {m["sha256"] for m in active if m["id"] in affected}
        norms = {
            m["normalized_sha256"]
            for m in active
            if m["id"] in affected and m.get("normalized_sha256")
        }
        more = {
            m["id"]
            for m in active
            if (
                m.get("parent_id") in affected
                or m["sha256"] in raw
                or m.get("normalized_sha256") in norms
            )
        } - affected
        if not more:
            break
        affected.update(more)
    for k in affected:
        db.execute("UPDATE documents SET withdrawn=1 WHERE id=?", (k,))
        log(db, k, "withdraw", {"source": key})
    return dict(withdrawn=len(affected))


def inventory_stats(records):
    def group(field):
        return dict(Counter(str(row.get(field) or "unknown") for row in records))

    return dict(
        documents=len(records),
        approved=sum(m["quality"] == "approved" and m["privacy"] == "cleared" for m in records),
        words=sum(m.get("word_count", 0) for m in records),
        families=len({m["family_id"] for m in records}),
        by_permission={k: sum(m["permissions"][k] for m in records) for k in PERMISSIONS},
        **{
            f"by_{k}": group(k)
            for k in (
                "label",
                "partition",
                "discipline",
                "year",
                "institution",
                "generator",
                "intervention",
                "quality",
                "degree",
                "source_format",
                "language",
            )
        },
    )
