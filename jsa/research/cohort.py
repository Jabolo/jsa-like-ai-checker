"""Frozen cohorts. Revisions, authors and near copies cannot cross a boundary."""

from collections import Counter, defaultdict
from hashlib import blake2b
from heapq import nsmallest
import json
import unicodedata

from ..parser import WORD_RE
from . import registry as reg


def fingerprint(doc):
    text = " ".join(p["text"] for p in doc["paragraphs"] if not p["excluded"])
    tokens = WORD_RE.findall(unicodedata.normalize("NFKC", text).casefold())
    if not tokens:
        raise ValueError("Brak narracji.")
    grams = (tokens[i : i + 5] for i in range(max(1, len(tokens) - 4)))
    return sorted(
        set(
            nsmallest(
                128, {blake2b(" ".join(g).encode(), digest_size=8).hexdigest() for g in grams}
            )
        )
    )


def links(record):
    """Metadata can impose restrictions even before extraction is approved."""
    return [
        reg.digest([key, record[key].strip().casefold()])
        for key in ("id", "family_id", "author_id", "sha256", "normalized_sha256")
        if record.get(key)
    ]


def _sketch(db, record):
    if record.get("quality") != "approved" or record.get("privacy") != "cleared":
        return []
    return fingerprint(reg.get(db, record["id"], full=True))


def _expanded(record, archived):
    keys = links(record)
    return {linked for key in keys for linked in archived.get(key, (key,))}


def groups(rows, sketches, archived=None):
    leader = {m["id"]: m["id"] for m in rows}

    def find(k):
        while leader[k] != k:
            leader[k] = leader[leader[k]]
            k = leader[k]
        return k

    def union(a, b):
        x, y = sorted((find(a), find(b)))
        leader[y] = x

    owners = {}
    inverted = defaultdict(list)
    near = []
    for m in rows:
        k = m["id"]
        for value in _expanded(m, archived or {}):
            union(k, owners.setdefault(value, k))
        hits = Counter()
        for g in sketches[k]:
            hits.update(inverted[g])
            inverted[g].append(k)
        for other, count in hits.items():
            # Conservative candidate screen. Confirm using the bottom-k union.
            if count < 0.4 * min(len(sketches[k]), len(sketches[other])):
                continue
            left, right = set(sketches[k]), set(sketches[other])
            sample = set(sorted(left | right)[:128])
            similarity = len(sample & left & right) / len(sample)
            if similarity >= 0.75:
                union(k, other)
                near.append((k, other, round(similarity, 3)))
    grouped = defaultdict(list)
    for m in rows:
        grouped[find(m["id"])].append(m)
    return list(grouped.values()), near


def _allocate(families, seed, ratios):
    by_class = defaultdict(list)
    placement = {}
    for group in families:
        forced = {m["partition"] for m in group if m.get("partition")}
        if any(m.get("development_only") for m in group):
            forced.add("development")
        if len(forced) > 1:
            raise ValueError("Powiązane prace mają sprzeczne przypisania do zbiorów.")
        if forced:
            placement.update(dict.fromkeys((m["id"] for m in group), forced.pop()))
        else:
            control = any(m["label"] in ("human", "historical") for m in group)
            positive = any(m["label"] in ("machine", "mixed") for m in group)
            by_class[(control, positive)].append(group)
    for pool in by_class.values():
        # Deterministic largest-remainder quotas per class at the family level.
        counts = [int(len(pool) * r / sum(ratios)) for r in ratios]
        remainders = [len(pool) * r % sum(ratios) for r in ratios]
        for i in sorted(range(3), key=lambda j: -remainders[j])[: len(pool) - sum(counts)]:
            counts[i] += 1
        if len(pool) >= sum(r > 0 for r in ratios):
            for i, r in enumerate(ratios):
                if r and not counts[i]:
                    counts[counts.index(max(counts))] -= 1
                    counts[i] = 1
        ordered = sorted(pool, key=lambda g: reg.digest([seed, sorted(m["id"] for m in g)]))
        for split, n in zip(reg.SPLITS, counts):
            for group in ordered[:n]:
                placement.update(dict.fromkeys((m["id"] for m in group), split))
            del ordered[:n]
    return placement


def _history(db, scope):
    prior = {}
    old_items = {}
    # A previous allocation is binding across snapshots of this research registry.
    # A separate, predeclared challenge may reuse training rows, never move them.
    for saved, sha in db.execute("SELECT manifest,sha FROM datasets"):
        if reg.digest(saved) != sha:
            raise ValueError("Niezgodny wcześniejszy podział.")
        d = json.loads(saved)
        if d["scope"] == scope:
            for item in d["items"]:
                existing = old_items.get(item["id"], {}).get("links", [])
                old_items[item["id"]] = dict(item, links=sorted(set(existing + item["links"])))
                for token in item["links"]:
                    if prior.setdefault(token, item["partition"]) != item["partition"]:
                        raise ValueError("Niespójne historyczne podziały.")

    return prior, old_items


def _current_groups(db, active, *, compare=True):
    prior, previous = _history(db, "thesis")
    archived = reg.linked_sets(r["links"] for r in previous.values())
    sketches = {m["id"]: _sketch(db, m) if compare else [] for m in active}
    components, _ = groups(active, sketches, archived)
    for group in components:
        tokens = {t for m in group for t in _expanded(m, archived)}
        roles = {prior[t] for t in tokens if t in prior}
        roles.update(m["partition"] for m in group if m.get("partition"))
        yield group, roles, tokens


def assigned(db, key):
    """Preregistration and allocation use the same transitive identity rules."""
    for group, roles, _ in _current_groups(db, reg.all_meta(db, "thesis")):
        if any(m["id"] == key for m in group):
            return bool(roles)
    raise ValueError("Brak aktywnego źródła.")


def _relatives(db, records):
    # The persisted manifest never changes. If later evidence merges distinct
    # groups, the independence claim and every derived report become unusable.
    lookup = {m["id"]: m for m in records}
    active = reg.all_meta(db, "thesis")
    # A new snapshot can contain evidence about an existing family even
    # after its bridging record was withdrawn. Use archived hashes only.
    compare = any(m["id"] not in lookup for m in active)
    extra = []
    linked = defaultdict(set)
    for group, roles, tokens in _current_groups(db, active, compare=compare):
        inside = [lookup[m["id"]] for m in group if m["id"] in lookup]
        if not inside:
            continue
        if any(m.get("development_only") for m in group):
            roles.add("development")
        if len(roles) != 1 or len({m["group"] for m in inside}) != 1:
            raise ValueError("Nowe powiązanie narusza niezależność zamrożonego podziału.")
        extra.extend(m["id"] for m in group if m["id"] not in lookup)
        linked[inside[0]["partition"]].update(tokens)
    return extra, linked


def effective_links(manifest, partition=None):
    """Use a single identity boundary for readers, interventions and test locks."""
    result = {
        token
        for item in manifest["items"]
        if partition is None or item["partition"] == partition
        for token in item["links"]
    }
    for role, keys in manifest.get("related_links", {}).items():
        if partition is None or role == partition:
            result.update(keys)
    return result


def load(db, name):
    row = db.execute("SELECT manifest,sha FROM datasets WHERE name=?", (reg.code(name),)).fetchone()
    if not row or reg.digest(row[0]) != row[1]:
        raise ValueError("Brak spójnego, zamrożonego zbioru danych.")
    manifest = json.loads(row[0])
    if manifest["name"] != name:
        raise ValueError("Niezgodna nazwa podziału.")
    records = []
    for ref in manifest["items"]:
        m = reg.get(db, ref["id"])
        if reg.digest(m) != ref["meta_sha"]:
            raise ValueError("Po podziale zmieniła się zgoda lub wersja dokumentu.")
        m.update(partition=ref["partition"], group=ref["group"])
        records.append(m)
    if manifest["scope"] == "thesis":
        extra, linked = _relatives(db, records)
        # Expose only additions in memory. Do not edit the stored manifest.
        new = {
            role: sorted(keys - effective_links(manifest, role)) for role, keys in linked.items()
        }
        if any(new.values()):
            manifest["related_links"] = new
        if extra:
            manifest["related_ids"] = extra
    return {**manifest, "fingerprint": row[1]}, records


def doc(db, meta):
    record = reg.get(db, meta["id"], full=True)
    record.update(partition=meta["partition"], group=meta["group"])
    return record


def freeze(db, name, records, *, seed=42, ratios=(60, 20, 20), study=None, holdout=()):
    reg.code(name)
    if db.execute("SELECT 1 FROM datasets WHERE name=?", (name,)).fetchone():
        raise ValueError("Nazwa zamrożonego zbioru jest już zajęta.")
    if not records or len({m["scope"] for m in records}) != 1:
        raise ValueError("Wymagany jeden niepusty rodzaj zbioru.")
    if len({m["id"] for m in records}) != len(records):
        raise ValueError("Powtórzony rekord.")
    if any(x < 0 for x in ratios) or len(ratios) != 3 or sum(ratios) == 0:
        raise ValueError("Niepoprawne proporcje.")
    records = sorted(records, key=lambda m: m["id"])
    scope = records[0]["scope"]
    sketches = {}
    prior, old_items = _history(db, scope)
    constraints = []
    for m in records:
        if (
            m.get("privacy") != "cleared"
            or m.get("quality") != "approved"
            or not m["permissions"]["local_analysis"]
            or not m.get("prepared_sha")
        ):
            raise PermissionError("Do zbioru można włączyć tylko zatwierdzone odczyty.")
        fixed = {prior[token] for token in links(m) if token in prior}
        from .quality import model_family

        fields = {
            k: str(m.get(k, ""))
            for k in ("institution", "discipline", "generator", "year", "degree")
        }
        fields["generator_family"] = model_family(m["generator"])
        if set(holdout) & (set(fields.values()) | {k + "=" + v for k, v in fields.items()}):
            fixed.add("test")
        if m.get("partition"):
            fixed.add(m["partition"])
        if len(fixed) > 1:
            raise ValueError("Kolizja z wcześniejszym podziałem.")
        constraints.append({**m, "partition": next(iter(fixed), None)})
        sketches[m["id"]] = fingerprint(reg.get(db, m["id"], full=True))
    current = {m["id"] for m in records}
    # Include earlier eligible work when closing near-copy groups, even if a
    # caller requests only newly imported documents. Never reopen a withdrawn item.
    for m in reg.all_meta(db, scope):
        key = m["id"]
        if key in current:
            continue
        if key not in old_items:
            if scope != "thesis":
                continue
            # Pending records supply links only. They are never opened here.
            fixed = {prior[t] for t in links(m) if t in prior}
            if m.get("partition"):
                fixed.add(m["partition"])
            if len(fixed) > 1:
                raise ValueError("Sprzeczność z historycznym podziałem.")
            constraints.append(dict(m, partition=next(iter(fixed), None)))
            sketches[key] = _sketch(db, m)
            continue
        if reg.digest(m) != old_items[key]["meta_sha"]:
            raise ValueError("Historyczny rekord zmienił się po podziale.")
        constraints.append(dict(m, partition=old_items[key]["partition"]))
        sketches[key] = fingerprint(reg.get(db, key, full=True))
    archived = reg.linked_sets(r["links"] for r in old_items.values())
    components, near = groups(constraints, sketches, archived)
    near = [p for p in near if p[0] in current or p[1] in current]
    families = [g for g in components if any(m["id"] in current for m in g)]
    assignment = {k: v for k, v in _allocate(families, seed, ratios).items() if k in current}
    group_ids = {}
    combined = {}
    for group in families:
        group_id = reg.digest(sorted(x["id"] for x in group if x["id"] in current))[:24]
        inherited = {
            token
            for item in group
            if item["id"] in old_items
            for token in old_items[item["id"]]["links"]
        }
        if scope == "thesis":
            inherited.update(token for m in group for token in _expanded(m, archived))
        for m in group:
            group_ids[m["id"]] = group_id
            combined[m["id"]] = sorted(set(links(m)) | inherited)
    items = [
        dict(
            id=m["id"],
            meta_sha=reg.digest(m),
            links=combined[m["id"]],
            group=group_ids[m["id"]],
            partition=assignment[m["id"]],
        )
        for m in records
    ]
    manifest = dict(
        name=name,
        scope=scope,
        study=study or scope,
        version=1,
        created=reg.now(),
        seed=seed,
        ratios=list(ratios),
        holdout=sorted(holdout),
        items=items,
        groups=len(families),
        near_pairs=near,
        partitions=dict(Counter(assignment.values())),
    )
    data = reg.encode(manifest)
    db.execute("INSERT INTO datasets VALUES(?,?,?)", (name, data, reg.digest(data)))
    reg.log(db, name, "freeze", manifest)
    return dict(
        name=name,
        scope=scope,
        documents=len(items),
        groups=len(families),
        partitions=manifest["partitions"],
        near_pairs=len(near),
        fingerprint=reg.digest(data),
    )


def split(args, root):
    with reg.database(root, write=True) as db:
        records = reg.all_meta(db, "thesis")
        if args.ids:
            records = [reg.get(db, k) for k in args.ids]
        if any(m["scope"] != "thesis" for m in records):
            raise ValueError("W tym trybie dozwolone są wyłącznie prace.")
        chosen = [
            m for m in records if m.get("quality") == "approved" and m.get("privacy") == "cleared"
        ]
        if args.ids and len(chosen) != len(records):
            raise ValueError("Nie wszystkie podane rekordy są zatwierdzone.")
        ratios = (1, 0, 0) if args.development_only else (60, 20, 20)
        report = freeze(
            db, args.dataset, chosen, seed=args.seed, ratios=ratios, holdout=args.holdout
        )
        if args.development_only and set(report["partitions"]) != {"development"}:
            raise ValueError("Zbiór rozwojowy zawiera pozycję z innego podziału.")
        return dict(report, skipped=len(records) - len(chosen))


def audit(root, scope="thesis", *, detailed=False):
    with reg.database(root) as db:
        rows = reg.all_meta(db, scope)
        derived = {
            m["id"]: fingerprint(reg.get(db, m["id"], full=True))
            for m in rows
            if m.get("word_count")
        }
        families, near = groups([m for m in rows if m["id"] in derived], derived)
        result = dict(
            scope=scope,
            **reg.inventory_stats(rows),
            prepared=sum(bool(m.get("prepared_sha")) for m in rows),
            linked_groups=len(families),
            near_pairs=len(near),
            duplicates=len(derived)
            - len({m["normalized_sha256"] for m in rows if m["id"] in derived}),
            quality_flags=dict(Counter(f for m in rows for f in m.get("quality_flags", []))),
            verified_independence=sum(m["independence"] for m in rows),
            withdrawn=db.execute("SELECT COUNT(*) FROM documents WHERE withdrawn").fetchone()[0],
        )
        if detailed:
            result.update(items=[reg.review_item(m) for m in rows], near=near)
        return result
