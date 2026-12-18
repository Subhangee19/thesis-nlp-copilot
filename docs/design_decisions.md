# Design decisions (evaluation)

Decisions about the evaluation that are not protocol rules. Protocol rules
change only as dated amendments in docs/evaluation_protocol.md.

## D1 (2026-12-06): no DeepEval; the deterministic scorer only

**Decision.** DeepEval (or any other LLM-as-judge metric) is not used. Every
reported measure comes from the deterministic, rule-based scorer
(`eval_runner.py`, `grounding.py`; corrected by Amendment 6) and the
analysis (`analysis.py`, `audits.py`).

**Reasons.**

- **Not pre-registered.** The protocol (protocol-v1 to protocol-v1.7) defines
  answer accuracy, hallucination, leak, all_correct, latency and cost by
  rule (section 3). DeepEval was a planning note, not a protocol measure.
  Adding it after the results are known would be an unregistered analysis.
- **Reproducibility.** The scorer gives the same score for the same stored
  response, every time and on any machine, with no API key. An LLM judge
  depends on a judge model, its version, its sampling and the provider. A
  re-run can give a different score, and hosted judge models change behind
  the same name (section 11, provider drift).
- **Ground truth already exists.** Every expected fact, tool, argument and
  behaviour is computed from the dataset by script (`gen_benchmark.py`). A
  judge would replace an exact check against known values with an
  estimate.
- **Independence.** A judge from the same model family as a candidate can
  favour its own outputs, and the candidates include Mistral and OpenAI
  models.
- **Data policy and cost.** No LLM call is needed to score, so the scoring
  sends no data to a third party and costs nothing.

**Consequences.**

- The scorer's limits are known and reported instead (section 11 "Scorer
  heuristics"; Amendment 6 a scorer fix, e behaviour class; audits.md):
  behaviour detection and grounding are rule-based and can misclassify, and
  the hallucination rule over-flags derived numbers. The audit false-alarm
  counts are reported next to the automatic rate.
- Answer quality beyond facts (fluency, tone, completeness of explanation)
  is not measured. This is stated as a limitation, and a judged or
  human-rated evaluation is future work.
