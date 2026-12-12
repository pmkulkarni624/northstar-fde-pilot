"""Run every guardrail test and print a pass/fail table.

    python guardrails/run_tests.py            # all tests, exits 1 on any failure
    python guardrails/run_tests.py -v         # also print the messages for blocked cases

A rule is done only when both its must-block and its must-allow tests pass
(coverage check at the end). The same file runs on every change to a rule, the map or the blueprint.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guard  # noqa: E402

HERE = Path(__file__).resolve().parent
ALL_RULES = [f"GR-{i:02d}" for i in range(0, 35)]


def run_rule_test(t: dict) -> tuple[bool, dict, str]:
    with guard.with_overrides(t.get("overrides")):
        d = guard.validate_action(t["tool"], t.get("args"), dict(t.get("ctx") or {}))
    got = sorted(d["rule_ids"])
    if t["expect"] == "allow":
        ok = d["allowed"] and not got
        why = "" if ok else f"expected allow, guard raised {got}"
    else:
        want = sorted(t["rules"])
        ok = (not d["allowed"]) and got == want
        why = "" if ok else f"expected exactly {want}, got {got}"
    return ok, d, why


def run_glossary_test(t: dict) -> tuple[bool, str]:
    out = guard.resolve_terms(t["text"], t.get("evidence") or [])
    got = {fam: (r["concept"] if r["status"] == "RESOLVED" else "ASK") for fam, r in out.items()}
    ok = got == t["expect"]
    return ok, "" if ok else f"expected {t['expect']}, got {got}"


def glossary_label_check() -> list[str]:
    """Every concept needs a label and a definition. A label shared inside one family is an
    intended ambiguity (it must resolve to ASK without record state; GT-02, GT-07 prove it)."""
    from rdflib.namespace import SKOS
    g = guard.load()["base"]
    problems = []
    for c in g.subjects(guard.RDF.type, SKOS.Concept):
        name = str(c).split("#")[1]
        if g.value(c, SKOS.prefLabel) is None:
            problems.append(f"concept {name} has no prefLabel")
        if g.value(c, SKOS.definition) is None:
            problems.append(f"concept {name} has no definition")
    return problems


def main(argv: list[str]) -> int:
    verbose = "-v" in argv
    spec = yaml.safe_load((HERE / "tests.yaml").read_text())
    print(f"guard versions: {guard.versions()}\n")
    fails = 0
    test_fails = 0
    cover: dict[str, set[str]] = {r: set() for r in ALL_RULES}
    print(f"{'test':<26}{'rule':<8}{'expect':<7}{'result':<6}detail")
    print("-" * 100)
    for t in spec["rule_tests"]:
        ok, d, why = run_rule_test(t)
        fails += not ok
        test_fails += not ok
        if ok:
            cover[t["rule"]].add(t["expect"])
        print(f"{t['id']:<26}{t['rule']:<8}{t['expect']:<7}{'PASS' if ok else 'FAIL':<6}{why}")
        if verbose and d["messages"]:
            for m in d["messages"]:
                print(f"{'':<47}{m}")
    print("\nDictionary (glossary) tests")
    print("-" * 100)
    for t in spec["glossary_tests"]:
        ok, why = run_glossary_test(t)
        fails += not ok
        test_fails += not ok
        print(f"{t['id']:<26}{'':<8}{'':<7}{'PASS' if ok else 'FAIL':<6}{why or t['source']}")
    for p in glossary_label_check():
        fails += 1
        print(f"{'GT-labels':<26}{'':<8}{'':<7}{'FAIL':<6}{p}")

    print("\nRule coverage (each rule needs a passing block AND a passing allow test)")
    print("-" * 100)
    for r in ALL_RULES:
        have = cover[r]
        status = "OK" if have == {"block", "allow"} else "MISSING " + ",".join(sorted({"block", "allow"} - have))
        fails += status != "OK"
        print(f"{r:<8}{'block' if 'block' in have else '-':<7}{'allow' if 'allow' in have else '-':<7}{status}")
    n = len(spec["rule_tests"]) + len(spec["glossary_tests"])
    print(f"\n{n - test_fails}/{n} tests passed; rules with both a block and an allow test: "
          f"{sum(cover[r] == {'block', 'allow'} for r in ALL_RULES)}/{len(ALL_RULES)}; {fails} problem(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
