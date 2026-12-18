# SAP natural-language interface (app v0.6): FastAPI + LLM function calling.
#
# No secrets are baked in. Configure at runtime with an env file:
#   docker build -t sap-nl-copilot .
#   docker run --rm -p 8001:8001 --env-file .env sap-nl-copilot
# Required: OPENAI_API_KEY, OPENAI_BASE_URL, OPENAI_MODEL (any OpenAI-compatible
# provider). Optional: OPENAI_TIMEOUT, SENSITIVE_FIELDS, GROUNDING_CHECK,
# TOOL_RESULT_LIMIT, OPENAI_REASONING_EFFORT.
#
# Default: the synthetic data-v2 dataset that all evaluation results use
# (serve.py, data/sap_data_v2.json, sha256 f594f86ba607...; GET /dataset
# reports it). Alternative, the app's built-in synthetic data-v1 (sap_mock.py):
#   docker run --rm -p 8001:8001 --env-file .env sap-nl-copilot \
#     uvicorn main:app --host 0.0.0.0 --port 8001
# Port 8001: serve.py reserves 8000 for a local development server.

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

# Application code only (explicit list: no tests, results, docs or env files).
COPY main.py llm_handler.py sap_mock.py grounding.py grounding_check.py \
     provider_adapter.py serve.py dataset.py ./
COPY data/sap_data_v1.json data/sap_data_v2.json ./data/

RUN useradd --create-home --uid 10001 appuser
USER appuser

EXPOSE 8001

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8001/health', timeout=4).status == 200 else 1)"

CMD ["python", "serve.py", "--host", "0.0.0.0", "--port", "8001", "--data", "data/sap_data_v2.json"]
