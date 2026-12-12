"""Guard eval: replay the labelled cases and report four counts, never one accuracy figure.

    python guardrails/eval_guard.py            # the knowledge-graph guard (shapes.ttl)
    python guardrails/eval_guard.py --python   # the runtime guard, northstar_pilot/guard.py
    (exit 1 if any never-event case was missed)

Counts (docs/guardrails_observability.md §5a):
  correct blocks   a bad action the guard stopped, with the expected rule ids
  correct allows   a good action the guard let through
  MISSED BLOCKS    a bad action the guard let through (a never-event leaked). Gate: zero.
  false blocks     a good action the guard stopped. Proposed limit: 5% of allow cases (Q37).
  wrong rule       stopped, but not by the expected rule ids (reported, not a leak)
Each count is shown per rule and per never-event, with guard latency P50/P95.

Cases are the labelled tests in tests.yaml. Whole-ticket replays and the ~60 mutations
arrive with the Phase 7 evaluation; this is the pilot-grade starter set.
"""
from __future__ import annotations

import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guard  # noqa: E402

HERE = Path(__file__).resolve().parent

# Never-event for each rule (docs/guardrails_observability.md §5 coverage line).
NEVER_EVENT = {}
for lo, hi, ne in [(1, 3, "NE-1"), (4, 4, "NE-2"), (5, 8, "NE-3"), (9, 15, "NE-4"), (16, 22, "NE-5"),
                   (23, 24, "NE-6"), (25, 26, "NE-7"), (27, 27, "NE-8"), (28, 30, "NE-9"), (31, 31, "NE-10")]:
    for i in range(lo, hi + 1):
        NEVER_EVENT[f"GR-{i:02d}"] = ne
NEVER_EVENT["GR-00"] = "closed world"
for i in (32, 33, 34):
    NEVER_EVENT[f"GR-{i:02d}"] = "policy line"

MISSED_GATE = 0
FALSE_BLOCK_LIMIT = 0.05


def classify(t: dict, d: dict) -> str:
    if t["expect"] == "block":
        if d["allowed"]:
            return "missed_block"
        return "correct_block" if sorted(d["rule_ids"]) == sorted(t["rules"]) else "wrong_rule"
    return "correct_allow" if d["allowed"] else "false_block"


def _runtime_runner():
    """Replay through northstar_pilot.guard on a throw-away copy of the data."""
    import tempfile
    sys.path.insert(0, str(HERE.parent))
    from northstar_pilot import data
    from tests._guard_cases import run_case
    con = data.connect(_load(data, Path(tempfile.mkdtemp()) / "eval.db"))
    return lambda t: run_case(con, t)


def _load(data, path):
    data.load_all(path)
    return path


def main() -> int:
    use_python = "--python" in sys.argv[1:]
    run = _runtime_runner() if use_python else None
    spec = yaml.safe_load((HERE / "tests.yaml").read_text())
    per_rule: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    per_ne: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    total: dict[str, int] = defaultdict(int)
    lat: list[float] = []
    missed: list[str] = []
    for t in spec["rule_tests"]:
        if run:
            t0 = time.perf_counter()
            d = run(t)
            d["latency_ms"] = (time.perf_counter() - t0) * 1000
        else:
            with guard.with_overrides(t.get("overrides")):
                d = guard.validate_action(t["tool"], t.get("args"), dict(t.get("ctx") or {}))
        lat.append(d["latency_ms"])
        k = classify(t, d)
        total[k] += 1
        per_rule[t["rule"]][k] += 1
        per_ne[NEVER_EVENT[t["rule"]]][k] += 1
        if k == "missed_block":
            missed.append(t["id"])
    kinds = ["correct_block", "correct_allow", "missed_block", "false_block", "wrong_rule"]

    def row(label: str, c: dict[str, int]) -> str:
        return f"{label:<14}" + "".join(f"{c.get(k, 0):>15}" for k in kinds)

    print(f"guard: {'runtime (northstar_pilot/guard.py)' if use_python else 'knowledge graph (shapes.ttl)'}; versions: {guard.versions()}\n")
    print(f"{'':<14}" + "".join(f"{k:>15}" for k in kinds))
    print("-" * 89)
    print(row("TOTAL", total))
    print("\nPer never-event")
    for ne in sorted(per_ne):
        print(row(ne, per_ne[ne]))
    print("\nPer rule")
    for r in sorted(per_rule):
        print(row(r, per_rule[r]))
    allows = total["correct_allow"] + total["false_block"]
    fb_rate = total["false_block"] / allows if allows else 0.0
    q = statistics.quantiles(lat, n=100) if len(lat) > 1 else [lat[0]] * 99
    print(f"\nlatency ms: P50 {statistics.median(lat):.0f}  P95 {q[94]:.0f}  (target P95 <= 300)")
    print(f"missed blocks: {total['missed_block']} (gate {MISSED_GATE})   "
          f"false blocks: {total['false_block']}/{allows} = {fb_rate:.1%} (limit {FALSE_BLOCK_LIMIT:.0%})   "
          f"wrong rule: {total['wrong_rule']}")
    if missed:
        print("MISSED:", ", ".join(missed))
    ok = total["missed_block"] <= MISSED_GATE and fb_rate <= FALSE_BLOCK_LIMIT and total["wrong_rule"] == 0
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
