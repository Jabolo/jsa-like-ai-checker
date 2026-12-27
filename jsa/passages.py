"""Experimental reading priorities, independent of the legacy tercile/series rule."""

from bisect import bisect_right
from collections import defaultdict
from math import exp, fsum, isfinite
from statistics import median

from .parser import WORD_RE

SIZES = (150, 300, 600)
CUTOFF = 1.5
MIN_GROUP = 12


def word_losses(p):
    """Assign each token once, by start offset. Leading separators go right."""
    ends = [m.end() for m in WORD_RE.finditer(p["text"])]
    losses = [[] for _ in ends]
    for start, end, loss in p["evidence"]:
        if not (0 <= start < end <= len(p["text"]) and isfinite(loss) and loss >= 0):
            raise ValueError("Błędny zakres lub strata tokenu.")
        losses[min(len(ends) - 1, bisect_right(ends, start))].append(loss)
    if (
        len(ends) != p["word_count"]
        or len(p["evidence"]) != p["neural"]["token_count"]
        or abs(fsum(map(fsum, losses)) - p["neural"]["nll_sum"]) > 1e-5
    ):
        raise ValueError("Niezgodność pomiaru z tekstem.")
    return [(fsum(values), len(values)) for values in losses]


def windows(rows):
    streams = defaultdict(list)
    for p in rows:
        if p["neural"]:
            streams[p["section_id"]].extend(
                (p["id"], i, loss, count) for i, (loss, count) in enumerate(word_losses(p))
            )
    result = []
    for sid, stream in streams.items():
        chapter = next(p["chapter_id"] for p in rows if p["section_id"] == sid)
        for size in SIZES:
            last = len(stream) - size
            if last < 0:
                continue
            # Anchor the final window to the end, even for an uneven tail.
            for start in sorted(set(range(0, last + 1, size // 2)) | {last}):
                block = stream[start : start + size]
                count = sum(t[3] for t in block)
                if not count:
                    continue
                nll = fsum(t[2] for t in block) / count
                parts = []
                for pid, i, _, _ in block:
                    if not parts or parts[-1][0] != pid:
                        parts.append([pid, i, i + 1])
                    else:
                        parts[-1][2] = i + 1
                result.append(
                    dict(
                        id=f"w_{len(result) + 1}",
                        section_id=sid,
                        chapter_id=chapter,
                        size=size,
                        opening=start == 0,
                        parts=parts,
                        token_count=count,
                        nll_mean=nll,
                        ppl=exp(nll),
                    )
                )
    return result


def units(rows, passages):
    for p in rows:
        if p.get("neural") and not p["short_paragraph"]:
            bucket = "short" if p["word_count"] < 90 else "mid" if p["word_count"] < 180 else "long"
            yield p, ("paragraph", p["opening"], bucket, p["kind"]), p["neural"]["nll_mean"]
    for w in passages:
        yield w, (str(w["size"]), w["opening"]), w["nll_mean"]


def distributions(sources):
    groups = defaultdict(list)
    for source in sources:
        for _, key, value in units(source["paragraphs"], source["windows"]):
            if not isfinite(value):
                raise ValueError("Nieprawidłowy pomiar referencyjny.")
            for length in range(1, len(key) + 1):
                groups[key[:length]].append(value)
    stats = {}
    for key, values in groups.items():
        if len(values) >= MIN_GROUP:
            center = median(values)
            scale = 1.4826 * median(abs(x - center) for x in values)
            if scale > 1e-9:
                stats[key] = (center, scale, len(values))
    return stats


def merge(spans):
    union = []
    for a, b in sorted(spans):
        if union and a <= union[-1][1]:
            union[-1][1] = max(union[-1][1], b)
        else:
            union.append([a, b])
    return union


def length(spans):
    return sum(b - a for a, b in spans)


def select(rows, passages, cutoff=CUTOFF, sizes=SIZES, commit=False):
    """Union of word intervals, regardless of how many windows overlap."""
    coverage, selected, eligible = defaultdict(list), defaultdict(list), defaultdict(list)

    def high(unit):
        return unit.get("priority") is not None and unit["priority"] >= cutoff

    for w in passages:
        if w["size"] not in sizes:
            continue
        if commit:
            w["selected"] = high(w)
        for pid, a, b in w["parts"]:
            coverage[pid].append((a, b))
            if w.get("priority") is not None:
                eligible[pid].append((a, b))
            if high(w):
                selected[pid].append((a, b))
    total = 0
    for p in rows:
        individual = high(p)
        spans = merge(selected[p["id"]])
        unique = [[0, p["word_count"]]] if individual else spans
        total += length(unique)
        if commit:
            reviewable = (
                p["word_count"]
                if p.get("priority") is not None
                else length(merge(eligible[p["id"]]))
            )
            p.update(
                eligible_words=reviewable,
                individual=individual,
                spans=unique,
                selected_words=length(unique),
                passage_words=length(spans),
                window_words=length(merge(coverage[p["id"]])),
            )
    return total


def summarize(rows):
    narrative = [p for p in rows if not p["excluded"]]
    scored = [p for p in narrative if p["neural"]]
    return dict(
        total_words=sum(p["word_count"] for p in narrative),
        excluded_words=sum(p["word_count"] for p in rows if p["excluded"]),
        scored_words=sum(p["word_count"] for p in scored),
        paragraphs=len(narrative),
        scored_paragraphs=len(scored),
        selected_paragraphs=sum(bool(p["selected_words"]) for p in scored),
        individual_words=sum(p["word_count"] for p in scored if p["individual"]),
        citations=sum(p["citations"] for p in rows),
        **{
            k: sum(p[k] for p in scored)
            for k in ("selected_words", "window_words", "passage_words", "eligible_words")
        },
    )


def analyze(data, references=()):
    rows = data["paragraphs"]
    seen = set()
    for p in rows:
        p["opening"] = p["section_id"] not in seen
        if not p["excluded"]:
            seen.add(p["section_id"])
        p.pop("priority", None)
        p.pop("peer_group", None)
    passages = data["windows"] = windows(rows)
    stats = distributions(references or [data])
    for unit, key, value in units(rows, passages):
        while key and key not in stats:
            key = key[:-1]
        if key:
            center, scale, n = stats[key]
            unit.update(
                priority=(center - value) / scale,
                peer_group=dict(key=list(key), n=n, center=center, scale=scale),
            )
    select(rows, passages, commit=True)
    data["summary"] = summarize(rows)
    titles = {s["id"]: s["title"] for s in data["sections"]}
    groups = defaultdict(list)
    for p in rows:
        groups[p["chapter_id"]].append(p)
    data["chapters"] = [
        dict(id=k, title=titles[k], **summarize(group)) for k, group in groups.items()
    ]
    data["sensitivity"] = [
        dict(label=label, selected_words=select(rows, passages, cutoff, sizes))
        for label, cutoff, sizes in [
            ("Same akapity", CUTOFF, ()),
            *((f"Akapity + {s} słów", CUTOFF, (s,)) for s in SIZES),
            ("Wszystkie · 1,0", 1.0, SIZES),
            ("Wszystkie · 1,5", CUTOFF, SIZES),
            ("Wszystkie · 2,0", 2.0, SIZES),
        ]
    ]
    source = f"Zbiór referencyjny ({len(references)} prac)" if references else "Tylko ten dokument"
    data["method"] = (
        f"{source}. Priorytet lektury otrzymują akapity od {data['meta']['min_words']} słów "
        "oraz okna 150, 300 i 600 słów z wyjątkowo niską średnią stratą tokenów (log PPL). "
        "Próg roboczy to mediana minus 1,5 × 1,4826 × MAD. Grupy od 12 obserwacji uwzględniają "
        "rozmiar okna i początek sekcji, a dla akapitów również długość i pomiary. "
        "Przy małej grupie lub zerowym rozrzucie kolejno pomijamy rodzaj, długość akapitu i pozycję. "
        "Bez wystarczającej grupy nie wyznaczamy priorytetu. Okna przesuwają się o połowę długości, "
        "ostatnie kończy się na końcu sekcji. Nakładające się słowa liczymy raz. "
        "Nie ustalono trafności ani prawdopodobieństwa autorstwa AI."
    )
    return data
