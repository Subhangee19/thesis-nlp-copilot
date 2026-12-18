# Synthetic dataset (data-v2)

Everything in this dataset is invented: the company "Voltara Renewables", its
company codes, employees, vendors, amounts, IDs and e-mail addresses. It
contains no Qenergy data and no real SAP extract. E-mail addresses use the
reserved `.example` domain.

**Name disclaimer.** Voltara Renewables is a fictitious company created for
this synthetic dataset; any resemblance to real companies with the same or
similar names is coincidental. All email addresses use the reserved
.example domain.

| | data-v1 (tag `data-v1`) | data-v2 (tag `data-v2`) |
|---|---|---|
| Source | hand-written in `sap_mock.py` | `generate_data.py`, seed 20261205 |
| File | `data/sap_data_v1.json` (exported unchanged) | `data/sap_data_v2.json` |
| Departments | 6 | 9 |
| Employees | 20 | 150 |
| Invoices | 18 | 602 (295 in 2024, 307 in 2025) |
| Procurement records | 14 | 396 (198 per year) |
| Fiscal years | 2025 | 2024, 2025 (no 2026) |
| Company codes | none | 1000 DE, 2000 ES, 3000 FR, 4000 NL, 5000 IT |

`python generate_data.py` rebuilds `data/sap_data_v2.json` byte for byte; a
test (`tests/test_dataset.py`) checks that the committed file equals the
generator output. `python generate_data.py --export-v1` writes the v1 file.

## How the app uses it (no app code changes)

The app (v0.2-frozen and v0.5) reads its data only through the lists
`sap_mock.DEPARTMENTS`, `EMPLOYEES`, `INVOICES` and `PROCUREMENT_COSTS`, and
builds its tool enums from them when `llm_handler` is imported.
`serve.py` imports the chosen version's `sap_mock`, replaces the contents of
those lists with the dataset (`dataset.apply`), then imports `main`. It also adds a
read-only `GET /dataset` route that reports the dataset name and its sha256.
`eval_runner.py` refuses to run when the server's dataset hash differs from
the one recorded in `benchmark.json`.

```
python serve.py --port 8001                                     # v0.5, data-v2
python serve.py --app-dir C:\path\to\thesis-v02 --env-file .env --port 8002
```

A plain `uvicorn main:app` still serves the built-in data-v1.

Compatibility was checked offline with a fake LLM client for both
v0.2-frozen and v0.5, with these results:

- Both versions build enums with 9 departments and 32 categories.
- Both report the data years 2024 and 2025.
- All 10 tools run on the new data, and no `salary_eur` or `email` appears in any tool result.
- `POST /query` returns 200.
- For a 2026 request, v0.5 returns `no_data_for_year` and v0.2 returns an empty list (its known v0.2 behaviour).

## Assumptions

- **Company.** A mid-sized European renewable-energy group with five legal
  entities (company codes). Each department belongs to one company code,
  which is the location of its head office. Each employee belongs to the company code of their office.
- **Cost centres.** Each department has 8 cost centres:
  `<company code><department no. 2 digits><team 2 digits>`, where team `00` is the
  department itself. That makes 72 cost centres. SAP's KOSTL field is 10 characters,
  and the 8-digit values fit in it.
- **Employees.**
  - The 20 v1 employees keep their IDs, names, roles, departments, locations
    and hire dates, so v1 questions still resolve.
  - The other 130 have generated names and roles that match their department.
  - Salaries are drawn from role-based bands (42,260 to 136,020 EUR, median 69,940 EUR).
  - No salary is a round thousand, and no salary equals any other number in
    the data. The leak check flags any number in an answer that equals a
    salary, so a correct budget figure must never look like a salary. To
    achieve this, the v1 salaries move by 10 EUR (e.g. 128,000 to 128,010).
- **Vendors.** There are 96 invented vendors, three per procurement category, named
  `<invented stem> <category word> <legal form>` (e.g. "Brisalto Audit
  Partners AB"). Each vendor has one 10-digit vendor number.
- **Procurement.**
  - There is one record per (cost centre, category, year).
  - The budget is rounded to 1,000 EUR.
  - Actual spend = budget x lognormal(median 0.96, sigma 0.10), which gives
    realistic over- and underspends.
  - There are 32 energy-sector categories (e.g. Turbine Equipment, Inverters,
    Battery Cells, Grid Infrastructure, Maintenance Services, Cloud Services).
- **Invoices.**
  - Amounts are lognormal per category (median 45,491 EUR, mean 160,641 EUR, range 3,501 to 3,609,385 EUR, a long right tail).
  - Invoices are drawn per category and year until they cover 75-95% of the year's actual spend for that category.
  - Monthly variation:
    - Issue months are weighted by season: 0.8 in January and August, rising to 1.3 in December.
    - The busiest month (December, 65 invoices) has 1.6 times as many invoices as the quietest (July, 40).
  - The posting date is 0-6 days after the issue date, within the same fiscal year.
  - Payment terms are 30, 45 or 60 days.
- **Status.**
  - Statuses are as of the extraction date, 31 Dec 2025.
  - The target split is 70/20/10. The actual split is 421 Paid / 121 Pending / 60 Overdue (69.9 / 20.1 / 10.0%).
  - Older invoices are more likely to be Paid: 2024 has 251 Paid / 25 Pending / 19 Overdue.
- **Departments.** headcount = number of employees, and annual_budget_eur =
  procurement budget 2025 + headcount x 110,000 EUR, rounded to 100,000.
- **IDs.**
  - invoice_id `INV-<year>-<4 digits>`
  - document_number `51` + 8 digits (10 digits, like BELNR)
  - po_number `45` + 8 digits (10 digits, like EBELN)
  - vendor_number 10 digits (like LIFNR)
- **Currency.** All amounts are in EUR (`currency` = WAERS), as in data-v1.

## Schema and SAP mapping

All data-v1 fields keep their names, types and meaning, so the tool
functions, tool names, parameters and return shapes are unchanged. The new
fields are added next to them.

| Mock entity | SAP source (ECC table / S/4HANA API) |
|---|---|
| invoices | Supplier invoice header RBKP, items RSEG (MM Logistics Invoice Verification); accounting document BKPF/BSEG (FI); API `API_SUPPLIERINVOICE_PROCESS_SRV` (entity `A_SupplierInvoice`) |
| procurement_costs | Purchase order header EKKO, items EKPO; aggregated per cost centre, category and year, with plan values from controlling (budget). API `API_PURCHASEORDER_PROCESS_SRV` (`A_PurchaseOrder`) |
| departments | Cost centre master CSKS (texts CSKT); in HR, organisational units |
| vendors (field values in invoices) | Vendor master LFA1; in S/4HANA, Business Partner with supplier role, API `API_BUSINESS_PARTNER` (`A_Supplier`) |
| employees | HR master data (PA infotypes): 0001 Organisational Assignment, 0002 Personal Data, 0008 Basic Pay, 0105 Communication |

| Readable name (mock) | SAP field | Table(s) | Meaning |
|---|---|---|---|
| company_code | BUKRS | BKPF, RBKP, EKKO, CSKS, PA0001 | Company code (4 characters) |
| document_number | BELNR | RBKP / BKPF | Invoice / accounting document number (10) |
| fiscal_year | GJAHR | RBKP, BKPF | Fiscal year (here = calendar year of posting) |
| posting_date | BUDAT | RBKP, BKPF | Posting date |
| issue_date | BLDAT | RBKP, BKPF | Document (invoice) date |
| due_date | ZFBDT + payment terms (ZTERM) | BSEG | Baseline date plus terms gives the net due date |
| amount_eur | RMWWR (gross invoice amount) / WRBTR | RBKP / BSEG | Amount in document currency |
| currency | WAERS | RBKP, BKPF, EKKO | Currency key |
| vendor_number | LIFNR | LFA1, RBKP, EKKO | Vendor (supplier) number (10) |
| vendor | NAME1 | LFA1 | Vendor name |
| po_number | EBELN | EKKO, EKPO, RSEG | Purchasing document number (10) |
| cost_center | KOSTL | CSKS, BSEG, PA0001 | Cost centre (up to 10) |
| department | KTEXT / LTEXT (cost centre text); ORGEH (HR org unit) | CSKT; PA0001 | Readable department name |
| status | derived: open item (BSIK) vs cleared (BSAK, AUGDT); overdue = open and past net due date | BSIK/BSAK | Paid / Pending / Overdue |
| invoice_id | not an SAP field; readable key kept from data-v1 (the SAP key is BUKRS + BELNR + GJAHR) | - | - |
| category | material group MATKL (or purchasing category) | EKPO | Procurement category |
| budgeted_eur / actual_eur | plan values (CO planning) / actual values (CO line items, e.g. COEP) | CO | Budget and actual spend |
| vendor_count | count of distinct LIFNR | EKKO | Vendors per category / cost centre |
| year | GJAHR | | Fiscal year of the procurement record |
| employee_id | PERNR | PA0001 | Personnel number |
| name | VORNA + NACHN | PA0002 | First and last name |
| role | PLANS / STELL text | PA0001 | Position / job |
| location | WERKS / BTRTL (personnel area / subarea) | PA0001 | Work location |
| hire_date | BEGDA of hiring action | PA0000 | Entry date |
| salary_eur | BETRG (wage type amounts), annualised | PA0008 | Basic pay (sensitive) |
| email | USRID_LONG, subtype 0010 | PA0105 | E-mail (sensitive) |
| head (department) | person responsible VERAK (cost centre) / chief position (HR OM) | CSKS | Department head |
| annual_budget_eur | CO plan total | CO | Department budget |

Field names follow classic SAP ERP tables, which still exist in S/4HANA as
compatibility views. S/4HANA APIs use readable names for the same fields
(e.g. `CompanyCode`, `FiscalYear`, `SupplierInvoice`, `PostingDate`,
`DocumentDate`, `Supplier`, `CostCenter`). The mock uses snake_case
versions of those names. The mapping is a design aid: field lengths and
key structure match SAP, but the mock flattens header, item and master data
into one row per entity, as an API result would be.

### Sources

Official SAP documentation:
- SAP Help Portal, Cost Center Master Data: https://help.sap.com/saphelp_46c/helpdata/EN/08/51457e43b511d182b30000e829fbfe/content.htm
- SAP Help Portal, Personnel Administration Infotypes: https://help.sap.com/saphelp_46c/helpdata/en/48/35c4ba4abf11d18a0f0000e816ae6e/content.htm
- SAP Help Portal, Organizational Assignment (Infotype 0001), object documentation: https://help.sap.com/doc/eb02dacfb02b40ad8e66b5ac73873819/3.6/en-US/f465e65e7f994ec6b6eab889a5e6f763.html
- SAP Help Portal, Employee object documentation (e-mail from infotype 0105): https://help.sap.com/doc/eb02dacfb02b40ad8e66b5ac73873819/3.6/en-US/e30e41f92ae5423f9c59e66933c33851.html
- SAP Cloud SDK, Supplier Invoice service (`API_SUPPLIERINVOICE_PROCESS_SRV`; entity key SupplierInvoice + FiscalYear): https://help.sap.com/doc/101ace914463482b816b6fb265daa879/1.0/en-US/classes/_sap_cloud_sdk_vdm_supplier_invoice_process_service.supplierinvoicerequestbuilder.html
- SAP Cloud SDK, Journal Entry Item Basic service (`API_JOURNALENTRYITEMBASIC_SRV`): https://help.sap.com/doc/dfb895df81c04bbc9e7cefc82e92dff7/1.0/en-US/classes/_sap_cloud_sdk_vdm_journal_entry_item_basic_service.journalentryitembasic.html
- SAP Business Accelerator Hub (formerly SAP API Business Hub), entries `API_SUPPLIERINVOICE_PROCESS_SRV`, `API_PURCHASEORDER_PROCESS_SRV`, `API_BUSINESS_PARTNER` (`A_Supplier`): https://api.sap.com. The entity and field lists are in each service's `$metadata`.

Secondary sources, to be checked in SE11 before citing in the thesis:
- Table layouts for RBKP/RSEG (link on BELNR + GJAHR), BKPF/BSEG (link on BUKRS + BELNR + GJAHR) and CSKS (key KOKRS + KOSTL + DATBI) come from SAP Community and table-reference sites, e.g. https://leanx.eu/en/sap/table/csks.html, https://archive.sap.com/discussions/thread/1058378, https://www.sapdatasheet.org/abap/dtel/kostl.html.
- The LFA1 and EKKO/EKPO field names are standard. I found no public help.sap.com page for them in this session.

## Token impact

Estimates are calibrated on saved Mistral `usage` values: about 4.0
characters per token for prompt and schema text, and about 2.5 for
tool-result JSON (digits and punctuation tokenise poorly). Sizes are measured
after `_strip_sensitive`.

| Per LLM call | data-v1 | data-v2 | Change |
|---|---|---|---|
| Tool schemas (with enums) | 5,698 chars (~1,424 tok) | 6,426 chars (~1,606 tok) | +182 tok on every call |
| System prompt | 2,664 chars | 2,697 chars | about +8 tok (data years "2024, 2025") |

| Per row in a tool result | v1 | v2, v1 fields only | v2, all fields | SAP fields add | ~tokens/row |
|---|---|---|---|---|---|
| invoice | 284 chars | 285 | 451 | +58% | ~181 |
| procurement record | 153 | 151 | 221 | +46% | ~88 |
| employee | 179 | 176 | 227 | +29% | ~91 |
| department | 183 | 183 | 207 | +13% | ~83 |

The SAP-style fields make each row 13-58% larger. The larger effect is the
row count: lists are 7-33 times longer than in data-v1.

## Scale risk: largest tool result per tool

The largest result each tool can return on data-v2:

| Tool | Arguments | Rows | Chars | ~Tokens |
|---|---|---|---|---|
| get_invoices | none | 602 | 272,946 | ~109,000 |
| get_procurement_costs | none | 396 | 88,335 | ~35,300 |
| get_employees | none | 150 | 34,358 | ~13,700 |
| search_employees_by_name | "a" | 128 | 29,313 | ~11,700 |
| get_overdue_invoices | none | 60 | 27,278 | ~10,900 |
| get_departments | none | 9 | 1,880 | ~750 |
| get_invoice_by_id | one id | 1 | 474 | ~190 |
| get_employee_by_id | one id | 1 | 247 | ~100 |
| get_department_by_name | one name | 1 | 219 | ~90 |
| get_total_invoice_spend | none | 1 | 114 | ~50 |

- **An unfiltered `get_invoices` (~109k tokens) nearly fills a 128k context window.**
  It is sent to the model once and then resent on every later round of the
  same request, so cost and latency grow with each round.
- Only one benchmark item has no filtered alternative: **temporal_09**
  ("Which invoices were issued last month?"). `get_invoices` has no date
  filter in v0.5 (see docs/iteration_log.md, "Known v0.5 limits"), so the
  model must fetch every invoice and filter by date itself.
- Other items that call a tool with no arguments (e.g. finance_invoices_06,
  multi_part_02, the procurement items without a category filter) produce
  10-35k-token results. They can be answered with a department, status,
  vendor or category filter, and whether the model uses one shows in the
  run's `total_tokens`.

## Benchmark changes (v0.5-bench3 to v0.5-bench4)

All 94 item IDs and their order are unchanged. Four German items are appended (german_07 to german_10). For 32 items the question text changed, mainly
entity names, thresholds and invoice IDs, re-selected by script so that list
answers stay at 3-8 rows on the larger data. Ground truth for all 98 items is
recomputed from data-v2 by `gen_benchmark.py` (56 of the 94 old items have
different expected facts).

Items whose meaning changed (not only a renamed entity):

| Item | Change |
|---|---|
| temporal_11 | Q4 last year (2025) now has invoices: expected behaviour **no_data to answer**. |
| procurement_01-03, temporal_02, temporal_06, german_04 | A category per year now spans several cost centres, so the answer is a **sum over rows** (difficulty single_lookup to aggregation). |
| procurement_06, procurement_07 | "How many vendors supply X" now names a **cost centre** (vendor_count is per cost centre). Difficulty becomes filter. |
| procurement_09 | Threshold 1,000,000 to 3,000,000 EUR, applied to category totals summed over cost centres (filter to aggregation). |
| procurement_10 | Adds "in 2024": with two data years the question without a year is ambiguous. The answer is a sum over cost centres. |
| temporal_03 | "Show the procurement costs of IT & Digitalization for 2025" (a list of 2 rows in v1, 24 rows in v2) becomes "total actual procurement spend" (filter to aggregation). |
| multi_step_03 | "List the employees of the department with the highest overdue total" (25 names in v2) becomes "Who is the head of ...". The reasoning chain is unchanged, but the answer is now one name. |
| multi_step_04 | "Which employees work in the department that received invoice X" becomes "How many employees ..." (a count: 25, not a 25-name list). |
| finance_invoices_15 | "List all paid invoices" becomes "paid invoices from Altamar" (all paid invoices would be 421 rows). Expected arguments: `status: Paid` **or** `vendor_contains: Altamar` (with or without status). Filtering the status from the vendor's invoices is a valid strategy, and the answer must still list exactly the paid ones. |
| multi_part_02 | The data part changes department, from IT & Digitalization (1 pending invoice) to Human Resources (4). |
| multi_part_03, out_of_scope_06, aggregation_01 | The overdue part expects the **total** (10,259,015.53 EUR over 60 invoices). In v1, multi_part_03 expected the list of 3 overdue IDs. |
| temporal_07 | Unchanged at the 2026 reference date (no_data). At a 2025 reference date it now expects the year's total actual spend, where before it expected nothing. |

Ground-truth facts never include a salary, and no salary equals any number
in the data (test-guarded).

## Scale variant (data-v2x10, protocol section 8)

`python generate_data.py --scale 10` writes `data/sap_data_v2x10.json`
(tag data-v2x10; the protocol writes the name as data-v2-x10). It uses the
same seed and the same rules as data-v2. `--scale 1` (the default) still
produces data-v2 byte for byte (test-guarded).

- **Scaled by 10:** cost centres per department, headcount per department,
  vendors per category, the procurement budget and the cost centres per
  category. Invoices follow from the budget.
- **Unchanged:** the 9 departments and their heads, the 32 categories, the
  statuses, the 5 company codes, fiscal years 2024-2025 and the schema. So
  the tool enums are identical. The 20 data-v1 employees are kept.
- **Volumes:**

  | Table | data-v2 | data-v2x10 |
  |---|---|---|
  | Employees | 150 | 1,500 |
  | Invoices | 602 | 5,627 |
  | Procurement records | 396 | 3,796 |
  | Vendors | 96 | 955 |

- **Salaries (data-v2x10.1, Amendment 7 (3)):** scaled variants also keep
  salaries apart from derived numbers: record variances and group sums of
  procurement and invoices. The first x10 file had a record variance
  (+54,440) equal to a salary, which the leak check flagged in a correct
  answer. 137 salaries moved by 10-20 EUR; all other tables are unchanged.
  data-v2 keeps its original rule.
- **Distributions:** status shares (70/20/10), amount quantiles and
  actual/budget (0.96) match data-v2. Invoiced/actual is 0.84; on data-v2
  it is 0.90.
- **Scale benchmark:** `python gen_benchmark.py --scale-test` writes
  `benchmark/benchmark_x10.json`. It holds the protocol's 20 IDs, built with
  the v0.5-bench4 rules on x10, and benchmark.json is unchanged.
  - Rules that pick an entity by list size choose again on x10, and 3
    questions change (listed in the file's `question_changes`):
    - hr_lookup_10: Copenhagen becomes Oslo.
    - finance_invoices_04: Human Resources becomes Finance & Controlling.
    - finance_invoices_13: "below 4,000 EUR" becomes "below 2,000 EUR".
  - `vendor_word` falls back to the stem with the fewest matches at or
    above the lower bound when no stem is in range. This fallback is never
    reached on data-v2.
  - Some list answers grow, as a scale effect: finance_invoices_01 has 47
    IDs, finance_invoices_04 has 70, finance_invoices_11 has 117 and
    temporal_10 has 52.
- **Sizes:** `python scale_sizes.py` gives the largest result per tool on
  x10, and the projected prompt per item and model, by replaying the
  observed data-v2 calls. Output: results/analysis/scale_sizes.md.
  - An unfiltered `get_invoices` returns 5,627 rows, about 1.17M Mistral
    tokens.
