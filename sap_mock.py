"""
sap_mock.py

Mock SAP data layer for the thesis prototype.

This module simulates the kind of master and transactional data you'd find
in an SAP system (HCM/SuccessFactors for HR, MM/FI for procurement and
invoicing) for a fictitious renewable energy company, "Voltara Renewables".
All data lives in memory as Python structures so the prototype can run with
zero external dependencies (no real SAP connection, no database).

Every public function here is deliberately simple and side-effect free —
they just filter/aggregate the in-memory tables — so they can be wired up
1:1 as "tools" for the LLM function-calling layer in llm_handler.py.
"""

from __future__ import annotations

from datetime import date
from typing import Optional


# ---------------------------------------------------------------------------
# Master data: Departments
# ---------------------------------------------------------------------------

DEPARTMENTS = [
    {
        "department_id": "D100",
        "name": "Wind Development",
        "cost_center": "CC-1000",
        "head": "Anna Kowalski",
        "location": "Hamburg, DE",
        "annual_budget_eur": 18_500_000,
        "headcount": 42,
    },
    {
        "department_id": "D200",
        "name": "Solar PV Engineering",
        "cost_center": "CC-2000",
        "head": "Miguel Torres",
        "location": "Madrid, ES",
        "annual_budget_eur": 14_200_000,
        "headcount": 35,
    },
    {
        "department_id": "D300",
        "name": "Grid Operations & Asset Management",
        "cost_center": "CC-3000",
        "head": "Sophie Laurent",
        "location": "Lyon, FR",
        "annual_budget_eur": 9_800_000,
        "headcount": 28,
    },
    {
        "department_id": "D400",
        "name": "Procurement & Supply Chain",
        "cost_center": "CC-4000",
        "head": "Jonas Berg",
        "location": "Hamburg, DE",
        "annual_budget_eur": 6_100_000,
        "headcount": 17,
    },
    {
        "department_id": "D500",
        "name": "Finance & Controlling",
        "cost_center": "CC-5000",
        "head": "Elena Rossi",
        "location": "Milan, IT",
        "annual_budget_eur": 4_300_000,
        "headcount": 22,
    },
    {
        "department_id": "D600",
        "name": "IT & Digitalization",
        "cost_center": "CC-6000",
        "head": "Priya Nair",
        "location": "Amsterdam, NL",
        "annual_budget_eur": 5_700_000,
        "headcount": 19,
    },
]


# ---------------------------------------------------------------------------
# Master data: Employees
# ---------------------------------------------------------------------------

EMPLOYEES = [
    {"employee_id": "E10001", "name": "Anna Kowalski", "role": "Head of Wind Development", "department": "Wind Development", "location": "Hamburg, DE", "hire_date": "2016-03-01", "salary_eur": 128_000, "email": "a.kowalski@voltara-renewables.com"},
    {"employee_id": "E10002", "name": "Lukas Meier", "role": "Senior Wind Site Engineer", "department": "Wind Development", "location": "Hamburg, DE", "hire_date": "2018-07-15", "salary_eur": 84_000, "email": "l.meier@voltara-renewables.com"},
    {"employee_id": "E10003", "name": "Fatima Al-Sayed", "role": "Wind Project Manager", "department": "Wind Development", "location": "Rotterdam, NL", "hire_date": "2019-01-10", "salary_eur": 92_000, "email": "f.alsayed@voltara-renewables.com"},
    {"employee_id": "E10004", "name": "Tom Nilsson", "role": "Permitting Specialist", "department": "Wind Development", "location": "Copenhagen, DK", "hire_date": "2021-05-03", "salary_eur": 68_000, "email": "t.nilsson@voltara-renewables.com"},
    {"employee_id": "E20001", "name": "Miguel Torres", "role": "Head of Solar PV Engineering", "department": "Solar PV Engineering", "location": "Madrid, ES", "hire_date": "2015-09-01", "salary_eur": 125_000, "email": "m.torres@voltara-renewables.com"},
    {"employee_id": "E20002", "name": "Chiara Bianchi", "role": "PV Design Engineer", "department": "Solar PV Engineering", "location": "Milan, IT", "hire_date": "2020-02-17", "salary_eur": 74_000, "email": "c.bianchi@voltara-renewables.com"},
    {"employee_id": "E20003", "name": "David Osei", "role": "Solar Project Manager", "department": "Solar PV Engineering", "location": "Madrid, ES", "hire_date": "2019-11-04", "salary_eur": 89_000, "email": "d.osei@voltara-renewables.com"},
    {"employee_id": "E20004", "name": "Ingrid Solberg", "role": "Structural Engineer", "department": "Solar PV Engineering", "location": "Oslo, NO", "hire_date": "2022-04-11", "salary_eur": 71_000, "email": "i.solberg@voltara-renewables.com"},
    {"employee_id": "E30001", "name": "Sophie Laurent", "role": "Head of Grid Operations", "department": "Grid Operations & Asset Management", "location": "Lyon, FR", "hire_date": "2014-06-20", "salary_eur": 132_000, "email": "s.laurent@voltara-renewables.com"},
    {"employee_id": "E30002", "name": "Marco Fischer", "role": "SCADA Systems Engineer", "department": "Grid Operations & Asset Management", "location": "Lyon, FR", "hire_date": "2018-10-08", "salary_eur": 79_000, "email": "m.fischer@voltara-renewables.com"},
    {"employee_id": "E30003", "name": "Julia Kowalczyk", "role": "Asset Performance Analyst", "department": "Grid Operations & Asset Management", "location": "Warsaw, PL", "hire_date": "2021-08-16", "salary_eur": 66_000, "email": "j.kowalczyk@voltara-renewables.com"},
    {"employee_id": "E40001", "name": "Jonas Berg", "role": "Head of Procurement", "department": "Procurement & Supply Chain", "location": "Hamburg, DE", "hire_date": "2017-01-09", "salary_eur": 118_000, "email": "j.berg@voltara-renewables.com"},
    {"employee_id": "E40002", "name": "Nadia Haddad", "role": "Procurement Manager - Turbines", "department": "Procurement & Supply Chain", "location": "Hamburg, DE", "hire_date": "2019-03-25", "salary_eur": 82_000, "email": "n.haddad@voltara-renewables.com"},
    {"employee_id": "E40003", "name": "Peter van Dijk", "role": "Category Buyer - EPC Services", "department": "Procurement & Supply Chain", "location": "Rotterdam, NL", "hire_date": "2020-06-01", "salary_eur": 73_000, "email": "p.vandijk@voltara-renewables.com"},
    {"employee_id": "E50001", "name": "Elena Rossi", "role": "Head of Finance & Controlling", "department": "Finance & Controlling", "location": "Milan, IT", "hire_date": "2013-11-12", "salary_eur": 136_000, "email": "e.rossi@voltara-renewables.com"},
    {"employee_id": "E50002", "name": "Sebastian Wolf", "role": "Financial Controller", "department": "Finance & Controlling", "location": "Milan, IT", "hire_date": "2018-02-19", "salary_eur": 77_000, "email": "s.wolf@voltara-renewables.com"},
    {"employee_id": "E50003", "name": "Hannah Schmidt", "role": "Accounts Payable Specialist", "department": "Finance & Controlling", "location": "Hamburg, DE", "hire_date": "2021-09-06", "salary_eur": 58_000, "email": "h.schmidt@voltara-renewables.com"},
    {"employee_id": "E60001", "name": "Priya Nair", "role": "Head of IT & Digitalization", "department": "IT & Digitalization", "location": "Amsterdam, NL", "hire_date": "2016-04-04", "salary_eur": 122_000, "email": "p.nair@voltara-renewables.com"},
    {"employee_id": "E60002", "name": "Erik Johansson", "role": "Data Platform Engineer", "department": "IT & Digitalization", "location": "Amsterdam, NL", "hire_date": "2022-01-17", "salary_eur": 75_000, "email": "e.johansson@voltara-renewables.com"},
    {"employee_id": "E60003", "name": "Yasmin Khan", "role": "SAP Analytics Consultant", "department": "IT & Digitalization", "location": "Amsterdam, NL", "hire_date": "2023-03-13", "salary_eur": 69_000, "email": "y.khan@voltara-renewables.com"},
]


# ---------------------------------------------------------------------------
# Transactional data: Invoices (accounts payable, SAP FI-style)
# ---------------------------------------------------------------------------

INVOICES = [
    {"invoice_id": "INV-2025-1001", "vendor": "Nordex Turbine Components GmbH", "department": "Wind Development", "category": "Turbine Equipment", "amount_eur": 2_450_000.00, "currency": "EUR", "issue_date": "2025-01-14", "due_date": "2025-02-13", "status": "Paid", "po_number": "PO-88231"},
    {"invoice_id": "INV-2025-1002", "vendor": "Siemens Gamesa Renewable Energy", "department": "Wind Development", "category": "Turbine Equipment", "amount_eur": 3_120_500.00, "currency": "EUR", "issue_date": "2025-02-02", "due_date": "2025-03-04", "status": "Paid", "po_number": "PO-88240"},
    {"invoice_id": "INV-2025-1003", "vendor": "Vestas Wind Systems A/S", "department": "Wind Development", "category": "Turbine Equipment", "amount_eur": 1_875_000.00, "currency": "EUR", "issue_date": "2025-03-19", "due_date": "2025-04-18", "status": "Overdue", "po_number": "PO-88257"},
    {"invoice_id": "INV-2025-1004", "vendor": "OffshoreLogix Marine Services", "department": "Wind Development", "category": "Installation & Logistics", "amount_eur": 612_300.00, "currency": "EUR", "issue_date": "2025-04-05", "due_date": "2025-05-05", "status": "Pending", "po_number": "PO-88301"},
    {"invoice_id": "INV-2025-2001", "vendor": "JinkoSolar Holding Co.", "department": "Solar PV Engineering", "category": "PV Modules", "amount_eur": 1_340_200.00, "currency": "EUR", "issue_date": "2025-01-22", "due_date": "2025-02-21", "status": "Paid", "po_number": "PO-91011"},
    {"invoice_id": "INV-2025-2002", "vendor": "SMA Solar Technology AG", "department": "Solar PV Engineering", "category": "Inverters", "amount_eur": 458_900.00, "currency": "EUR", "issue_date": "2025-02-27", "due_date": "2025-03-29", "status": "Paid", "po_number": "PO-91045"},
    {"invoice_id": "INV-2025-2003", "vendor": "Nextracker Inc.", "department": "Solar PV Engineering", "category": "Mounting Systems", "amount_eur": 276_450.00, "currency": "EUR", "issue_date": "2025-03-30", "due_date": "2025-04-29", "status": "Overdue", "po_number": "PO-91078"},
    {"invoice_id": "INV-2025-2004", "vendor": "Iberia Solar Construction S.L.", "department": "Solar PV Engineering", "category": "EPC Services", "amount_eur": 987_600.00, "currency": "EUR", "issue_date": "2025-05-11", "due_date": "2025-06-10", "status": "Pending", "po_number": "PO-91102"},
    {"invoice_id": "INV-2025-3001", "vendor": "ABB Power Grids Europe AG", "department": "Grid Operations & Asset Management", "category": "Grid Infrastructure", "amount_eur": 1_120_000.00, "currency": "EUR", "issue_date": "2025-02-08", "due_date": "2025-03-10", "status": "Paid", "po_number": "PO-77410"},
    {"invoice_id": "INV-2025-3002", "vendor": "Schneider Electric SCADA Systems", "department": "Grid Operations & Asset Management", "category": "SCADA & Monitoring", "amount_eur": 214_750.00, "currency": "EUR", "issue_date": "2025-03-15", "due_date": "2025-04-14", "status": "Paid", "po_number": "PO-77455"},
    {"invoice_id": "INV-2025-3003", "vendor": "GridServe Maintenance Ltd.", "department": "Grid Operations & Asset Management", "category": "Maintenance Services", "amount_eur": 189_300.00, "currency": "EUR", "issue_date": "2025-06-01", "due_date": "2025-07-01", "status": "Pending", "po_number": "PO-77502"},
    {"invoice_id": "INV-2025-4001", "vendor": "DNV Certification Services", "department": "Procurement & Supply Chain", "category": "Consulting & Certification", "amount_eur": 94_500.00, "currency": "EUR", "issue_date": "2025-01-30", "due_date": "2025-03-01", "status": "Paid", "po_number": "PO-65210"},
    {"invoice_id": "INV-2025-4002", "vendor": "TÜV Rheinland Group", "department": "Procurement & Supply Chain", "category": "Consulting & Certification", "amount_eur": 61_200.00, "currency": "EUR", "issue_date": "2025-04-18", "due_date": "2025-05-18", "status": "Overdue", "po_number": "PO-65244"},
    {"invoice_id": "INV-2025-5001", "vendor": "Deloitte Advisory GmbH", "department": "Finance & Controlling", "category": "Professional Services", "amount_eur": 152_000.00, "currency": "EUR", "issue_date": "2025-02-14", "due_date": "2025-03-16", "status": "Paid", "po_number": "PO-54012"},
    {"invoice_id": "INV-2025-5002", "vendor": "AllianzGI Insurance Services", "department": "Finance & Controlling", "category": "Insurance", "amount_eur": 340_000.00, "currency": "EUR", "issue_date": "2025-03-01", "due_date": "2025-04-30", "status": "Pending", "po_number": "PO-54033"},
    {"invoice_id": "INV-2025-6001", "vendor": "SAP SE", "department": "IT & Digitalization", "category": "Software Licensing", "amount_eur": 218_000.00, "currency": "EUR", "issue_date": "2025-01-05", "due_date": "2025-02-04", "status": "Paid", "po_number": "PO-40077"},
    {"invoice_id": "INV-2025-6002", "vendor": "Microsoft Ireland Operations Ltd.", "department": "IT & Digitalization", "category": "Cloud Services", "amount_eur": 87_400.00, "currency": "EUR", "issue_date": "2025-04-09", "due_date": "2025-05-09", "status": "Paid", "po_number": "PO-40103"},
    {"invoice_id": "INV-2025-6003", "vendor": "Snowflake Computing Inc.", "department": "IT & Digitalization", "category": "Cloud Services", "amount_eur": 63_750.00, "currency": "EUR", "issue_date": "2025-06-20", "due_date": "2025-07-20", "status": "Pending", "po_number": "PO-40129"},
]


# ---------------------------------------------------------------------------
# Transactional data: Procurement cost summary (SAP MM-style spend analysis)
# ---------------------------------------------------------------------------

PROCUREMENT_COSTS = [
    {"category": "Turbine Equipment", "department": "Wind Development", "year": 2025, "budgeted_eur": 8_500_000, "actual_eur": 7_445_500, "vendor_count": 3},
    {"category": "Installation & Logistics", "department": "Wind Development", "year": 2025, "budgeted_eur": 900_000, "actual_eur": 612_300, "vendor_count": 1},
    {"category": "PV Modules", "department": "Solar PV Engineering", "year": 2025, "budgeted_eur": 1_500_000, "actual_eur": 1_340_200, "vendor_count": 1},
    {"category": "Inverters", "department": "Solar PV Engineering", "year": 2025, "budgeted_eur": 500_000, "actual_eur": 458_900, "vendor_count": 1},
    {"category": "Mounting Systems", "department": "Solar PV Engineering", "year": 2025, "budgeted_eur": 320_000, "actual_eur": 276_450, "vendor_count": 1},
    {"category": "EPC Services", "department": "Solar PV Engineering", "year": 2025, "budgeted_eur": 1_100_000, "actual_eur": 987_600, "vendor_count": 1},
    {"category": "Grid Infrastructure", "department": "Grid Operations & Asset Management", "year": 2025, "budgeted_eur": 1_200_000, "actual_eur": 1_120_000, "vendor_count": 1},
    {"category": "SCADA & Monitoring", "department": "Grid Operations & Asset Management", "year": 2025, "budgeted_eur": 250_000, "actual_eur": 214_750, "vendor_count": 1},
    {"category": "Maintenance Services", "department": "Grid Operations & Asset Management", "year": 2025, "budgeted_eur": 220_000, "actual_eur": 189_300, "vendor_count": 1},
    {"category": "Consulting & Certification", "department": "Procurement & Supply Chain", "year": 2025, "budgeted_eur": 180_000, "actual_eur": 155_700, "vendor_count": 2},
    {"category": "Professional Services", "department": "Finance & Controlling", "year": 2025, "budgeted_eur": 160_000, "actual_eur": 152_000, "vendor_count": 1},
    {"category": "Insurance", "department": "Finance & Controlling", "year": 2025, "budgeted_eur": 350_000, "actual_eur": 340_000, "vendor_count": 1},
    {"category": "Software Licensing", "department": "IT & Digitalization", "year": 2025, "budgeted_eur": 230_000, "actual_eur": 218_000, "vendor_count": 1},
    {"category": "Cloud Services", "department": "IT & Digitalization", "year": 2025, "budgeted_eur": 170_000, "actual_eur": 151_150, "vendor_count": 2},
]


# ---------------------------------------------------------------------------
# Query helpers — these are the "tools" exposed to the LLM
# ---------------------------------------------------------------------------

def get_employees(department: Optional[str] = None, role_contains: Optional[str] = None) -> list[dict]:
    """Return employees, optionally filtered by department (exact, case-insensitive)
    and/or a substring match on their role/title."""
    results = EMPLOYEES
    if department:
        results = [e for e in results if e["department"].lower() == department.lower()]
    if role_contains:
        results = [e for e in results if role_contains.lower() in e["role"].lower()]
    return results


def get_employee_by_id(employee_id: str) -> Optional[dict]:
    """Look up a single employee by their SAP personnel number (employee_id)."""
    for e in EMPLOYEES:
        if e["employee_id"].lower() == employee_id.lower():
            return e
    return None


def search_employees_by_name(name: str) -> list[dict]:
    """Search employees whose name contains the given substring (case-insensitive)."""
    return [e for e in EMPLOYEES if name.lower() in e["name"].lower()]


def get_departments() -> list[dict]:
    """Return all departments with headcount, budget, cost center and location."""
    return DEPARTMENTS


def get_department_by_name(name: str) -> Optional[dict]:
    """Look up a single department by name (case-insensitive)."""
    for d in DEPARTMENTS:
        if d["name"].lower() == name.lower():
            return d
    return None


def _in_dates(invoice: dict, date_from: Optional[str], date_to: Optional[str]) -> bool:
    """Issue date within [date_from, date_to] (ISO strings, both inclusive)."""
    d = invoice["issue_date"]
    return (not date_from or d >= date_from) and (not date_to or d <= date_to)


def _status_matches(invoice: dict, status: str) -> bool:
    """Exact status (case-insensitive); 'Open' means Pending + Overdue."""
    if status.lower() == "open":
        return invoice["status"] in OPEN_STATUSES
    return invoice["status"].lower() == status.lower()


OPEN_STATUSES = ("Pending", "Overdue")


def get_invoices(
    department: Optional[str] = None,
    status: Optional[str] = None,
    vendor_contains: Optional[str] = None,
    min_amount_eur: Optional[float] = None,
    max_amount_eur: Optional[float] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> list[dict]:
    """Return invoices filtered by any combination of department, status
    (Paid/Pending/Overdue), a vendor name substring, a min/max amount in EUR,
    and an issue-date range (date_from / date_to, ISO dates, inclusive; v0.6)."""
    results = INVOICES
    if department:
        results = [i for i in results if i["department"].lower() == department.lower()]
    if status:
        results = [i for i in results if _status_matches(i, status)]
    if vendor_contains:
        results = [i for i in results if vendor_contains.lower() in i["vendor"].lower()]
    if min_amount_eur is not None:
        results = [i for i in results if i["amount_eur"] >= min_amount_eur]
    if max_amount_eur is not None:
        results = [i for i in results if i["amount_eur"] <= max_amount_eur]
    if date_from or date_to:
        results = [i for i in results if _in_dates(i, date_from, date_to)]
    return results


def get_invoice_by_id(invoice_id: str) -> Optional[dict]:
    """Look up a single invoice by its invoice number."""
    for i in INVOICES:
        if i["invoice_id"].lower() == invoice_id.lower():
            return i
    return None


def get_overdue_invoices() -> dict:
    """Convenience helper: all invoices currently in 'Overdue' status, with
    their count and total amount in EUR."""
    overdue = [i for i in INVOICES if i["status"] == "Overdue"]
    return {
        "invoices": overdue,
        "count": len(overdue),
        "total_eur": round(sum(i["amount_eur"] for i in overdue), 2),
    }


def get_procurement_costs(
    department: Optional[str] = None,
    category: Optional[str] = None,
    year: Optional[int] = None,
) -> list[dict]:
    """Return procurement/spend-analysis records, optionally filtered by
    department, spend category, and fiscal year."""
    results = PROCUREMENT_COSTS
    if department:
        results = [p for p in results if p["department"].lower() == department.lower()]
    if category:
        results = [p for p in results if category.lower() in p["category"].lower()]
    if year is not None:
        results = [p for p in results if p["year"] == year]
    return results


def get_total_invoice_spend(department: Optional[str] = None, status: Optional[str] = None,
                            date_from: Optional[str] = None, date_to: Optional[str] = None) -> dict:
    """Aggregate helper: total invoiced amount in EUR, optionally scoped to a
    department, an invoice status and an issue-date range (v0.6)."""
    matched = get_invoices(department=department, status=status,
                           date_from=date_from, date_to=date_to)
    total = sum(i["amount_eur"] for i in matched)
    out = {
        "department": department or "All departments",
        "status": status or "All statuses",
        "invoice_count": len(matched),
        "total_amount_eur": round(total, 2),
    }
    if date_from or date_to:
        out["issue_date_from"] = date_from or "start of data"
        out["issue_date_to"] = date_to or "end of data"
    return out


# ---------------------------------------------------------------------------
# Server-side aggregation (v0.6): exact totals computed in code, so the model
# quotes values instead of adding up rows itself.
# ---------------------------------------------------------------------------

METRICS = ("sum", "count", "avg", "min", "max")
INVOICE_GROUPS = ("vendor", "status", "department", "category", "cost_center",
                  "company_code", "month", "quarter", "year")
PROCUREMENT_GROUPS = ("category", "department", "cost_center", "company_code", "year")
PROCUREMENT_FIELDS = ("actual_eur", "budgeted_eur", "variance_eur")
TIME_GROUPS = ("month", "quarter", "year")


def _metric(values: list[float], metric: str) -> Optional[float]:
    if metric == "count":
        return len(values)
    if not values:
        return 0 if metric == "sum" else None
    if metric == "sum":
        return round(sum(values), 2)
    if metric == "avg":
        return round(sum(values) / len(values), 2)
    return round(min(values) if metric == "min" else max(values), 2)


def _invoice_group_key(invoice: dict, group_by: str):
    d = invoice["issue_date"]
    if group_by == "month":
        return d[:7]
    if group_by == "quarter":
        return f"{d[:4]}-Q{(int(d[5:7]) - 1) // 3 + 1}"
    if group_by == "year":
        return int(d[:4])
    return invoice.get(group_by) or "(none)"


def _sorted_groups(groups: list[dict], group_by: str) -> list[dict]:
    """Time groups in calendar order; other groups by value, largest first."""
    if group_by in TIME_GROUPS:
        return sorted(groups, key=lambda g: g[group_by])
    return sorted(groups, key=lambda g: (g["value"] is None, -(g["value"] or 0), str(g[group_by])))


def aggregate_invoices(
    group_by: Optional[str] = None,
    metric: str = "sum",
    department: Optional[str] = None,
    status: Optional[str] = None,
    vendor_contains: Optional[str] = None,
    min_amount_eur: Optional[float] = None,
    max_amount_eur: Optional[float] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> dict:
    """Sum / count / average / min / max of invoice amount_eur over the
    invoices matching the filters (as get_invoices; status may also be
    'Open' = Pending + Overdue), overall and optionally per group."""
    if metric not in METRICS:
        raise ValueError(f"metric must be one of {METRICS}")
    if group_by is not None and group_by not in INVOICE_GROUPS:
        raise ValueError(f"group_by must be one of {INVOICE_GROUPS}")
    rows = get_invoices(department, status, vendor_contains, min_amount_eur, max_amount_eur,
                        date_from, date_to)
    out: dict = {"metric": metric, "field": "amount_eur", "currency": "EUR",
                 "total": {"value": _metric([r["amount_eur"] for r in rows], metric),
                           "invoice_count": len(rows)}}
    if group_by:
        buckets: dict = {}
        for r in rows:
            buckets.setdefault(_invoice_group_key(r, group_by), []).append(r["amount_eur"])
        out["group_by"] = group_by
        out["groups"] = _sorted_groups(
            [{group_by: k, "value": _metric(v, metric), "invoice_count": len(v)}
             for k, v in buckets.items()], group_by)
        out["group_count"] = len(buckets)
    return out


def aggregate_procurement(
    group_by: Optional[str] = None,
    metric: str = "sum",
    field: str = "actual_eur",
    department: Optional[str] = None,
    category: Optional[str] = None,
    year: Optional[int] = None,
) -> dict:
    """Budget vs actual over the procurement records matching the filters (as
    get_procurement_costs), overall and optionally per group. Every total and
    group carries the sums of budgeted_eur, actual_eur and variance_eur
    (actual - budgeted; positive = over budget) and the record count;
    `value` is `metric` applied to `field` per record."""
    if metric not in METRICS:
        raise ValueError(f"metric must be one of {METRICS}")
    if field not in PROCUREMENT_FIELDS:
        raise ValueError(f"field must be one of {PROCUREMENT_FIELDS}")
    if group_by is not None and group_by not in PROCUREMENT_GROUPS:
        raise ValueError(f"group_by must be one of {PROCUREMENT_GROUPS}")
    rows = get_procurement_costs(department, category, year)

    def field_value(r: dict) -> float:
        return r["actual_eur"] - r["budgeted_eur"] if field == "variance_eur" else r[field]

    def summary(rs: list[dict]) -> dict:
        budget = round(sum(r["budgeted_eur"] for r in rs), 2)
        actual = round(sum(r["actual_eur"] for r in rs), 2)
        return {"value": _metric([field_value(r) for r in rs], metric), "records": len(rs),
                "budgeted_eur": budget, "actual_eur": actual,
                "variance_eur": round(actual - budget, 2)}

    out: dict = {"metric": metric, "field": field, "currency": "EUR", "total": summary(rows)}
    if group_by:
        buckets: dict = {}
        for r in rows:
            buckets.setdefault(r.get(group_by) or "(none)", []).append(r)
        out["group_by"] = group_by
        out["groups"] = _sorted_groups([{group_by: k, **summary(v)} for k, v in buckets.items()],
                                       group_by)
        out["group_count"] = len(buckets)
    return out
