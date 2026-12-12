"""One thin model client for the whole pilot (D3).

Only two jobs use a model: reading (classify fallback) and writing (draft).
Neither makes a decision. Both model names live on the single MODELS line.
No key means ``available()`` is False and callers use their non-model path.
"""

from __future__ import annotations

import os
from pathlib import Path

from .data import ROOT

MODELS = {"classify": "claude-haiku-5-5", "draft": "claude-sonnet-5-5"}  # change models here only


class LLMError(Exception):
    """The model call failed or returned something unusable."""

    def __init__(self, code: str, message: str, retryable: bool = True):
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable

    def as_error(self) -> dict:
        return {"ok": False, "code": self.code, "message": self.message, "retryable": self.retryable}


def load_env(path: Path | None = None) -> None:
    """Read KEY=VALUE lines from .env into os.environ (never overrides a set variable)."""
    path = path or ROOT / ".env"
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def model_name(job: str) -> str:
    return os.environ.get(f"NORTHSTAR_MODEL_{job.upper()}", MODELS[job])


def available() -> bool:
    load_env()
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def complete(job: str, system: str, user: str, max_tokens: int = 400) -> str:
    """Call the model for ``job``. ``user`` may hold untrusted text; ``system`` never does."""
    if not available():
        raise LLMError("NO_API_KEY", "ANTHROPIC_API_KEY is not set", retryable=False)
    try:
        import anthropic

        client = anthropic.Anthropic()
        resp = client.messages.create(
            model=model_name(job), max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": user}],
        )
        return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    except LLMError:
        raise
    except Exception as e:  # network, auth, rate limit
        raise LLMError("MODEL_UNAVAILABLE", f"model call failed: {type(e).__name__}", retryable=True) from e
