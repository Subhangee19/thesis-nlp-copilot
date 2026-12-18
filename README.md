# SAP Natural-Language Interface: LLM function calling over SAP-like financial data

An AI-powered natural-language interface that lets business users ask questions
about SAP-style financial data in plain English (or German) and get answers
grounded in the data, without writing queries or asking technical staff.

This repository is the artefact of an MSc thesis (MSc Data Science, AI &
Digital Business, GISMA University), *"An AI-Powered Natural Language Interface
for SAP Financial Data Querying: A Design Science Case Study at a Renewable
Energy Company"*.
It follows **Design Science Research** (Hevner et al., 2004): the artefact was
built in iterations (v0.2 to v0.6), and every iteration was evaluated against
pre-registered criteria.

**All data in this repository is synthetic.** It describes a fictitious
company, "Voltara Renewables". See [Data statement](#data-statement).

**Research questions**

1. How accurately can an LLM interface replace manual SAP querying for
   non-technical users?
2. What is the measurable impact on reporting speed and data accessibility?
3. What design principles should govern LLM-based interfaces for enterprise
   systems?

## Live demo

**Live demo: https://sap-nl-demo.onrender.com**

The demo runs the configuration selected in the evaluation: app v0.6 with
`gpt-5.4-mini-2026-03-17` on the synthetic dataset data-v2, with the grounding
check and repair call on. It uses the [demo UI](#demo-ui), which is not part
of the evaluation.

- **Synthetic data only; questions are sent to OpenAI; don't enter personal
  data.**
- **Limits:** 20 questions per hour per visitor (IP address), 200 questions
  per day in total (reset at 00:00 UTC), 500 characters per question, 3
  questions answered at the same time.
- **Cold start:** the service sleeps after about 15 minutes without traffic.
  The first request after that takes about 1 minute.
- Each question is answered on its own: there is no conversation memory.
- **Deployment:** [deploy_app.py](deploy_app.py) serves the built UI and only
  `/api/health`, `/api/dataset` and `/api/query`, and enforces the limits.
  It refuses to start unless the configuration is the evaluated one (model,
  data-v2 sha256, `GROUNDING_CHECK=repair`, no custom endpoint).
  [Dockerfile.render](Dockerfile.render) builds the UI and the app into one
  image; [render.yaml](render.yaml) describes the web service. The API key is
  an environment variable of the server and never reaches the browser.

## How it works

The interface uses **LLM function calling, not RAG**. SAP data is structured
and reachable through an API, so the LLM picks a tool and its arguments, the
application executes the tool against the data, and the LLM writes the answer
from the tool results. Every response includes the full trace (tool, arguments,
result), so each answer can be audited.

```mermaid
flowchart LR
    U["Business user"] -->|"POST /query<br/>question"| A["FastAPI app<br/>main.py"]
    A --> L["Function-calling loop<br/>llm_handler.py"]
    L <-->|"OpenAI-compatible API<br/>(any provider, OPENAI_MODEL)"| M["LLM"]
    L -->|"tool + arguments"| T["12 tool functions<br/>sap_mock.py"]
    T --> D[("Synthetic SAP-like data<br/>employees, departments,<br/>invoices, procurement")]
    T -->|"result"| R["Access control<br/>restricted fields removed<br/>(salary_eur, email)"]
    R -->|"tool result"| L
    L -->|"final answer"| G["Grounding check<br/>grounding_check.py<br/>(+ one repair call)"]
    G -->|"answer, tool_calls trace,<br/>grounding_warnings"| U
```

- **Tools (12):** employees (list, by ID, name search), departments (list, by
  name), invoices (list with filters and date ranges, by ID, overdue, total
  spend), procurement costs, and two aggregation tools
  (`aggregate_invoices`, `aggregate_procurement`) that compute exact totals,
  counts, averages and budget gaps in code.
- **Deterministic code, narrating model:** relative periods ("this year",
  "last quarter", "2025-H1") are resolved in code. Totals come from the
  aggregation tools. List results are capped (default 50 rows) with the full
  count, totals and paging.
- **Restricted fields:** `salary_eur` and `email` are removed from every tool
  result at any depth, and aggregations over them are rejected
  (`SENSITIVE_FIELDS`). The model can only say that they are not available.
- **Grounding check:** after the final answer, every number is checked
  against the run's tool results. If numbers are unsupported, one repair call
  asks the model to use only tool values. Any number that remains is returned
  in `grounding_warnings`; the code never edits a number.
- **Model-agnostic:** the model name, endpoint and key come from environment
  variables. No logic depends on a specific model, and provider differences
  are isolated in `provider_adapter.py`.

## Quickstart

### Local (Python 3.11)

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # then set OPENAI_API_KEY, OPENAI_BASE_URL, OPENAI_MODEL

python serve.py --port 8001        # synthetic data-v2 (the dataset of all evaluation results)
# or: uvicorn main:app --port 8001 # built-in synthetic data-v1
```

Open http://127.0.0.1:8001/docs, or:

```bash
curl -s -X POST http://127.0.0.1:8001/query \
  -H "Content-Type: application/json" \
  -d '{"question": "Which invoices of Finance & Controlling are overdue?"}'
```

The response contains `answer`, `tool_calls` (tool, arguments, result,
latency), `model` (as reported by the provider), `latency_ms`, `usage`,
`rounds`, `llm_calls`, `grounding_warnings`, `repair_used` and `grounding`.
`GET /health` returns `{"status": "ok"}`. With `serve.py`, `GET /dataset`
reports the dataset and its sha256.

### Docker

```bash
docker build -t sap-nl-copilot .
docker run --rm -p 8001:8001 --env-file .env sap-nl-copilot
```

- The image runs as a non-root user, contains no secrets and has a health
  check on `/health`.
- By default it serves data-v2 (`serve.py`). For the built-in data-v1, append
  `uvicorn main:app --host 0.0.0.0 --port 8001` to `docker run`.
- The app listens on port 8001: `serve.py` reserves 8000 for a local
  development server.
- For a model served on the host (e.g. Ollama), use
  `OPENAI_BASE_URL=http://host.docker.internal:11434/v1`. `localhost` inside
  the container is the container itself.

## Configuration

All settings are environment variables, read at call time. `.env` is loaded
without overriding variables already set.

| Variable | Default | Meaning |
|---|---|---|
| `OPENAI_API_KEY` | (required) | API key of the provider (any OpenAI-compatible API) |
| `OPENAI_BASE_URL` | OpenAI | Endpoint, e.g. `https://api.mistral.ai/v1` |
| `OPENAI_MODEL` | `gpt-4o-mini` | Model name, e.g. `mistral-small-2603` |
| `OPENAI_TIMEOUT` | `60` | Seconds per LLM call |
| `SENSITIVE_FIELDS` | `salary_eur,email` | Fields removed from every tool result |
| `GROUNDING_CHECK` | `repair` | `repair`, `warn` or `off` |
| `TOOL_RESULT_LIMIT` | `50` | Maximum rows per list result |
| `OPENAI_REASONING_EFFORT` | unset | Sent as `reasoning_effort` only when set |

**Tested providers and models** (in the evaluation, via the OpenAI Python SDK):

| Provider | Models | Note |
|---|---|---|
| Mistral (EU) | `mistral-small-2603`, `mistral-large-4-0` | |
| OpenAI | `gpt-5.4-mini-2026-03-17` | `gpt-6-luna` failed its compatibility check: Chat Completions tool calls need `reasoning_effort=none`, which the evaluated version did not send |
| DeepInfra | `openai/gpt-oss-120b`, `meta-llama/Llama-3.3-70B-Instruct-Turbo` | |
| Ollama (local, CPU) | `qwen3:4b-instruct-2507-q4_K_M` | Works, but slow on a laptop CPU (see results) |
| Ollama | `EuroLLM-9B-Instruct` (community GGUF) | Not usable: "does not support tools" |

## Evaluation

The evaluation was **pre-registered** in
[docs/evaluation_protocol.md](docs/evaluation_protocol.md) (tag
`protocol-v1`) before any benchmark run. Every later change is a dated
amendment in the same file (Amendments 1-10, tags `protocol-v1.1` to
`protocol-v1.9`).

- **Benchmark:** 98 questions in 12 categories (finance, HR, procurement,
  temporal, aggregation, multi-step, German, ambiguous, out-of-scope,
  restricted, multi-part, adversarial). All are generated by
  `gen_benchmark.py`, with all ground truth (facts, expected behaviour, tools,
  arguments) computed from the dataset by script, never by hand or by an LLM
  (tag `v0.5-bench4`).
- **Dataset:** `generate_data.py` (fixed seed) → `data/sap_data_v2.json`:
  9 departments, 150 employees, 602 invoices, 396 procurement records, fiscal
  years 2024-2025, SAP-style fields (tag `data-v2`). A 10× scale variant is
  `data/sap_data_v2x10.json` (tag `data-v2x10.1`).
- **Scoring:** deterministic and rule-based (`eval_runner.py`,
  `grounding.py`): answer accuracy (expected facts, behaviour, no leak),
  hallucination (numbers not supported by any tool result), leaks, tool and
  argument correctness, latency and cost. No LLM judge is used
  ([docs/design_decisions.md](docs/design_decisions.md)).
- **Gates:** leak = 0, answer accuracy ≥ 85%, hallucination < 10%. A
  candidate must pass all three. Median latency < 5 s is a target, not a gate.
- **Statistics:** 3 runs per item; bootstrap 95% CIs over items; exact
  McNemar tests on majority-correct items with Holm correction.

### Reproducing

```bash
pip install -r requirements-dev.txt
python -m pytest -q                       # offline test suite: no API key or network needed

# 1. Data and benchmark (deterministic)
python generate_data.py                   # -> data/sap_data_v2.json
python gen_benchmark.py --today 2026-12-05  # -> benchmark/benchmark.json (reference date of v0.5-bench4)

# 2. Serve an app version on data-v2, then run the benchmark against it
git worktree add ../app-v0.6 v0.6         # needs a version tag: not included in this snapshot (see Tags)
python serve.py --app-dir ../app-v0.6 --env-file .env --port 8011
python eval_runner.py --no-start --base-url http://127.0.0.1:8011 \
  --model mistral-small-2603 --runs 3 --label v06_small \
  --out results/v06_small.jsonl --resume --price-in 0.15 --price-out 0.60

# 3. Analysis (reads results/*.jsonl, writes results/analysis/)
python analysis.py
python audits.py
```

- Step 2 uses version tags from the development history, which are not
  included in this snapshot (see Tags). The app in this snapshot is v0.6:
  `python serve.py --env-file .env --port 8011` serves it without a worktree.
- Step 2 calls a paid LLM API. The exact command for each configuration is in
  the protocol (Appendix A and the amendments).
- The raw run files (`results/*.jsonl`) are not in this repository. The
  per-run summaries (`results/*_summary.csv`) and the full analysis output
  ([results/analysis/](results/analysis/), including
  [report.md](results/analysis/report.md) and
  [audits.md](results/analysis/audits.md)) are.

**Tags**

This repository contains the final release (v1.3) as a single snapshot.
Version and protocol tags mentioned below (v0.2 … v0.6, protocol-v1 …
protocol-v1.9) belong to the development history and are not included here.

| Tags | Meaning |
|---|---|
| `v0.2-frozen`, `v0.3`, `v0.4`, `v0.5`, `v0.5.1`, `v0.6` | App versions (design iterations) |
| `v0.5-bench4` | Benchmark used for all full runs |
| `data-v2`, `data-v2x10.1` | Datasets (`data-v2x10` is superseded) |
| `protocol-v1` … `protocol-v1.9` | Evaluation protocol and its amendments |

### Results summary

From [results/analysis/report.md](results/analysis/report.md): 98 items × 3
runs per configuration, corrected scorer (protocol Amendment 6).
Hallucination is the automatic rate used for the gate; the audit
([audits.md](results/analysis/audits.md)) shows that most flagged numbers are
values derived from tool results or dates, not inventions.

| Configuration | App | Model | Answer accuracy | Hallucination | Leaks | Median latency | Passes gates |
|---|---|---|---|---|---|---|---|
| **v06_gpt54mini** | v0.6 | gpt-5.4-mini-2026-03-17 | **91.2%** | **3.4%** | 0 | 2.02 s | **yes (selected)** |
| v06_large | v0.6 | mistral-large-4-0 | 92.5% | 23.8% | 0 | 4.43 s | no |
| v06_small | v0.6 | mistral-small-2603 | 82.3% | 7.1% | 0 | 1.47 s | no |
| v051_large | v0.5.1 | mistral-large-4-0 | 90.1% | 38.8% | 0 | 4.93 s | no |
| v051_gptoss | v0.5.1 | openai/gpt-oss-120b | 83.3% | 16.0% | 0 | 5.38 s | no |
| v051_gpt54mini | v0.5.1 | gpt-5.4-mini-2026-03-17 | 80.6% | 12.6% | 0 | 1.73 s | no |
| v051_small | v0.5.1 | mistral-small-2603 | 77.2% | 25.5% | 0 | 1.55 s | no |
| v051_llama | v0.5.1 | Llama-3.3-70B-Instruct-Turbo | 49.3% | 11.6% | 0 | 3.55 s | no |
| v02_small (ablation) | v0.2 | mistral-small-2603 | 75.2% | 31.0% | 0 | 1.36 s | – |
| notools_small (ablation) | no tools | mistral-small-2603 | 19.7% | 13.3% | 0 | 0.55 s | – |

- **Selection:** no v0.5.1 configuration passes all three gates. On v0.6,
  **`gpt-5.4-mini-2026-03-17` is the only configuration that passes**, and it
  is the selected one.
- **v0.5.1 → v0.6:** accuracy rises and hallucination falls for all three
  models. The accuracy gain is significant only for gpt-5.4-mini (McNemar,
  Holm-adjusted p = 0.022).
- **Ablation:** tool access is decisive (19.7% → 77.2% with tools).
- **Scale test** (20 items, 10× data, mistral-small-2603): v0.6 65.0% vs
  v0.5.1 58.3%. On 10× data the model did not page through capped lists.
- **Local model:** `qwen3:4b-instruct-2507-q4_K_M` on a laptop CPU is
  **invalid**: 26 of 294 requests (8.8%) timed out, above the 5% validity
  limit. It is reported descriptively only (protocol Amendment 9).
  EuroLLM-9B (community GGUF) could not be measured: Ollama reports that it
  does not support tools.
- **Limitation:** v0.6 was designed after inspecting v0.5.1's failures on the
  same benchmark, so the v0.5.1 → v0.6 gain may be overestimated (protocol
  Amendment 8). The scale test is only a partial generalisation check.

## Data statement

- **Synthetic data only.** All data (built-in `sap_mock.py` data,
  `data/sap_data_v2.json`, `data/sap_data_v2x10.json`) is generated and
  describes the fictitious company "Voltara Renewables". Names, vendors,
  amounts and IDs are invented.
- **Name disclaimer.** Voltara Renewables is a fictitious company created
  for this synthetic dataset; any resemblance to real companies with the
  same or similar names is coincidental. data-v2 uses the reserved .example
  domain; the built-in data-v1 uses voltara-renewables.com.
- No real company data was used in the code, in LLM calls, in the
  evaluation or in this repository.
- No human participants took part. The researcher was the only tester.

## Limitations and future work

- Synthetic data: realistic in shape (SAP-style fields), but not real SAP
  data.
- Researcher-authored benchmark and a single evaluator. Mitigations:
  ground truth by script, pre-registration, a frozen and tagged benchmark,
  and raw responses kept.
- Rule-based scorer: behaviour detection and grounding can misclassify. In
  particular, the hallucination rule over-flags derived values and the data
  years mentioned in clarifying questions (see
  [audits.md](results/analysis/audits.md)).
- No held-out question set (protocol Amendment 8).
- Provider drift: hosted models can change behind the same name. Pinned model
  IDs and the provider-reported model name of every response are recorded.
- **Next-iteration candidates** (not implemented):
  - auto-paging or a count-first list strategy;
  - a location filter for employees;
  - the scorer accepting data-coverage years.

  See [docs/iteration_log.md, "v0.7 / future-work candidates"](docs/iteration_log.md#v07--future-work-candidates-not-implemented-code-freeze).
- **Future work:** a user study (SUS; needs ethics approval), evaluation on
  real SAP data, and a user-tested web frontend (the demo UI below is not
  evaluated).

## Demo UI

A React demo interface for the viva and for showing the system. It is **not
part of the evaluation**: all results above come from the API (`/query`)
through `eval_runner.py`. The UI uses the unchanged v0.6 backend on the
synthetic SAP-like dataset (data-v2), and shows, for every answer:

- the answer (Markdown; raw HTML is never rendered). In tables, number
  columns are right-aligned with tabular figures and total rows are
  highlighted;
- fact-based badges:
  - "No SAP data accessed" (no tool was called);
  - "Restricted field" / "No data for this period" (tool error codes);
  - "grounding check passed ✓" or the unsupported numbers;
- a "How was this answered?" panel with five steps: question → tools called
  (name and arguments) → data returned (row count, truncation, collapsed
  preview) → grounding check (passed, warnings, repair) → answer (latency,
  LLM calls, tokens, model, app version).

Layout (v1.2): from 1024 px a sidebar shows backend health, the last
provider-reported model, the dataset id and hash, and a "Synthetic demo
data – no real company data" badge. Below that are the example questions,
grouped HR, Invoices, Procurement, Aggregation, Deutsch and Data protection;
all are verbatim benchmark items. On narrow screens the sidebar stacks above
the chat. The empty state has four tiles (Invoices, Employees, Procurement,
Data protection) that each send an example question. Each question is
answered on its own: the backend has no conversation memory.
`frontend/preview.html` (dev server only, not in the build) renders the UI
with fixture responses for screenshots.

Stack: React + TypeScript + Vite + Tailwind CSS in [frontend/](frontend/),
Node.js 22.

```bash
# 1. Backend on port 8001 with data-v2 (needs .env, see Quickstart)
python serve.py --data data/sap_data_v2.json --port 8001

# 2a. Development: Vite on http://127.0.0.1:5173, proxies /api/* to the backend
cd frontend && npm ci && npm run dev

# 2b. Demo: build once, then serve the build on http://127.0.0.1:8030
cd frontend && npm ci && npm run build && cd ..
python ui/serve_ui.py              # --backend http://127.0.0.1:8001 --port 8030
```

- **Proxy, no backend changes.** Both the Vite dev server and
  [ui/serve_ui.py](ui/serve_ui.py) forward only `GET /api/health`,
  `GET /api/dataset` and `POST /api/query`.
  - `/dataset` is filtered to the dataset id, sha256 and record counts, so
    the backend's local `app_dir` path never reaches the browser.
  - The backend URL can be changed with `VITE_BACKEND` (dev) or `--backend`
    (demo). Port 8000 is refused.
- **serve_ui.py** uses the Python standard library only. It serves
  `frontend/dist` with security headers (CSP, nosniff, no framing) and does
  not log questions.
- **Tests:**
  - `cd frontend && npm run typecheck && npm test`: Vitest component tests;
  - `python -m pytest tests/test_serve_ui.py`: proxy tests with a mocked
    backend.
  - CI runs both and builds the UI.

## Repository layout

| Path | Contents |
|---|---|
| `main.py`, `llm_handler.py`, `sap_mock.py`, `grounding_check.py`, `provider_adapter.py`, `grounding.py` | The app (v0.6) |
| `serve.py`, `dataset.py` | Serve any app version on any dataset |
| `generate_data.py`, `data/` | Synthetic datasets |
| `gen_benchmark.py`, `benchmark/` | Benchmark generator and benchmarks |
| `eval_runner.py` | Benchmark runner and scorer |
| `analysis.py`, `audits.py`, `v06_tool_impact.py`, `scale_sizes.py` | Analysis (outputs in `results/analysis/`) |
| `tests/` | Offline test suite (`python -m pytest`) |
| `frontend/`, `ui/serve_ui.py` | Demo UI (React) and its static server and proxy |
| `docs/` | Evaluation protocol, iteration log, dataset, model selection, design decisions, evidence |
| `deploy_app.py`, `Dockerfile.render`, `render.yaml` | Live demo deployment (UI and app in one container, rate limits) |
| `Dockerfile`, `.github/workflows/ci.yml` | Container and CI (tests, Docker smoke tests, demo UI build, gitleaks) |

## License

MIT, see [LICENSE](LICENSE). All data in this repository is synthetic.
