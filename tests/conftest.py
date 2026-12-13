"""Tests never call a live model, even when .env holds a key."""
import os

from northstar_pilot import llm  # noqa: F401  (loads .env now, so the removal below sticks)

os.environ.pop("ANTHROPIC_API_KEY", None)
