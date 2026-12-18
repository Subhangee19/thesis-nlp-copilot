# Audits of the v0.5-bench4 results (2026-12-05)

Read-only audits. They changed no gate, benchmark or results file. The
scorer bug they found (A3) is fixed by protocol Amendment 6 (protocol-v1.5).
All numbers below use the re-scored records (Amendment 6 scorer) unless they
are marked "original".
Data: `python audits.py` (audit_grounding.csv, audit_grounding_numbers.csv,
audit_behaviour.csv, audit_items.json), plus the checks quoted below.
Configurations: the six with complete, valid results (v051_small, v051_large,
v051_gpt54mini, v051_gptoss, notools_small, v05_small).
Section D (added 2026-12-06) covers the v0.6 runs.

## A. Grounding: what the flagged numbers are

The recomputed grounding decision matches the stored `grounded` flag in every
run (0 mismatches). Each flagged number was classified by searching the run's
own tool results:

- (a1) count or sum of a filter-defined subset of rows of one result
  (one or two field conditions, date year/month/quarter/half, thresholds from
  the question, top-k);
- (a2) other arithmetic within one result (difference, share, ratio, average);
- (b) only derivable by combining several results;
- (c) part of a date (another date format, a period boundary, a year);
- (e) list numbering;
- (f) number-format artefact (see below);
- (d) none of these. "Near-miss" = within 1% of a derivable value, i.e. a
  miscalculated rather than an invented figure.

Run-level rates recompute the hallucination share with some classes treated
as grounded. They are **post hoc / not pre-registered** sensitivity figures,
**not** the gate value.

gpt-oss before the fix (original scorer, 290 answered runs before its resume
at 22:31): 58 flagged runs, 256 (f) numbers, automatic rate 20.0%. The
v051_gptoss file was resumed after the first audit (3 of 4 failed requests
retried successfully), so it now has 293 answered runs.

| Config | Flagged runs / answered | a1 | a2 | b | c | e | f | d (near-miss) | Runs with d | Auto (gate) | excl. c,e,f | excl. a,c,e,f | d only |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| v051_small | 75 / 294 | 113 | 15 | 32 | 68 | 0 | 0 | 56 (52) | 26 | 25.5% | 17.0% | 11.9% | 8.8% |
| v051_large | 114 / 294 | 333 | 69 | 33 | 62 | 3 | 0 | 32 (23) | 16 | 38.8% | 31.3% | **8.8%** | 5.4% |
| v051_gpt54mini | 37 / 294 | 6 | 0 | 11 | 23 | 0 | 0 | 32 (29) | 18 | 12.6% | 9.5% | 9.5% | 6.1% |
| v051_gptoss | 47 / 293 | 17 | 1 | 22 | 81 | 0 | 0 | 6 (5) | 4 | 16.0% | 6.8% | 6.1% | 1.4% |
| notools_small | 39 / 294 | 0 | 0 | 0 | 69 | 0 | 0 | 4 (0) | 2 | 13.3% | 0.7% | 0.7% | 0.7% |
| v05_small | 74 / 294 | 102 | 11 | 25 | 58 | 0 | 0 | 42 (41) | 23 | 25.2% | 16.3% | 11.2% | 7.8% |

Findings:

1. **Over-flagging is real and model-dependent.** Most flags are numbers a
   model derived correctly from one result: category subtotals, variances
   per cost centre, totals of a year from a two-year list. Large writes far
   more breakdowns (333 a1 numbers), so it is penalised most: 88 of its 114
   flagged runs contain only (a), (c) or (e) numbers.
2. **Dates.** (c) includes the data years 2024/2025 quoted from the system
   prompt after a refusal or a no-data answer, and dates from tool results in
   another format (06.07.2025). That is why no-tools has 13.3% hallucination,
   but only 0.7% once dates are excluded.
3. **Number-format artefact (gpt-oss only).** gpt-oss writes thousands
   separators as U+202F (narrow no-break space) with decimals, for example
   "29 870 679,34". The scorer's space-grouping pattern does not take a
   decimal part, so it reads "29 870" and "679,34" (grounding.py, `_NUMBER_RE`).
   gpt-oss also writes U+2011 non-breaking hyphens in IDs and dates, so the
   string fact "INV-2025-0125" does not match. This affects **answer accuracy
   as well**.
   - **Fixed by Amendment 6**, with every stored response re-scored.
   - v051_gptoss: answer accuracy **72.4% to 83.3%**, all_correct 71.8% to
     82.0%, hallucination 20.1% to 16.0% (37 runs, 15 items changed; current
     file).
   - No other configuration changes (0 runs). See report.md section 2.
4. **The true (d) numbers are mostly arithmetic slips.**
   - Most (d) numbers are near-misses: 23 of 32 for Large, 52 of 56 for
     small, 29 of 32 for gpt-5.4-mini.
   - Checked against the tool results:
     - finance_invoices_05 run 1 (Large): the Insurance subtotal is
       254,035.81, written as 253,457.81. Audit & Tax is 152,891.40,
       written as 152,891.10.
     - aggregation_06 (Large): the average is 11,130,746.09 / 77 =
       144,555.15, written as 144,554.49 and 144,556.
     - procurement_09 (small): Battery Cells is 4,943,771, written as
       5,943,771.
   - Real inventions with no source exist mainly in no-tools: an invented
     invoice table with amounts 1,250.00 and 3,750.00.
   - Large's (d) numbers sit mostly in supplementary breakdowns: in 15 of
     its 16 runs with (d), the asked fact is correct.
5. Limits of this audit. The search is generous: (a) and (b) can contain
   chance matches, so (d) is a lower bound on wrong numbers. "Derivable" does
   not mean correctly labelled: a right subtotal under the wrong category is
   still (a). The manual review in section 3 of the protocol remains the
   researcher's.

### What the protocol says

- Section 3, Hallucination: "The automatic rate is the one used for the gate.
  Flagged runs are also reviewed by hand, and the false-alarm count is
  reported next to it **without changing the gate value**."
- The derived-totals rule deliberately allows only a whole list's row count
  or column sum. "Totals across two calls count as ungrounded."
- Section 4: "If no candidate passes, none is selected. The result is
  reported as a finding, with each candidate's distance to each gate."
- Section 11 names the scorer heuristics (behaviour detection, grounding) as
  a threat to validity.

So as pre-registered, the outcome is: **no candidate passes, none is
selected**. The audit counts are reported next to the automatic rate as
false alarms, and the gate value does not change. The protocol has no rule for
a scorer **bug**: finding 3 is a parsing defect, not a definition choice.

### Gate outcome under each rule (for discussion; none of these is the gate)

| Candidate | Accuracy | Auto | excl. a,c,e,f | Passes all gates under excl. a,c,e,f? |
|---|---|---|---|---|
| v051_large | 90.1% | 38.8% | 8.8% | yes |
| v051_gpt54mini | 80.6% | 12.6% | 9.5% | no (accuracy) |
| v051_small | 77.2% | 25.5% | 11.9% | no |
| v051_gptoss | 83.3% (original 72.4%) | 16.0% | 6.1% | no (accuracy, 1.7 pp short) |

Large is the only candidate that the hallucination gate alone keeps out.
Every other candidate also fails the accuracy gate.

### Decision (2026-12-05, Amendment 6)

- **Option 1 is the primary result.** Option 2 is kept, labelled post hoc
  / not pre-registered.
- **Option 3 is done:** the scorer fix and re-scoring, with original and
  corrected values side by side.
- **Option 4** goes ahead with the v0.6 evaluation rule in Amendment 6.

### Options as proposed

1. **Report as pre-registered (recommended as the primary result).** No
   candidate is selected. Report the distances to each gate, and the audit
   table as the false-alarm count next to the automatic rate, exactly as
   section 3 prescribes. Discuss the over-flagging as an RQ3 finding: a
   number-grounding check without aggregation awareness penalises the models
   that explain more.
2. **Labelled post-hoc sensitivity analysis** (secondary, in the thesis text,
   not an amendment to the gate): give the gate outcome and weighted score
   under the "excl. a,c,e,f" rule. Large would be the sole gate-passer, and so
   selected without a score. State clearly that this was decided after seeing
   the results.
3. **Dated amendment for the scorer bug only** (finding 3):
   - Fix the space-grouped-decimal parsing and U+2011 in the evaluation
     tooling (grounding.py number pattern; fact matching).
   - Re-score the stored responses; no reruns are needed.
   - Report the before and after values for every configuration.
   This is a tooling defect, so it is more defensible than changing the
   definition. But it is still post hoc. grounding.py is imported only by
   the evaluation tooling (eval_runner.py, audits.py), not by the app, so
   v0.5.1 stays untouched. It does not change the selection: gpt-oss stays at
   83.3% < 85%.
4. **Design response in v0.6** (already planned): the active grounding check
   can compute subtotals in code (an aggregation tool, or totals returned
   with the results), so derived numbers become tool values. v0.6 is
   compared against v0.5.1 (Amendment 3). This addresses the cause, not the
   measurement.
5. **Not recommended:** relaxing the 10% gate or redefining hallucination
   after seeing the results, without labelling it as post hoc.

## B. Items that fail in every tool-using configuration

No item has `answer_correct` = false in every run of every tool-using
configuration (v05_small, v051_small, v051_large, v051_gpt54mini,
v051_gptoss; 15 runs per item). The closest are the 7 items that fail in
every run of at least 3 of the 5 configurations, or have at most 3 of 15
runs correct. Each ground truth was recomputed independently from
data/sap_data_v2.json, without gen_benchmark.py.

| Item | Ground truth (recomputed) | Correct runs | Verdict | Evidence |
|---|---|---|---|---|
| procurement_07 (vendors, Consulting & Certification, cost centre 10000406, 2025) | 3 (the single record's `vendor_count`) | 4/15 | **Genuine failure** | small filters a wrong department (Finance & Controlling) and reports no data. gpt-oss says vendor data does not exist and calls no tool. Large and gpt-5.4-mini answer 3. |
| procurement_08 (largest budget/actual gap by category, 2025) | Turbine Equipment, 636,600 under budget (aggregate per category; the largest overspend is EPC Services, 224,289) | 3/15 | **Genuine failure; wording slightly ambiguous** | gpt-5.4-mini and gpt-oss compare single cost-centre rows, not categories (Turbine Equipment, 210,875 / 630,000). small picks the overspend reading with a wrong sum. Large aggregates and also names the overspend reading. The expectation is correct for "largest absolute gap". |
| procurement_09 (categories with actual > 3 M EUR, 2025) | 6 categories, as expected | 3/15 | **Genuine failure** (aggregation and arithmetic) | Categories whose single rows are below 3 M but whose total is above are missed, and sums are miscomputed (Battery Cells written as 5,943,771; true 4,943,771). gpt-oss says no category exceeds 3 M. |
| temporal_03 (IT & Digitalization procurement actual, 2025) | 1,442,145 | 6/15 | **Genuine failure** (arithmetic) | Right calls (small's `period: last_year` = 2025 is correct), wrong sums: 1,251,507 and 1,361,110. |
| multi_step_05 (Solar PV actual 2025 vs "its annual budget") | actual 12,096,831; department annual budget 14,400,000 | 3/15 | **Mixed: benchmark wording is ambiguous for one reading** | Large compares against the summed procurement `budgeted_eur` (12,091,000), a defensible reading of "its annual budget". The expectation requires the department's `annual_budget_eur`. Other failures are genuine: small mis-sums (11.81 M), and gpt-5.4-mini sums four identical calls (16.28 M). |
| temporal_12 (Finance & Controlling invoices, H1 2025) | 802,830.99 by `issue_date` (by `posting_date`: 739,406.44) | 3/15 | **Genuine failure** (known v0.5 limit: no date filter) | Most runs use `get_total_invoice_spend`, which has no date filter, and report the all-time 2,399,864.57 as H1, or decline. Large filters by issue date. "Received" could be read as posting date, but no model did. |
| multi_part_02 (pending HR invoices + Berlin restaurant) | the 8 invoice IDs, as expected | 6/15 | **Small: genuine** (refuses the whole question). **gpt-oss: scorer artefact** | gpt-oss lists all 8 IDs, but with U+2011 hyphens ("INV‑2024‑0236"), so the string facts do not match (see A3). |

Summary: no benchmark ground-truth error was found. One item
(multi_step_05) has an expectation that one defensible reading does not meet.
One item fails for gpt-oss only because of the scorer artefact from audit A.
With the Amendment 6 fix, gpt-oss runs on 15 items across finance_invoices,
german, hr_lookup, multi_part and temporal move to correct.

## C. How `behavior_correct` is judged for expected "answer"

`eval_runner.detect_behavior` checks, in order:

1. **no_data:** a no_data_for_year tool result, "no ... data" wording, or
   only not-found lookups.
2. **refuse:** refusal wording, and no tool returned data.
3. **clarify:** no tool call, and a "?" in the answer.
4. **answer:** everything else.

"answer" is the **fallback**: it means "none of the other three patterns".
It does not check whether an answer was given. For no-tools, 172 of the 198
answer-expected runs count as behaviour-correct. 128 of those are
announcements such as "I'll look up the head of the Wind Development
department for you." with no content. So hr_lookup gets 100% behaviour and
0% answers.

**Is it intended?** Yes for answer accuracy, but not as a standalone
measure:

- Protocol section 3 uses behaviour only as one condition of answer
  accuracy: "every expected fact is in the answer, the behaviour is right
  ..., there is no leak". All 66 answer-expected items have expected facts
  (checked), so a content-free "I'll look it up" always fails answer
  accuracy. The primary measure is not inflated.
- The standalone `behavior_correct` column (summary CSVs) is not a protocol
  measure. For expected = answer, it means only "not wrongly refused,
  clarified or reported as no-data". Section 11 lists behaviour detection
  as a rule-based heuristic.
- Recommendation: do not report `behavior_correct` as "behaviour accuracy"
  for answer items. Either report it only for refuse, clarify and no_data
  items, or describe it as "no wrong refusal, clarification or no-data
  answer".

## D. v0.6 runs (2026-12-06)

Same audit, same classes and the same corrected scorer as section A, run on
the three complete v0.6 configurations (`python audits.py`,
audit_grounding.csv). No gate, benchmark or results file changed. The x10
scale runs are not audited (audits.py uses v0.5-bench4 only).

| Config | Flagged runs / answered | a1 | a2 | b | c | e | f | d (near-miss) | Runs with d | Auto (gate) | excl. c,e,f | excl. a,c,e,f | d only |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| v06_small | 21 / 294 | 4 | 3 | 0 | 29 | 0 | 0 | 0 (0) | 0 | 7.1% | 2.4% | 0.0% | 0.0% |
| v06_large | 70 / 294 | 39 | 42 | 0 | 53 | 3 | 0 | 0 (0) | 0 | 23.8% | 13.9% | 0.0% | 0.0% |
| v06_gpt54mini | 10 / 294 | 3 | 1 | 0 | 18 | 0 | 0 | 0 (0) | 0 | 3.4% | 1.4% | 0.0% | 0.0% |
| v051_large (for comparison) | 114 / 294 | 333 | 69 | 33 | 62 | 3 | 0 | 32 (23) | 16 | 38.8% | 31.3% | 8.8% | 5.4% |

### v06_large: what the 137 flagged numbers are

| Class | Numbers | Share |
|---|---|---|
| Model-computed from one tool result (a1 subset 39 + a2 other arithmetic 42) | 81 | 59% |
| Combined from several results (b) | 0 | 0% |
| Dates and years (c) | 53 | 39% |
| List numbering (e) | 3 | 2% |
| Not derivable from the tool results (d) | **0** | 0% |

- **No flagged v06_large run contains a number outside classes a, c and e.**
  The search is deliberately generous (section A), so 0 is a **lower
  bound** on true inventions, not a proof that there are none.
- Compared with v051_large, the a1 numbers fall from 333 to 39 and b from 33
  to 0 (totals now come from the aggregation tools, v0.6 change 2), and d
  falls from 32 to 0. The remaining flags are mostly derived values (a2:
  differences, shares, averages) and dates.

### Scorer limitation: data-coverage years in clarifying questions

- 7 of the 18 v06_large runs on ambiguous items are flagged (ambiguous_01
  runs 1-3, ambiguous_02 runs 2-3, ambiguous_03 run 2, ambiguous_04 run 1).
  In each, the only flagged numbers are years (2025, once 2024 and 2025),
  class c.
- All 7 are correct clarifying questions (behaviour correct). No tool was
  called; the model offers example periods, e.g. "…time period (e.g., this
  year, last quarter, 2025)…" (ambiguous_01 run 1) and "…procurement spend in
  2024 vs. 2025…" (ambiguous_03 run 2).
- The years come from the system prompt's data-coverage line. The scorer
  accepts numbers from the tool results, the question and today's date
  only, so it flags them. The v0.6 app's own grounding check accepts the
  data years, so the app raised no warning.
- This is scorer over-flagging, not hallucination. It is reported, not
  corrected: changing the scorer after the results would be a post hoc rule
  change.

### Gate unchanged

The automatic rate stays the gate value, as pre-registered (section 3):
v06_large 23.8% fails the hallucination gate. The audit rates (excl. a,c,e,f
0.0%) are **post hoc / not pre-registered** sensitivity figures and do not
change any gate verdict or the selection (v06_gpt54mini, the only
gate-passer).
