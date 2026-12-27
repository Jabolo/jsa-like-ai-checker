"""Reproducible, text-private Śmigiel scientific-abstract transfer benchmark.

This is *not* an input to the thesis registry or to its held-out validation gate.
The two challenge views may overlap and must never be pooled.
"""

from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from ..parser import WORD_RE
from .prepare import pseudonymize

SOURCE = "https://zenodo.org/records/18919631"
API = "https://zenodo.org/api/records/18919631/files/"
LICENSE = "https://creativecommons.org/licenses/by/4.0/"
ATTRIBUTION = "Śmigiel · Jakub Strebeyko, Alina Wróblewska, Piotr Przybyła (2026)"
PROTOCOL = "smigiel-plsc-v1"
SPLITS = {"training": "train", "testA": "test_a", "testB": "test_b"}
# Versioned record, approved files only. Pin bytes before parsing TSV, labels and text.
FILES = {
    "training.meta": (2245200, "8062a407f386d2826ae11e5a57a19cd58b3ec66362798e692eeb3248ce45a9a0"),
    "training.key": (71526, "9e6bc828feaff7eb46d78c9d0e36791bc51dcfab44a6500447e44a79bb248b9e"),
    "training.txt": (26831208, "b2da5f6464acf08a271bc71fb45f6b50a6bc172015d6ce0b1b5f68d57ba56a7d"),
    "testA.meta": (635633, "9c63c41d942edd435427c38c2a252f014c7176d030851b1d2f005494c3108411"),
    "testA.key": (20686, "d20b80a3127032ada230fcf4908d8a5d0f6bf516bbb51ecdfd50c48c9e37d025"),
    "testA.txt": (6505047, "4cccd6e176d79bdaabfa976851d257ea9776847c0f27a8f9429a0147b709e4ee"),
    "testB.meta": (1127190, "68e93db4abda1cb19a56593031d62abeef9e26bd2ba1f1ea77f7edee359c2359"),
    "testB.key": (36864, "3a42b2c2f57107a9901cfdd56ffd92657b885e522dfa3b41264c32facc44099e"),
    "testB.txt": (11185443, "12b28db1ed6134af10e1bb89734e92ddfc16dea1257d0a59b7dc39812dcda6af"),
    "RAW_testbeta.csv": (
        12631300,
        "1b12f4796949704c7dabe0a5a1558e735635e7fadf05b52be99451fcfea4c8e3",
    ),
}
OUTPUTS = ("sample.jsonl", "paired_beta.jsonl")

# Conservative review exclusions in addition to the authors' preprocessing.
# These filters change the population. They do not prove anonymisation.
_SKIP = re.compile(
    r"@|https?://|www\.|\b(?:PESEL|ORCID|telefon|fax|adres|e-mail|pacjen|klinicz|"
    r"medycz|chorob|terapi|seksual|psychia|samobój|onkolog|nowotw|szpital|uzależn|"
    r"zakaże|wirus|bakter|zakaż|patogen|szczep|hodowl|drobnoust|mikrobi|biotechnol|"
    r"genety|genom|transfek|komórk|toksyn|antybiot|enzym|\w*DNA\b|\w*RNA\b|PCR\b|"
    r"laborator|syntez|wybuch|bojow|narkoty|nazwisko|imienia i nazwiska)",
    re.IGNORECASE,
)


def _download(name):
    size, digest = FILES[name]
    request = Request(API + name + "/content", headers={"User-Agent": "JSA-research/1.0"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=90) as response:
                raw = response.read(size + 1)
            break
        except (URLError, TimeoutError) as error:
            if isinstance(error, HTTPError) and error.code not in (429, 500, 502, 503, 504):
                raise RuntimeError(f"Zenodo HTTP {error.code} ({name})") from None
            if attempt == 2:
                raise RuntimeError(f"Nie ukończono pobierania z Zenodo ({name}).") from None
            time.sleep(2**attempt)
    if len(raw) != size or sha256(raw).hexdigest() != digest:
        raise ValueError(f"Niezgodny plik Śmigiel ({name}).")
    return raw.decode("utf-8")


def _fragment(split, upstream, index, text, key, model, strategy, family_id=None):
    if key not in (0, 1) or (key == 0) != (model == "human") or (key == 0) != (strategy == "human"):
        raise ValueError(f"Niespójna etykieta Śmigiel ({split}, {index}).")
    if len(text) > 10_000 or _SKIP.search(text) or text != pseudonymize(text):
        return None
    count = len(WORD_RE.findall(text))
    if not 45 <= count <= 500:
        return None
    return dict(
        id=f"smigiel-{split}-{index:05d}-{key}",
        split=split,
        upstream_split=upstream,
        source="plsc",
        row_index=index,
        sha256=sha256(text.encode()).hexdigest(),
        key=key,
        label=("human", "machine")[key],
        model=model,
        strategy=strategy,
        text=text,
        word_count=count,
        family_id=family_id,
        author_id=None,
    )


def _processed(upstream, load):
    metadata = load(upstream + ".meta").splitlines()
    labels = load(upstream + ".key").splitlines()
    # Split on LF only to preserve the published row indices.
    texts = load(upstream + ".txt").removesuffix("\n").split("\n")
    for idx, (meta, label, text) in enumerate(zip(metadata, labels, texts, strict=True)):
        _, model, strategy, origin = meta.split("\t")
        if origin == "plsc":
            row = _fragment(SPLITS[upstream], upstream, idx, text, int(label), model, strategy)
            if row:
                yield row


def _shingles(row):
    words = WORD_RE.findall(unicodedata.normalize("NFKC", row["text"]).casefold())
    return {" ".join(words[i : i + 12]) for i in range(len(words) - 11)}


def _balanced(candidates, seen, cap):
    """Match label counts within length bands. Prevent shared 12-grams across splits."""
    bins = defaultdict(lambda: [[], []])
    # Stable shuffling independent of label, interpreter RNG and input ordering.
    for row in sorted(candidates, key=lambda x: (x["sha256"], x["id"])):
        band = sum(row["word_count"] >= bound for bound in (60, 90, 120, 180))
        bins[band][row["key"]].append(row)
    result = []
    remaining = cap
    while remaining > 0:
        exhausted = True
        for band in sorted(bins):
            picks = []
            for group in bins[band]:
                while group:
                    row = group.pop()
                    fingerprints = _shingles(row)
                    if fingerprints.isdisjoint(seen):
                        picks.append((row, fingerprints))
                        break
            if len(picks) == 2:
                if not picks[0][1].isdisjoint(picks[1][1]):
                    continue
                for row, fingerprints in picks:
                    seen.update(fingerprints)
                    result.append(row)
                exhausted = False
                remaining -= 1
                if not remaining:
                    break
        if exhausted:
            break
    return sorted(result, key=lambda x: x["row_index"])


def _pairs(load, train_seen):
    """Second evaluation view only. Keep both continuations or drop both."""
    seen = train_seen.copy()
    rows = csv.DictReader(StringIO(load("RAW_testbeta.csv"), newline=""))
    for idx, row in enumerate(rows):
        if row["dataset"] != "plsc":
            continue
        if row["model"] != "llama-lg":
            raise ValueError("Nieznany generator test_beta.")
        family_id = f"smigiel-beta-{idx:05d}"
        fields = ("test_beta", "RAW_testbeta", idx)
        human = _fragment(*fields, row["text"], 0, "human", "human", family_id)
        machine = _fragment(*fields, row["gen"], 1, row["model"], row["strategy"], family_id)
        if human and machine:
            fingerprints = _shingles(human) | _shingles(machine)
            if not seen.isdisjoint(fingerprints):
                continue
            seen.update(fingerprints)
            yield from (human, machine)


def sample(load=_download):
    """Yield named views separately. No fitting or inspection of test performance."""
    seen = set()
    training = _balanced(_processed("training", load), seen, 600)
    train_seen = seen.copy()
    primary = list(training)
    for name in ("testA", "testB"):
        primary.extend(_balanced(_processed(name, load), seen, 250))
    pairs = list(_pairs(load, train_seen))
    if {r["split"] for r in primary} != set(SPLITS.values()) or not pairs:
        raise ValueError("Niepełna próbka Śmigiel.")
    return primary, pairs


def _counts(rows):
    return {
        split: dict(Counter(r["label"] for r in rows if r["split"] == split))
        for split in sorted({r["split"] for r in rows})
    }


def _write(path, content):
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
        stream.write(content)


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False).encode() + b"\n"


def _metadata(primary, pairs):
    return dict(
        protocol=PROTOCOL,
        source=SOURCE,
        license=LICENSE,
        attribution=ATTRIBUTION,
        source_dataset="https://huggingface.co/datasets/rafalposwiata/plsc",
        retrieved_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        purpose="Auxiliary scientific abstract benchmark. Not a corpus of theses.",
        modifications="PLSC subset. Length, content and overlap filtering. Selected text unchanged.",
        warning="Do not pool test_beta with test_a or test_b. No author IDs or independent thesis families.",
        splits=_counts(primary + pairs),
        paired_families=len(pairs) // 2,
        models=dict(Counter(r["model"] for r in primary)),
        files=FILES,
        local_analysis_only=True,
    )


def _integrity(folder):
    manifest = folder / "manifest.json"
    if folder.is_symlink() or manifest.is_symlink() or not manifest.is_file():
        raise ValueError("Niepoprawny folder Śmigiel.")
    meta = json.loads(manifest.read_text(encoding="utf-8"))
    if meta.get("protocol") != PROTOCOL:
        raise ValueError("Niezgodny protokół Śmigiel.")
    for name in OUTPUTS:
        path = folder / name
        if (
            path.is_symlink()
            or not path.is_file()
            or sha256(path.read_bytes()).hexdigest() != meta["outputs"][name]
        ):
            raise ValueError(f"Zmiana w próbce Śmigiel ({name}).")
    return meta


def handler(args, root):
    root = Path(root)
    parent = root / "sources" / "benchmark"
    folder = parent / "smigiel"
    if any(p.is_symlink() for p in (root, parent.parent, parent, folder)):
        raise ValueError("Nieobsługiwane dowiązanie w ścieżce Śmigiel.")
    plan = dict(
        source=SOURCE,
        license=LICENSE,
        protocol=PROTOCOL,
        download_bytes=sum(size for size, _ in FILES.values()),
        sample=str(folder / OUTPUTS[0]),
        paired_beta=str(folder / OUTPUTS[1]),
        manifest=str(folder / "manifest.json"),
    )
    if args.dry_run:
        return dict(plan, status="planned", exists=folder.exists())
    cached = folder.exists()
    if not cached:
        if args.offline:
            raise ValueError("Brak lokalnej próbki Śmigiel.")
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        primary, pairs = sample()
        meta = _metadata(primary, pairs)
        meta["outputs"] = {}
        with TemporaryDirectory(prefix=".pending-", dir=parent) as tmp:
            for name, rows in zip(OUTPUTS, (primary, pairs), strict=True):
                blob = b"".join(_json(row) for row in rows)
                meta["outputs"][name] = sha256(blob).hexdigest()
                _write(Path(tmp) / name, blob)
            _write(Path(tmp) / "manifest.json", _json(meta))
            Path(tmp).rename(folder)
    meta = _integrity(folder)
    return dict(
        plan,
        status="verified" if cached else "imported",
        splits=meta["splits"],
        paired_families=meta["paired_families"],
        warning=meta["warning"],
    )


def register(subparsers):
    parser = subparsers.add_parser(
        "benchmark", help="Próbka abstraktów Śmigiel, wyłącznie lokalnie"
    )
    parser.add_argument("--dry-run", action="store_true", help="tylko plan bez połączenia i zapisu")
    parser.add_argument(
        "--offline", action="store_true", help="wyłącznie kontrola lokalnych plików"
    )
    parser.add_argument("--json", action="store_true")
    parser.set_defaults(handler=handler)
