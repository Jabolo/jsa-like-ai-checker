"""Descriptive measurements and independent-family human reference summaries.

Offsets use the v2 word definition over non-excluded paragraphs in reading order.
No labels, source metadata or vocabulary enter the feature vector. The human
reference is descriptive and is intentionally separate from the classifier.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from math import fsum, isfinite, sqrt
from statistics import median
import re

from ..engine import MEASUREMENT_PATTERNS
from ..parser import WORD_RE
from ..passages import SIZES, length, merge, word_losses

LOCAL_FEATURES = (
    "word_length_mean",
    "word_length_cv",
    "sentence_length_mean",
    "sentence_length_cv",
    "lexical_diversity",
    "repeated_trigram_rate",
    "comma_rate",
    "numeric_rate",
    "measurement_rate",
    "citation_rate",
    "function_word_rate",
)
NEURAL_FEATURES = ("nll_mean", "token_loss_sd", "tokens_per_word")
CHAPTERS = frozenset(
    "abstract introduction literature aim methods results discussion conclusions other".split()
)
MIN_FAMILIES = 5

_ABBREVIATIONS = frozenset(
    "np tj tzn m in i itp itd dr prof mgr inż r ul s str wyd red zob por ok rys tab nr al".split()
)
_FUNCTION_WORDS = frozenset(
    "a ale albo ani bądź bez bo by dla do gdy i ich jak jako je jednak jest są że "
    "na nad nie o od oraz po pod przez przy się tak to w we z za ze lub czy".split()
)
_END = re.compile(r"[!?…]|\.(?=$|\s|[”’»\)])")
_CITATION = re.compile(
    r"\[\s*\d+(?:\s*[,;–-]\s*\d+)*\s*\]|"
    r"\([A-ZĄĆĘŁŃÓŚŹŻ][^()\n]{0,80}?\b(?:19|20)\d{2}[a-z]?\s*\)"
)


def _paragraph(row, matches, neural):
    """Align observable signals to words; discarded field metadata is not a feature."""
    text = row["text"]
    ends = [m.end() for m in matches]

    def word_index(pos):
        return min(len(ends) - 1, bisect_right(ends, pos))

    measures = {m.span("value") for pattern in MEASUREMENT_PATTERNS for m in pattern.finditer(text)}
    measured = {word_index(start) for start, _ in measures}
    citations = {word_index(m.start()) for m in _CITATION.finditer(text)}
    losses = word_losses(row) if neural else None
    squares = [0.0] * len(matches)
    if neural:
        # Keep all tokenizer observations, including multiple subwords sharing offsets.
        for start, _, nll in row["evidence"]:
            squares[word_index(start)] += nll * nll
    for i, m in enumerate(matches):
        word = m.group().casefold()
        final = i == len(matches) - 1
        gap = text[m.end() :] if final else text[m.end() : matches[i + 1].start()]
        # A punctuation-based proxy. Decimal points, initials and common Polish
        # abbreviations should not each create a separate sentence.
        boundary = final or (
            bool(_END.search(gap))
            and not (
                gap.startswith(".")
                and (
                    word in _ABBREVIATIONS
                    or (len(word) == 1 and word.isalpha())
                    or (
                        gap == "."
                        and word.isdecimal()
                        and not final
                        and matches[i + 1].group().isdecimal()
                    )
                )
            )
        )
        comma = "," in gap and not (
            gap == "," and word.isdecimal() and not final and matches[i + 1].group().isdecimal()
        )
        yield (
            word,
            boundary,
            comma,
            i in measured,
            i in citations,
            ((*losses[i], squares[i]) if neural else None),
        )


def _mean_cv(values):
    mean = sum(values) / len(values)
    return mean, sqrt(fsum((value - mean) ** 2 for value in values) / len(values)) / mean


def _diversity(words, width=50):
    """Moving-average type/token ratio, shortening the window for short passages."""
    size = min(width, len(words))
    counts = Counter(words[:size])
    total = len(counts)
    for i in range(size, len(words)):
        before = words[i - size]
        counts[before] -= 1
        if not counts[before]:
            del counts[before]
        counts[words[i]] += 1
        total += len(counts)
    return total / (size * (len(words) - size + 1))


def _values(block, neural):
    words, stops, commas, measures, citations, evidence = zip(*block)
    n = len(words)
    lengths = []
    left = 0
    for i, stop in enumerate(stops, 1):
        if stop or i == n:
            lengths.append(i - left)
            left = i
    mean_word, cv_word = _mean_cv([len(w) for w in words])
    mean_sentence, cv_sentence = _mean_cv(lengths)
    distinct = len(set(zip(words, words[1:], words[2:])))
    values = dict(
        word_length_mean=mean_word,
        word_length_cv=cv_word,
        sentence_length_mean=mean_sentence,
        sentence_length_cv=cv_sentence,
        lexical_diversity=_diversity(words),
        repeated_trigram_rate=1.0 - distinct / (n - 2) if n >= 3 else 0.0,
        comma_rate=sum(commas) / n,
        numeric_rate=sum(any(c.isdigit() for c in w) for w in words) / n,
        measurement_rate=sum(measures) / n,
        citation_rate=sum(citations) / n,
        function_word_rate=sum(w in _FUNCTION_WORDS for w in words) / n,
    )
    if neural:
        losses, counts, squares = zip(*evidence)
        count = sum(counts)
        if count == 0:
            return None
        mean = fsum(losses) / count
        values.update(
            nll_mean=mean,
            token_loss_sd=sqrt(max(0.0, fsum(squares) / count - mean**2)),
            tokens_per_word=count / n,
        )
    if not all(map(isfinite, values.values())):
        raise ValueError("Non-finite research features")
    return values


def _windows(stream, offset, chapter, opening, neural):
    """50% strides plus one end-aligned tail, or one short standalone span."""
    n = len(stream)
    if not n:
        return
    for size in (n,) if n < min(SIZES) else SIZES:
        last = n - size
        if last < 0:
            continue
        stride = max(1, size // 2)
        for start in range(0, last + stride, stride):
            start = min(start, last)
            values = _values(stream[start : start + size], neural)
            if values is not None:
                yield dict(
                    start=offset + start,
                    end=offset + start + size,
                    chapter_type=chapter,
                    opening=opening and start == 0,
                    values=values,
                )


def extract(document, *, neural=False):
    """Return all narrative windows. One word suffices for descriptive local use.

    In neural mode a paragraph with no v2 score starts a gap. Do not silently
    join the two sides of a gap, compact its word offsets, or impute losses.
    Paragraph Top-10 and curvature are intentionally excluded: v2 did not
    retain enough per-token information to assign them to a sub-paragraph.
    """
    units = []
    section = None
    offset = 0
    stream = []
    opening = True
    for row in document["paragraphs"]:
        if row.get("excluded"):
            continue
        matches = list(WORD_RE.finditer(row["text"]))
        n = len(matches)
        if n != row.get("word_count", n):
            raise ValueError("Narrative word count does not match the extracted paragraph")
        if not n:
            continue
        chapter = row.get("chapter_type", "other")
        key = (row["section_id"], chapter if chapter in CHAPTERS else "other")
        supported = not neural or row.get("neural") is not None
        if section != key or not supported:
            if stream:
                units.extend(_windows(stream, offset, section[1], opening, neural))
                offset += len(stream)
                stream = []
            if section != key:
                opening = True
            section = key
        if not supported:
            offset += n
            opening = False
            continue
        stream.extend(_paragraph(row, matches, neural))
    if stream:
        units.extend(_windows(stream, offset, section[1], opening, neural))
    return units


def _key(record, unit):
    count = unit["end"] - unit["start"]
    if count <= 0 or unit["start"] < 0:
        raise ValueError("Invalid feature interval")
    size = (
        "1-44" if count < 45 else "45-89" if count < 90 else "90-149" if count < 150 else str(count)
    )
    discipline = record.get("discipline") or "other"
    if not isinstance(discipline, str) or not re.fullmatch(
        r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}", discipline
    ):
        raise ValueError("Discipline must be a non-identifying registry code")
    if unit["chapter_type"] not in CHAPTERS or type(unit["opening"]) is not bool:
        raise ValueError("Invalid reference stratum")
    return (size, unit["chapter_type"], discipline, unit["opening"])


def _levels(record, unit):
    # Stay within comparable lengths. Never substitute arbitrary long passages
    # for very short material, even in a small pilot.
    key = _key(record, unit)
    for i, level in enumerate(("exact", "chapter_discipline", "chapter", "size")):
        yield level, key[: 4 - i] + (None,) * i


def _quantile(ordered, fraction):
    position = fraction * (len(ordered) - 1)
    left = int(position)
    right = min(left + 1, len(ordered) - 1)
    return ordered[left] + (position - left) * (ordered[right] - ordered[left])


def _stats(values):
    ordered = sorted(values)
    center = median(ordered)
    return dict(
        median=center,
        mad=median(abs(x - center) for x in ordered),
        q05=_quantile(ordered, 0.05),
        q95=_quantile(ordered, 0.95),
    )


def _unit_values(unit, names):
    values = unit["values"]
    keys = set(values)
    if (
        keys not in (set(LOCAL_FEATURES), set(LOCAL_FEATURES + NEURAL_FEATURES))
        or (names and keys != set(names))
        or any(isinstance(v, bool) or not isfinite(v) for v in values.values())
    ):
        raise ValueError("Mixed backends or invalid research feature schema")
    return values


def _family_groups(controls):
    """Collapse transitive author/family/content links without exporting identities."""
    roots = list(range(len(controls)))
    seen = {}

    def find(i):
        while roots[i] != i:
            roots[i] = roots[roots[i]]
            i = roots[i]
        return i

    for i, record in enumerate(controls):
        if record.get("spans"):
            raise ValueError("A reference control cannot have intervention annotations")
        for field in ("family_id", "author_id", "sha256", "normalized_sha256"):
            value = record.get(field)
            if value is None and field != "family_id":
                continue
            if not isinstance(value, str) or value.strip().casefold() in {"", "unknown"}:
                raise ValueError("Missing or invalid control identity")
            token = field, value.strip().casefold()
            prior = seen.setdefault(token, i)
            roots[find(i)] = find(prior)
    return [find(i) for i in range(len(controls))]


def fit_reference(records):
    """Build family-balanced control distributions, never fitting on validation data.

    Each family contributes the median of its observations for each stratum.
    Empirical 5th/95th percentiles therefore refer to family medians, not
    predictive confidence bounds. Keep counts of both families and windows.
    """
    strata = defaultdict(lambda: defaultdict(list))
    family_ids = set()
    documents = 0
    names = []
    controls = [
        r
        for r in records
        if r["partition"] == "development" and r["label"] in {"human", "historical"}
    ]
    for record, family in zip(controls, _family_groups(controls), strict=True):
        if not record["units"]:
            continue
        family_ids.add(family)
        documents += 1
        for unit in record["units"]:
            values = _unit_values(unit, names)
            if not names:
                names = sorted(values)
            for _, key in _levels(record, unit):
                strata[key][family].append(values)
    groups = []
    for key, families in sorted(strata.items(), key=lambda item: repr(item[0])):
        if len(families) < MIN_FAMILIES:
            continue
        stats = {
            name: _stats(median(row[name] for row in rows) for rows in families.values())
            for name in names
        }
        size, chapter, discipline, opening = key
        groups.append(
            dict(
                size=size,
                chapter_type=chapter,
                discipline=discipline,
                opening=opening,
                families=len(families),
                units=sum(map(len, families.values())),
                stats=stats,
            )
        )
    return dict(
        version=1,
        features=names,
        family_count=len(family_ids),
        document_count=documents,
        min_families=MIN_FAMILIES,
        groups=groups,
    )


def _coverage(units):
    matched = [u for u in units if u["z"]]
    measured_words = length(merge((u["start"], u["end"]) for u in units))
    matched_words = length(merge((u["start"], u["end"]) for u in matched))
    return dict(
        total_units=len(units),
        matched_units=len(matched),
        measured_words=measured_words,
        matched_words=matched_words,
        coverage_pct=100 * matched_words / measured_words if measured_words else None,
    )


def compare(record, profile):
    """Report signed deviations and disjoint word coverage, never a probability."""
    if profile["version"] != 1:
        raise ValueError("Unsupported reference schema")
    minimum = max(MIN_FAMILIES, profile["min_families"])
    index = {
        (g["size"], g["chapter_type"], g["discipline"], g["opening"]): g
        for g in profile["groups"]
        if g["families"] >= minimum
    }
    units = []
    chapters = defaultdict(list)
    deviations = defaultdict(list)
    names = profile["features"]
    for unit in record["units"]:
        values = _unit_values(unit, names)
        out = {k: unit[k] for k in ("start", "end", "chapter_type")}
        out.update(level="none", families=0, z={})
        for level, key in _levels(record, unit):
            group = index.get(key)
            if not group:
                continue
            z = {}
            for name in names:
                stats = group["stats"][name]
                if stats["mad"] > 1e-9:
                    z[name] = (values[name] - stats["median"]) / (1.4826 * stats["mad"])
            if z:
                out.update(level=level, families=group["families"], z=z)
                for name, value in z.items():
                    deviations[name].append(value)
                break
        units.append(out)
        chapters[out["chapter_type"]].append(out)
    return dict(
        reference_families=profile["family_count"],
        **_coverage(units),
        features=[
            dict(name=name, median_z=median(scores), matched_units=len(scores))
            for name, scores in sorted(deviations.items())
        ],
        chapters=[
            dict(chapter_type=chapter, **_coverage(block)) for chapter, block in chapters.items()
        ],
        units=units,
    )
