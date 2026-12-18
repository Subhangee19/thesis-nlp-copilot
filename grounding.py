"""
grounding.py

Number grounding: find numbers in an answer that do not appear in the tool
results of the same /query run. A number that no tool returned is a likely
hallucination (e.g. v0.4 run 4: "12.4 M EUR" with no 2025 data fetched).

Formats understood in the answer and in tool-result strings:
    1234   1,234   1.234   2,212,650.00   2.212.650,00   8 500 000
    12.4   12,4    12.4 M  12,4 Mio.   7.4 million   250k   1.2 bn
Ambiguous forms such as "1.234" or "1,234" (thousands or decimal) count as
grounded if either reading matches. A rounded scaled number ("7.4 M") is
grounded if a tool value rounds to it at the precision shown.

Known limits (by design, keep in mind when using it for evaluation):
- Derived numbers (sums, differences, percentages) are reported as
  ungrounded, because they are not literally in the tool results.
- Counts are grounded only if they equal the length of a list in the tool
  results or a number in them.
- Dates are split into their parts (2025-04-18 -> 2025, 4, 18), so dates
  from the tool results are grounded, but other dates (e.g. today's) are
  not unless passed in `allowed`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

# Scale words after a number, mapped to their multiplier.
_SCALES = {
    "k": 1e3, "tsd": 1e3, "thousand": 1e3, "tausend": 1e3,
    "m": 1e6, "mio": 1e6, "mn": 1e6, "million": 1e6, "millions": 1e6, "millionen": 1e6,
    "bn": 1e9, "b": 1e9, "mrd": 1e9, "billion": 1e9, "billions": 1e9, "milliarden": 1e9,
}

_NUMBER_RE = re.compile(
    r"(?<![\w.,])"                                   # not part of a word or a longer number
    r"(?P<num>"
    # 29 870 679,34 with NBSP / narrow NBSP thousands and a decimal part
    # (e.g. gpt-oss; protocol Amendment 6). Plain spaces keep the old rule.
    r"\d{1,3}(?:[  ]\d{3})+[.,]\d+(?![\d.,]?\d)"
    r"|\d{1,3}(?:[   ]\d{3})+(?![\d.,]?\d)"   # 8 500 000 (space thousands)
    r"|\d+(?:[.,]\d+)*"                              # 1234, 1,234.56, 1.234,56, 12.4
    r")"
    r"(?:[   ]?(?P<scale>" + "|".join(sorted(_SCALES, key=len, reverse=True)) + r")\.?(?![A-Za-z]))?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class _Reading:
    value: float      # numeric value shown, before the scale (12.4 for "12.4 M")
    decimals: int     # digits after the decimal mark, for rounding tolerance
    scale: float      # multiplier from the scale word (1e6 for "M")


def _readings(num: str, scale: float) -> list[_Reading]:
    """All plausible readings of one number string."""
    num = re.sub(r"[   ]", "", num)
    seps = [c for c in num if c in ".,"]
    if not seps:
        return [_Reading(float(num), 0, scale)]
    if "." in seps and "," in seps:            # both: last one is the decimal mark
        dec = seps[-1]
        thou = "," if dec == "." else "."
        whole, frac = num.replace(thou, "").split(dec)
        return [_Reading(float(f"{whole}.{frac}"), len(frac), scale)]
    sep = seps[0]
    parts = num.split(sep)
    if len(seps) > 1:                          # 2.212.650 / 2,212,650: thousands
        return [_Reading(float("".join(parts)), 0, scale)]
    whole, frac = parts
    decimal = _Reading(float(f"{whole}.{frac}"), len(frac), scale)
    if len(frac) == 3:                         # 1.234 / 1,234: ambiguous
        return [_Reading(float(whole + frac), 0, scale), decimal]
    return [decimal]


def extract_numbers(text: str) -> list[tuple[str, list[_Reading]]]:
    """Find numbers in text. Returns (raw text as shown, possible readings)."""
    found = []
    for m in _NUMBER_RE.finditer(text):
        scale_word = (m.group("scale") or "").lower()
        scale = _SCALES.get(scale_word, 1.0)
        found.append((m.group(0).strip(), _readings(m.group("num"), scale)))
    return found


def _tool_values(value: Any, out: set[float]) -> None:
    """Collect every number in the tool results: numeric values, list
    lengths, and numbers inside strings (IDs, dates)."""
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        out.add(float(value))
    elif isinstance(value, str):
        for _, readings in extract_numbers(value):
            out.update(r.value * r.scale for r in readings)
    elif isinstance(value, dict):
        for v in value.values():
            _tool_values(v, out)
    elif isinstance(value, (list, tuple)):
        out.add(float(len(value)))
        for v in value:
            _tool_values(v, out)


def _matches(reading: _Reading, values: Iterable[float]) -> bool:
    tolerance = 0.5 * 10 ** -reading.decimals + 1e-9
    return any(abs(v / reading.scale - reading.value) <= tolerance for v in values)


def find_ungrounded_numbers(
    answer: str, tool_results: Any, allowed: Iterable[float] = ()
) -> list[str]:
    """Return the numbers in `answer` (as written) that are not found in
    `tool_results` or `allowed`. An empty list means every number is grounded."""
    values: set[float] = {float(a) for a in allowed}
    _tool_values(tool_results, values)
    ungrounded = []
    for raw, readings in extract_numbers(answer):
        if not any(_matches(r, values) for r in readings):
            ungrounded.append(raw)
    return ungrounded
