"""Tests never call a live model, even when .env holds a key."""
import os

# Set to empty, not removed: load_dotenv() never overrides a variable that already exists,
# so no later call (app.py, eval/run_eval.py) can put the real key back.
os.environ["ANTHROPIC_API_KEY"] = ""
