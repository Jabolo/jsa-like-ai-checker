"""Descriptive measurement strata for v3.1. Independent of frozen v3 scores."""

import re


# Consume exponents together with the mantissa. A minus between digits
# (e.g. 10-12) is a range separator, unlike the leading sign in -12.
_NUM = (
    r"[+−-]?\d+(?:[.,]\d+)?"
    r"(?:[eE][+−-]?\d+|\s*[×·x]\s*10(?:\s*\^\s*[+−-]?\d+|\s*[+−-]\d+|[⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+))?"
)
_VALUE = re.compile(rf"(?<![\w.,]){_NUM}")
# Case matters for SI symbols. Accept common plain-text micro prefixes and
# superscripts. Recognize compound denominators without swallowing prose.
_SYMBOL = (
    r"(?:[fpnuµμmcdhkMGT]?(?:g|mol|[lL]|m|s|Pa|N|J|W|V|A|Hz|Ω|F|H|C|S|T|Bq|Gy|Sv|Wb|cd|lm|lx|rad)"
    r"|K|bar|atm|eV|mmHg|dB[A]?|°\s*[CF]|°|min|h|rpm|obr\.?|%|‰|"
    r"(?i:[kmgt]?i?b|[kmgt]?bps|op\.?|req\.?|żąd\.?|pln|eur|usd))"
    r"(?:[⁻⁺]?[¹²³]|\^?[−-]?[123])?"
)
# Require a space before bare S and C to avoid sedimentation labels
# and alphanumeric isolate identifiers. Keep prefixed units and °C.
_UNIT = re.compile(rf"(?![SC]\b)\s*{_SYMBOL}(?:\s*[/·⋅]\s*{_SYMBOL})*(?![\w/]|\.in\.)")
_SHARED = re.compile(r"\s*(?:i|oraz|do|[–—−\-÷±×]|,(?=\s)|\+/-)\s*", re.I)
_P = re.compile(rf"(?<!\w)[pP]\s*(?:<=|>=|[=<>≤≥])\s*({_NUM})(?!\w|[.,]\d)")
_CI_NAME = r"(?:CI|przedział\s+ufności)\b"
_LEVEL = re.compile(rf"\s*%\s*{_CI_NAME}", re.I)
_CI = re.compile(
    rf"\b{_CI_NAME}\s*+(?:(\d+)\s*%)?\s*+[:=]?\s*+[\[(]?\s*+"
    rf"({_NUM})\s*(?:[–—−\-;]|,(?=\s)|do)\s*({_NUM})(?!\w|[.,]\d)",
    re.I,
)


def measurement_count(text: str) -> int:
    """Count distinct written value locations, including repeated magnitudes.

    Use min(2, count) for M0/M1/M2. This is a Polish notation heuristic,
    not dimensional analysis. A trailing unit also qualifies an adjacent
    list, range or uncertainty. CI endpoints count, confidence levels do not.
    """
    starts = {m.start(1) for m in _P.finditer(text)}
    levels = set()
    for m in _CI.finditer(text):
        levels.add(m.start(1))
        starts.update((m.start(2), m.start(3)))

    pending = []
    end = 0
    for value in _VALUE.finditer(text):
        if pending and not _SHARED.fullmatch(text, end, value.start()):
            pending.clear()
        pending.append(value.start())
        end = value.end()
        if value.start() in levels or _LEVEL.match(text, end):
            pending.clear()
        elif _UNIT.match(text, end):
            starts.update(pending)
            pending.clear()
    return len(starts)
