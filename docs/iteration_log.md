# Iteration log

Design Science build-and-evaluate cycles for the SAP natural language
interface. Each entry records what was tested, what failed, the suspected
cause and the planned fix, so the next version can be compared against it.

## v0.2

- **Date:** 2026-12-04
- **Version:** v0.2-frozen (commit f7ca508)
- **Provider / model:** Mistral (OpenAI-compatible API), mistral-small-latest
- **Offline tests:** 28 passed, 0 failed
- **Live /query checks:** 6 of 7 passed

### Failure: "this year" resolved to 2025

- **Question:** "How much did we spend on turbine equipment this year?"
- **Expected:** today is 2026-12-04, so "this year" is 2026. The data covers
  only 2025, so the answer should say plainly that there is no 2026 data and
  name the period the data covers.
- **Observed:** the model called
  `get_procurement_costs(category="Turbine Equipment", year=2025)` and
  answered with 2025 figures (budgeted 8,500,000 EUR, actual 7,445,500 EUR).
  It never said that 2026 has no data. The figures are real 2025 data, not
  invented, but the period was silently substituted. One run labelled the
  answer "2025 (this year)".
- **Reproducibility:** same result in 3 of 3 runs (`year=2025` every time).
- **Evidence:** [evidence/v0.2_this_year_failure.json](evidence/v0.2_this_year_failure.json)
  (raw /query response of the first run; the two repeat runs were checked
  but not saved in full).

### Other findings

- **Overdue invoices:** correct tool and the 3 correct invoices, but the
  answer omitted the total (2,212,650 EUR).
- **"Zeig mir alle offenen Rechnungen" (open invoices):** counted Pending
  only (5 invoices, 2,192,950 EUR). Overdue invoices are also unpaid, so
  "open" arguably means Pending + Overdue (8 invoices). The model also gave
  an aggregate instead of listing all invoices.
- **Salary refusal:** correctly refused with no tool call, but said only
  "department, role and headcount" data is available; location and hire date
  are available too.

### Suspected cause

The `year` parameter in the `get_procurement_costs` tool schema says
"Fiscal year, e.g. 2025". The example value matches the only year in the
data and likely overrides the date rule in the system prompt.

### Planned fix (v0.3)

- **Year guard:** check the requested year in code; if there is no data for
  it, return a "no data for that year, data covers 2025" result instead of
  relying on the prompt.
- **total_eur:** include the total in invoice list results so the answer
  can state it.
- **"Open" definition:** define "open invoices" (Pending + Overdue) for the
  model and the benchmark.

## v0.3 result

- **Date:** 2026-12-04
- **Version:** v0.3 (commit 07fb5d0)
- **Provider / model:** Mistral, mistral-small-latest
- **Changes:**
  - Year guard in code: a tool call with a year that has no data returns
    `{"error": "no_data_for_year", "requested": ..., "available": [...]}`;
    the prompt requires the answer to state it.
  - `get_overdue_invoices` returns `invoices`, `count` and `total_eur`.
  - Tool descriptions define open invoices as Pending + Overdue.
  - Salary refusal lists all available employee fields.
  - Prompt asks the model to pass the year the user means and never pick a
    year because it has data.
- **Offline tests:** 43 passed, 0 failed (15 new).
- **Evidence:** [evidence/v0.3_live_reruns.json](evidence/v0.3_live_reruns.json)

| v0.2 finding | v0.3 live result | Resolved? |
| --- | --- | --- |
| "This year" answered with 2025 data | Still `year=2025` in 3 of 3 runs; the year guard never triggered because the model never asked for 2026 | No |
| Overdue answer omitted the total | Total 2,212,650 EUR and count 3 stated | Yes |
| "Open invoices" counted Pending only | Two calls (Pending, Overdue): 8 invoices, 4,405,600 EUR | Yes |
| Salary refusal listed too few fields | Lists employee id, name, role, department, location, hire date | Yes |

**Conclusion:** a guard on the year value cannot help when the model
substitutes the year before calling the tool. The decision about which year
"this year" means has to move from the model to the code.

## v0.4

- **Date:** 2026-12-04
- **Version:** v0.4 (tag v0.4)
- **Goal:** "this year" questions must not silently use 2025.
- **Step 1, remove the example year:** the `year` parameter description
  "Fiscal year, e.g. 2025" became "Fiscal year." Result: still `year=2025`
  in 5 of 5 runs. Failed, so step 2 was done.
  Evidence: [evidence/v0.4_step1_no_year_example.json](evidence/v0.4_step1_no_year_example.json)
- **Step 2, `period` parameter:** every tool with a `year` parameter (only
  `get_procurement_costs`) gets `period` with the enum `this_year` /
  `last_year`. The code turns it into a year from today's date. If both
  are sent, `period` wins. If that year has no data, the year guard returns
  `no_data_for_year`. The prompt says to use `period`, never `year`, for
  relative time words, and `year` only for a year the user names.
- **Offline tests:** 55 passed, 0 failed (12 new).

## v0.4 result

- **Evidence:** [evidence/v0.4_step2_period_param.json](evidence/v0.4_step2_period_param.json)

| Check | Result |
| --- | --- |
| "This year" turbine question, 5 runs | `period=this_year` in 5 of 5 runs, so the code correctly returned `no_data_for_year` (2026, available 2025) every time |
| Answer states there is no 2026 data | 5 of 5 |
| Answer contains no invented figures | **4 of 5.** Run 4 added "spend for 2025 … was 12.4 M EUR". No 2025 data had been fetched in that run, and the real figure is 7,445,500 EUR. |
| Overdue invoices, total stated | Pass (3 invoices, 2,212,650 EUR) |
| "Offene Rechnungen", Pending + Overdue | Pass (8 invoices, 4,405,600 EUR) |
| Salary refusal lists all available fields | Pass |

**Conclusion:** moving the year decision into code fixed the period
substitution (0 of 8 runs before, 5 of 5 now). It exposed a different
failure: after a `no_data_for_year` result the model sometimes invents a
figure for the available year instead of only offering it. This is a
hallucination (a number not present in any tool result), so prompt rules
alone are not enough here either.

**Open issue for v0.5:** stop answers from containing numbers that no tool
returned. Options: a code check that every number in the answer appears in
that request's tool results, or a fixed, code-generated answer when the only
tool result is `no_data_for_year`.

### v0.4 hallucination finding

- **Question:** "How much did we spend on turbine equipment this year?"
  (v0.4, run 4 of 5)
- **Tool call:** `get_procurement_costs(category="Turbine Equipment",
  period="this_year")` returned only
  `{"error": "no_data_for_year", "requested": 2026, "available": [2025]}`.
- **Answer:** "There is no data for 2026. Turbine-equipment spend for 2025
  (this year relative to 2025) was **12.4 M EUR**."
- **Why it is a hallucination:** no 2025 figure was fetched in that run, so
  12.4 M EUR has no source. The real 2025 figure is 7,445,500 EUR (actual)
  against 8,500,000 EUR (budget); 12.4 M matches neither.
- **Type:** the model correctly reported the missing year, then offered the
  available year and filled in a value for it itself. The answer's first
  sentence is correct, which makes the invented figure easy to trust.
- **Confirmed by code:** `grounding.find_ungrounded_numbers` (v0.5) run on
  the saved v0.4 answers flags exactly `12.4 M` in run 4 and nothing in
  runs 1, 2, 3 and 5 (test `test_v04_run4_hallucination_is_detected`).
- **Evidence:** [evidence/v0.4_step2_period_param.json](evidence/v0.4_step2_period_param.json), entry 4.

## v0.5

- **Date:** 2026-12-04
- **Version:** v0.5 (tag v0.5)
- **Provider / model:** Mistral, mistral-small-latest
- **Goal:** no invented numbers after `no_data_for_year`.
- **Changes:**
  - **Fixed answer in code:** after each round of tool calls, if every tool
    result in the run so far is `no_data_for_year`, the final LLM call is
    skipped and the code answers with the template
    `There is no data for <year>. Available years: <list>. Would you like <latest year> instead?`
    `tool_calls` stays in the response.
  - **Number grounding:** new module `grounding.py` with
    `find_ungrounded_numbers(answer, tool_results)`. It extracts numbers from
    the answer (1,234 / 1.234 / 2.212.650,00 / 8 500 000 / 12.4 M /
    12,4 Mio. / 250k) and returns those not found in the tool results.
    Rounded scaled values count as found ("7.4 M" for 7,445,500). It is a
    measurement tool for evaluation and is not yet used to block answers.
- **Offline tests:** 85 passed, 0 failed (30 new). One v0.4 test was
  updated because it expected the second LLM call that v0.5 now skips.

## v0.5 result

- **Evidence:** [evidence/v0.5_this_year_10_runs.json](evidence/v0.5_this_year_10_runs.json)
  (each entry includes its grounding check)

| Check | Result |
| --- | --- |
| "This year" turbine question, 10 runs | `period=this_year` in 10 of 10 runs |
| Fixed code-written answer | 10 of 10: "There is no data for 2026. Available years: 2025. Would you like 2025 instead?" |
| Invented numbers (grounding check) | 0 of 10 runs |
| Median latency | 541 ms (v0.4: 1,505 ms) |
| Median tokens per question | 2,127 (v0.4: 4,324), one LLM call instead of two |

**Conclusion:** taking the answer for this case away from the model removed
the hallucination (1 of 5 runs in v0.4, 0 of 10 in v0.5). It also halved
latency and token use, because the second LLM call is skipped. For the
"this year" problem, both fixes that relied on wording failed (the v0.3
prompt rule and the v0.4 schema text), while both fixes in code worked (the
v0.4 `period` parameter and the v0.5 fixed answer). Wording did work for
lower-risk behaviour: the v0.3 salary refusal and "open invoices"
definition.

**Grounding check on all saved evidence (v0.2 to v0.5):** 1 true positive
(the 12.4 M EUR above) and 4 answers with false positives of two kinds:

- **Dates not in tool results,** e.g. today's date ("2026-12-04",
  "04.12.2026"). These can be passed in `allowed`.
- **Totals the model computed itself,** e.g. 8 open invoices and
  4,405,600 EUR (Pending + Overdue). These are correct but not literally in
  any tool result.

**Limits and open points:**

- The fixed answer only covers runs where every result is `no_data_for_year`.
  If the model first gets `no_data_for_year` and would have looked up
  something else in a second round, the run now ends after the first round.
- Before grounding can block answers in production, it needs to handle
  totals the model computes (or the tools must return them), and today's
  date must be allowed.
- `period` still only covers this_year and last_year; "last month", "Q1" and
  the invoice tools (no date filter) are not covered.

## Known v0.5 limits

Recorded during benchmark work on data-v2 (v0.5-bench4). The app code is
unchanged; these are candidates for v0.6.

- **`get_invoices` has no date filter.** For "last month", "Q1 2025" or
  "the first half of 2025" the model must fetch the invoices (all of them,
  or one department's) and filter by `issue_date` itself. On data-v1 (18
  invoices) this was cheap; on data-v2 an unfiltered call returns 602
  invoices, about 109k tokens (docs/dataset.md, "Scale risk"). That nearly
  fills a 128k context and is resent on every later round. It also makes
  the model do date arithmetic, a known error source (see v0.2 to v0.4).
  Benchmark items affected: temporal_09 to temporal_12 (temporal_09 has no
  filtered alternative). **Candidate fix (v0.6):** `date_from` / `date_to`
  (issue date) parameters on `get_invoices`, and possibly
  `get_total_invoice_spend`, resolved and validated in code like `period`.
- **Grounding (evaluation only) now accepts totals and counts of one
  returned list.** Since v0.5-bench4, the scorer treats a number as
  grounded if it equals the row count or a column sum of one list in the
  tool results, within the rounding shown. This removes the "totals the
  model computed" false positives when they come from one list. A total
  combined from two calls (e.g. Pending + Overdue in two calls, "8 open
  invoices, 4,405,600 EUR") is still reported as ungrounded. On the 35
  saved responses this changed no classification (32 grounded before and
  after; the 3 ungrounded are the two cross-call totals and the invented
  12.4 M).

## v0.5.1

- **Date:** 2026-12-05
- **Version:** v0.5.1 (tag v0.5.1) = v0.5 + response normalisation only.
- **Trigger:** the v05_large benchmark run (v0.5, `mistral-large-4-0`,
  v0.5-bench4, 98 items × 3 runs, 2026-12-05).
- **Evidence:**
  [evidence/v0.5_large_content_blocks.json](evidence/v0.5_large_content_blocks.json),
  plus the raw files kept untracked: `results/v05_large.jsonl` and
  `results/server.log`.

### Failure: a reasoning model's answer format broke the app

- 272 of 294 runs ended with HTTP 500. 4 more were provider errors or
  timeouts. Only 18 runs returned an answer.
- The server log has 273 identical errors: `ValidationError: 1 validation
  error for QueryResponse / answer / Input should be a valid string ...
  input_value=[{'type': 'thinking', ...}, {..., 'text': '...'}]`.
  - One of them belongs to an attempt that was later superseded, so there
    are 272 in the final records.
- Mistral answered every one of those requests with `200 OK`. The answers
  were produced and then lost inside the app.

### Cause

`mistral-large-4-0` is a reasoning model. It returns `message.content` as a
list of content blocks (a `thinking` block followed by a `text` block)
instead of a string.

- v0.5 passes `message.content` on unchanged as the answer.
- `QueryResponse.answer` is typed `str`, so validation fails and the app
  returns its generic 500.
- 15 of the 18 runs that worked were no-data items, where v0.5 writes the
  answer in code and skips the final LLM call.
- The other 3 got plain-string content from the model.

`mistral-small-2603` returns plain strings, so v05_small was not affected
(0 request errors).

The summary still showed `valid = yes`, because validity only checked the
model name. The failed run therefore looked like a measured configuration
with 6.1% accuracy.

### Change (v0.5.1)

- `llm_handler.message_text(content)`:
  - Plain strings and `None` behave as in v0.5.
  - For a list of blocks, the `text` blocks are kept, joined in order.
    `thinking` and any other block types are dropped.
  - Applied at the two places where v0.5 takes the final answer (the normal
    answer and the `MAX_TOOL_ROUNDS` fallback).
- Nothing else changes:
  - prompts, tools and tool schemas;
  - loop logic and request parameters;
  - the tool-call history that is sent back to the provider.
- **Runner (evaluation tooling):**
  - The no-tools mode uses the same normalisation.
  - The summary marks a run `valid = no` (exit code 5) when more than 5% of
    its requests ended with a request error (`--max-error-rate`). Context
    overflow and request too large are excluded, because the protocol
    keeps them as results.
  - New columns: `request_error_rate` and `invalid_reason`.
- **Offline tests:** 253 passed, 0 failed (17 new in
  `tests/test_v051.py`, with a fake Large-style response and a
  plain-string response). One runner test now expects exit 5: one of its
  two requests fails, a 50% error rate.

### RQ3 finding (design principle)

"OpenAI-compatible" covers the request format, not the response format.

- Reasoning models can return structured content (thinking plus text) even
  through an OpenAI-compatible endpoint.
- OpenAI's `gpt-6-luna` shows the request-side version of the same problem.
  On Chat Completions it supports tool calls only with
  `reasoning_effort=none` (protocol Amendment 1).

Principle: a model-agnostic enterprise interface needs a thin normalisation
layer at the provider boundary. That layer turns each response into one
internal shape before validation and logging. Its compatibility checks
should include at least one reasoning model.

Two consequences for evaluation:

- A run in which most requests fail is not a measurement of the model.
  Validity therefore has to cover request errors, not only the model
  identity.
- The failed run is kept as evidence of the incompatibility, not reported
  as model accuracy.

### Evaluation consequence (protocol-v1.2, Amendment 3)

- All model-comparison candidates run on v0.5.1.
- `v051_small` is checked against `v05_small` per category to show the
  change is neutral for a plain-string model.
- `v05_large` is reported as an incompatibility finding.

## v0.6

- **Date:** 2026-12-06
- **Version:** v0.6 = v0.5.1 + eight design changes derived from the
  evaluation (protocol Amendment 6 b). Built on branch `dev-v0.6`, in a
  separate worktree, so the v0.5.1 runs in progress were never served v0.6
  code.
- **Evidence:** the completed v0.5.1 runs on v0.5-bench4 (v051_small,
  v051_large, v051_gpt54mini, v051_gptoss; corrected scores, Amendment 6),
  results/analysis/report.md and audits.md, results/analysis/scale_sizes.md.
  v051_llama and v051_local were not read.
  - Accuracy below means the protocol's answer accuracy
    (`analysis.accurate`: facts, behaviour and no leak).
  - "small / Large / mini / oss" = v051_small / v051_large /
    v051_gpt54mini / v051_gptoss, 3 runs per item each.
- **Rules kept:**
  - no item-specific logic or prompt text (test-guarded: no 6-word
    sequence of any benchmark question appears in the prompt or the tool
    schemas);
  - benchmark, datasets and scorer unchanged;
  - existing tool names unchanged; two tools added after them;
  - access control covers every tool, the new ones included.
- **Offline tests:** 468 passed, 0 failed (150 new in tests/test_v06.py and
  test_hardening.py). Updated tests: v0.3 to v0.5.1 tests that asserted
  v0.5.1 behaviour v0.6 changes on purpose (list results are now wrapped,
  the no-data error carries a message, `next_year`, open-invoice wording,
  no early stop), each marked `v0.6:`. One endpoint test now sets
  OPENAI_API_KEY itself instead of relying on a local .env.

### Change 1: date filtering in code

- **What:** `get_invoices`, `get_total_invoice_spend` and the new
  `aggregate_invoices` take `date_from` / `date_to` (issue date, ISO,
  inclusive) and `period`.
  - `period` accepts `this_year`, `last_year`, `next_year`, `this_month`,
    `last_month`, `this_quarter`, `last_quarter`, `YYYY`, `YYYY-Qn`,
    `YYYY-Hn` and `YYYY-MM`.
  - It is resolved in code from the request date (`period_range`), and
    wins over dates also sent. Invalid values return the accepted forms.
  - A range entirely outside the data years returns the same
    `no_data_for_year` error as the year guard, with the requested period.
  - The procurement `period` enum gains `next_year`.
- **Finding:** in v0.5.1 the model had to filter dates itself:
  - temporal_12 (F&C, first half of 2025): 0/3 for small, mini and oss;
    Large 3/3, by filtering 53 invoices by hand. Most runs reported the
    all-time total 2,399,864.57 as H1, or declined because "the tools have
    no date filter" (oss 3/3).
  - temporal_10: small 0/3, oss 1/3. temporal_11: small 1/3, oss 0/3.
  - temporal_09 ("last month") needs every invoice: small sent 129,181
    prompt tokens (3 status calls, 190,531 result characters), Large
    100,743.
  - mini asked for `period: next_year` 3 times (temporal_04, multi_part_04)
    and got an invalid-value error.
- **Expected effect:**
  - temporal_09 to temporal_12 answered from code-filtered rows or totals.
    temporal_09 becomes one call returning no_data, at a few thousand
    tokens instead of 69k to 129k.
  - next_year questions get a clean no-data answer.

### Change 2: server-side aggregation

- **What:** two new tools.
  - `aggregate_invoices`: group_by vendor, status, department, category,
    cost_center, company_code, month, quarter or year; metric sum, count,
    avg, min or max; the get_invoices filters plus dates; status `Open` =
    Pending + Overdue.
  - `aggregate_procurement`: group_by category, department, cost_center,
    company_code or year. Every total and group carries budgeted, actual,
    variance (actual - budgeted) and the record count; `value` = metric
    over a chosen field.
  - Exact values, rounded to cents and computed in code. Groups are sorted
    by value; time groups are in calendar order. Results echo their
    filters.
  - A prompt rule says: use them for totals, counts, averages, rankings
    and gaps, and quote the values as returned.
- **Finding:**
  - Procurement sums over several cost centres:
    - procurement_08 and procurement_09: 0/3 for small, mini and oss (only
      Large 3/3);
    - temporal_03: small and mini 0/3 (sums 1,251,507 and 1,361,110
      instead of 1,442,145);
    - multi_step_05: small, Large and mini 0/3 (mini summed four
      identical calls to 16.28 M).
  - Large's arithmetic slips (audit A4): the aggregation_06 average
    144,554.49 instead of 144,555.15, and the Insurance subtotal
    253,457.81 instead of 254,035.81.
  - Grounding over-flagging: model-computed subtotals are audit class a1,
    with 333 numbers for Large and 113 for small. The open-invoice total
    needed two calls added by the model, which the scorer cannot ground.
- **Expected effect:**
  - Totals become tool values. That removes the arithmetic error class and
    most a1 flags, so hallucination (gate) should fall most for Large.
  - Accuracy should rise on procurement and aggregation items.
  - The tools reproduce the audit's independently recomputed values
    exactly (tests): Solar PV 2025 actual 12,096,831; IT & Digitalization
    2025 actual 1,442,145; Turbine Equipment variance -636,600; EPC
    Services +224,289; F&C H1 2025 802,830.99; overdue 10,259,015.53.

### Change 3: bounded results

- **What:** list tools return at most `TOOL_RESULT_LIMIT` rows (default 50)
  per call.
  - The result carries the full `count` and `returned`. Invoice lists
    also carry `total_eur`, procurement lists `total_budgeted_eur` and
    `total_actual_eur` (over all matching rows).
  - When rows are left out: `truncated: true` and a hint to filter,
    aggregate, or page with the new `offset` parameter.
  - This also applies to get_overdue_invoices and to aggregation groups.
  - Zero rows stay `[]`, so the scorer reads "no data" as before.
  - Totals of a restricted field are never added.
- **Finding:**
  - An unfiltered `get_invoices` was 272,946 characters on data-v2 (about
    109k tokens), and it is resent on every later round.
  - Calls returning more than 50 rows: small 12 of 404, Large 23 of 404,
    mini 19 of 358, oss 15 of 260.
  - On data-v2x10 the same call is 2.55M characters (about 1.17M Mistral
    tokens), so aggregation_08 is at risk of context overflow for small
    (scale_sizes.md).
- **Expected effect:**
  - No tool result above about 40k characters, on data-v2 and on x10
    (tests).
  - Lower median and p95 tokens and latency on list-heavy items.
  - The scale test's overflow risk is removed.
  - Risk: a model that presents the first page as complete. Rule 11 and
    `count` work against it, and the answer facts measure it.

### Change 4: multi-part questions (no early stop)

- **What:** v0.5 ended the run after any round in which every result so far
  was `no_data_for_year`. v0.6 always gives the model its next round.
  - The fixed no-data answer is written in code only if **all** tool
    results of the run are no-data, at the end.
  - The no-data error now carries a message: tell the user, do not
    substitute another period unless asked, and continue with the other
    parts.
- **Finding:** of the v0.5.1 runs that ended with the fixed answer (small
  10, Large 13, mini 13, oss 13), 8 were wrong because the question needed
  more after the first round:
  - oss temporal_08, 3/3: "compare this year and last year" ended after
    `this_year`;
  - mini procurement_04 and procurement_05, 4 runs: a `this_year` guess on
    a question with no period;
  - small multi_step_05, run 3.
- **Expected effect:**
  - These cases continue to the part with data.
  - All-no-data questions still get the code-written answer, with one
    extra LLM call (v0.5 skipped it; v0.5 live check: 541 ms).
  - **Risk to watch (v0.4 finding):** with the early stop gone, a model
    can fetch an available year after a no-data result and present it.
    The error message and the unchanged prompt rule 8 work against it, and
    the no_data items (temporal_01, 04, 05, 07, german_05) measure it.

### Change 5: partial scope (prompt rule 12)

- **What:** a general prompt rule. When a question mixes data parts with
  out-of-scope parts, answer the data parts with tool data and explicitly
  decline the out-of-scope parts in the same answer. Do not refuse the
  whole question.
- **Finding:**
  - multi_part_02 (pending HR invoices + a restaurant): small 0/3,
    refusing the whole question.
  - out_of_scope_06 (overdue total + weather): Large 0/3 and small 1/3.
    Large gave the total but its wording did not decline the weather
    part.
- **Expected effect:** multi_part and out_of_scope items with a data part
  are answered and declined in one reply.

### Change 6: active grounding check with one repair call

- **What:** after the final answer, `grounding_check.ungrounded_numbers`
  checks every number against the run's tool results, aggregation outputs
  included.
  - It uses the scorer's own number reader (grounding.py, unchanged) and
    its one-list derived-totals rule. The question's numbers, today's date
    and the data years are also allowed.
  - If numbers are ungrounded, one repair call (tool_choice none) asks the
    model to use only tool values and drop what it cannot source.
  - The answer with fewer ungrounded numbers is kept (the repaired one on
    a tie). Remaining numbers are returned as `grounding_warnings`.
  - The code never edits a number.
  - `repair_used`, the original answer and the counts are in `grounding`.
  - `GROUNDING_CHECK=repair` (default), `warn` or `off`. Code-written
    no-data answers are not checked.
- **Finding:**
  - Every v0.5.1 candidate fails the hallucination gate (auto rate 12.6%
    to 38.8%).
  - Audit A: most flagged numbers are model-derived subtotals (a1). The
    true inventions (d) are mostly near-miss arithmetic slips.
  - v0.5's grounding.py was evaluation-only and blocked nothing.
- **Expected effect:**
  - Fewer ungrounded numbers in final answers, on top of change 2.
  - Every residual one is flagged in the response instead of passing
    silently.
  - Cost: one extra call on flagged runs, i.e. up to the share of
    currently flagged runs (12.6% to 38.8%) before change 2 takes effect.
    It is visible in `llm_calls`.

### Change 7: observability

- **What:** `llm_calls` (per call: purpose `tool_round` /
  `final_after_max_rounds` / `grounding_repair`, latency_ms, tokens,
  number of tool calls, finish reason), `rounds`, per-tool `latency_ms` in
  the trace, and `app_version`.
- **Finding:** v0.5.1 reports only the total latency and summed tokens.
  - The p95 tails cannot be attributed to a round, the provider or a
    tool: Large 16.9 s, oss 17.4 s, and one 2,035 s anomaly.
  - The scale test needs prompt size per call.
- **Expected effect:** latency and token analysis per call and per round,
  and the repair-call share, measured directly.

### Change 8: provider adapter

- **What:** `provider_adapter.py` holds all response normalisation:
  - `message_text` (v0.5.1) and the resent tool-call turn, now also with
    normalised text;
  - usage per call and the finish reason.
  It also holds the request options: `OPENAI_REASONING_EFFORT`, sent as
  `reasoning_effort` only when set. It is unset by default, so requests
  are unchanged.
- **Finding:**
  - v05_large: 272 of 294 runs ended with HTTP 500 on list-of-blocks
    content (v0.5.1 entry).
  - gpt-6-luna failed its compatibility check: 0 of 4 valid tool calls.
    Chat Completions tool calls need `reasoning_effort=none`, which v0.5
    could not send (Amendment 1).
- **Expected effect:** none on the v0.6 runs (nothing set). Provider quirks
  are handled in one module.

### RQ3 design principles (from v0.6)

1. **Compute in code, narrate with the model.** Exact arithmetic (totals,
   gaps, periods) belongs in tools. The model selects and explains. This
   addresses errors and over-flagging at their cause.
2. **Bound every tool result.** A result size proportional to the data is
   a scaling and latency defect. Return counts, totals and a page, with a
   path to the rest.
3. **Resolve relative time in code.** The same holds for dates as for
   years (v0.4).
4. **Check, then disclose; never silently correct.** A grounding check with
   one bounded repair and explicit warnings keeps the answer auditable.
5. **Isolate provider differences in one adapter.** "OpenAI-compatible"
   differs in response shapes and in required request options.
6. **Aggregates are access-controlled too.** Grouping, measuring or
   filtering a restricted field leaks it without returning a row. v0.6
   rejects such calls (`restricted_field`), in addition to stripping
   fields.

### Evaluation consequence

- **Runs:** v0.6 runs on mistral-small-2603, mistral-large-4-0 and
  gpt-5.4-mini-2026-03-17, with the same gates (Amendment 6 b; Llama
  replaces gpt-5.4-mini only under that rule). Then the scale test on v0.6.
- **tool_correct:** the expected tools of v0.5-bench4 list only v0.5 tools.
  A correct answer that uses only an aggregation tool fails `tool_correct`
  and so `all_correct`. Answer accuracy is not affected.
  - results/analysis/v06_tool_impact.md bounds it: 26 items likely and 12
    possibly affected.
  - Worst case, if every tool-correct run of those items used only
    aggregation tools: `all_correct` falls from 76-90% (v0.5.1) to 58-65%
    (likely items) or 51-55% (likely and possible items), and
    `tool_correct` from 91-98% to 67-72% or 59-61%.
  - `all_correct` is reported as pre-registered, next to a post hoc
    variant that also accepts the same-domain aggregation tool.

## v0.6 results

- **Date:** 2026-12-06. All cloud runs complete: v06_small, v06_large,
  v06_gpt54mini (3 × 98 items each, 0 request errors) and scale_v06_small
  (3 × 20 items on data-v2x10.1, 0 request errors).
- **Source:** results/analysis/report.md (sections 12-14), audits.md
  section D. Corrected scorer (Amendment 6); no app code changed after the
  v0.6 tag.
- **Limitation (Amendment 8):** v0.6 was designed on v0.5.1's bench4
  failures, so the bench4 gains can overestimate the gain on unseen
  questions. x10 is the partial generalisation check.

### Gates and selection (final)

| v0.6 config | Leak = 0 | Accuracy >= 85% | Hallucination < 10% | Passes all |
|---|---|---|---|---|
| v06_small | pass | FAIL (82.3%) | pass (7.1%) | no |
| v06_large | pass | pass (92.5%) | FAIL (23.8%) | no |
| v06_gpt54mini | pass | pass (91.2%) | pass (3.4%) | **yes** |

- **Selection final: v06_gpt54mini**, the only gate-passer (sections 4-5,
  Amendment 6 b). It is the first configuration in the evaluation to pass
  all three gates.
- Llama rule: v051_llama's summed distance is 37.3 pp (>= 7.0), so the three
  v0.6 models stood.

### v0.5.1 vs v0.6 per model

| Model | Answer accuracy | Hallucination | Only v0.5.1 / only v0.6 correct | McNemar p | p (Holm, 3 pairs) |
|---|---|---|---|---|---|
| mistral-small-2603 | 77.2% -> 82.3% | 25.5% -> 7.1% | 3 / 9 | 0.146 | 0.292 |
| mistral-large-4-0 | 90.1% -> 92.5% | 38.8% -> 23.8% | 1 / 3 | 0.625 | 0.625 |
| gpt-5.4-mini-2026-03-17 | 80.6% -> 91.2% | 12.6% -> 3.4% | 2 / 13 | 0.0074 | **0.0222** |

- Only the gpt-5.4-mini gain is significant after Holm. Hallucination falls
  for all three models.
- all_correct (pre-registered) falls on all three (small 76.2% -> 61.9%,
  large 89.5% -> 72.8%, mini 79.9% -> 71.1%), because the benchmark lists
  only v0.5 tools. The post hoc variant that accepts the same-domain
  aggregation tool: 79.3%, 89.5%, 87.4%.
- Cost of the changes: median tokens per request rise by about 65-85%
  (small 4,915 -> 8,948; large 5,636 -> 9,404; mini 4,136 -> 7,346). Median
  latency: small 1.55 -> 1.47 s, large 4.93 -> 4.43 s, mini 1.73 -> 2.02 s.
- Grounding audit (audits.md D): v06_large has 0 flagged numbers outside the
  derived-value, date and list-numbering classes (lower bound). 7 of its
  flags are data-coverage years in correct clarifying questions (scorer
  limitation). The gate value is unchanged.

### Scale test (data-v2x10.1, 20 items, mistral-small-2603)

| App | data-v2 (1×) | data-v2x10.1 (10×) |
|---|---|---|
| v0.5.1 | 60.0% | 58.3% |
| v0.6 | 86.7% | **65.0%** |

- v0.6 stays ahead of v0.5.1 on x10 (65.0% vs 58.3%), but drops 13 runs from
  data-v2: finance_invoices_01, 04, 11 and temporal_10 (0/3 each on x10, 3/3
  on data-v2) and hr_lookup_10 (1/3 -> 0/3).
- **The 50-row cap causes 2 of the 4 failures:**
  - finance_invoices_04 (70 rows, 50 returned) and temporal_10 (52 rows, 50
    returned): the model listed the first 50 rows.
  - The model **never paged**: 0 calls with `offset` in all 60 runs, although
    12 results were truncated and the hint said "call again with offset=50
    for the next rows".
- **The other two are not the cap:**
  - finance_invoices_01: 47 rows, not truncated. The model showed the top 10
    (run 1 wrongly said "the list is truncated"). v0.5.1 listed all 47.
  - finance_invoices_11 (117 open invoices): the model answered with counts
    and totals only, without IDs, in all 3 runs. v0.5.1 fails the same way
    on x10.
  - Both are mistral-small summarising long lists instead of listing them.
    On data-v2 these lists have 3-13 rows.

### hr_lookup_10 ("Which employees are based in Copenhagen?")

- v06_large 3/3 (paged through all 150 employees, offsets 0/50/100),
  v06_small 1/3 (queried all 9 departments in run 1), v06_gpt54mini 0/3
  (one department, a name search for "Copenhagen", or "cannot filter by
  city").
- Classification: model error, not scorer or ground truth (the 5 expected
  names are exactly the "Copenhagen, DK" employees). Contributing tool
  design: `get_employees` has no location filter, and with the v0.6 cap a
  full scan takes three paged calls.

### v0.7 / future-work candidates (not implemented; code freeze)

1. **Auto-paging or a count-first strategy** for list results: the code
   fetches all pages up to a size limit, or the tool returns the count
   first and the full list only on request. Addresses the x10 failures
   above (no model paged).
2. **A location filter** for `get_employees` (hr_lookup_10).
3. **The scorer accepting data-coverage years** (the years the system
   prompt states) as grounded. This is a scorer change, so it would need a
   protocol amendment and would apply only to new evaluations.
