"""One private, explicitly approved section replay. No corpus grant or training."""

from contextlib import contextmanager
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .. import model, remote
from . import batch, pilot, prepare, priorities, reader, results31
from . import registry as reg

JOB = r"""
import gzip, json, sys, time, zipfile
import jsa_t4_model as m
with zipfile.ZipFile(sys.argv[0]) as z:
    data = json.loads(z.read('input.json'))
start = time.monotonic()
model, tokenizer = m.load_bielik("NF4")
loaded = time.monotonic()
output = [None] * len(data)
groups = {}
for i, (sid, paragraph) in enumerate(data):
    groups.setdefault(sid, []).append(i)
for ids in groups.values():
    chunks = [data[i][1] for i in ids]
    text = "\n\n".join(chunks)
    spans, cursor = [], 0
    for chunk in chunks:
        spans.append((cursor, cursor + len(chunk)))
        cursor += len(chunk) + 2
    tokens = m.compute_section_token_signals(text, model, tokenizer)
    for i, row in zip(ids, m.assign_tokens(text, spans, tokens), strict=True):
        output[i] = row
meta = m.runtime_metadata(model, tokenizer, "NF4")
meta.update(load_s=loaded-start, score_s=time.monotonic()-loaded)
with gzip.open(sys.argv[1], "wt") as f:
    json.dump(dict(meta=meta, tokens=output), f, allow_nan=False)
"""


def load_case(root, args):
    raw = args.file.read_bytes()
    sha = reg.digest(raw)
    doc = prepare.prepare(raw, args.file.suffix.lower())
    if not doc["word_count"] or set(doc["quality_flags"]) & reg.CRITICAL:
        raise ValueError("Nieprawidłowa narracja.")
    with reg.database(root) as db:
        reg.check_revoked(db, sha, doc["normalized_sha256"])
        keys = priorities.reviewed_sources(db, sha, doc)
        doc["sha256"] = sha
        _, job, replay = reader._private_run(doc, args.reuse_v2, None)
        if not replay:
            raise ValueError("Wymagany standardowy pomiar v2.")
        for key in keys:
            job.compare_cached(root / "checkpoints", key, sha)
        rule = priorities.load(root, db, args.priorities_from, job.runtime)
        results31.protocol(rule["fingerprint"])
    return sha, job, replay, rule


def measure(root, args, snapshot, sha, job):
    # A separate, single-document authorization, never a corpus permission.
    signature = reg.digest([sha, job.inputs, JOB, batch.signature()])
    directory = reg.private(root / "v4")
    path = directory / (signature + ".json.gz")
    if args.confirm_t4:
        if args.confirm_t4 != signature or path.exists():
            raise PermissionError("Niezgodny lub już użyty plan T4.")
        account = pilot.verify_account()

        @contextmanager
        def guard():
            if (
                pilot.verify_account() != account
                or reg.digest(args.file.read_bytes()) != sha
            ):
                raise PermissionError("Zmiana konta lub dokumentu.")
            with reg.publish_report(root, snapshot):
                yield

        with guard():
            reg.publish(
                directory / (signature + ".started"),
                dict(at=reg.now(), account_hash=account),
            )
        with TemporaryDirectory() as tmp:
            result = remote._run(Path(tmp), job.inputs, guard, job_source=JOB)
        validate_result(job, result)
        packed = reg.encode(dict(signature=signature, result=result))
        with reg.publish_report(root, snapshot):
            reg.publish(path, gzip.compress(packed))
            reg.publish(path.with_suffix(".sha"), reg.digest(packed))
    if not path.exists():
        return signature, None
    raw = gzip.decompress(path.read_bytes())
    if reg.digest(raw) != path.with_suffix(".sha").read_text():
        raise ValueError("Uszkodzony zapis v4.")
    saved = json.loads(raw)
    if saved["signature"] != signature:
        raise ValueError("Inny pomiar v4.")
    validate_result(job, saved["result"])
    return signature, saved["result"]


def validate_result(job, result):
    if batch._runtime(result["meta"]) != job.runtime:
        raise ValueError("Inne środowisko pomiaru v4.")
    apply_tokens([dict(text=text) for _, text in job.inputs], result["tokens"])


def run(args, root):
    snapshot = reg.report_snapshot(root)
    sha, job, replay, rule = load_case(root, args)
    signature, result = measure(root, args, snapshot, sha, job)
    if result is None or args.measure_only:
        return dict(
            plan=signature,
            words=job.words,
            paragraphs=len(job.inputs),
            cached=result is not None,
        )
    return report(root, args, snapshot, job, replay, rule, result)


def apply_tokens(rows, tokens):
    scores = []
    for p, seq in zip(rows, tokens, strict=True):
        end = 0
        last = (0, 0)
        for a, b, signals in seq:
            if (
                type(a) is not int
                or type(b) is not int
                or not 0 <= a < b <= len(p["text"])
                or (a, b) < last
                or p["text"][end:a].strip()
                or len(signals) != 4
                or not all(batch._number(x) for x in signals)
                or signals[0] < 0
                or signals[1] not in (0, 1)
                or signals[3] < 0
            ):
                raise ValueError("Niepoprawny token v4.")
            last = (a, b)
            end = max(b, end)
        if p["text"][end:].strip():
            raise ValueError("Niepełny pomiar tokenów.")
        z = model.summarize_token_signals(seq)
        evidence = [[a, b, v[0]] for a, b, v in seq] if z else []
        p.update(neural=z, evidence=evidence)
        scores.append(dict(neural=z, evidence=evidence) if z else None)
    batch._validate(rows, scores)


def bundles(rows):
    """Shortest contiguous whole-paragraph neighbourhood, ties prefer preceding text."""
    seen = set()
    for i, p in enumerate(rows):
        if p["word_count"] >= 45:
            continue
        import heapq

        queue = [(p["word_count"], i, i)]
        visited = set()
        while queue:
            n, left, right = heapq.heappop(queue)
            if (left, right) in visited:
                continue
            visited.add((left, right))
            if n >= 45:
                text = " ".join(rows[j]["text"] for j in range(left, right + 1))
                if prepare._guesses(text, "")[0] == "pl":
                    if (left, right) not in seen:
                        seen.add((left, right))
                        yield range(left, right + 1)
                    break
            for j in (left - 1, right + 1):
                if (
                    0 <= j < len(rows)
                    and rows[j]["section_id"] == p["section_id"]
                    and rows[j]["chapter_id"] == p["chapter_id"]
                    and n + rows[j]["word_count"] <= 500
                ):
                    heapq.heappush(
                        queue, (n + rows[j]["word_count"], min(left, j), max(right, j))
                    )


def combine(rows, tokens, rule):
    from . import statistics

    checks = []
    for group in bundles(rows):
        if any(not tokens[i] for i in group):
            continue
        z = model.summarize_token_signals([t for i in group for t in tokens[i]])
        if not z:
            continue
        n = sum(rows[i]["word_count"] for i in group)
        values = {k: z[k] for k in priorities.SIGNALS}
        result = statistics.predict(
            rule, dict(word_count=n, units=[dict(start=0, end=n, values=values)])
        )
        checks.append(
            dict(
                indices=list(group),
                words=n,
                signals=values,
                score=result["score"],
                flag=result["selected"],
            )
        )
    return checks


def highlights(row):
    bands = [None] * row["n"]
    for a, b, band in row["fresh"] + row["old"]:
        bands[a:b] = [band] * (b - a)
    return bands


def parts(text, row):
    bands = highlights(row)
    result = []
    cursor = 0
    start = 0
    for i, word in enumerate(priorities.WORD_RE.finditer(text)):
        if i and bands[i] != bands[i - 1]:
            result.append(
                [text[cursor : word.start()], bands[start], bool(row["context"])]
            )
            cursor = word.start()
            start = i
    result.append([text[cursor:], bands[start], bool(row["context"])])
    return result


def summarize(rows):
    from ..passages import merge, length

    def count(keys):
        return sum(
            length(merge([(x[0], x[1]) for key in keys for x in r[key]])) for r in rows
        )

    base = count(["old"])
    together = count(["old", "fresh"])
    total = count(["old", "fresh", "context"])
    return dict(
        words=sum(r["n"] for r in rows),
        baseline=base,
        fresh=count(["fresh"]),
        new=together - base,
        added=total - together,
        selected=total,
        measured=sum(r["n"] for r in rows if r["measured"]),
        standalone=sum(r["n"] for r in rows if r["eligible"]),
        covered=sum(r["n"] for r in rows if r["eligible"] or r["combined"]),
        short=sum(r["short"] for r in rows),
        short_combined=sum(r["short"] and r["combined"] for r in rows),
        selected_paragraphs=sum(
            bool(r["context"] or r["fresh"] or r["old"]) for r in rows
        ),
    )


def report(root, args, snapshot, job, replay, rule, result):
    from .. import passages
    from . import reader_ui, ui4

    meta = result["meta"]
    if batch._runtime(meta) != job.runtime:
        raise ValueError("Inne środowisko pomiaru v4.")
    old = priorities.build(replay, rule)
    results31.enrich(old, replay)
    rows, _ = batch._inputs(replay)
    tokens = result["tokens"]
    apply_tokens(rows, tokens)
    passages.analyze(replay)
    fresh = priorities.build(replay, rule)
    checks = combine(rows, tokens, rule)
    combined = {i for c in checks for i in c["indices"]}
    marked = {i for c in checks if c["flag"] for i in c["indices"]}
    chapters = []
    focus = None
    allrows = []
    for i, (p, o, f) in enumerate(zip(rows, old["rows"], fresh["rows"], strict=True)):
        if o["chapter"] > len(chapters):
            label = reader_ui._CHAPTER[reader_ui._kind(p)]
            if p["chapter_type"] == "results" and focus is None:
                focus = len(chapters)
            lang = old["abstracts"][len(chapters)]
            if lang in ("pl", "en"):
                label += f" ({lang.upper()})"
            chapters.append(dict(label=label, rows=[]))
        r = dict(
            id=o["id"],
            n=o["n"],
            m=o["m"],
            old=o["spans"],
            fresh=f["spans"],
            context=[[0, o["n"]]] if i in marked else [],
            eligible=f["gap"] is None,
            measured=f["measured"],
            short=o["n"] < 45,
            combined=i in combined,
        )
        r["parts"] = parts(p["text"], r) if args.include_text else None
        chapters[-1]["rows"].append(r)
        allrows.append(r)
    html = ui4.render(
        dict(chapters=chapters, private=args.include_text, focus=focus or 0)
    )
    with reg.publish_report(root, snapshot):
        path = reg.publish(args.output, html)
    return dict(
        report=path,
        private=args.include_text,
        total=summarize(allrows),
        chapters=[dict(label=c["label"], **summarize(c["rows"])) for c in chapters],
        passages=checks,
        threshold=rule["threshold"],
        runtime=meta,
    )
