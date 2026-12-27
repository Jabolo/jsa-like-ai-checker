"""Opt-in single-session experiment with a pinned, screened public sample.

The thesis registry cannot grant access to this path. Build the transfer from
published bytes, never from paths, metadata strings or private document payloads.
"""

from collections import Counter, defaultdict
from contextlib import contextmanager
import json
import os
import re
import subprocess

from ..parser import WORD_RE
from . import auxiliary, batch, benchmark, cohort, registry as reg
from .prepare import pii_counts

PROTOCOL = "smigiel-masked-v1"
PUBLIC_SHA = "d12740aa810c8be6b895c8215122ac46990de8631930b905ab0525a51f5a3fcd"
MAX_WORDS = 60_000
# Only common function words and academic sentence openings can keep capitals.
_SAFE = set(
    """W Na Z Do Od Pod Po O Ze We Przez Aby A I Jednak Wśród Wykazano
Wyniki Celem Przedstawiono Praca Artykuł Na Podstawą Wprowadzenie Metody
Wnioski Badania Badanie Oceniono Dla Autor Analiza Przeprowadzono Jest
Przy Omówiono Zastosowano Nie Wykorzystano Stwierdzono Tak Za Opisano
Przedmiotem Przedmiot Artykuł Szczególną Spośród Również Ponadto Można
Wykorzystując Jednym To Są Było Ich U Zaobserwowano Dzięki Opracowano
Wskazano Jak Dotyczy Przeanalizowano Zbadano Wykorzystanie Uzyskane
Dotychczasowe Problem Materiał Najważniejszym Zostały Obecnie Pierwsza
Niniejszy Drugą Wynika Dane Zaprezentowano Pomiary""".split()
)
_PERSONAL = re.compile(
    r"[@_/\\]|(?:\d\W{0,3}){7}|\d{5}|://|www\.|\b(?:ul\.|nr\b|"
    r"poczta|prof\b|hab\b|mgr\b|dr\b|autor(?:a|em)? o imieniu|imię|studentk|"
    r"uczenni|zgoda na|sygnatur|mieszka(?:ł|nka)|rocznik|urodzon|zameldow|"
    r"rękopis|biograf|wywiad z|oskarż|pseudonim|kontakt|identyfikator|"
    r"oświadczen|rejestrac|przypadek|przypadku osoby|ankietowan|respondent)",
    re.I,
)


def screen(text):
    if (
        pii_counts(text)
        or _PERSONAL.search(text)
        or benchmark._SKIP.search(text)
        or any(ord(c) < 32 for c in text)
        or len(text) > 10_000
    ):
        return None
    masked = 0

    def redact(match):
        nonlocal masked
        word = match.group()
        if word in _SAFE or word == word.lower():
            return word
        masked += 1
        return "nazwa"

    clean = WORD_RE.sub(redact, text)
    n = len(WORD_RE.findall(clean))
    if (
        not 45 <= n <= 500
        or masked > 0.20 * n
        or pii_counts(clean)
        or len(WORD_RE.findall(text)) != n
        or _PERSONAL.search(clean)
    ):
        return None
    return clean, masked


def select(root, db, source):
    parent, rows = cohort.load(db, source)
    if parent["scope"] != "benchmark" or parent["study"] != "smigiel-main":
        raise ValueError("Wymagana próba główna Śmigiel.")
    folder = root / "sources" / "benchmark" / "smigiel"
    benchmark._integrity(folder)
    data = (folder / "sample.jsonl").read_bytes()
    if reg.digest(data) != PUBLIC_SHA:
        raise ValueError("Nieznany plik publiczny. Odmowa eksportu.")
    by_id = {m["id"]: m for m in rows}
    pairs = defaultdict(lambda: defaultdict(lambda: [[], []]))
    for line in data.splitlines():
        r = json.loads(line)
        m = by_id[r["id"]]
        if (
            reg.digest(r["text"].encode()) != m["sha256"]
            or m["source"] != benchmark.SOURCE
            or m["label"] != r["label"]
            or m["license"] != benchmark.LICENSE
            or m["privacy"] != "cleared"
            or m["quality"] != "approved"
            or m["scope"] != "benchmark"
            or m["source_split"] != r["split"]
        ):
            raise ValueError("Nieprawidłowy rekord źródłowy.")
        filtered = screen(r["text"])
        if not filtered:
            continue
        band = sum(r["word_count"] >= b for b in (60, 90, 120, 180))
        pairs[m["partition"]][r["split"], band][r["key"]].append((m, *filtered))
    chosen = {}
    for role in reg.SPLITS:
        paired = []
        for left, right in pairs[role].values():

            def key(x):
                return reg.digest([PROTOCOL, x[0]["id"]])

            paired.extend(zip(sorted(left, key=key), sorted(right, key=key)))
        chosen[role] = sorted(
            paired, key=lambda pair: reg.digest([PROTOCOL, *[x[0]["id"] for x in pair]])
        )[: (100 if role == "calibration" else 130)]

    def cost():
        return sum(m["word_count"] for role in chosen.values() for pair in role for m, _, _ in pair)

    while cost() > MAX_WORDS:
        # Keep the threshold-estimation sample fixed. Drop complete length pairs.
        group = max(("development", "test"), key=lambda k: len(chosen[k]))
        chosen[group].pop()
    if len(chosen["calibration"]) < 100 or min(map(len, chosen.values())) < 75:
        raise ValueError("Za mało rekordów do podziału w ramach budżetu.")
    return [
        (m, text, masked)
        for role in reg.SPLITS
        for pair in chosen[role]
        for m, text, masked in pair
    ]


def _proof(selected):
    return dict(
        protocol=PROTOCOL,
        public_sha=PUBLIC_SHA,
        input_sha=reg.digest(
            [[m["id"], m["partition"], reg.digest(t.encode())] for m, t, _ in selected]
        ),
        documents=len(selected),
        masked_tokens=sum(k for _, _, k in selected),
        words=sum(len(WORD_RE.findall(t)) for _, t, _ in selected),
        partitions=dict(Counter(m["partition"] for m, _, _ in selected)),
        max_words=MAX_WORDS,
        source=benchmark.SOURCE,
        license=benchmark.LICENSE,
        attribution=benchmark.ATTRIBUTION,
    )


def stage(root, name, source, *, freeze=False):
    """Freeze local-only, masked inputs. No account access or network."""
    with reg.database(root, write=freeze) as db:
        selected = select(root, db, source)
        receipt = _proof(selected)
        if freeze:
            records = []
            for original, text, _ in selected:
                meta = reg._metadata(
                    dict(
                        original,
                        id="masked-" + original["id"],
                        parent_id=original["id"],
                        sha256=reg.digest(text.encode()),
                        provenance=f"{PROTOCOL}/{original['provenance']}",
                        permissions=dict(local_analysis=True),
                    ),
                    scope="benchmark",
                )
                reg.insert(db, meta)
                reg.attach(db, meta, auxiliary.fragment(text), trusted_fixture=True)
                records.append(meta)
            study = cohort.freeze(db, name, records, study=PROTOCOL)
            reg.log(db, name, "pilot-freeze", receipt)
            receipt["cohort"] = study
        return receipt


def verify_account():
    expected = os.environ.get("JSA_COLAB_ACCOUNT", "").strip().casefold()
    if not expected or "@" not in expected:
        raise PermissionError("Wskaż oczekiwane konto w zmiennej JSA_COLAB_ACCOUNT.")
    result = subprocess.run(
        ["colab", "whoami"], stdin=subprocess.DEVNULL, timeout=60, text=True, capture_output=True
    )
    found = re.findall(r"^Email:\s*(\S+)\s*$", result.stdout, flags=re.M | re.I)
    if result.returncode or len(found) != 1 or found[0].casefold() != expected:
        raise PermissionError("Nie potwierdzono oczekiwanego konta Colab.")
    return reg.digest(expected.encode())


def execute(root, name, source, *, confirm_sha=None):
    """Only explicit confirmation of this input digest can start one T4."""
    with reg.database(root) as db:
        selected = select(root, db, source)
        proof = _proof(selected)
        manifest, rows = cohort.load(db, name)
        if (
            manifest["study"] != PROTOCOL
            or manifest["scope"] != "benchmark"
            or proof["words"] > MAX_WORDS
            or len(rows) != proof["documents"]
        ):
            raise PermissionError("Nieprawidłowa próba pilotażowa.")
        approved = {m["id"]: (m["partition"], text) for m, text, _ in selected}
        docs = []
        for row in rows:
            role, text = approved[row["parent_id"]]
            if (
                role != row["partition"]
                or row["id"] != "masked-" + row["parent_id"]
                or row["sha256"] != reg.digest(text.encode())
                or row["scope"] != "benchmark"
                or row["source"] != benchmark.SOURCE
                or row["license"] != benchmark.LICENSE
            ):
                raise PermissionError("Rozbieżność z wykazem dopuszczonym do pomiaru.")
            # This volatile, single-use grant never changes registry permissions.
            docs.append(
                dict(row, **auxiliary.fragment(text))
                | {"permissions": dict(local_analysis=True, remote_inference=True)}
            )
        settings = dict(batch_size=len(docs), max_words=MAX_WORDS)
        plan = batch.score(docs, root / "checkpoints", **settings)
        if plan["batches"] > 1 or plan["blocked"] or plan["words"] != proof["words"]:
            raise PermissionError("Niezgodny plan sesji pilotażowej.")
        if confirm_sha is None or not plan["batches"]:
            return dict(proof, plan=plan)
        if confirm_sha != proof["input_sha"]:
            raise PermissionError("Potwierdzenie musi pasować do planu.")
        account = verify_account()
        receipt = reg.private(root / "transfers")
        grant = receipt / (PROTOCOL + "-started.json")
        reg.publish(
            grant,
            dict(
                proof,
                at=reg.now(),
                account_hash=account,
                dataset=manifest["fingerprint"],
                plan=plan,
            ),
        )

        @contextmanager
        def publication():
            with reg.database(root, write=True) as db_current:
                updated, _ = cohort.load(db_current, name)
                if updated["fingerprint"] != manifest["fingerprint"]:
                    raise PermissionError("Zmiana dopuszczonej próbki.")
                yield

        @contextmanager
        def authorize():
            if verify_account() != account:
                raise PermissionError("Zmiana konta przed uruchomieniem sesji.")
            with publication():
                yield

        result = batch.score(
            docs,
            root / "checkpoints",
            execute=True,
            expected_plan=plan,
            transfer_guard=authorize,
            publication=publication,
            **settings,
        )
        reg.publish(
            receipt / (PROTOCOL + "-finished.json"), dict(proof, at=reg.now(), result=result)
        )
        return dict(proof, result=result)
