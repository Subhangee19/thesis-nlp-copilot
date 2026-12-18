"""
main.py

FastAPI application exposing the AI-powered Natural Language Interface for
(mock) SAP data — the backend prototype for the master's thesis.

Endpoints:
    GET  /            -> basic service info
    GET  /health       -> health check
    POST /query        -> accepts a plain-English question, runs it through
                           the OpenAI function-calling pipeline in
                           llm_handler.py, and returns a natural-language
                           answer (plus an optional trace of which mock SAP
                           data was fetched, for demo/thesis purposes).

Run locally with:
    uvicorn main:app --reload
"""

from __future__ import annotations

import logging
import os

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

# Load .env before importing llm_handler, so any setting read at import time
# sees the .env values (llm_handler also reads them lazily as a safeguard).
load_dotenv()

import llm_handler  # noqa: E402

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("main")

app = FastAPI(
    title="Voltara Renewables — SAP Natural Language Interface",
    description=(
        "Prototype backend for a master's thesis: an AI-powered natural "
        "language interface over mock SAP data (HR, Finance, Procurement) "
        "for a fictitious renewable energy company."
    ),
    version=llm_handler.APP_VERSION,
)

# Permissive CORS for local prototype use (e.g. a React/Streamlit frontend
# running on a different port). Tighten this before any real deployment.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class QueryRequest(BaseModel):
    question: str = Field(
        ...,
        min_length=1,
        description="A plain-English question about SAP data, e.g. 'Which invoices from Wind Development are overdue?'",
        examples=["How much did we spend on turbine equipment this year?"],
    )


class ToolCallTrace(BaseModel):
    tool: str
    arguments: str
    result: object
    latency_ms: int | None = Field(default=None, description="Tool execution time (v0.6).")


class TokenUsage(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class LLMCall(BaseModel):
    call: int
    purpose: str = Field(description="tool_round, final_after_max_rounds or grounding_repair.")
    latency_ms: int
    usage: TokenUsage | None = None
    tool_calls: int
    finish_reason: str | None = None


class QueryResponse(BaseModel):
    question: str
    answer: str
    tool_calls: list[ToolCallTrace]
    model: str = Field(description="Model that produced the answer, as reported by the provider.")
    latency_ms: int = Field(description="Total time for the LLM + tool loop, in milliseconds.")
    usage: TokenUsage | None = Field(
        default=None, description="Token usage summed over all LLM calls, if the provider reports it."
    )
    rounds: int = Field(default=0, description="Number of tool rounds (v0.6).")
    llm_calls: list[LLMCall] = Field(default_factory=list, description="Per LLM call (v0.6).")
    grounding_warnings: list[str] = Field(
        default_factory=list,
        description="Numbers in the answer that no tool result supports, after the check (v0.6).")
    repair_used: bool = Field(default=False, description="Whether the one repair call was made (v0.6).")
    grounding: dict = Field(default_factory=dict, description="Details of the grounding check (v0.6).")
    app_version: str | None = None


@app.get("/")
def root():
    return {
        "service": "Voltara Renewables SAP NLI - Prototype Backend",
        "status": "running",
        "docs": "/docs",
    }


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/query", response_model=QueryResponse)
def query(request: QueryRequest):
    """Accept a plain-English question, resolve it via OpenAI function
    calling against mock SAP data, and return a natural-language answer."""
    if not os.getenv("OPENAI_API_KEY"):
        raise HTTPException(
            status_code=500,
            detail="OPENAI_API_KEY is not configured on the server. Set it in your .env file.",
        )

    try:
        result = llm_handler.answer_question(request.question)
    except llm_handler.LLMError as exc:
        logger.warning("LLM provider error for query %r: %s", request.question, exc.__cause__ or exc)
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except Exception as exc:
        logger.exception("Failed to process query: %s", request.question)
        raise HTTPException(
            status_code=500, detail="Internal error while processing the query. See server logs."
        ) from exc

    return QueryResponse(
        question=request.question,
        answer=result["answer"],
        tool_calls=result["tool_calls"],
        model=result["model"],
        latency_ms=result["latency_ms"],
        usage=result["usage"],
        rounds=result.get("rounds", 0),
        llm_calls=result.get("llm_calls", []),
        grounding_warnings=result.get("grounding_warnings", []),
        repair_used=result.get("repair_used", False),
        grounding=result.get("grounding", {}),
        app_version=result.get("app_version"),
    )
