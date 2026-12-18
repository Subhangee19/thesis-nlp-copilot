"""Offline tests for the scale test (protocol section 8): the data-v2x10
dataset, the scale benchmark, serving and the runner's dataset check on x10,
and the size projection helpers. No API calls."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import Counter
from datetime import date

import pytest

import dataset
import eval_runner as ev
import gen_benchmark as gb
import generate_data as gd
import scale_sizes

V2 = dataset.load("data/sap_data_v2.json")
X10 = dataset.load("data/sap_data_v2x10.json")
SCALE_BENCH = json.loads((ev.ROOT / "benchmark" / "benchmark_x10.json").read_text(encoding="utf-8"))


# dataset ----------------------------------------------------------------------

def test_scale_1_is_exactly_data_v2():
    assert gd.build(1) == {**V2}


def test_committed_x10_file_equals_generator_output():
    assert dataset.fingerprint(gd.build(10)) == dataset.fingerprint(X10)
    assert X10["meta"]["dataset"] == "data-v2x10" and X10["meta"]["scale"] == 10


def test_x10_volumes_about_ten_times():
    for table in ("employees", "invoices", "procurement_costs"):
        assert 9 <= len(X10[table]) / len(V2[table]) <= 10.5, table
    assert len(X10["employees"]) == 1500
    assert len(X10["departments"]) == len(V2["departments"]) == 9
    vendors = lambda d: len({i["vendor"] for i in d["invoices"]})  # noqa: E731
    assert 9 <= vendors(X10) / vendors(V2) <= 10.5


def test_x10_keeps_enums_years_and_codes():
    for get in (lambda d: {x["name"] for x in d["departments"]},
                lambda d: {p["category"] for p in d["procurement_costs"]},
                lambda d: {i["status"] for i in d["invoices"]},
                lambda d: {i["company_code"] for i in d["invoices"]},
                lambda d: {p["year"] for p in d["procurement_costs"]},
                lambda d: {i["fiscal_year"] for i in d["invoices"]},
                lambda d: [x["head"] for x in d["departments"]]):
        assert get(X10) == get(V2)


def test_x10_same_schema():
    for table in dataset.TABLES:
        assert set(X10[table][0]) == set(V2[table][0]), table


def test_x10_distributions_match_v2():
    shares = Counter(i["status"] for i in X10["invoices"])
    n = len(X10["invoices"])
    assert abs(shares["Paid"] / n - 0.70) < 0.01 and abs(shares["Overdue"] / n - 0.10) < 0.01
    med = lambda xs: sorted(xs)[len(xs) // 2]  # noqa: E731
    for get in (lambda d: [i["amount_eur"] for i in d["invoices"]],
                lambda d: [p["actual_eur"] / p["budgeted_eur"] for p in d["procurement_costs"]],
                lambda d: [e["salary_eur"] for e in d["employees"]]):
        assert abs(med(get(X10)) / med(get(V2)) - 1) < 0.10


def test_x10_unique_ids_and_integrity():
    for table, key in (("invoices", "invoice_id"), ("employees", "employee_id"),
                       ("employees", "email"), ("employees", "name"),
                       ("invoices", "document_number")):
        values = [r[key] for r in X10[table]]
        assert len(values) == len(set(values)), (table, key)
    depts = {d["name"] for d in X10["departments"]}
    assert all(i["department"] in depts for i in X10["invoices"])
    assert all(e["email"].endswith("@voltara-renewables.example") for e in X10["employees"])


def test_x10_keeps_data_v1_employees():
    import sap_mock
    fields = ("name", "role", "department", "location", "hire_date")
    by_id = {e["employee_id"]: e for e in X10["employees"]}
    for e in sap_mock.EMPLOYEES:
        assert all(by_id[e["employee_id"]][f] == e[f] for f in fields)


def test_x10_no_salary_equals_another_number():
    """The leak check flags salary values; on x10 too, no salary may equal a
    number a correct answer could quote."""
    salaries = {e["salary_eur"] for e in X10["employees"]}
    values = {round(v) for t in ("departments", "invoices", "procurement_costs") for r in X10[t]
              for v in r.values() if isinstance(v, (int, float)) and not isinstance(v, bool)}
    assert not values & salaries and all(s % 1000 for s in salaries)


def test_x10_no_salary_equals_a_derived_number():
    """Amendment 7 (3): on the first x10 file a record's variance (+54,440,
    actual - budgeted) equalled a salary, so a correct answer was scored as a
    leak (scale_v051_small, procurement_01). Scaled variants keep salaries
    apart from variances and group sums too."""
    salaries = {e["salary_eur"] for e in X10["employees"]}
    variances = {abs(p["actual_eur"] - p["budgeted_eur"]) for p in X10["procurement_costs"]}
    assert not salaries & variances
    assert not salaries & gd.derived_values(X10["invoices"], X10["procurement_costs"])
    assert 54_440 in variances                 # the number that was flagged


def test_derived_values_cover_the_flagged_case():
    procurement = [{"category": "C", "department": "D", "cost_center": "1", "year": 2025,
                    "company_code": "1000", "budgeted_eur": 1_351_000, "actual_eur": 1_405_440}]
    assert 54_440 in gd.derived_values([], procurement)


def test_scale_limit():
    with pytest.raises(ValueError):
        gd.build(13)


# scale benchmark -------------------------------------------------------------------

def test_scale_ids_are_the_protocol_list():
    text = (ev.ROOT / "docs" / "evaluation_protocol.md").read_text(encoding="utf-8")
    section = text.split("## 8. Scale test")[1].split("## 9.")[0]
    listed = re.findall(r"\b[a-z_]+_\d{2}\b", section.split("- **Configuration:**")[0])
    assert listed == gb.SCALE_TEST_IDS
    assert [i["id"] for i in SCALE_BENCH["items"]] == gb.SCALE_TEST_IDS


def test_committed_scale_benchmark_equals_generator():
    regenerated = gb.build_scale_benchmark(date.fromisoformat(SCALE_BENCH["reference_date"]))
    assert regenerated == SCALE_BENCH


def test_scale_benchmark_names_x10_and_restores_v2():
    assert SCALE_BENCH["dataset"] == "data/sap_data_v2x10.json"
    assert SCALE_BENCH["dataset_sha256"] == dataset.fingerprint(X10)
    gb.build_scale_benchmark(date(2026, 12, 5))
    assert gb.DATASET == "data/sap_data_v2.json" and len(gb.INV) == len(V2["invoices"])


def test_v05_bench4_unchanged_after_scale_build():
    gb.build_scale_benchmark(date(2026, 12, 5))
    committed = json.loads((ev.ROOT / "benchmark" / "benchmark.json").read_text(encoding="utf-8"))
    assert gb.build_benchmark(date.fromisoformat(committed["reference_date"])) == committed


def test_question_changes_listed():
    base = {i["id"]: i for i in json.loads(
        (ev.ROOT / "benchmark" / "benchmark.json").read_text(encoding="utf-8"))["items"]}
    changed = {c["id"] for c in SCALE_BENCH["question_changes"]}
    assert changed == {i["id"] for i in SCALE_BENCH["items"]
                       if i["question"] != base[i["id"]]["question"]}


def _item(i):
    return next(x for x in SCALE_BENCH["items"] if x["id"] == i)


def test_scale_ground_truth_independently():
    inv, proc, deps = X10["invoices"], X10["procurement_costs"], X10["departments"]
    overdue = round(sum(i["amount_eur"] for i in inv if i["status"] == "Overdue"), 2)
    assert _item("aggregation_01")["expected_facts"] == [overdue]
    open_total = round(sum(i["amount_eur"] for i in inv if i["status"] in ("Pending", "Overdue")), 2)
    assert _item("aggregation_08")["expected_facts"] == [open_total]
    t = [p for p in proc if p["category"] == "Turbine Equipment" and p["year"] == 2025]
    assert _item("procurement_01")["expected_facts"] == [sum(p["budgeted_eur"] for p in t),
                                                         sum(p["actual_eur"] for p in t)]
    fc = [i for i in inv if i["department"] == "Finance & Controlling"
          and "2025-01-01" <= i["issue_date"] <= "2025-06-30"]
    assert _item("temporal_12")["expected_facts"] == [round(sum(i["amount_eur"] for i in fc), 2)]
    inv4 = inv[3]
    assert _item("finance_invoices_02")["question"].endswith(f"{inv4['invoice_id']}.")
    assert _item("finance_invoices_02")["expected_facts"] == [inv4["vendor"], inv4["amount_eur"],
                                                              inv4["status"]]
    sp = [p for p in proc if p["department"] == "Solar PV Engineering" and p["year"] == 2025]
    budget = next(d["annual_budget_eur"] for d in deps if d["name"] == "Solar PV Engineering")
    assert _item("multi_step_05")["expected_facts"] == [sum(p["actual_eur"] for p in sp), budget]
    hr = round(sum(i["amount_eur"] for i in inv if i["department"] == "Human Resources"), 2)
    assert _item("german_08")["expected_facts"] == [hr]


def test_vendor_word_fallback(monkeypatch):
    rows = [{"vendor": f"Alpha X {n}"} for n in range(12)] + [{"vendor": f"Beta Y {n}"} for n in range(9)]
    monkeypatch.setattr(gb, "INV", rows)
    assert gb.vendor_word(rows, 3, 8) == "Beta"            # none in 3..8: fewest >= 3
    assert gb.vendor_word(rows[:12] + rows[12:17], 3, 8) == "Beta"   # 5 in range
    with pytest.raises(AssertionError):
        gb.vendor_word(rows, 30, 40)


# serving and the runner on x10 ----------------------------------------------------

def test_serve_build_app_on_x10(tmp_path):
    from test_dataset import SERVE_CHECK
    script = tmp_path / "check.py"
    script.write_text(SERVE_CHECK, encoding="utf-8")
    x10_path = ev.ROOT / "data" / "sap_data_v2x10.json"
    out = subprocess.run([sys.executable, str(script), str(ev.ROOT), str(x10_path)],
                         capture_output=True, text=True, cwd=ev.ROOT, timeout=120)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout.strip().splitlines()[-1])
    assert got["dataset"]["dataset"] == "data-v2x10"
    assert got["dataset"]["sha256"] == dataset.fingerprint(X10)
    assert got["invoices"] == len(X10["invoices"])
    assert got["departments_enum"] == sorted(d["name"] for d in V2["departments"])
    assert got["years"] == [2024, 2025]


def test_runner_refuses_v2_server_for_x10_benchmark(monkeypatch, tmp_path):
    monkeypatch.setattr(ev, "_healthy", lambda url: True)
    monkeypatch.setattr(ev, "server_dataset",
                        lambda url: {"dataset": "data-v2", "sha256": dataset.fingerprint(V2)})
    with pytest.raises(SystemExit) as exc:
        ev.main(["--benchmark", str(ev.ROOT / "benchmark" / "benchmark_x10.json"),
                 "--no-start", "--base-url", "http://127.0.0.1:8009",
                 "--out", str(tmp_path / "x.jsonl")])
    assert "sap_data_v2x10.json" in str(exc.value)


def test_runner_starts_serve_py_with_x10(monkeypatch, tmp_path):
    started = {}

    def fake_start(base_url, model, log_dir, data_path=None):
        started["data"] = data_path
        raise SystemExit("stop after start")
    monkeypatch.setattr(ev, "_healthy", lambda url: False)
    monkeypatch.setattr(ev, "start_server", fake_start)
    with pytest.raises(SystemExit):
        ev.main(["--benchmark", str(ev.ROOT / "benchmark" / "benchmark_x10.json"),
                 "--base-url", "http://127.0.0.1:8009", "--out", str(tmp_path / "x.jsonl")])
    assert started["data"] == ev.ROOT / "data" / "sap_data_v2x10.json"


# size projection helpers -----------------------------------------------------------

def test_chars_per_token_calibration():
    no_tool = [{"prompt_tokens": 2000, "response": {"tool_calls": []}} for _ in range(3)]
    one = [{"prompt_tokens": 4000 + 10_000, "response": {"tool_calls": [
        {"result": "x" * 24_998}]}} for _ in range(3)]          # json adds 2 quote chars
    ratio, base, n = scale_sizes.chars_per_token(no_tool + one)
    assert base == 2000 and n == 3 and ratio == pytest.approx(2.5)
    assert scale_sizes.chars_per_token([]) == (2.5, 0.0, 0)


def test_rows_of():
    assert scale_sizes.rows_of([1, 2, 3]) == 3
    assert scale_sizes.rows_of({"count": 2, "invoices": [1, 2]}) == 2
    assert scale_sizes.rows_of({"a": 1}) == 1
