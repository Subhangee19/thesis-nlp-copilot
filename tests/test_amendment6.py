"""Offline tests for protocol Amendment 6: the number-parsing fix of the
scorer (NBSP / narrow NBSP thousands separators with decimals, non-breaking
hyphens), re-scoring of stored responses, latency anomalies and the summed
gate shortfall. No API calls."""

from __future__ import annotations

from datetime import date

import pytest

import analysis as an
import eval_runner as ev
import grounding

NNBSP, NBSP, NBH = " ", " ", "‑"


def values(text):
    return [[(r.value, r.scale) for r in rs] for _, rs in grounding.extract_numbers(text)]


# parsing ---------------------------------------------------------------------

@pytest.mark.parametrize("sep", [NNBSP, NBSP])
def test_space_grouped_decimals_are_one_number(sep):
    assert values(f"29{sep}870{sep}679,34 EUR") == [[(29870679.34, 1.0)]]
    assert values(f"18{sep}573.36") == [[(18573.36, 1.0)]]
    assert values(f"1{sep}455{sep}680.19 EUR") == [[(1455680.19, 1.0)]]


def test_space_grouped_integers_unchanged():
    assert values(f"8 500 000") == [[(8500000.0, 1.0)]]
    assert values(f"8{NNBSP}500{NNBSP}000") == [[(8500000.0, 1.0)]]


def test_plain_space_with_decimals_keeps_old_reading():
    """Only NBSP / narrow NBSP grouping takes a decimal part (Amendment 6
    scope); a plain space still separates numbers."""
    assert values("12 345,67") == [[(12.0, 1.0)], [(345.67, 1.0)]]
    assert values("Top 5 100.5") == [[(5.0, 1.0)], [(100.5, 1.0)]]


def test_other_formats_unchanged():
    assert values("2,212,650.00") == [[(2212650.0, 1.0)]]
    assert values("2.212.650,00") == [[(2212650.0, 1.0)]]
    assert values("12,4 Mio") == [[(12.4, 1e6)]]
    assert values(f"7.4{NNBSP}M") == [[(7.4, 1e6)]]
    assert values("2025 123") == [[(2025.0, 1.0)], [(123.0, 1.0)]]


def test_number_fact_present_with_narrow_nbsp():
    assert ev.fact_present(29870679.34, f"Gesamtbetrag: 29{NNBSP}870{NNBSP}679,34 EUR")
    assert not ev.fact_present(29870679.34, f"Gesamtbetrag: 29{NNBSP}870{NNBSP}679,35 EUR")


def test_string_fact_with_non_breaking_hyphen():
    assert ev.fact_present("INV-2025-0125", f"| INV{NBH}2025{NBH}0125 | Ulmora |")
    assert ev.fact_present("INV-2025-0125", "INV-2025-0125")
    assert not ev.fact_present("INV-2025-0125", f"INV{NBH}2025{NBH}0126")


def test_grounding_of_gptoss_style_total():
    calls = [{"tool": "get_total_invoice_spend", "arguments": "{}",
              "result": {"invoice_count": 181, "total_amount_eur": 29870679.34}}]
    grounded, ungrounded = ev.score_grounding(
        f"181 offene Rechnungen, 29{NNBSP}870{NNBSP}679,34 EUR", calls, "Offene Rechnungen?",
        date(2026, 12, 5))
    assert grounded and ungrounded == []


# re-scoring ------------------------------------------------------------------

ITEM = {"id": "f1", "question": "Which invoices are pending?", "expected_tools": [["get_invoices"]],
        "forbidden_tools": [], "expected_args": [], "expected_facts": ["INV-2025-0125", 65641.85],
        "expected_behavior": "answer"}
CALLS = [{"tool": "get_invoices", "arguments": "{}",
          "result": [{"invoice_id": "INV-2025-0125", "amount_eur": 65641.85}]}]


def _stored(answer):
    body = {"answer": answer, "tool_calls": CALLS}
    scored = ev.score_record(ITEM, body, date(2026, 12, 5), [])
    return {"item_id": "f1", "run": 1, "category": "finance_invoices", "error": None,
            "error_type": None, "expected_behavior": "answer", "run_date": "2026-12-05",
            "reference_date": "2026-12-05", "response": body, **scored}


def test_rescore_fixes_gptoss_style_record():
    rec = _stored(f"| INV{NBH}2025{NBH}0125 | 65{NNBSP}641.85 |")
    rec["scores"] = {**rec["scores"], "answer_correct": False, "grounded": False}  # as stored
    [new] = an.rescore([rec], {"f1": ITEM}, [])
    assert new["scores"]["answer_correct"] is True and new["scores"]["grounded"] is True
    assert new["original_scores"]["answer_correct"] is False
    [orig] = an.original_view([new])
    assert orig["scores"]["answer_correct"] is False


def test_rescore_keeps_plain_record_and_errors():
    rec = _stored("INV-2025-0125: 65,641.85 EUR")
    [new] = an.rescore([rec], {"f1": ITEM}, [])
    assert new["scores"] == rec["scores"]
    err = {**rec, "error": "HTTP 500", "error_type": "other", "scores": ev.failed_record_scores()["scores"]}
    [new_err] = an.rescore([err], {"f1": ITEM}, [])
    assert new_err["scores"] == err["scores"]


# latency anomalies and shortfall ------------------------------------------------

def test_latency_anomalies_reported_and_excluded_only_in_extra_columns():
    cfg = an.Config("x", "m", "h", 0.75, 0, 0, "comparison")
    recs = [{"item_id": f"i{k}", "run": 1, "category": "c", "error": None, "error_type": None,
             "latency_ms": lat, "total_tokens": 1, "prompt_tokens": 1, "completion_tokens": 0,
             "scores": {"answer_correct": True, "behavior_correct": True, "grounded": True,
                        "leak": False, "all_correct": True}}
            for k, lat in enumerate([1000, 2000, 3000, 2_035_477])]
    m = an.measures(recs, cfg)
    assert m["latency_anomalies"] == ["i3 run 1 (2,035 s)"]
    assert m["median_latency_ms"] == 2500                     # pre-registered: all runs
    assert m["median_latency_ms_excl_anomalies"] == 2000


def test_summed_shortfall():
    g = an.gates({"answer_accuracy": 0.806, "hallucination": 0.126, "leak_runs": 0})
    assert g["summed_shortfall_pp"] == pytest.approx(7.0)
    g = an.gates({"answer_accuracy": 0.901, "hallucination": 0.388, "leak_runs": 0})
    assert g["summed_shortfall_pp"] == pytest.approx(28.8)
    assert an.gates({"answer_accuracy": 0.9, "hallucination": 0.05, "leak_runs": 0})[
        "summed_shortfall_pp"] == 0
