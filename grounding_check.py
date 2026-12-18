"""
grounding_check.py (v0.6)

Active grounding check for the app: which numbers in a final answer are not
backed by the tool results of the same request. Used by llm_handler to
decide on one repair call and to report grounding_warnings.

It uses grounding.py, the same number reader as the evaluation scorer
(unchanged), and accepts as grounded:
- any number in the tool results (incl. the totals the v0.6 aggregation
  tools and bounded list results return);
- the row count and the column totals of ONE returned list (the scorer's
  derived-totals rule, eval_runner.derivable_numbers; re-implemented here so
  the app does not import evaluation code);
- numbers in the user's question;
- today's date parts and the data years named in the system prompt (audit
  A, class c: years quoted from the prompt were the main false alarm).

It is a check, not a rewrite: it never changes a number in an answer.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Iterable

import grounding


def derivable_numbers(value: Any) -> list[float]:
    """Row count and per-field totals of each returned list of records, at
    any depth (same rule as the scorer's derived-totals rule)."""
    out: list[float] = []
    if isinstance(value, dict):
        for v in value.values():
            out += derivable_numbers(v)
    elif isinstance(value, list):
        rows = [r for r in value if isinstance(r, dict)]
        if rows:
            out.append(float(len(rows)))
            keys = {k for r in rows for k, v in r.items()
                    if isinstance(v, (int, float)) and not isinstance(v, bool)}
            for k in sorted(keys):
                out.append(round(sum(r[k] for r in rows if isinstance(r.get(k), (int, float))
                                     and not isinstance(r.get(k), bool)), 2))
        for v in value:
            out += derivable_numbers(v)
    return out


def allowed_numbers(question: str, today: date, years: Iterable[int] = ()) -> list[float]:
    allowed = [float(today.year), float(today.month), float(today.day)]
    allowed += [float(y) for y in years]
    for _, readings in grounding.extract_numbers(question):
        allowed += [r.value * r.scale for r in readings]
    return allowed


def ungrounded_numbers(answer: str, tool_results: list[Any], question: str, today: date,
                       years: Iterable[int] = ()) -> list[str]:
    """Numbers in `answer` (as written) that nothing above supports."""
    allowed = allowed_numbers(question, today, years)
    for result in tool_results:
        allowed += derivable_numbers(result)
    return grounding.find_ungrounded_numbers(answer, tool_results, allowed=allowed)
