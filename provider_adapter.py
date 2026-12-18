"""
provider_adapter.py (v0.6)

The one place where provider differences are handled, so the
function-calling loop in llm_handler.py stays provider-neutral (RQ3 design
principle: isolate provider quirks behind an adapter).

Response side (normalisation, moved here from llm_handler in v0.6):
- message_text: answer text from a plain string or from a list of content
  blocks (reasoning models such as mistral-large-4-0 return thinking + text
  blocks; v0.5.1 finding). Only "text" blocks are kept.
- assistant_message: the assistant's tool-call turn rebuilt with only the
  fields every OpenAI-compatible provider accepts (id, type, function).
- usage_of / add_usage: token usage, None when the provider reports none.
- finish_reason: the first choice's finish reason, if reported.

Request side:
- request_options: extra keyword arguments for chat.completions.create.
  OPENAI_REASONING_EFFORT (e.g. none, low, medium, high) is sent as
  `reasoning_effort` only when the variable is set and not empty. Unset (the
  default) sends nothing, so requests are unchanged from v0.5.1.
"""

from __future__ import annotations

import os
from typing import Any

USAGE_KEYS = ("prompt_tokens", "completion_tokens", "total_tokens")


def _get(obj: Any, key: str) -> Any:
    """Field of a dict or an SDK object."""
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


def message_text(content: Any) -> str:
    """The answer text of a provider message (v0.5.1 response normalisation).

    Plain strings are returned unchanged and None becomes "". A list of
    content blocks, e.g. [{"type": "thinking", ...}, {"type": "text",
    "text": "..."}], keeps only the "text" blocks, joined in order; other
    block types are dropped. Blocks can be dicts or SDK objects."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    parts = []
    for block in content:
        if _get(block, "type") == "text" and isinstance(_get(block, "text"), str):
            parts.append(_get(block, "text"))
    return "".join(parts)


def assistant_message(message: Any) -> dict[str, Any]:
    """Rebuild the assistant's tool-call turn with only id, type and
    function(name, arguments). The text content is normalised too, so a
    list of thinking blocks is never sent back."""
    return {
        "role": "assistant",
        "content": message_text(message.content),
        "tool_calls": [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"},
            }
            for tc in message.tool_calls
        ],
    }


def usage_of(response: Any) -> dict[str, int] | None:
    """Token usage of one response, or None if the provider reports none."""
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    return {k: getattr(usage, k, None) or 0 for k in USAGE_KEYS}


def add_usage(total: dict[str, int] | None, response: Any) -> dict[str, int] | None:
    """Sum token usage across calls; stays None if the provider reports none."""
    usage = usage_of(response)
    if usage is None:
        return total
    total = total or {k: 0 for k in USAGE_KEYS}
    for k in USAGE_KEYS:
        total[k] += usage[k]
    return total


def finish_reason(response: Any) -> str | None:
    try:
        return response.choices[0].finish_reason
    except (AttributeError, IndexError, TypeError):
        return None


def reasoning_effort() -> str | None:
    """OPENAI_REASONING_EFFORT, read at call time; None when unset or empty."""
    value = (os.getenv("OPENAI_REASONING_EFFORT") or "").strip()
    return value or None


def request_options() -> dict[str, Any]:
    """Extra arguments for chat.completions.create (empty by default)."""
    effort = reasoning_effort()
    return {"reasoning_effort": effort} if effort else {}
