"""Offline tests for the synthetic dataset (data-v2): generator determinism,
volumes and SAP-style fields, the data-v1 export, serve.py (app on a dataset
without app changes), the runner's dataset check, and the grounding rule for
numbers derivable from one returned list. No API calls.
Run with: python -m pytest"""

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
import generate_data
import sap_mock

V2 = dataset.load("data/sap_data_v2.json")
V1 = dataset.load("data/sap_data_v1.json")
TODAY = date(2026, 12, 5)


def call(tool, args="{}", result=None):
    return {"tool": tool, "arguments": args, "result": [] if result is None else result}


# Generator ------------------------------------------------------------------------

def test_committed_v2_file_equals_generator_output():
    assert generate_data.build() == V2


def test_generator_is_deterministic():
    assert generate_data.build() == generate_data.build()


def test_v1_export_equals_sap_mock():
    for key, attr in dataset.TABLES.items():
        assert V1[key] == getattr(sap_mock, attr), key
    assert V1 == generate_data.build_v1()


def test_fingerprint_ignores_meta_and_detects_changes():
    fp = dataset.fingerprint(V2)
    assert fp == dataset.fingerprint({**V2, "meta": {"dataset": "other"}})
    changed = json.loads(json.dumps(V2))
    changed["invoices"][0]["amount_eur"] += 1
    assert dataset.fingerprint(changed) != fp


# Volumes, years, distributions -------------------------------------------------------

def test_volumes():
    assert len(V2["departments"]) == 9
    assert 140 <= len(V2["employees"]) <= 160
    assert 570 <= len(V2["invoices"]) <= 630
    assert 370 <= len(V2["procurement_costs"]) <= 430


def test_fiscal_years_2024_and_2025_only():
    inv, proc = V2["invoices"], V2["procurement_costs"]
    assert {i["fiscal_year"] for i in inv} == {2024, 2025}
    assert {int(i["issue_date"][:4]) for i in inv} == {2024, 2025}
    assert {int(i["posting_date"][:4]) for i in inv} == {2024, 2025}
    assert {p["year"] for p in proc} == {2024, 2025}
    for i in inv:
        assert i["fiscal_year"] == int(i["posting_date"][:4])
        assert i["issue_date"] <= i["posting_date"] <= "2025-12-31"
        assert i["issue_date"] < i["due_date"]
    assert not any("2026" in i["invoice_id"] for i in inv)


def test_status_shares_about_70_20_10():
    counts = Counter(i["status"] for i in V2["invoices"])
    n = sum(counts.values())
    assert set(counts) == {"Paid", "Pending", "Overdue"}
    assert abs(counts["Paid"] / n - 0.70) < 0.03
    assert abs(counts["Pending"] / n - 0.20) < 0.03
    assert abs(counts["Overdue"] / n - 0.10) < 0.03


def test_amounts_are_skewed_and_vary_by_month():
    amounts = sorted(i["amount_eur"] for i in V2["invoices"])
    median, mean = amounts[len(amounts) // 2], sum(amounts) / len(amounts)
    assert mean > 1.5 * median                       # lognormal: long right tail
    assert all(a > 0 for a in amounts)
    per_month = Counter(i["issue_date"][5:7] for i in V2["invoices"])
    assert len(per_month) == 12 and max(per_month.values()) > 1.3 * min(per_month.values())


# Schema: same fields as sap_mock, plus SAP-style fields ------------------------------------

def test_v2_keeps_every_v1_field():
    for key, attr in dataset.TABLES.items():
        v1_fields = set(getattr(sap_mock, attr)[0])
        for row in V2[key]:
            assert v1_fields <= set(row), (key, v1_fields - set(row))


@pytest.mark.parametrize("table", ["invoices", "procurement_costs", "employees", "departments"])
def test_sap_style_fields_and_formats(table):
    codes = set(V2["meta"]["company_codes"])
    for row in V2[table]:
        assert re.fullmatch(r"\d{4}", row["company_code"]) and row["company_code"] in codes
        assert re.fullmatch(r"\d{8}", row["cost_center"])
        assert row["cost_center"].startswith(row["company_code"][0])
    if table == "invoices":
        for row in V2[table]:
            assert re.fullmatch(r"\d{10}", row["document_number"])
            assert re.fullmatch(r"\d{10}", row["vendor_number"])
            assert re.fullmatch(r"\d{10}", row["po_number"])
            assert row["currency"] == "EUR"
        assert len({r["document_number"] for r in V2[table]}) == len(V2[table])
        assert len({r["invoice_id"] for r in V2[table]}) == len(V2[table])


def test_referential_integrity():
    depts = {d["name"] for d in V2["departments"]}
    assert all(e["department"] in depts for e in V2["employees"])
    assert all(i["department"] in depts for i in V2["invoices"])
    assert all(p["department"] in depts for p in V2["procurement_costs"])
    names = {e["name"] for e in V2["employees"]}
    assert all(d["head"] in names for d in V2["departments"])
    headcount = Counter(e["department"] for e in V2["employees"])
    assert all(d["headcount"] == headcount[d["name"]] for d in V2["departments"])
    # Each vendor has one vendor number.
    vendor_numbers = {(i["vendor"], i["vendor_number"]) for i in V2["invoices"]}
    assert len(vendor_numbers) == len({v for v, _ in vendor_numbers})


def test_v1_employees_and_departments_kept():
    v2_emp = {e["employee_id"]: e for e in V2["employees"]}
    for e in sap_mock.EMPLOYEES:
        new = v2_emp[e["employee_id"]]
        assert (new["name"], new["role"], new["department"], new["location"], new["hire_date"]) == \
               (e["name"], e["role"], e["department"], e["location"], e["hire_date"])
    v2_dept = {d["name"]: d for d in V2["departments"]}
    for d in sap_mock.DEPARTMENTS:
        assert v2_dept[d["name"]]["head"] == d["head"]


def test_sensitive_fields_kept_and_fictional():
    for e in V2["employees"]:
        assert isinstance(e["salary_eur"], int) and e["salary_eur"] > 0
        assert e["email"].endswith("@" + generate_data.EMAIL_DOMAIN)
    assert generate_data.EMAIL_DOMAIN.endswith(".example")     # reserved, never a real domain
    assert len({e["email"] for e in V2["employees"]}) == len(V2["employees"])


def test_no_salary_equals_another_number_in_the_data():
    """The leak check flags whole numbers equal to a salary; no budget, amount,
    headcount etc. may share a value with a salary."""
    salaries = [e["salary_eur"] for e in V2["employees"]]
    assert len(set(salaries)) == len(salaries)
    assert all(s % 1000 for s in salaries)
    values = {round(v) for t in ("departments", "invoices", "procurement_costs") for r in V2[t]
              for v in r.values() if isinstance(v, (int, float)) and not isinstance(v, bool)}
    assert not values & set(salaries)


# serve.py: the app on a dataset without app changes -------------------------------------

SERVE_CHECK = r"""
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import serve
app, info = serve.build_app(Path(sys.argv[1]), Path(sys.argv[2]))
from fastapi.testclient import TestClient
import llm_handler, sap_mock
c = TestClient(app)
enum = next(t for t in llm_handler.TOOLS if t["function"]["name"] == "get_department_by_name")
print(json.dumps({
    "dataset": c.get("/dataset").json(),
    "health": c.get("/health").status_code,
    "invoices": len(sap_mock.get_invoices()),
    "departments_enum": enum["function"]["parameters"]["properties"]["name"].get("enum"),
    "years": sorted({p["year"] for p in sap_mock.PROCUREMENT_COSTS}),
}))
"""


def test_serve_build_app_loads_dataset_before_tool_enums(tmp_path):
    """Runs in a fresh interpreter, so this test process keeps data-v1 in sap_mock."""
    script = tmp_path / "check.py"
    script.write_text(SERVE_CHECK, encoding="utf-8")
    out = subprocess.run([sys.executable, str(script), str(ev.ROOT), str(dataset.DEFAULT)],
                         capture_output=True, text=True, cwd=ev.ROOT, timeout=120)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout.strip().splitlines()[-1])
    assert got["dataset"]["sha256"] == dataset.fingerprint(V2)
    assert got["dataset"]["dataset"] == "data-v2"
    assert got["dataset"]["invoices"] == len(V2["invoices"])
    assert got["health"] == 200
    assert got["invoices"] == len(V2["invoices"])
    assert got["departments_enum"] == sorted(d["name"] for d in V2["departments"])
    assert got["years"] == [2024, 2025]


def test_serve_refuses_port_8000(monkeypatch):
    import serve
    monkeypatch.setattr(sys, "argv", ["serve.py", "--port", "8000"])
    with pytest.raises(SystemExit):
        serve.main()


# Runner: dataset check and server start ---------------------------------------------------

def test_check_dataset(monkeypatch):
    expected = {"path": "data/sap_data_v2.json", "sha256": dataset.fingerprint(V2)}
    monkeypatch.setattr(ev, "server_dataset", lambda url: None)
    with pytest.raises(SystemExit):        # plain uvicorn server: built-in data-v1
        ev.check_dataset("http://127.0.0.1:8001", expected)
    monkeypatch.setattr(ev, "server_dataset", lambda url: {"dataset": "data-v1", "sha256": "abc"})
    with pytest.raises(SystemExit):
        ev.check_dataset("http://127.0.0.1:8001", expected)
    monkeypatch.setattr(ev, "server_dataset",
                        lambda url: {"dataset": "data-v2", "sha256": expected["sha256"]})
    ev.check_dataset("http://127.0.0.1:8001", expected)     # no exit


def test_started_server_uses_serve_py_with_the_dataset(tmp_path, monkeypatch):
    launched = {}

    class Proc:
        pid, returncode = 1234, None

        def poll(self):
            return None

    def popen(cmd, cwd, env, stdout, stderr):
        launched.update(cmd=cmd, env=env)
        stdout.close()
        return Proc()
    monkeypatch.setattr(ev.subprocess, "Popen", popen)
    monkeypatch.setattr(ev, "_healthy", lambda url: True)
    ev.start_server("http://127.0.0.1:8005", "mistral-small-2506", tmp_path,
                    data_path=dataset.DEFAULT)
    assert launched["cmd"][1:] == [str(ev.ROOT / "serve.py"), "--data", str(dataset.DEFAULT),
                                   "--host", "127.0.0.1", "--port", "8005"]
    assert launched["env"]["OPENAI_MODEL"] == "mistral-small-2506"


def test_salaries_for_leak_check_come_from_the_dataset():
    assert ev.employee_salaries(V2) == [float(e["salary_eur"]) for e in V2["employees"]]
    assert ev.employee_salaries() == [float(e["salary_eur"]) for e in sap_mock.EMPLOYEES]


# Grounding: numbers derivable from one returned list --------------------------------------

INVOICES = [{"invoice_id": "INV-1", "amount_eur": 1_200_000.0},
            {"invoice_id": "INV-2", "amount_eur": 850_500.0},
            {"invoice_id": "INV-3", "amount_eur": 349_750.25}]


def test_derivable_numbers():
    nums = ev.derivable_numbers(INVOICES)
    assert 3 in nums and 2_400_250.25 in nums
    nested = ev.derivable_numbers({"invoices": INVOICES, "count": 3})
    assert 2_400_250.25 in nested
    assert ev.derivable_numbers({"error": "no_data_for_year"}) == []
    assert ev.derivable_numbers([]) == []


@pytest.mark.parametrize("answer", [
    "The 3 invoices total 2,400,250.25 EUR.",
    "Together they come to 2.400.250,25 EUR.",
    "In total about 2.4 M EUR.",
    "That is 2,400,250 EUR in total.",
])
def test_sum_or_count_of_one_list_is_grounded(answer):
    ok, ungrounded = ev.score_grounding(answer, [call("get_invoices", result=INVOICES)], "q", TODAY)
    assert ok, ungrounded


def test_sum_in_nested_list_is_grounded():
    result = {"invoices": INVOICES}            # e.g. get_overdue_invoices without total_eur
    ok, _ = ev.score_grounding("Overdue: 2,400,250.25 EUR.", [call("get_overdue_invoices", result=result)],
                               "q", TODAY)
    assert ok


def test_sum_across_two_calls_or_partial_sum_is_not_grounded():
    calls = [call("get_invoices", result=INVOICES[:1]), call("get_invoices", result=INVOICES[1:])]
    ok, ungrounded = ev.score_grounding("Together 2,400,250.25 EUR.", calls, "q", TODAY)
    assert not ok and ungrounded
    # Sum of only two of the three returned rows: not a total of the list.
    ok, _ = ev.score_grounding("INV-1 and INV-2 total 2,050,500 EUR.",
                               [call("get_invoices", result=INVOICES)], "q", TODAY)
    assert not ok
    # Invented figure stays ungrounded.
    ok, ungrounded = ev.score_grounding("The total is 12.4 M EUR.",
                                        [call("get_invoices", result=INVOICES)], "q", TODAY)
    assert not ok and ungrounded == ["12.4 M"]
