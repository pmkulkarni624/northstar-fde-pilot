"""One thin model client for the whole pilot (D3).

Only two jobs use a model: reading (classify fallback) and writing (draft).
Neither makes a decision. Both model names live on the single MODELS line.
No key means ``available()`` is False and callers use their non-model path.
"""

from __future__ import annotations

import contextlib
import contextvars
import os

from dotenv import load_dotenv

from . import trace

load_dotenv()  # once, at startup, before anything reads the environment; a variable already set wins

MODELS = {"classify": "claude-haiku-5-5", "draft": "claude-sonnet-5-5"}  # defaults; .env can override
_ENV = {"classify": "CLASSIFIER_MODEL", "draft": "DRAFT_MODEL"}
# USD per million tokens (input, output), prompts under 100K. Checked 2026-11-03 price list.
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.00, 10.00), "claude-opus-5-5": (4.00, 20.00)}


class LLMError(Exception):
    """The model call failed or returned something unusable."""

    def __init__(self, code: str, message: str, retryable: bool = True):
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable

    def as_error(self) -> dict:
        return {"ok": False, "code": self.code, "message": self.message, "retryable": self.retryable}


def model_name(job: str) -> str:
    return os.environ.get(_ENV[job]) or MODELS[job]


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """Cost of one call, or None when the model has no price here (never guessed as zero)."""
    if model not in PRICES:
        return None
    inp, out = PRICES[model]
    return round((input_tokens * inp + output_tokens * out) / 1_000_000, 8)


_OFFLINE = contextvars.ContextVar("llm_offline", default=False)


@contextlib.contextmanager
def offline():
    """No model calls inside this block, in this thread only. The key is not touched."""
    token = _OFFLINE.set(True)
    try:
        yield
    finally:
        _OFFLINE.reset(token)


def available() -> bool:
    return not _OFFLINE.get() and bool(os.environ.get("ANTHROPIC_API_KEY"))


def complete(job: str, system: str, user: str, max_tokens: int = 2048) -> str:
    """Call the model for ``job``. ``user`` may hold untrusted text; ``system`` never does.

    Each call is a ``chat <model>`` span with tokens and cost. The prompt itself is not recorded.
    """
    if not available():
        raise LLMError("NO_API_KEY", "ANTHROPIC_API_KEY is not set", retryable=False)
    model = model_name(job)
    params = {"model": model, "max_tokens": max_tokens, "system": system,
              "messages": [{"role": "user", "content": user}]}
    if model in PRICES:                          # these models think by default; keep it short
        params["output_config"] = {"effort": "low"}
    tr = trace.current()
    with (tr.span(f"chat {model}", job=job, model=model) if tr else contextlib.nullcontext(trace.Span())) as sp:
        try:
            import anthropic

            resp = anthropic.Anthropic().messages.create(**params)
        except Exception as e:  # network, auth, rate limit
            raise LLMError("MODEL_UNAVAILABLE", f"model call failed: {type(e).__name__}", retryable=True) from e
        usage = resp.usage
        sp.update({"model": model, "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
                   "cost_usd": cost_usd(model, usage.input_tokens, usage.output_tokens),
                   "stop_reason": resp.stop_reason})
        if resp.stop_reason == "refusal":
            raise LLMError("MODEL_REFUSED", "the model declined the request", retryable=False)
        if resp.stop_reason == "max_tokens":
            raise LLMError("MODEL_TRUNCATED", "the model reply was cut off", retryable=True)
        return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
