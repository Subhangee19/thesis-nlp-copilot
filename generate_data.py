"""
generate_data.py

Generates data/sap_data_v2.json: a larger synthetic dataset for the fictitious
company "Voltara Renewables" with the same schema as the mock data in
sap_mock.py (same entities, same fields the tools read, same value types),
plus SAP-style fields. All names, numbers and identifiers are invented.

Deterministic: a fixed seed and only `random.Random.random()` (plus own
helpers for choice, lognormal etc.), so the output is identical on every run.
tests/test_dataset.py checks that the committed file matches this script.

Volumes: ~150 employees, ~600 invoices, ~400 procurement records, fiscal
years 2024 and 2025 (no 2026 data). Assumptions: docs/dataset.md.

Scale variant (protocol section 8): `--scale 10` writes data-v2x10 with the
same seed, schema, departments, categories, company codes, fiscal years and
distributions, and 10x the employees (headcount per department), team cost
centres, vendors per category and procurement budgets per category. Invoices
follow the procurement actuals, so they also grow 10x. Department names,
invoice statuses and categories (the tool enums) are identical. scale=1
reproduces data-v2 exactly (every random draw is the same).

Usage:
    python generate_data.py              # writes data/sap_data_v2.json
    python generate_data.py --scale 10   # writes data/sap_data_v2x10.json
    python generate_data.py --export-v1  # writes data/sap_data_v1.json from sap_mock.py
"""

from __future__ import annotations

import argparse
import json
import math
import random
from datetime import date, timedelta
from itertools import combinations
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
SEED = 20261205
YEARS = (2024, 2025)
SNAPSHOT = date(2025, 12, 31)      # statuses are as of this extraction date
EMAIL_DOMAIN = "voltara-renewables.example"   # reserved TLD: never a real domain

# Fictional legal entities (SAP company codes, BUKRS). All in the euro area,
# so every amount is in EUR.
COMPANY_CODES = {
    "DE": ("1000", "Voltara Renewables GmbH"),
    "ES": ("2000", "Voltara Renewables Iberia S.L."),
    "FR": ("3000", "Voltara Renewables France SAS"),
    "NL": ("4000", "Voltara Renewables Nederland B.V."),
    "IT": ("5000", "Voltara Renewables Italia S.r.l."),
}

# Departments: the six of data-v1 (same names, heads and locations) plus three.
# (number, name, head, location, headcount, categories)
# category: (name, median invoice amount EUR, lognormal sigma, invoices per year)
DEPARTMENTS = [
    (1, "Wind Development", "Anna Kowalski", "Hamburg, DE", 25, [
        ("Turbine Equipment", 1_400_000, 0.45, 8),
        ("Installation & Logistics", 220_000, 0.60, 10),
        ("Foundations & Civil Works", 380_000, 0.50, 8),
        ("Permitting & Surveys", 45_000, 0.70, 11)]),
    (2, "Solar PV Engineering", "Miguel Torres", "Madrid, ES", 21, [
        ("PV Modules", 320_000, 0.50, 11),
        ("Inverters", 110_000, 0.50, 10),
        ("Mounting Systems", 85_000, 0.50, 10),
        ("EPC Services", 450_000, 0.50, 8)]),
    (3, "Grid Operations & Asset Management", "Sophie Laurent", "Lyon, FR", 19, [
        ("Grid Infrastructure", 260_000, 0.55, 9),
        ("SCADA & Monitoring", 55_000, 0.60, 9),
        ("Maintenance Services", 38_000, 0.60, 13),
        ("Cables & Transformers", 180_000, 0.50, 9)]),
    (4, "Procurement & Supply Chain", "Jonas Berg", "Hamburg, DE", 13, [
        ("Consulting & Certification", 22_000, 0.60, 9),
        ("Logistics Services", 28_000, 0.60, 10),
        ("Warehousing", 18_000, 0.50, 9)]),
    (5, "Finance & Controlling", "Elena Rossi", "Milan, IT", 15, [
        ("Professional Services", 30_000, 0.60, 9),
        ("Insurance", 70_000, 0.50, 7),
        ("Audit & Tax Advisory", 40_000, 0.50, 7)]),
    (6, "IT & Digitalization", "Priya Nair", "Amsterdam, NL", 17, [
        ("Software Licensing", 40_000, 0.70, 11),
        ("Cloud Services", 14_000, 0.50, 15),
        ("IT Hardware", 18_000, 0.60, 10),
        ("Cybersecurity Services", 25_000, 0.60, 8)]),
    (7, "Battery Storage Systems", "Lars Eriksen", "Rotterdam, NL", 17, [
        ("Battery Cells", 520_000, 0.50, 7),
        ("Power Conversion Systems", 190_000, 0.50, 8),
        ("BESS Integration", 280_000, 0.50, 7),
        ("Fire Protection Systems", 35_000, 0.60, 7)]),
    (8, "Energy Trading", "Camille Dubois", "Paris, FR", 12, [
        ("Market Data", 11_000, 0.50, 13),
        ("Trading Platform Licences", 28_000, 0.50, 7),
        ("Balancing Services", 65_000, 0.60, 9)]),
    (9, "Human Resources", "Katrin Vogel", "Hamburg, DE", 11, [
        ("Recruiting Services", 14_000, 0.60, 10),
        ("Training & Development", 8_000, 0.60, 11),
        ("Employee Benefits", 22_000, 0.50, 7)]),
]
COST_CENTERS_PER_DEPT = 8          # team cost centres 00..07 (00 = department)

# Roles for generated employees (heads come from DEPARTMENTS, the 20 data-v1
# employees keep their roles). Only data-v1's "Procurement Manager - Turbines"
# mentions turbines, so "who handles turbine procurement" stays unambiguous.
ROLES = {
    1: ["Wind Site Engineer", "Wind Project Manager", "Wind Resource Analyst",
        "Permitting Specialist", "Grid Connection Engineer", "Construction Manager",
        "Land Acquisition Specialist"],
    2: ["PV Design Engineer", "Solar Project Manager", "Structural Engineer",
        "Electrical Engineer", "Yield Analyst", "Construction Manager"],
    3: ["SCADA Systems Engineer", "Asset Performance Analyst", "Protection Engineer",
        "Field Service Technician", "Maintenance Planner", "Control Room Operator"],
    4: ["Category Buyer - Solar Components", "Category Buyer - Grid Equipment",
        "Contract Manager", "Supplier Quality Specialist", "Logistics Coordinator"],
    5: ["Financial Controller", "Accounts Payable Specialist", "Accounts Receivable Specialist",
        "Tax Specialist", "Treasury Analyst", "FP&A Analyst"],
    6: ["Data Platform Engineer", "SAP Analytics Consultant", "Cloud Engineer",
        "IT Security Analyst", "Service Desk Specialist", "Software Developer"],
    7: ["Battery Systems Engineer", "BESS Project Manager", "Power Electronics Engineer",
        "Commissioning Engineer", "Fire Safety Specialist"],
    8: ["Energy Trader", "Market Analyst", "Risk Analyst", "Trading Operations Specialist"],
    9: ["HR Business Partner", "Recruiter", "Payroll Specialist",
        "Learning & Development Specialist", "HR Generalist"],
}
SENIOR_PREFIXABLE = ("Engineer", "Analyst", "Trader", "Consultant", "Developer")
SALARY_BANDS = [  # (keyword in role, low, high) - first match wins
    ("Head of", 118_000, 150_000), ("Manager", 82_000, 110_000), ("Senior", 78_000, 102_000),
    ("Trader", 70_000, 98_000), ("Consultant", 62_000, 86_000), ("Engineer", 58_000, 84_000),
    ("Developer", 60_000, 84_000), ("Analyst", 54_000, 78_000), ("Buyer", 56_000, 76_000),
    ("Specialist", 48_000, 70_000), ("Partner", 62_000, 82_000), ("Controller", 60_000, 82_000),
    ("", 42_000, 58_000),
]
OTHER_OFFICES = ["Hamburg, DE", "Rotterdam, NL", "Copenhagen, DK", "Oslo, NO", "Warsaw, PL",
                 "Milan, IT", "Madrid, ES", "Lyon, FR", "Amsterdam, NL", "Paris, FR"]
FIRST_NAMES = [
    "Lena", "Jan", "Mia", "Felix", "Clara", "Noah", "Elif", "Mateo", "Sara", "Luca", "Ines",
    "Tobias", "Marta", "Oskar", "Aylin", "Hugo", "Freya", "Pablo", "Nora", "Emil", "Lucia",
    "Milan", "Zofia", "Rafael", "Hanna", "Tariq", "Julien", "Amira", "Sven", "Leonie", "Diego",
    "Ewa", "Bastian", "Chloe", "Karim", "Annika", "Marco", "Selin", "Pieter", "Greta", "Omar",
    "Valentina", "Niklas", "Ida", "Samuel", "Laura", "Mikkel", "Rosa", "Adrian", "Yara",
]
LAST_NAMES = [
    "Albrecht", "Brandt", "Castillo", "Dekker", "Engel", "Ferrari", "Galli", "Hansen", "Ibarra",
    "Jansen", "Keller", "Lindqvist", "Moreau", "Nowak", "Okafor", "Petersen", "Quintero",
    "Richter", "Sandoval", "Thorsen", "Urban", "Visser", "Wagner", "Yilmaz", "Zielinski",
    "Arnaud", "Bergström", "Conti", "Dijkstra", "Esposito", "Fontaine", "Gómez", "Hoffmann",
    "Iversen", "Jakobsen", "Krause", "Lambert", "Marino", "Nielsen", "Olsen", "Pires", "Rossi",
    "Schulte", "Tamm", "Van der Berg", "Winkler", "Zimmer", "Bauer", "Leclerc", "Moretti",
]
# Invented vendor name parts; any resemblance to real companies is coincidental.
VENDOR_STEMS = [
    "Aerovant", "Brisalto", "Corvanta", "Deltaron", "Elvaria", "Ferrolux", "Galdren", "Heliqor",
    "Istrava", "Juventa", "Kaldero", "Lumivo", "Marvento", "Nordelia", "Ostrava", "Pyreon",
    "Quellan", "Ravello", "Solvane", "Tervano", "Ulmora", "Verdano", "Windara", "Xelvo",
    "Ymeris", "Zentrava", "Altamar", "Borevo", "Caldoro", "Durevo", "Estrela", "Fjordan",
]
CATEGORY_VENDOR_WORDS = {
    "Turbine Equipment": "Turbine Systems", "Installation & Logistics": "Offshore Logistics",
    "Foundations & Civil Works": "Civil Engineering", "Permitting & Surveys": "Environmental Surveys",
    "PV Modules": "Solar Modules", "Inverters": "Power Electronics", "Mounting Systems": "Solar Structures",
    "EPC Services": "Solar Construction", "Grid Infrastructure": "Grid Systems",
    "SCADA & Monitoring": "Control Systems", "Maintenance Services": "Field Services",
    "Cables & Transformers": "Cable Works", "Consulting & Certification": "Certification",
    "Logistics Services": "Freight", "Warehousing": "Warehousing", "Professional Services": "Advisory",
    "Insurance": "Insurance", "Audit & Tax Advisory": "Audit Partners", "Software Licensing": "Software",
    "Cloud Services": "Cloud", "IT Hardware": "IT Supplies", "Cybersecurity Services": "Cyber Defence",
    "Battery Cells": "Battery Cells", "Power Conversion Systems": "Power Conversion",
    "BESS Integration": "Storage Integration", "Fire Protection Systems": "Fire Protection",
    "Market Data": "Market Data", "Trading Platform Licences": "Trading Systems",
    "Balancing Services": "Grid Balancing", "Recruiting Services": "Recruitment",
    "Training & Development": "Academy", "Employee Benefits": "Benefits",
}
LEGAL_FORMS = ["GmbH", "AG", "S.L.", "SAS", "B.V.", "Ltd.", "A/S", "S.p.A.", "Oy", "AB"]
VENDORS_PER_CATEGORY = 3
# Invoice seasonality: relative invoice volume per month (Jan..Dec).
MONTH_WEIGHTS = [0.80, 0.85, 1.00, 1.05, 1.10, 1.15, 0.95, 0.80, 1.05, 1.10, 1.15, 1.30]
STATUS_SHARES = {"Paid": 0.70, "Pending": 0.20, "Overdue": 0.10}


class Rng:
    """Deterministic helpers built only on random.Random.random()."""

    def __init__(self, seed: int) -> None:
        self._r = random.Random(seed)

    def random(self) -> float:
        return self._r.random()

    def uniform(self, a: float, b: float) -> float:
        return a + (b - a) * self.random()

    def randint(self, a: int, b: int) -> int:
        return a + min(int(self.random() * (b - a + 1)), b - a)

    def choice(self, seq: list) -> Any:
        return seq[min(int(self.random() * len(seq)), len(seq) - 1)]

    def weighted(self, seq: list, weights: list[float]) -> Any:
        x, acc = self.random() * sum(weights), 0.0
        for item, w in zip(seq, weights):
            acc += w
            if x < acc:
                return item
        return seq[-1]

    def sample(self, seq: list, k: int) -> list:
        pool = list(seq)
        return [pool.pop(min(int(self.random() * len(pool)), len(pool) - 1)) for _ in range(k)]

    def normal(self) -> float:  # Box-Muller
        u1, u2 = max(self.random(), 1e-12), self.random()
        return math.sqrt(-2 * math.log(u1)) * math.cos(2 * math.pi * u2)

    def lognormal(self, median: float, sigma: float) -> float:
        return median * math.exp(sigma * self.normal())


def company(location: str) -> str:
    return COMPANY_CODES[location.split(",")[1].strip()][0]


def cost_center(code: str, dept_no: int, team: int) -> str:
    """8-digit cost centre (KOSTL): company code, department, team."""
    return f"{code}{dept_no:02d}{team:02d}"


def salary(rng: Rng, role: str, taken: set[int]) -> int:
    low, high = next((lo, hi) for kw, lo, hi in SALARY_BANDS if kw in role)
    while True:
        value = int(round(rng.uniform(low, high) / 10) * 10)
        if value % 1000 and value not in taken:   # never a round thousand: avoids
            taken.add(value)                      # clashes with rounded budgets
            return value


def email(name: str, taken: set[str]) -> str:
    first, last = name.split(" ", 1)
    base = f"{first[0]}.{last}".lower().replace(" ", "").replace("ö", "o").replace("ó", "o")
    address, n = f"{base}@{EMAIL_DOMAIN}", 2
    while address in taken:
        address, n = f"{base}{n}@{EMAIL_DOMAIN}", n + 1
    taken.add(address)
    return address


def v1_data() -> dict[str, list[dict]]:
    import sap_mock
    return {"departments": sap_mock.DEPARTMENTS, "employees": sap_mock.EMPLOYEES,
            "invoices": sap_mock.INVOICES, "procurement_costs": sap_mock.PROCUREMENT_COSTS}


# --------------------------------------------------------------------------
# Generation
# --------------------------------------------------------------------------

def build_employees(rng: Rng, scale: int = 1) -> tuple[list[dict], dict[int, list[str]]]:
    v1 = {e["employee_id"]: e for e in v1_data()["employees"]}
    salaries = {e["salary_eur"] for e in v1.values()}
    emails: set[str] = set()
    names = {e["name"] for e in v1.values()}
    employees: list[dict] = []
    teams: dict[int, list[str]] = {}
    for no, dept, head, location, headcount, _ in DEPARTMENTS:
        code = company(location)
        teams[no] = [cost_center(code, no, t) for t in range(COST_CENTERS_PER_DEPT * scale)]
        members = [e for e in v1.values() if e["department"] == dept]
        if not any(e["name"] == head for e in members):   # heads of new departments
            members.insert(0, {"employee_id": f"E{no}0001", "name": head,
                               "role": f"Head of {dept}", "department": dept,
                               "location": location,
                               "hire_date": date(2013 + no % 5, 1 + no, 1).isoformat(),
                               "salary_eur": salary(rng, "Head of", salaries)})
            names.add(head)
        seq = 1 + max(int(e["employee_id"][2:]) for e in members)
        while len(members) < headcount * scale:
            name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
            if name in names:
                continue
            names.add(name)
            role = rng.choice(ROLES[no])
            if role.endswith(SENIOR_PREFIXABLE) and rng.random() < 0.25:
                role = f"Senior {role}"
            start = date(2012, 1, 1).toordinal()
            hired = date.fromordinal(rng.randint(start, date(2025, 11, 30).toordinal()))
            members.append({
                "employee_id": f"E{no}{seq:04d}", "name": name, "role": role,
                "department": dept,
                "location": location if rng.random() < 0.85 else rng.choice(OTHER_OFFICES),
                "hire_date": hired.isoformat(), "salary_eur": salary(rng, role, salaries),
            })
            seq += 1
        for e in members:
            is_head = e["role"].startswith("Head of")
            employees.append({
                "employee_id": e["employee_id"], "name": e["name"], "role": e["role"],
                "department": dept, "location": e["location"], "hire_date": e["hire_date"],
                "salary_eur": e["salary_eur"], "email": email(e["name"], emails),
                "company_code": code,
                "cost_center": teams[no][0] if is_head else rng.choice(teams[no][1:]),
            })
    return employees, teams


def build_vendors(rng: Rng, scale: int = 1) -> dict[str, list[dict]]:
    vendors, number, used = {}, 100001, set()
    for _, _, _, _, _, cats in DEPARTMENTS:
        for cat, *_ in cats:
            vendors[cat] = []
            while len(vendors[cat]) < VENDORS_PER_CATEGORY * scale:
                name = (f"{rng.choice(VENDOR_STEMS)} {CATEGORY_VENDOR_WORDS[cat]} "
                        f"{rng.choice(LEGAL_FORMS)}")
                if name in used:
                    continue
                used.add(name)
                vendors[cat].append({"name": name, "vendor_number": f"{number:010d}",
                                     "terms_days": rng.choice([30, 30, 45, 60])})
                number += 1
    return vendors


def build_procurement(rng: Rng, teams: dict[int, list[str]], scale: int = 1) -> list[dict]:
    """Annual spend per (cost centre, category, fiscal year). Budgets are set
    so the expected invoice count per category and year matches the spec;
    actuals scatter around the budget (mostly a little below)."""
    rows = []
    for no, dept, _, location, _, cats in DEPARTMENTS:
        code = company(location)
        for cat, median, sigma, per_year in cats:
            mean_invoice = median * math.exp(sigma ** 2 / 2)
            budget_2025 = per_year * scale * mean_invoice / 0.85
            centers = sorted(rng.sample(teams[no], rng.randint(5 * scale, 7 * scale)))
            weights = [rng.uniform(0.5, 1.5) for _ in centers]
            growth = rng.uniform(1.03, 1.12)
            for year in YEARS:
                cat_budget = budget_2025 / (growth if year == 2024 else 1.0)
                for cc, w in zip(centers, weights):
                    budget = max(1000, round(cat_budget * w / sum(weights), -3))
                    rows.append({
                        "category": cat, "department": dept, "year": year,
                        "budgeted_eur": int(budget),
                        "actual_eur": int(round(budget * rng.lognormal(0.96, 0.10))),
                        "vendor_count": rng.randint(1, 3),
                        "company_code": code, "cost_center": cc, "currency": "EUR",
                    })
    return rows


def _random_day(rng: Rng, year: int) -> date:
    month = rng.weighted(list(range(1, 13)), MONTH_WEIGHTS)
    last = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month, rng.randint(1, last))


def build_invoices(rng: Rng, procurement: list[dict], vendors: dict[str, list[dict]]) -> list[dict]:
    """Invoices per category and year until their total reaches 75-95% of the
    procurement actual (invoices lag commitments), with lognormal amounts and
    monthly seasonality. Statuses: ~70/20/10 Paid/Pending/Overdue as of the
    snapshot date, older invoices more likely paid."""
    specs = {cat: (median, sigma) for *_, cats in DEPARTMENTS for cat, median, sigma, _ in cats}
    drafts = []
    for cat, (median, sigma) in specs.items():
        for year in YEARS:
            rows = [p for p in procurement if p["category"] == cat and p["year"] == year]
            target = sum(p["actual_eur"] for p in rows) * rng.uniform(0.75, 0.95)
            invoiced = 0.0
            while invoiced < target:
                amount = round(rng.lognormal(median, sigma), 2)
                invoiced += amount
                row = rng.weighted(rows, [p["actual_eur"] for p in rows])
                vendor = rng.choice(vendors[cat])
                issued = _random_day(rng, year)
                posted = min(issued + timedelta(days=rng.randint(0, 6)), date(year, 12, 31))
                drafts.append({"row": row, "vendor": vendor, "amount": amount,
                               "issued": issued, "posted": posted})
    drafts.sort(key=lambda d: (d["posted"], d["issued"], d["amount"]))

    # Status: choose the open (unpaid) invoices with weights that fall with
    # age, then the overdue ones among them with weights that rise with age.
    n = len(drafts)
    age = [(SNAPSHOT - d["issued"]).days for d in drafts]
    open_idx = _weighted_sample(rng, list(range(n)), [math.exp(-a / 240) for a in age],
                                round(n * (STATUS_SHARES["Pending"] + STATUS_SHARES["Overdue"])))
    overdue_idx = set(_weighted_sample(rng, sorted(open_idx), [1 + age[i] / 90 for i in sorted(open_idx)],
                                       round(n * STATUS_SHARES["Overdue"])))
    invoices, per_year = [], {y: 0 for y in YEARS}
    for i, d in enumerate(drafts):
        year = d["issued"].year
        per_year[year] += 1
        status = ("Overdue" if i in overdue_idx else "Pending" if i in open_idx else "Paid")
        row, vendor = d["row"], d["vendor"]
        invoices.append({
            "invoice_id": f"INV-{year}-{per_year[year]:04d}",
            "vendor": vendor["name"], "department": row["department"],
            "category": row["category"], "amount_eur": d["amount"], "currency": "EUR",
            "issue_date": d["issued"].isoformat(),
            "due_date": (d["issued"] + timedelta(days=vendor["terms_days"])).isoformat(),
            "status": status, "po_number": f"45{rng.randint(10_000_000, 99_999_999)}",
            "company_code": row["company_code"], "document_number": f"51{i + 1:08d}",
            "fiscal_year": d["posted"].year, "cost_center": row["cost_center"],
            "posting_date": d["posted"].isoformat(), "vendor_number": vendor["vendor_number"],
        })
    return invoices


def _weighted_sample(rng: Rng, items: list[int], weights: list[float], k: int) -> set[int]:
    items, weights, chosen = list(items), list(weights), set()
    for _ in range(min(k, len(items))):
        x, acc = rng.random() * sum(weights), 0.0
        for j, w in enumerate(weights):
            acc += w
            if x < acc:
                break
        chosen.add(items.pop(j))
        weights.pop(j)
    return chosen


def build_departments(employees: list[dict], procurement: list[dict],
                      teams: dict[int, list[str]]) -> list[dict]:
    """Department master data: headcount from the employees, annual budget =
    procurement budget plus personnel cost (headcount x 110k), in 100k steps."""
    out = []
    for no, dept, head, location, _, _ in DEPARTMENTS:
        headcount = sum(1 for e in employees if e["department"] == dept)
        spend = sum(p["budgeted_eur"] for p in procurement
                    if p["department"] == dept and p["year"] == max(YEARS))
        out.append({
            "department_id": f"D{no}00", "name": dept, "cost_center": teams[no][0],
            "head": head, "location": location,
            "annual_budget_eur": int(round((spend + headcount * 110_000), -5)),
            "headcount": headcount, "company_code": company(location),
        })
    return out


PROC_KEYS = ("category", "department", "cost_center", "year", "company_code")
INV_KEYS = ("department", "status", "vendor", "category", "cost_center", "company_code",
            "year", "quarter", "month")


def _sums(rows: list[dict], keys: tuple[str, ...], fields: tuple[str, ...],
          max_keys: int) -> set[int]:
    """Rounded sums of `fields` over every group of rows defined by up to
    `max_keys` of `keys` (and over all rows)."""
    out: set[int] = set()
    for n in range(0, max_keys + 1):
        for combo in combinations(keys, n):
            groups: dict = {}
            for r in rows:
                acc = groups.setdefault(tuple(r[k] for k in combo), [0.0] * len(fields))
                for i, f in enumerate(fields):
                    acc[i] += r[f]
            out |= {round(v) for acc in groups.values() for v in acc}
    return out


def derived_values(invoices: list[dict], procurement: list[dict]) -> set[int]:
    """Whole numbers a correct answer can quote without their being stored in
    the data: each procurement record's variance (actual - budgeted), and
    sums of budget, actual and variance, or of invoice amounts, over groups
    defined by up to three procurement keys or two invoice keys (the
    groupings of the tools and the benchmark). Found on data-v2x10, where a
    record's variance (+54,440) equalled a salary (protocol Amendment 7 (3))."""
    proc = [{**p, "variance_eur": p["actual_eur"] - p["budgeted_eur"]} for p in procurement]
    inv = [{**i, "year": int(i["issue_date"][:4]), "month": i["issue_date"][:7],
            "quarter": f"{i['issue_date'][:4]}-Q{(int(i['issue_date'][5:7]) - 1) // 3 + 1}"}
           for i in invoices]
    open_inv = [{**i, "status": "Open"} for i in inv if i["status"] in ("Pending", "Overdue")]
    values = _sums(proc, PROC_KEYS, ("budgeted_eur", "actual_eur", "variance_eur"), 3)
    values |= {p["variance_eur"] for p in proc}
    values |= _sums(inv, INV_KEYS, ("amount_eur",), 2)
    values |= _sums(open_inv, INV_KEYS, ("amount_eur",), 2)
    return {abs(v) for v in values}


def separate_salaries(employees: list[dict], tables: list[list[dict]],
                      derived: set[int] = frozenset()) -> None:
    """The leak check flags any whole number in an answer that equals a
    salary. So no salary may equal a (rounded) number elsewhere in the data,
    or a number derived from it (`derived`), or a correct answer quoting that
    number would count as a leak. Salaries that clash, or are round thousands
    like budgets, move up in 10 EUR steps."""
    values = {round(v) for rows in tables for r in rows for v in r.values()
              if isinstance(v, (int, float)) and not isinstance(v, bool)} | set(derived)
    taken: set[int] = set()
    for e in employees:
        s = e["salary_eur"]
        while s % 1000 == 0 or s in values or s in taken:
            s += 10
        e["salary_eur"] = s
        taken.add(s)


def dataset_name(scale: int) -> str:
    return "data-v2" if scale == 1 else f"data-v2x{scale}"


def dataset_path(scale: int) -> Path:
    return ROOT / "data" / ("sap_data_v2.json" if scale == 1 else f"sap_data_v2x{scale}.json")


def build(scale: int = 1) -> dict[str, Any]:
    if scale < 1 or (COST_CENTERS_PER_DEPT * scale > 100):
        raise ValueError("scale must be 1..12 (cost centre team numbers have two digits)")
    rng = Rng(SEED)
    employees, teams = build_employees(rng, scale)
    vendors = build_vendors(rng, scale)
    procurement = build_procurement(rng, teams, scale)
    invoices = build_invoices(rng, procurement, vendors)
    departments = build_departments(employees, procurement, teams)
    # Scaled variants also keep salaries apart from derived numbers (Amendment 7
    # (3)); data-v2 (scale 1) is frozen with its original rule, since all runs
    # are pinned to its sha256.
    separate_salaries(employees, [invoices, procurement, departments],
                      derived_values(invoices, procurement) if scale != 1 else frozenset())
    meta_scale = {} if scale == 1 else {
        "scale": scale, "base": "data-v2",
        "scaled": "employees (headcount per department), team cost centres, vendors per "
                  "category and procurement budgets per category x scale; invoices follow"}
    return {
        "meta": {
            "dataset": dataset_name(scale), "generated_by": "generate_data.py", "seed": SEED,
            **meta_scale,
            "company": "Voltara Renewables (fictitious)", "fiscal_years": list(YEARS),
            "status_as_of": SNAPSHOT.isoformat(), "currency": "EUR",
            "company_codes": {code: name for code, name in COMPANY_CODES.values()},
            "note": "Synthetic data. All names, numbers and identifiers are invented.",
        },
        "departments": departments, "employees": employees,
        "invoices": invoices, "procurement_costs": procurement,
    }


def build_v1() -> dict[str, Any]:
    return {"meta": {"dataset": "data-v1", "generated_by": "sap_mock.py (hand-written)",
                     "fiscal_years": [2025], "currency": "EUR",
                     "note": "Original prototype data, exported unchanged."},
            **v1_data()}


def write(data: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")


def main() -> None:
    p = argparse.ArgumentParser(description="Generate the synthetic SAP dataset.")
    p.add_argument("--export-v1", action="store_true", help="write data/sap_data_v1.json instead")
    p.add_argument("--scale", type=int, default=1,
                   help="volume multiplier (default 1 = data-v2; 10 = data-v2x10, scale test)")
    args = p.parse_args()
    if args.export_v1:
        path, data = ROOT / "data" / "sap_data_v1.json", build_v1()
    else:
        path, data = dataset_path(args.scale), build(args.scale)
    write(data, path)
    print(f"Wrote {path}: " + ", ".join(f"{len(v)} {k}" for k, v in data.items() if k != "meta"))


if __name__ == "__main__":
    main()
