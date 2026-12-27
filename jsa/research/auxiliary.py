"""Separate protocols for the published Polish scientific-abstract benchmark.

No thesis labels are inferred here. IDs without known families are bookkeeping
keys only. This cohort never supports independence or a thesis-level claim.
"""

import json
from collections import defaultdict

from . import benchmark, cohort, registry as reg
from .prepare import normalized_sha256, pii_counts
from ..parser import WORD_RE


def fragment(text):
    wc = len(WORD_RE.findall(text))
    if not wc:
        raise ValueError("Pusty fragment.")
    return dict(
        word_count=wc,
        normalized_sha256=normalized_sha256(text),
        sections=[dict(id="sec_1", title="Streszczenie", level=1, chapter_type="abstract")],
        paragraphs=[
            dict(
                id="p_1",
                chapter_id="sec_1",
                section_id="sec_1",
                kind="prose",
                excluded=False,
                chapter_type="abstract",
                text=text,
                original=text,
                word_count=wc,
                short_paragraph=wc < 45,
                neural=None,
                reason=None,
                citations=0,
            )
        ],
        quality_flags=[],
        pii_counts=pii_counts(text),
        info={},
    )


def prepare_split(root, name, *, paired=False, seed=42):
    """Use only the official training portion for development and calibration."""
    folder = root / "sources" / "benchmark" / "smigiel"
    info = benchmark._integrity(folder)
    study = "smigiel-beta" if paired else "smigiel-main"
    source = folder / "sample.jsonl"
    rows = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines()]
    if paired:
        rows = [r for r in rows if r["split"] == "train"]
        rows.extend(
            json.loads(line)
            for line in (folder / "paired_beta.jsonl").read_text(encoding="utf-8").splitlines()
        )
    with reg.database(root, write=True) as db:
        records = []
        for r in rows:
            text = r["text"]
            content = fragment(text)
            if (
                reg.digest(text.encode()) != r["sha256"]
                or content["word_count"] != r["word_count"]
                or content["pii_counts"]
                or r["label"] not in ("human", "machine")
                or r["split"] not in ("train", "test_beta", "test_a", "test_b")
            ):
                raise ValueError("Niezgodny fragment próbki. Odśwież źródło.")
            ident = r["id"]
            group = r.get("family_id") or ident
            m = reg._metadata(
                dict(
                    id=ident,
                    family_id=group,
                    author_id=group,
                    language="pl",
                    label=r["label"],
                    sha256=r["sha256"],
                    provenance=f"{benchmark.PROTOCOL}/{r['upstream_split']}/{r['row_index']}",
                    institution="PLSC",
                    discipline="other",
                    degree="abstract",
                    license=benchmark.LICENSE,
                    source=benchmark.SOURCE,
                    source_split=r["split"],
                    partition=None if r["split"] == "train" else "test",
                    intervention="unmodified" if r["label"] == "human" else "generated",
                    generator=r["model"],
                    permissions={"local_analysis": True},
                ),
                scope="benchmark",
            )
            if db.execute("SELECT 1 FROM documents WHERE id=?", (ident,)).fetchone():
                old = reg.get(db, ident)
                if old.get("prepared_sha") != reg.digest(content) or any(
                    old.get(k) != v for k, v in m.items() if k not in ("privacy", "quality")
                ):
                    raise ValueError("Niezgodny rekord w rejestrze benchmarku.")
                m = old
            else:
                reg.insert(db, m)
                reg.attach(db, m, content, trusted_fixture=True)
            records.append(m)
        result = cohort.freeze(db, name, records, seed=seed, ratios=(75, 25, 0), study=study)
        return dict(
            result,
            study=study,
            source=benchmark.SOURCE,
            attribution=benchmark.ATTRIBUTION,
            input_sha=info["outputs"],
            independence=False,
        )


def paired_stress(model, documents):
    """Local word splices, NOT real assistance. No generative calls or raw output.

    Within an official pair, substitute a central interval from its continuation
    into an equal-length prefix of the human fragment. This deliberately
    artificial intervention tests localization at a fixed operating point.
    """
    from . import features, statistics
    from ..passages import length

    by_group = defaultdict(dict)
    for doc in documents:
        if (
            doc["scope"] != "benchmark"
            or doc["source_split"] != "test_beta"
            or doc["partition"] != "test"
        ):
            raise ValueError("Eksperyment obejmuje wyłącznie surowe pary beta z testu.")
        by_group[doc["family_id"]][doc["label"]] = doc["paragraphs"][0]["text"]

    def clip(text, matches, a, b):
        if a == b:
            return ""
        return text[
            matches[a].start() : matches[b].start() if b < len(matches) else len(text)
        ].strip()

    summaries = []
    for pct in (0, 5, 10, 25, 50, 75, 100):
        flagged = truth = total = overlap = selected = 0
        for pair in by_group.values():
            h, a = pair["human"], pair["machine"]
            hm, am = list(WORD_RE.finditer(h)), list(WORD_RE.finditer(a))
            n = min(len(hm), len(am))
            count = round(n * pct / 100)
            start = (n - count) // 2
            end = start + count
            text = " ".join(
                x
                for x in (clip(h, hm, 0, start), clip(a, am, start, end), clip(h, hm, end, n))
                if x
            )
            record = fragment(text)
            if record["word_count"] != n:
                raise ValueError("Niezgodna długość kontrolnej podmiany.")
            record["units"] = features.extract(record)
            prediction = statistics.predict(model, record)
            flagged += int(bool(prediction["selected"]))
            truth += count
            total += n
            selected += length(prediction["spans"])
            overlap += sum(
                max(0, min(right, end) - max(left, start)) for left, right in prediction["spans"]
            )
        summaries.append(
            dict(
                percent=pct,
                pairs=len(by_group),
                flagged=flagged,
                words=total,
                exposed=truth,
                selected=selected,
                overlap=overlap,
            )
        )
    return summaries
