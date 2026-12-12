---
description: Build one capstone phase from the guide, module by module, and stop at its exit gate
argument-hint: <phase number, e.g. 5>
---

Build Phase $ARGUMENTS of the Northstar capstone.

1. **Read the inputs.**
   - `docs/CAPSTONE_GUIDE.md`: the section "Phase $ARGUMENTS", including every step, its tag, its Claude Code prompts and its exit gate.
   - The design input for this phase, if any:
     - Phase 5: `docs/guardrails_observability.md`, and use the `fde-guardrails-observability` skill in **starter build** mode (it is in `.claude/skills/`).
     - Phase 6: `docs/harness_design.md` (tool list, triggers, acceptance tests).
     - Phase 7: the trace spec in `docs/guardrails_observability.md`.
   - `eval/answer_key.yaml` whenever the phase tests against it.
2. **Check what already exists** for this phase. Never rebuild a finished, tested module. Say what is done and what is left.
3. **Show a numbered build plan**: one item per [Claude Code] step, in the guide's order, naming the files each item creates or changes and the tests that prove it. List the [You] and [Claude chat] steps separately at the end as "Your steps". Then **wait for my OK**.
4. **After my OK, build the items in order without pausing between them.** After each item: run its tests with pytest, show a one-line pass/fail summary, and commit with the message "Phase $ARGUMENTS, step X.Y: <what>". If a test still fails after two fixes, stop and ask me.
5. **Where the design doc and the guide disagree**, follow the design doc's rule ids and names, and list each conflict in the final summary.
6. **Stop at the exit gate.** Run the exit-gate check, show the result, list the [You] steps still open for me, and suggest one entry for `DECISIONS.md` per design choice you made. Do not start the next phase.

Never change anything in `client_data/`, never put a business rule in a prompt, and never push to GitHub without asking.
