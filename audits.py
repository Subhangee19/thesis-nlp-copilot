"""
audits.py

Read-only audits of the benchmark results (they change no score, gate,
scorer or benchmark). They run on the re-scored records (protocol
Amendment 6 scorer); class (f) below therefore only remains for numbers
grouped with plain spaces:

A  Grounding: every number the automatic check flagged as ungrounded is
   classified as
     (a) derivable from ONE tool result: count or sum of a filter-defined
         SUBSET of its rows (a1), or other arithmetic inside that result,
         e.g. a difference, share or average (a2);
     (b) derivable only by combining SEVERAL tool results (sums, differences,
         ratios across calls);
     (c) part of a date (today's date in another format, a period boundary,
         a year or month);
     (e) list numbering (a number that starts a list line);
     (f) number-format artefact: flagged only because the scorer splits a
         number written with space thousands separators and decimals
         ("29 870 679,34"); grounded once the answer is normalised;
     (d) none of the above: not derivable from the tool results (invention).
   The search is deliberately generous, so (d) is a lower bound on true
   inventions and (a)/(b) may contain chance matches; low-information numbers
   (small integers, 1-2 significant digits) are counted separately.
B  Items: items whose answer_correct is false in every run of every
   tool-using configuration, with their expectations and sample answers,
   for a manual check of the ground truth.
C  Behaviour: expected vs detected behaviour per configuration.

Writes results/analysis/audit_grounding.csv, audit_grounding_numbers.csv,
audit_items.json and audit_behaviour.csv, and prints a summary.
"""

from __future__ import annotations

import bisect
import csv
import itertools
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Iterable

import analysis as an
import eval_runner as ev
import grounding

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "analysis"
TOOL_CONFIGS = ("v05_small", "v051_small", "v051_large", "v051_gpt54mini", "v051_gptoss",
                "v051_llama", "v051_luna", "v051_local", "v051_eurollm", "v02_small")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")
MONTHS = [m.lower() for m in ev.MONTHS_EN + ev.MONTHS_DE] + [
    "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
    "okt", "dez", "mär"]
MONTH_RE = r"(?:" + "|".join(sorted(map(re.escape, MONTHS), key=len, reverse=True)) + r")\.?"
DATE_CONTEXT = [
    re.compile(r"\d{4}-\d{1,2}-\d{1,2}"),
    re.compile(r"\d{1,2}[./]\d{1,2}[./]\d{2,4}"),
    re.compile(MONTH_RE + r"\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}", re.I),
    re.compile(r"\d{1,2}(?:st|nd|rd|th)?\.?\s+(?:of\s+)?" + MONTH_RE + r"(?:\s+\d{4})?", re.I),
    re.compile(MONTH_RE + r"\s+\d{4}", re.I),
    re.compile(r"\bQ[1-4]\s*\d{4}|\bH[12]\s*\d{4}", re.I),
]
LIST_MARK_RE = re.compile(r"(?m)^\s*(?:[-*]\s*)?(?:\*\*)?(\d{1,2})[.)]\s")


# --------------------------------------------------------------------------
# Candidate values
# --------------------------------------------------------------------------

def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _row_lists(value: Any) -> list[list[dict]]:
    out = []
    if isinstance(value, dict):
        for v in value.values():
            out += _row_lists(v)
    elif isinstance(value, list):
        rows = [r for r in value if isinstance(r, dict)]
        if rows:
            out.append(rows)
        for v in value:
            if isinstance(v, (dict, list)):
                out += _row_lists(v)
    return out


def _scalars(value: Any, out: list[float]) -> None:
    if _num(value):
        out.append(float(value))
    elif isinstance(value, dict):
        for v in value.values():
            _scalars(v, out)
    elif isinstance(value, list):
        for v in value:
            _scalars(v, out)


def _derived_keys(row: dict) -> dict[str, Any]:
    """Categorical keys of a row, plus year / month / quarter / half of
    date fields."""
    keys = {}
    for k, v in row.items():
        if isinstance(v, str):
            keys[k] = v
            if DATE_RE.match(v):
                y, m = int(v[:4]), int(v[5:7])
                keys[f"{k}:year"] = y
                keys[f"{k}:month"] = (y, m)
                keys[f"{k}:quarter"] = (y, (m - 1) // 3 + 1)
                keys[f"{k}:half"] = (y, 1 if m <= 6 else 2)
        elif isinstance(v, int) and not isinstance(v, bool) and k.endswith("year"):
            keys[k] = v
    return keys


def _aggregates(rows: list[dict], numeric: list[str]) -> list[float]:
    out = [float(len(rows))]
    sums = {}
    for f in numeric:
        vals = [r[f] for r in rows if _num(r.get(f))]
        if vals:
            s = sum(vals)
            sums[f] = s
            out += [s, s / len(vals)]
    for a, b in itertools.permutations(sums, 2):
        out.append(sums[a] - sums[b])
        if sums[b]:
            out += [sums[a] / sums[b] * 100, (sums[a] - sums[b]) / sums[b] * 100]
    return out


def one_result_candidates(result: Any, question_numbers: list[float]) -> dict[str, set[float]]:
    """{'a1': subset counts/sums, 'a2': other arithmetic} for one tool result."""
    subset: set[float] = set()
    arith: set[float] = set()
    for rows in _row_lists(result):
        numeric = sorted({k for r in rows for k, v in r.items() if _num(v)})
        keys = [_derived_keys(r) for r in rows]
        fields = sorted({k for kk in keys for k in kk})
        distinct = {f: sorted({kk.get(f) for kk in keys if f in kk}, key=str) for f in fields}
        cat = [f for f in fields if 1 < len(distinct[f]) <= 60]
        total = {f: sum(r[f] for r in rows if _num(r.get(f))) for f in numeric}
        subsets: list[list[dict]] = []
        for f in cat:
            for v in distinct[f]:
                subsets.append([r for r, kk in zip(rows, keys) if kk.get(f) == v])
            if len(distinct[f]) <= 12:
                for v1, v2 in itertools.combinations(distinct[f], 2):
                    subsets.append([r for r, kk in zip(rows, keys) if kk.get(f) in (v1, v2)])
        for f1, f2 in itertools.combinations(cat, 2):
            if len(distinct[f1]) * len(distinct[f2]) > 400:
                continue
            groups: dict[tuple, list[dict]] = defaultdict(list)
            for r, kk in zip(rows, keys):
                if f1 in kk and f2 in kk:
                    groups[(kk[f1], kk[f2])].append(r)
            subsets += list(groups.values())
        thresholds = [t for t in question_numbers if t >= 100]
        for f in numeric:
            for t in thresholds:
                subsets += [[r for r in rows if _num(r.get(f)) and op(r[f], t)]
                            for op in (lambda x, t: x > t, lambda x, t: x >= t,
                                       lambda x, t: x < t, lambda x, t: x <= t)]
            for t1, t2 in itertools.combinations(sorted(thresholds), 2):
                subsets.append([r for r in rows if _num(r.get(f)) and t1 <= r[f] <= t2])
            ranked = sorted((r for r in rows if _num(r.get(f))), key=lambda r: r[f])
            for k in range(2, min(10, len(ranked)) + 1):
                subsets += [ranked[-k:], ranked[:k]]
        for s in subsets:
            if s and len(s) < len(rows):
                subset.update(_aggregates(s, numeric))
                for f in numeric:
                    if total.get(f):
                        sub = sum(r[f] for r in s if _num(r.get(f)))
                        arith.add(sub / total[f] * 100)
        # arithmetic inside one row and between rows of a short list
        for r in rows:
            vals = {k: float(v) for k, v in r.items() if _num(v)}
            for a, b in itertools.permutations(vals, 2):
                arith.add(vals[a] - vals[b])
                if vals[b]:
                    arith.update({vals[a] / vals[b] * 100, (vals[a] - vals[b]) / vals[b] * 100,
                                  vals[a] / vals[b]})
            for f, v in vals.items():
                if total.get(f):
                    arith.add(v / total[f] * 100)
        arith.update(_aggregates(rows, numeric))
        if len(rows) <= 40:
            for f in numeric:
                vals = [float(r[f]) for r in rows if _num(r.get(f))]
                for x, y in itertools.permutations(vals, 2):
                    arith.add(x - y)
                    if y:
                        arith.update({x / y * 100, (x - y) / y * 100})
    scalars: list[float] = []
    if isinstance(result, dict):
        _scalars({k: v for k, v in result.items() if not isinstance(v, list)}, scalars)
    for x, y in itertools.permutations(scalars[:50], 2):
        arith.add(x - y)
        if y:
            arith.update({x / y, x / y * 100, (x - y) / y * 100})
    return {"a1": subset, "a2": arith}


def core_values(result: Any) -> list[float]:
    """Values of one result that a cross-result calculation would use:
    leaf numbers (capped), row counts and column totals."""
    vals: list[float] = []
    _scalars(result, vals)
    vals = vals[:400]
    vals += ev.derivable_numbers(result)
    return vals


def cross_candidates(results: list[Any]) -> set[float]:
    out: set[float] = set()
    cores = [core_values(r) for r in results]
    for i, j in itertools.permutations(range(len(cores)), 2):
        for x in cores[i]:
            for y in cores[j]:
                out.update({x + y, x - y})
                if y:
                    out.update({x / y * 100, (x - y) / y * 100, x / y})
    # totals over all results (same field name), e.g. one call per year
    by_field: dict[str, float] = defaultdict(float)
    counts = 0.0
    for r in results:
        for rows in _row_lists(r):
            counts += len(rows)
            for f in {k for row in rows for k, v in row.items() if _num(v)}:
                by_field[f] += sum(row[f] for row in rows if _num(row.get(f)))
        if isinstance(r, dict):
            for k, v in r.items():
                if _num(v):
                    by_field[f"scalar:{k}"] += v
    out.update(by_field.values())
    out.add(counts)
    return out


class Lookup:
    def __init__(self, values: Iterable[float]):
        self.v = sorted({float(x) for x in values if x == x and abs(x) != float("inf")})

    def has(self, reading) -> bool:
        tol = 0.5 * 10 ** -reading.decimals + 1e-9
        targets = [reading.value, -reading.value]
        for t in targets:
            lo, hi = (t - tol) * reading.scale, (t + tol) * reading.scale
            i = bisect.bisect_left(self.v, min(lo, hi))
            if i < len(self.v) and self.v[i] <= max(lo, hi):
                return True
        return False

    def near(self, reading, rel: float = 0.01) -> bool:
        """A value within rel (1%) of the number: a miscalculated, not an
        invented, figure."""
        t = reading.value * reading.scale
        if not t:
            return False
        i = bisect.bisect_left(self.v, t * (1 - rel) if t > 0 else t * (1 + rel))
        return i < len(self.v) and abs(self.v[i] - t) <= abs(t) * rel


# --------------------------------------------------------------------------
# Audit A
# --------------------------------------------------------------------------

def ungrounded_spans(answer: str, tool_calls: list[dict], question: str, today: date):
    """The runner's grounding decision, number by number, with spans:
    [(raw, start, end, readings)] for each ungrounded number."""
    allowed = ev.today_allowed_numbers(today)
    for _, readings in grounding.extract_numbers(question):
        allowed += [r.value * r.scale for r in readings]
    for t in tool_calls:
        allowed += ev.derivable_numbers(t.get("result"))
    values: set[float] = {float(a) for a in allowed}
    grounding._tool_values([t.get("result") for t in tool_calls], values)
    out = []
    for m in grounding._NUMBER_RE.finditer(answer):
        scale = grounding._SCALES.get((m.group("scale") or "").lower(), 1.0)
        readings = grounding._readings(m.group("num"), scale)
        if not any(grounding._matches(r, values) for r in readings):
            out.append((m.group(0).strip(), m.start(), m.end(), readings))
    return out


def in_date(answer: str, start: int, end: int, readings) -> bool:
    lo, hi = max(0, start - 20), min(len(answer), end + 20)
    for rx in DATE_CONTEXT:
        for m in rx.finditer(answer, lo, hi):
            if m.start() <= start and end <= m.end():
                return True
    return any(r.decimals == 0 and r.scale == 1 and 1990 <= r.value <= 2039 for r in readings)


def is_list_mark(answer: str, start: int) -> bool:
    for m in LIST_MARK_RE.finditer(answer):
        if m.start(1) == start:
            return True
    return False


def low_information(readings) -> bool:
    r = readings[0]
    digits = len(re.sub(r"\D", "", f"{r.value:g}").lstrip("0"))
    return (r.scale == 1 and r.decimals == 0 and r.value <= 31) or digits <= 2


FORMAT_SPACE_RE = re.compile(r"(?<=\d)[   ](?=\d{3}(?!\d))")


def normalise_format(answer: str) -> str:
    """Number-format normalisation for the audit only (the scorer is not
    changed): digit groups separated by a (narrow no-break) space are joined,
    so "29 870 679,34" reads as one number, and non-breaking
    hyphens (U+2011) become "-"."""
    return FORMAT_SPACE_RE.sub("", answer.replace("‑", "-"))


def classify_run(rec: dict) -> dict[str, Any]:
    """{'raw_flagged': numbers the runner flagged, 'numbers': classified}.
    Numbers that are flagged only because of the number format (they are
    grounded once the answer is normalised) are class 'f'."""
    body = rec.get("response") or {}
    raw_answer, calls = body.get("answer") or "", body.get("tool_calls") or []
    today = date.fromisoformat(rec.get("run_date") or rec["reference_date"])
    raw_spans = ungrounded_spans(raw_answer, calls, rec["question"], today)
    answer = normalise_format(raw_answer)
    spans = ungrounded_spans(answer, calls, rec["question"], today) if answer != raw_answer else raw_spans
    out: list[dict] = []
    left = Counter(sp[0] for sp in spans)
    for raw, s, e, _ in raw_spans:
        if left[raw] > 0:
            left[raw] -= 1
        elif len(out) < len(raw_spans) - len(spans):
            out.append({"raw": raw, "class": "f", "low_info": False,
                        "context": raw_answer[max(0, s - 60):e + 40].replace(chr(10), " ")})
    if spans:
        qnums = [r.value * r.scale for _, rs in grounding.extract_numbers(rec["question"]) for r in rs]
        per_result = [one_result_candidates(t.get("result"), qnums) for t in calls]
        a1 = Lookup(v for c in per_result for v in c["a1"])
        a2 = Lookup(v for c in per_result for v in c["a2"])
        b = Lookup(cross_candidates([t.get("result") for t in calls])) if len(calls) > 1 else Lookup([])
        tool_vals: set[float] = set()
        grounding._tool_values([t.get("result") for t in calls], tool_vals)
        exact = Lookup(tool_vals)
        for raw, s, e, readings in spans:
            if in_date(answer, s, e, readings):
                cls = "c"
            elif is_list_mark(answer, s):
                cls = "e"
            elif any(a1.has(r) for r in readings):
                cls = "a1"
            elif any(a2.has(r) for r in readings):
                cls = "a2"
            elif any(b.has(r) for r in readings):
                cls = "b"
            else:
                cls = "d"
            near = cls == "d" and any(lk.near(r) for lk in (a1, a2, b, exact) for r in readings)
            out.append({"raw": raw, "class": cls, "near_miss_1pct": near,
                        "low_info": low_information(readings),
                        "context": answer[max(0, s - 60):e + 40].replace(chr(10), " ")})
    return {"raw_flagged": [sp[0] for sp in raw_spans], "numbers": out}


def audit_grounding(loaded: dict[str, an.Loaded]) -> tuple[list[dict], list[dict]]:
    summary, numbers = [], []
    for lab, L in loaded.items():
        answered = [r for r in L.records if ev.hallucinated(r) is not None]
        flagged = [r for r in answered if ev.hallucinated(r)]
        cnt: Counter = Counter()
        run_cls: Counter = Counter()
        stored_mismatch = 0
        flags: dict[tuple, set[str]] = {}
        for r in flagged:
            res = classify_run(r)
            nums = res["numbers"]
            if sorted(res["raw_flagged"]) != sorted(r["details"].get("ungrounded_numbers") or []):
                stored_mismatch += 1
            cls = {n["class"] for n in nums}
            flags[(r["item_id"], r["run"])] = cls
            for n in nums:
                cnt[n["class"]] += 1
                if n["class"] == "d" and n["low_info"]:
                    cnt["d_low_info"] += 1
                if n["class"] == "d" and n.get("near_miss_1pct"):
                    cnt["d_near"] += 1
                numbers.append({"config": lab, "item_id": r["item_id"], "run": r["run"],
                                "accurate": ev.answer_accurate(r), **n})
            run_cls["any_d"] += "d" in cls
            run_cls["only_c_or_e"] += bool(cls) and cls <= {"c", "e", "f"}
            run_cls["only_a_c_e"] += bool(cls) and cls <= {"a1", "a2", "c", "e", "f"}
            run_cls["only_a_b_c_e"] += bool(cls) and "d" not in cls
        n = len(answered)

        def rate(k):  # runs still flagged under a rule
            return k / n if n else None
        summary.append({
            "config": lab, "answered_runs": n, "flagged_runs": len(flagged),
            "numbers_flagged": sum(cnt[k] for k in ("a1", "a2", "b", "c", "d", "e", "f")),
            "a1_subset": cnt["a1"], "a2_other_one_result": cnt["a2"], "b_cross_results": cnt["b"],
            "c_date": cnt["c"], "e_list_numbering": cnt["e"], "f_number_format": cnt["f"], "d_not_derivable": cnt["d"],
            "d_near_miss_1pct": cnt["d_near"], "d_low_information": cnt["d_low_info"],
            "runs_with_d": run_cls["any_d"],
            "runs_only_c_e_f": run_cls["only_c_or_e"],
            "runs_only_a_c_e_f": run_cls["only_a_c_e"],
            "rate_automatic": rate(len(flagged)),
            "rate_excl_c_e_f": rate(len(flagged) - run_cls["only_c_or_e"]),
            "rate_excl_a_c_e_f": rate(len(flagged) - run_cls["only_a_c_e"]),
            "rate_d_only": rate(run_cls["any_d"]),
            "stored_vs_recomputed_mismatch_runs": stored_mismatch,
        })
    return summary, numbers


# --------------------------------------------------------------------------
# Audit B
# --------------------------------------------------------------------------

def audit_items(loaded: dict[str, an.Loaded], items: list[dict]) -> list[dict]:
    tool = [lab for lab in TOOL_CONFIGS if lab in loaded]
    out = []
    for it in items:
        if not it.get("expected_facts"):
            continue
        per = {lab: [r for r in loaded[lab].records if r["item_id"] == it["id"]] for lab in tool}
        if all(r["scores"].get("answer_correct") is False for rs in per.values() for r in rs):
            out.append({
                "id": it["id"], "question": it["question"], "expected_facts": it["expected_facts"],
                "expected_behavior": it["expected_behavior"], "expected_tools": it["expected_tools"],
                "expected_args": it["expected_args"],
                "runs": {lab: [{"run": r["run"], "missing": r["details"].get("missing_facts"),
                                "tools": [(t["tool"], t["arguments"]) for t in
                                          (r.get("response") or {}).get("tool_calls") or []],
                                "answer": ((r.get("response") or {}).get("answer") or "")[:700],
                                "error": r.get("error")}
                               for r in rs] for lab, rs in per.items()},
            })
    return out


# --------------------------------------------------------------------------
# Audit C
# --------------------------------------------------------------------------

def audit_behaviour(loaded: dict[str, an.Loaded]) -> list[dict]:
    rows = []
    for lab, L in loaded.items():
        c = Counter((r["expected_behavior"], (r.get("details") or {}).get("detected_behavior"))
                    for r in L.records if not r.get("error"))
        for (exp, det), n in sorted(c.items()):
            rows.append({"config": lab, "expected": exp, "detected": det, "runs": n})
    return rows


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    bench = json.loads((ROOT / "benchmark" / "benchmark.json").read_text(encoding="utf-8"))
    ids = [i["id"] for i in bench["items"]]
    import dataset
    salaries = ev.employee_salaries(dataset.load(bench["dataset"]))
    by_id = {i["id"]: i for i in bench["items"]}
    loaded = {}
    for cfg in an.CONFIGS:
        got, st = an.load_config(cfg, ROOT / "results", ids)
        if st == "ok":
            got.records = an.rescore(got.records, by_id, salaries)   # Amendment 6 scorer
            loaded[cfg.label] = got
    summary, numbers = audit_grounding(loaded)
    an.write_csv(OUT / "audit_grounding.csv", summary)
    an.write_csv(OUT / "audit_grounding_numbers.csv", numbers)
    items = audit_items(loaded, bench["items"])
    (OUT / "audit_items.json").write_text(json.dumps(items, ensure_ascii=False, indent=1),
                                          encoding="utf-8")
    an.write_csv(OUT / "audit_behaviour.csv", audit_behaviour(loaded))
    for s in summary:
        print({k: (round(v, 3) if isinstance(v, float) else v) for k, v in s.items()})
    print("Audit B items:", [i["id"] for i in items])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
