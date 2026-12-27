"""Private, resumable Bielik scoring for approved, prepared corpus records.

Keep checkpointing independent of research labels and of the interactive CLI's
text-bearing token cache. A document is one checkpoint and never crosses jobs.
"""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
import gzip
from collections import Counter
import json
import math
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import zlib

from .. import cache, model, remote, v2
from ..parser import WORD_RE


def _json(obj):
    return json.dumps(
        obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def _digest(obj):
    return cache.digest(_json(obj))


def _settings():
    return dict(
        model_id=model.MODEL_ID,
        model_revision=model.MODEL_REVISION,
        tokenizer_revision=model.MODEL_REVISION,
        max_tokens=model.MAX_TOKENS,
        stride=model.WINDOW_STRIDE,
        min_scored_tokens=model.MIN_SCORED_TOKENS,
        precision="NF4",
    )


def signature():
    """Fingerprint model, scorer code, and measurement protocol (before inference)."""
    return _digest(
        dict(
            schema=1,
            context="sekcja",
            evidence=True,
            **_settings(),
            model_source=cache.digest(Path(model.__file__).read_bytes()),
            driver_source=cache.driver_digest(),
        )
    )


def _require(ok, message="Nieprawidłowe dane pomiaru Bielik."):
    if not ok:
        raise ValueError(message)


def _inputs(document):
    """Position-aligned rows and ordinal section groups, never titles or source IDs."""
    sections = {s["id"] for s in document["sections"]}
    _require(len(sections) == len(document["sections"]), "Powtórzony identyfikator sekcji.")
    groups, rows, inputs = {}, [], []
    for p in document["paragraphs"]:
        _require(type(p.get("excluded")) is bool, "Brak statusu wyłączenia akapitu.")
        if p["excluded"]:
            continue
        sid = p["section_id"]
        _require(
            sid in sections and p.get("kind") in ("prose", "measurement"),
            "Nieoczekiwany typ akapitu lub sekcji w narracji.",
        )
        text = p["text"]
        _require(
            isinstance(text, str) and len(WORD_RE.findall(text)) == p["word_count"] > 0,
            "Niezgodny odczyt narracji.",
        )
        rows.append(p)
        inputs.append((groups.setdefault(sid, len(groups)), text))
    _require(rows, "Brak narracji w dokumencie.")
    return rows, inputs


def _number(value):
    return type(value) in (float, int) and math.isfinite(value)


def _validate(rows, scores):
    """Validate all measures and unrounded offsets, even for an offline import."""
    _require(isinstance(scores, list) and len(scores) == len(rows))
    any_score = False
    for p, score in zip(rows, scores, strict=True):
        if score is None:
            continue  # Shorter than the model's token minimum.
        any_score = True
        _require(isinstance(score, dict) and set(score) == {"neural", "evidence"})
        n, tokens = score["neural"], score["evidence"]
        _require(
            isinstance(n, dict)
            and set(n)
            == {
                "token_count",
                "nll_sum",
                "nll_mean",
                "ppl",
                "top10_rate",
                "fast_detect_z",
                "fast_detect_z100",
                "nll_smooth_std",
            }
            and all(_number(v) for v in n.values())
        )
        count = n["token_count"]
        _require(
            type(count) is int
            and isinstance(tokens, list)
            and len(tokens) == count >= model.MIN_SCORED_TOKENS
        )
        _require(0 <= n["top10_rate"] <= 100 and n["nll_smooth_std"] >= 0 and n["ppl"] >= 1)
        for t in tokens:
            _require(isinstance(t, (list, tuple)) and len(t) == 3)
            a, b, loss = t
            _require(
                type(a) is type(b) is int
                and 0 <= a < b <= len(p["text"])
                and _number(loss)
                and loss >= 0
            )
        # A token may share offsets with another byte-piece of the same
        # character. An entire word may not silently lose all evidence.
        text = p["text"]
        end = 0
        last = (0, 0)
        for a, b, _ in tokens:
            _require(
                (a, b) >= last and not text[end:a].strip(), "Nieciągłe pozycje pomiarów tokenów."
            )
            last = (a, b)
            end = max(b, end)
        _require(not text[end:].strip(), "Brak pomiaru końca akapitu.")
        total = math.fsum(t[2] for t in tokens)
        _require(
            math.isclose(total, n["nll_sum"], abs_tol=1e-10)
            and math.isclose(total / count, n["nll_mean"], abs_tol=1e-10)
            and math.isclose(math.log(n["ppl"]), n["nll_mean"], abs_tol=1e-10)
            and math.isclose(
                n["fast_detect_z100"], n["fast_detect_z"] * math.sqrt(100 / count), abs_tol=1e-10
            )
        )
    _require(any_score, "Dokument nie ma akapitów z pomiarem Bielik.")


def _runtime(meta):
    _require(
        all(meta.get(k) == v for k, v in _settings().items())
        and not meta.get("mixed_runtime")
        and "T4" in str(meta.get("gpu", "")).split(),
        "Niekompatybilna konfiguracja obliczeń Bielik.",
    )
    return _digest([meta.get("tokenizer"), meta.get("runtime"), meta["gpu"]])


def _checkpoint(directory, signature, key, sha, inputs):
    return directory / (_digest([signature, key, sha, inputs]) + ".json.gz")


@dataclass
class _Job:
    rows: list
    inputs: list
    words: int
    path: Path
    scores: list | None = None
    runtime: str | None = None

    def reuse(self, path, sha):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        meta = data["meta"]
        _require(
            meta.get("source_sha256") == sha
            and meta.get("context_mode") == "sekcja"
            and meta.get("report_mode") == "full"
            and meta.get("schema_version") == 4
            and meta.get("analyst_release") == v2.RELEASE,
            "Niezgodny plik full.json v2.",
        )
        self.runtime = _runtime(meta)
        rows, inputs = _inputs(data)
        _require(inputs == self.inputs, "Inne teksty lub konteksty w pliku full.json v2.")
        _require(all(p["neural"] is not None or not p.get("evidence") for p in rows))
        measured = sum(p["word_count"] for p in rows if p["neural"])
        _require(
            meta.get("scored_words", measured) == measured,
            "Niezgodne pokrycie w pliku full.json v2.",
        )
        self.scores = [
            None if p["neural"] is None else dict(neural=p["neural"], evidence=p["evidence"])
            for p in rows
        ]
        _validate(self.rows, self.scores)
        return data

    def compare_cached(self, directory, key, sha):
        """Check this exact in-memory import. Never re-open the external full.json."""
        _require(not directory.is_symlink(), "Katalog wyników nie może być dowiązaniem.")
        sig = signature()
        path = _checkpoint(directory, sig, key, sha, self.inputs)
        if path.is_symlink() or path.exists():
            cached = _Job(self.rows, self.inputs, self.words, path)
            cached.read(sig)
            _require(
                cached.scores == self.scores and cached.runtime == self.runtime,
                "Rozbieżne wyniki lokalne i full.json v2.",
            )

    def read(self, sig):
        try:
            _require(not self.path.is_symlink() and self.path.is_file())
            with gzip.open(self.path, "rt", encoding="utf-8") as file:
                record = json.load(file)
            checksum = record.pop("checksum")
            _require(
                record["key"] == self.path.stem.split(".")[0]
                and record["signature"] == sig
                and checksum == _digest(record)
            )
            self.runtime = record["runtime"]
            _require(re.fullmatch(r"[a-f0-9]{64}", self.runtime))
            self.scores = record["scores"]
            _validate(self.rows, self.scores)
        except (
            ValueError,
            KeyError,
            TypeError,
            EOFError,
            OSError,
            OverflowError,
            zlib.error,
            AttributeError,
        ):
            raise ValueError("Niezgodny lub uszkodzony punkt zapisu Bielik.") from None

    def publish(self, sig):
        record = dict(
            key=self.path.stem.split(".")[0],
            signature=sig,
            runtime=self.runtime,
            scores=self.scores,
        )
        record["checksum"] = _digest(record)
        with TemporaryDirectory(prefix=".pending-", dir=self.path.parent) as tmp:
            staged = Path(tmp) / "scores.gz"
            fd = os.open(staged, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "wb") as file:
                file.write(gzip.compress(_json(record), compresslevel=3, mtime=0))
                file.flush()
                os.fsync(file.fileno())
            os.link(staged, self.path)  # Atomic, never replace another process's result.


def _measure(jobs, upload_guard):
    sections, sent = [], []
    for job in jobs:
        # Start a fresh namespace per document, including identical source section IDs.
        offset = len(sections)
        for group, text in job.inputs:
            sid = offset + group
            if sid == len(sections):
                sections.append({"id": sid})
            sent.append(
                dict(
                    section_id=sid, text=text, short_paragraph=False, excluded=False, evidence=True
                )
            )
    meta = remote.score(sections, sent, "sekcja", "NF4", upload_guard=upload_guard)
    _require(meta.get("model_ran") is True)
    runtime = _runtime(meta)
    cursor = iter(sent)
    for job in jobs:
        job.runtime = runtime
        job.scores = []
        for _ in job.rows:
            n = next(cursor)["neural"]
            if n is None:
                job.scores.append(None)
            else:
                job.scores.append(dict(evidence=n.pop("evidence"), neural=n))
        _validate(job.rows, job.scores)


def score(
    documents,
    directory,
    *,
    execute=False,
    cache_only=False,
    batch_size=4,
    max_words=60000,
    reuse=None,
    expected_plan=None,
    transfer_guard=None,
    publication=nullcontext,
):
    """Plan by default. On execution populate v2-shaped neural and evidence fields.

    `reuse` maps document IDs to local v2 full.json paths. Disk checkpoints are
    numerical and revalidated on every run. No remote fallback on invalid cache
    or import. The caller must pass the current permissions for every document.
    """
    _require(
        type(execute) is bool
        and type(cache_only) is bool
        and type(batch_size) is int
        and type(max_words) is int
        and min(batch_size, max_words) > 0,
        "Błędne opcje obliczeń grupowych.",
    )
    documents, directory = list(documents), Path(directory)
    reuse = {} if reuse is None else reuse
    ids = {doc["id"] for doc in documents}
    _require(
        len(ids) == len(documents) and set(reuse) <= ids,
        "Powtórzone lub nieznane identyfikatory dokumentów.",
    )
    _require(not directory.is_symlink(), "Katalog wyników nie może być dowiązaniem.")
    sig = signature()
    jobs, imports, batches = [], [], []
    cached = missing = batch_words = 0
    denied = Counter()

    # Preflight the entire request before any GPU work or checkpoint publication.
    for doc in documents:
        perms = doc.get("permissions") or {}
        if perms.get("local_analysis") is not True:
            denied["local_analysis"] += 1
            continue
        if doc.get("privacy") != "cleared":
            denied["privacy"] += 1
            continue
        if doc.get("quality") != "approved":
            denied["quality"] += 1
            continue
        sha = doc.get("sha256")
        _require(
            isinstance(sha, str) and re.fullmatch(r"[a-f0-9]{64}", sha), "Wymagany SHA-256 źródła."
        )
        rows, inputs = _inputs(doc)
        path = _checkpoint(directory, sig, doc["id"], sha, inputs)
        job = _Job(rows, inputs, sum(p["word_count"] for p in rows), path)
        jobs.append(job)
        if doc["id"] in reuse:
            job.reuse(reuse[doc["id"]], sha)
        if job.path.is_symlink() or job.path.exists():
            imported, imported_runtime = job.scores, job.runtime
            job.read(sig)
            if imported is not None:
                _require(
                    imported == job.scores and imported_runtime == job.runtime,
                    "Rozbieżne wyniki lokalne i full.json v2.",
                )
            cached += 1
        elif job.scores is not None:
            imports.append(job)
        else:
            missing += 1
            if cache_only or perms.get("remote_inference") is not True:
                denied["cache_only" if cache_only else "remote_inference"] += 1
                continue
            _require(job.words <= max_words, "Dokument przekracza limit słów pojedynczej partii.")
            if not batches or len(batches[-1]) >= batch_size or batch_words + job.words > max_words:
                batches.append([])
                batch_words = 0
            batches[-1].append(job)
            batch_words += job.words
        if not execute:
            job.scores = None
    summary = dict(
        signature=sig,
        plan_sha=_digest(
            [
                sig,
                [j.path.name for j in jobs],
                [j.path.name for j in imports],
                [[j.path.name for j in group] for group in batches],
            ]
        ),
        documents=len(documents),
        words=sum(j.words for j in jobs),
        cached=cached,
        reused=len(imports),
        missing=missing,
        blocked=sum(denied.values()),
        blocked_reasons=dict(denied),
        batches=len(batches),
        computed=0,
        cache_only=cache_only,
        executed=execute,
    )
    if not execute:
        return summary
    if expected_plan and (
        expected_plan.get("plan_sha") != summary["plan_sha"]
        or expected_plan.get("batches") != summary["batches"]
    ):
        raise PermissionError(
            "Kolejka lub punkty zapisu zmieniły się po kontroli planu. Sprawdź plan ponownie."
        )
    if denied:
        raise PermissionError("Brak zgód, weryfikacji lub lokalnego pomiaru. Sprawdź plan partii.")
    if imports or batches:
        directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    if imports:
        with publication():
            for job in imports:
                job.publish(sig)
    for batch in batches:
        if transfer_guard:
            with transfer_guard():
                pass  # Check before reserving quota, then again at the actual upload.
        _measure(batch, transfer_guard)
        with publication():
            for job in batch:
                job.publish(sig)
        summary["computed"] += len(batch)
    summary["runtime_signatures"] = sorted({job.runtime for job in jobs})
    summary["mixed_runtime"] = len(summary["runtime_signatures"]) > 1
    for job in jobs:
        for p, pair in zip(job.rows, job.scores, strict=True):
            p["neural"] = pair["neural"] if pair else None
            if pair:
                p["evidence"] = pair["evidence"]
            else:
                p.pop("evidence", None)
                p["reason"] = "Za mało tokenów do pomiaru"
    return summary
