"""
dataset.py

Loads a synthetic SAP dataset (data/sap_data_v*.json) and puts it into the
app's data module without changing any app file.

Both app versions (v0.2-frozen and v0.5) read their data only through the
module-level lists sap_mock.DEPARTMENTS / EMPLOYEES / INVOICES /
PROCUREMENT_COSTS, and build their tool enums from them when llm_handler is
imported. `apply()` replaces the contents of those lists in place, so it must
run before llm_handler (or main) is imported; serve.py does that.

Used by serve.py (the server), eval_runner.py (no-tools mode, leak check)
and gen_benchmark.py (ground truth).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DEFAULT = ROOT / "data" / "sap_data_v2.json"
TABLES = {  # JSON key -> sap_mock attribute
    "departments": "DEPARTMENTS",
    "employees": "EMPLOYEES",
    "invoices": "INVOICES",
    "procurement_costs": "PROCUREMENT_COSTS",
}


def load(path: str | Path = DEFAULT) -> dict[str, Any]:
    path = Path(path)
    if not path.is_absolute():
        path = ROOT / path
    data = json.loads(path.read_text(encoding="utf-8"))
    missing = [k for k in TABLES if k not in data]
    if missing:
        raise ValueError(f"{path}: missing tables {missing}")
    return data


def fingerprint(data: dict[str, Any]) -> str:
    """sha256 of the tables' content (independent of file line endings)."""
    tables = {k: data[k] for k in TABLES}
    return hashlib.sha256(json.dumps(tables, sort_keys=True, ensure_ascii=False)
                          .encode("utf-8")).hexdigest()


def describe(data: dict[str, Any]) -> dict[str, Any]:
    return {"dataset": data.get("meta", {}).get("dataset", "unknown"),
            "sha256": fingerprint(data),
            **{k: len(data[k]) for k in TABLES}}


def apply(module: Any, data: dict[str, Any]) -> None:
    """Replace the data lists of an imported sap_mock module in place."""
    for key, attr in TABLES.items():
        getattr(module, attr)[:] = data[key]
