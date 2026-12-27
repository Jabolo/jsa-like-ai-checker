"""One cache entry per model context. Never reuse scores across context changes."""
import hashlib
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from . import model, remote


def digest(data):
    return hashlib.sha256(data).hexdigest()


def driver_digest():
    """Only these audited transports run the identical numerical protocol."""
    actual = digest(Path(remote.__file__).read_bytes())
    # The second version gates the host-side upload after provisioning. Its
    # T4 job, scoring inputs and decoder are unchanged. Any other edit misses.
    original = "68d8dafdb5210824dd5b013bd5e1fbf2b903d9f3c0f8d73e0d867f8abbe72248"
    guarded = "e9cf0d099023c4aee2a942c26e3c4660fc2c4f77486bdd29c04e368eebf41de0"
    # v4 adds a separate job argument. The default v2/v3 archive is unchanged.
    separate_job = "8b6866a1d81561e7ea8c299c8e511c5d799e43c2cc27d45d275efd350f33eb77"
    return original if actual in (guarded, separate_job) else actual


def groups(sections, rows, context):
    by_section = defaultdict(list)
    for row in rows:
        row["neural"] = None
        if not row["excluded"]:
            by_section[row["section_id"]].append(row)
    for section in sections:
        block = by_section[section["id"]]
        candidates = [p for p in block if not p["short_paragraph"]]
        if context == "akapit":
            for p in candidates:
                yield [p]
        elif candidates:
            yield block


def measure(root, sections, rows, context, precision, min_words, refresh=False):
    key_base = [context, precision, min_words, model.MODEL_REVISION,
                digest(Path(model.__file__).read_bytes()), driver_digest()]
    missing, cached = [], []
    with closing(sqlite3.connect(root / "cache.sqlite", timeout=10)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, payload TEXT)")
        for block in groups(sections, rows, context):
            values = [(p["text"], p["short_paragraph"]) for p in block]
            key = digest(json.dumps([key_base, values], ensure_ascii=False).encode())
            hit = None if refresh else db.execute("SELECT payload FROM cache WHERE key=?", (key,)).fetchone()
            if hit:
                data = json.loads(hit[0])
                for p, result in zip(block, data["scores"], strict=True):
                    p["neural"], p["tokens"] = result
                cached.append(data["meta"])
            else:
                missing.append((key, block))
        meta = dict(cached[0]) if cached else dict(model_id=model.MODEL_ID,
                    model_revision=model.MODEL_REVISION, precision=precision)
        if missing:
            pending = [p for _, block in missing for p in block]
            ids = {p["section_id"] for p in pending}
            meta = remote.score([s for s in sections if s["id"] in ids], pending, context, precision)
        if meta["model_revision"] != model.MODEL_REVISION or not any(p["neural"] for p in rows):
            raise RuntimeError("Brak wyników lub niezgodna rewizja modelu")
        if missing:
            with db:
                for key, block in missing:
                    scores = [(p["neural"], p.get("tokens")) for p in block]
                    db.execute("INSERT OR REPLACE INTO cache VALUES (?,?)",
                               (key, json.dumps(dict(meta=meta, scores=scores), allow_nan=False)))
    if not missing:
        meta.pop("load_s", None)
        meta.pop("score_s", None)
    runtimes = {json.dumps(m.get("runtime"), sort_keys=True) for m in [*cached, meta]}
    return dict(meta, model_ran=bool(missing), cached_groups=len(cached),
                computed_groups=len(missing), mixed_runtime=len(runtimes)>1)
