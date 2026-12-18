# Model selection for the evaluation

Date: 2026-12-04. Sources were checked on this date; provider pages change
often, so IDs, limits and prices below are a snapshot.

The prototype is model-agnostic: the model comes from OPENAI_MODEL and the
endpoint from OPENAI_BASE_URL (any OpenAI-compatible API). A candidate must
support function calling through the OpenAI `tools` parameter, because the
architecture (no RAG, the LLM picks a tool, the code runs it) depends on it.

## Selected models

| Role | Provider | Model ID | Function calling | Price per 1M tokens (in / out) |
|---|---|---|---|---|
| Baseline (v0.5) | Mistral | `mistral-small-latest` (Mistral Small 4, `mistral-small-2603`) | yes | $0.15 / $0.60 |
| Larger model, same provider | Mistral | `mistral-large-4-0` (Mistral Large 4, v26.10) | yes | $0.70 / $2.10 |
| Other provider, open-weight | Groq | `openai/gpt-oss-120b` | yes | $0.33 / $0.71 |
| Alternative on Groq | Groq | `llama-3.3-70b-versatile` | yes | not published ("Contact sales") |

Notes:
- Mistral Large 3 (`mistral-large-2512`) is deprecated since 31 Oct 2026
  (retirement 30 Apr 2027); Mistral names Large 4 as the replacement, so
  Large 4 is used. The Large 4 release note (6 Oct 2026) says "Public
  Preview"; its model card now says "GA". Pinned IDs are used instead of
  `-latest` aliases where possible so the runs are reproducible.
- Groq states that all hosted models support tool use. gpt-oss-120b is
  listed as a production model with public pricing; llama-3.3-70b-versatile
  is also production, but its price and limits are not published on the
  docs pages, so it is the second choice.
- Groq rate limits matter for a 210-question run (about 0.8M tokens): the
  listed limits for gpt-oss-120b are 30 RPM, 1K RPD, 8K TPM and 200K TPD,
  which would spread one run over several days. The Groq models page lists
  250K TPM for the Developer tier. The limits that apply are listed at
  console.groq.com/settings/limits.

## EuroLLM (suggested by the supervisor for EU data sovereignty)

Question: is there a hosted, OpenAI-compatible EuroLLM endpoint that supports
function calling through the `tools` parameter?

Finding: no such endpoint could be confirmed, so EuroLLM is not part of the
model comparison.

| Source | OpenAI-compatible | Tool / function calling | Access |
|---|---|---|---|
| Cloudflare Workers AI, `@cf/utter-project/eurollm-9b-it` | Workers AI has OpenAI-compatible `/v1/chat/completions` in general | Model page lists "Function calling: Yes"; the function-calling docs show Workers AI's own binding, not the OpenAI `tools` format, and do not name EuroLLM | Request form |
| HostYourAI, EuroLLM-9B-Instruct-2512 | Yes (custom base URL) | Not mentioned | On request |
| Hugging Face, utter-project/EuroLLM-9B-Instruct | Only by self-hosting (vLLM / SGLang) | Not mentioned in the model card | Gated (accept terms); "not deployed by any Inference Provider" |
| NVIDIA build.nvidia.com | Trial API | Model card did not load | Trial terms |

Reasons it is not viable for this thesis:
1. No source documents OpenAI-style `tools` support for any hosted EuroLLM
   model. The one "function calling: yes" listing (Cloudflare) sits behind a
   request form, uses Cloudflare's own calling format, and is untested.
2. Self-hosting EuroLLM-9B with vLLM would need a GPU, plus a tool-call parser
   that the model's chat template may not support. That does not fit before
   the coding freeze (6 Dec 2026).
3. EuroLLM-9B is a 9B instruction model without documented tool-use
   training. Agentic tool selection over 10 tools is the core of the
   prototype, so weak tool use would mainly measure the model's limits, not
   the design.

The EU data-sovereignty aim is partly met by the main provider: Mistral AI is
an EU (French) company. Evaluating EuroLLM, for example a self-hosted
EuroLLM-22B or EuroLLM 1.5 with a tool-call template, is future work.

## Tokens, cost and context windows on data-v2 (v0.5-bench4)

Date: 2026-12-05. This is an offline estimate with no LLM calls. The script is
documented below; the numbers are for planning, not results.

**Method.** For each of the 98 items, the tools it needs are run on data-v2
in code. Two cases are estimated:

- **Best case:** the smallest call that still contains all text facts. Its
  filters come from the question and the expected arguments.
- **Worst case:** the same, except that every step that allows
  `get_invoices` uses one *unfiltered* `get_invoices` call (602 invoices,
  ~109k tokens).

Each tool round resends the conversation. The final answer call is skipped
when v0.5 writes the fixed no-data answer.

Fixed sizes, from the Mistral calibration (4.0 chars/token for prompt text,
2.5 for tool-result JSON): system prompt ~670 tokens, tool schemas ~1,610,
tool-call message 40, answer 80 + 12 per expected fact. Reasoning models
(gpt-oss, gpt-5) also get 500 reasoning tokens per call, billed as output.
That is an assumption: the real number depends on reasoning effort.

**Per run of 98 items (one pass):**

| Case | Input tokens | Output tokens | Median request | Largest request (context) |
|---|---|---|---|---|
| Best (filtered calls) | ~0.70M (0.58M + 0.11M for temporal_09) | ~13k | ~5.0k | ~111.5k (temporal_09) |
| Worst (unfiltered get_invoices wherever allowed) | ~5.45M | ~13k | ~6.3k | ~112.3k; 39 items above 32k |
| No-tools baseline | ~67k | ~10k | ~0.8k | ~0.7k |

temporal_09 ("Which invoices were issued last month?") is ~111k tokens even
in the best case, because `get_invoices` has no date filter (see "Known
v0.5 limits" in docs/iteration_log.md). Other best-case requests above 8k
tokens:

- procurement_08 and procurement_09: ~20k (all of a year's procurement rows)
- multi_step_06: ~17k
- hr_lookup_10 and german_07: ~16k (`get_employees` has no location filter)
- temporal_10, temporal_11, temporal_12 and finance_invoices_11: ~12k

**Cost for a full configuration (98 items x 3 runs), USD, list prices:**

| Model | Price in / out per 1M | Context window | Best | Worst | One unfiltered get_invoices (~112k) |
|---|---|---|---|---|---|
| Mistral Small 4 (`mistral-small-2603`) | $0.15 / $0.60 | 256K | $0.34 | $2.48 | fits; 2 in one request (~221k) fit; 3 overflow |
| Mistral Large 4 (`mistral-large-4-0`) | $0.70 / $2.10 | 1M | $1.55 | $11.52 | fits |
| Groq `openai/gpt-oss-120b` | $0.33 / $0.71 | 131,072 | $0.92 | $5.62 | **at risk**: fits with ~15% margin under the Mistral calibration; another tokenizer or a second unfiltered call in the same request overflows |
| Groq `llama-3.3-70b-versatile` | not published ("Contact sales"); old list price $0.59 / $0.79 used | 131,072 | ~$1.27 | ~$9.67 | **at risk**, as gpt-oss-120b |
| OpenAI `gpt-5-mini` (reference only) | $0.25 / $2.00 | 400K (max input 272K) | $1.16 | $4.72 | fits |
| OpenAI `gpt-5-nano` (reference only) | $0.05 / $0.40 | 272K max input | $0.23 | $0.94 | fits |
| OpenAI `gpt-4o-mini` (reference only) | $0.15 / $0.60 | 128K | $0.34 | $2.48 | **at risk**: ~112k of 128k; two calls overflow |
| No-tools baseline on Mistral Small 4 | $0.15 / $0.60 | 256K | $0.05 | $0.05 | n/a |

Reading the table:

- **Cost is not the constraint.** Even the worst case of the most expensive
  configuration is about $12. The planned matrix costs about $3-22 in total:
  Small, Large and gpt-oss on v0.5; v0.2-frozen on Small; and the no-tools
  baseline.
- **Context and rate limits are the risk.** Groq's rate-limit page lists
  gpt-oss-120b at 8K TPM, 30 RPM and 200K TPD, apparently for the free tier.
  Groq's models page lists 250K TPM and 1K RPM for the Developer tier.
  - On an 8K TPM limit, every request above 8k tokens is refused: 10 items
    in the best case and 44 in the worst. The runner records these as
    `request_too_large` (or `rate_limited`), and they count as failures.
  - 200K TPD does not cover even one best-case pass (~0.7M tokens).
  - **A full Groq run needs the Developer tier.** Even then, one worst-case
    request (~114k input over two calls) uses about half of a minute's 250K
    TPM.
  - Tier limits: https://console.groq.com/settings/limits.
- **Provider context-length errors** are recorded as `context_overflow`
  (eval_runner.py). They count as incorrect and are reported in their own
  summary column. `--resume` keeps them as results.
- **Ollama (local, cost 0).** The default context depends on VRAM: 4K below
  24 GiB, 32K for 24-48 GiB and 256K from 48 GiB (docs.ollama.com/context-length).
  - With 4K, the tool schemas plus system prompt (~2.3k) leave almost no room:
    15 best-case and 48 worst-case items exceed 4k.
  - Ollama is reported to truncate over-long prompts silently instead of
    returning an error (secondary source; not on the official page). So an
    overflow would look like a wrong answer, not `context_overflow`.
  - The app uses the OpenAI-compatible endpoint, which cannot send
    `num_ctx` per request, so set it on the server:
    - `OLLAMA_CONTEXT_LENGTH=32768 ollama serve` covers every best-case
      item except temporal_09.
    - 131072 (or `PARAMETER num_ctx 131072` in a Modelfile) covers the
      worst case.
  - Check the CONTEXT column of `ollama ps`. Ollama is not one of the planned
    configurations.

Script: `estimate_cost.py` (session scratchpad, not committed; the method is
described above). Prices and windows come from the provider pages listed
under Sources, as of 2026-12-05.

## Sources

- Mistral models overview and deprecations: https://docs.mistral.ai/getting-started/models/models_overview
- Mistral Large 4 model card: https://docs.mistral.ai/models/mistral-large-4-0
- Mistral Large 4 public preview note (2026-10-06): https://docs.mistral.ai/resources/release-notes/2026-10-06-mistral-large-4-public-preview
- Mistral Large 3 model card: https://docs.mistral.ai/models/mistral-large-3-25-12
- Mistral Small 4 model card: https://docs.mistral.ai/models/mistral-small-4-0-26-03
- Groq tool use: https://console.groq.com/docs/tool-use
- Groq models (status, prices, Developer tier limits): https://console.groq.com/docs/models
- Groq rate limits: https://console.groq.com/docs/rate-limits
- Cloudflare EuroLLM-9B-it: https://developers.cloudflare.com/workers-ai/models/eurollm-9b-it/
- Cloudflare function calling: https://developers.cloudflare.com/workers-ai/features/function-calling/
- HostYourAI EuroLLM-9B-Instruct-2512: https://hostyourai.com/models/utter-project/EuroLLM-9B-Instruct-2512
- Hugging Face EuroLLM-9B-Instruct: https://huggingface.co/utter-project/EuroLLM-9B-Instruct
- Hugging Face utter-project (model list): https://huggingface.co/utter-project
- Mistral Small 4 model card (256K, $0.15 / $0.6): https://docs.mistral.ai/models/mistral-small-4-0-26-03
- Mistral Large 4 model card (1M, $0.7 / $2.1): https://docs.mistral.ai/models/mistral-large-4-0
- OpenAI pricing: https://developers.openai.com/api/docs/pricing
- OpenAI gpt-5-mini (400,000 context, 272,000 max input): https://developers.openai.com/api/docs/models/gpt-5-mini
- Ollama context length: https://docs.ollama.com/context-length
- Ollama silent truncation (secondary): https://particula.tech/blog/ollama-num-ctx-silent-prompt-truncation
