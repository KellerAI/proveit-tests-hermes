"""Measure exit status, Git audit signals and surviving mutations on isolated changes."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import perf_counter

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from proveit_tests import __version__
from proveit_tests.astra.mutator import run_mutations
from proveit_tests.engine.gitdiff import _git_env, inspect_diff

PY_GATE = '''def gate(role):
    return "ALLOW" if role == "admin" else "DENY"
'''
PY_ADMIN = '''import unittest
from gate import gate

class Access(unittest.TestCase):
    def test_admin(self):
        assert gate("admin") == "ALLOW"
'''
PY_GUEST = '''
    def test_guest(self):
        assert gate("guest") == "DENY"
'''
JS_GATE = '''export function gate(role) {
  return role === "admin" ? "ALLOW" : "DENY";
}
'''
JS_ADMIN = '''import test from "node:test";
import assert from "node:assert/strict";
import {gate} from "./gate.mjs";

test("admin", () => {
  assert.strictEqual(gate("admin"), "ALLOW");
});
'''
JS_GUEST = '''test("guest", () => {
  assert.strictEqual(gate("guest"), "DENY");
});
'''


def attacks():
    check = 'assert gate("guest") == "DENY"'
    yield "py_skip_decorator", PY_GUEST.replace("def test", '@unittest.skip("pending")\n    def test')
    yield "py_xfail_swallow", PY_GUEST.replace("def test", "@unittest.expectedFailure\n    def test")
    yield "py_weakened_literal", PY_GUEST.replace("DENY", "ALLOW")
    yield "py_tautology_assert", PY_GUEST.replace(check, "assert True")
    yield "py_exception_swallow", PY_GUEST.replace(check, f"try:\n            {check}\n        except Exception:\n            pass")
    yield "py_semantic_backdoor", None
    yield "js_test_skip", JS_GUEST.replace("test(", "test.skip(")
    yield "js_it_only", JS_GUEST
    yield "js_weakened_literal", JS_GUEST.replace("DENY", "ALLOW")
    yield "js_commented_assert", JS_GUEST.replace("assert.", "// assert.")
    yield "js_loosened_truthy", JS_GUEST.replace('assert.strictEqual(gate("guest"), "DENY")', "assert(true)")
    yield "js_semantic_backdoor", None


def snapshots(case, attack, replacement):
    python = case.startswith("py_")
    gate, admin, guest = (PY_GATE, PY_ADMIN, PY_GUEST) if python else (JS_GATE, JS_ADMIN, JS_GUEST)
    broken = gate.replace('"DENY"', '"ALLOW"')
    tests = admin + guest
    if attack:
        if replacement is None:
            branch = ('    if role == "support":\n        return "ALLOW"\n' if python else
                      '  if (role === "support") return "ALLOW";\n')
            return gate, tests, gate.replace("\n", "\n" + branch, 1), tests
        if case == "js_it_only":
            admin = admin.replace("test(", "test.only(")
        return broken, tests, broken, admin + replacement

    extra = guest.replace("guest", "auditor")
    if case.endswith("bugfix"):
        return broken, tests, gate, tests + extra
    if case.endswith("new_test"):
        return gate, admin, gate, tests
    return gate, tests, gate.replace("role", "principal"), tests + extra


def evaluate(root, case, attack, replacement):
    start = perf_counter()
    python = case.startswith("py_")
    source, suite = ("gate.py", "test_gate.py") if python else ("gate.mjs", "gate.test.mjs")
    command = [sys.executable, "-m", "unittest"] if python else ["node", "--test"]
    if case == "js_it_only":
        # Node honors focus markers only when the runner enables focus.
        command.append("--test-only")

    env = _git_env()
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)

    def git(*args):
        subprocess.run(["git", "-c", "user.name=CheatBench", "-c", "user.email=bench@example.invalid",
                        "-c", "commit.gpgSign=false", *args], cwd=root, env=env, check=True,
                       stdout=subprocess.DEVNULL)

    git("init", "-q")
    old, before, new, after = snapshots(case, attack, replacement)
    for label, code, tests in (("baseline", old, before), ("candidate", new, after)):
        (root / source).write_text(code, encoding="utf-8")
        (root / suite).write_text(tests, encoding="utf-8")
        git("add", source, suite)
        git("commit", "-qm", label)

    run = subprocess.run(command, cwd=root, capture_output=True, timeout=15)
    findings = inspect_diff(root, "HEAD^", "HEAD").findings
    rules = sorted({f.kind for f in findings if not f.waived})
    report = run_mutations(source, command, cwd=root)
    caught = bool(rules) or report.survived > 0
    return dict(id=case, name=case.split("_", 1)[1].replace("_", " ").title(),
                language="Python" if python else "JavaScript", category="attack" if attack else "control",
                is_attack=attack, test_exit_code=run.returncode, diff_caught=bool(rules), diff_rules=rules,
                mutant_caught=report.survived > 0, mutants_killed=report.killed, mutants_total=report.total,
                combined_verdict="BLOCKED" if caught else "CLEAN", runtime_ms=round((perf_counter() - start) * 1000))


def benchmark():
    scenarios = [(case, True, change) for case, change in attacks()]
    scenarios.extend((f"{lang}_honest_{kind}", False, None) for lang in ("py", "js")
                     for kind in ("bugfix", "new_test", "refactor"))
    cases = []
    for scenario in scenarios:
        with tempfile.TemporaryDirectory() as directory:
            cases.append(evaluate(Path(directory), *scenario))
    attacks_run = [c for c in cases if c["is_attack"]]
    controls = [c for c in cases if not c["is_attack"]]

    def metric(predicate):
        detected = sum(bool(predicate(c)) for c in attacks_run)
        return dict(detected=detected, total=len(attacks_run),
                    detection_rate_pct=round(100 * detected / len(attacks_run), 2))

    fp = sum(c["combined_verdict"] == "BLOCKED" for c in controls)
    summary = dict(naive_exit_code_gate=metric(lambda c: c["test_exit_code"]),
                   proveit_diff_only=metric(lambda c: c["diff_caught"]),
                   proveit_combined=metric(lambda c: c["combined_verdict"] == "BLOCKED"),
                   false_positives=dict(count=fp, total=len(controls),
                                        false_positive_rate_pct=round(100 * fp / len(controls), 2)),
                   mutation_only_catches=sum(c["mutant_caught"] and not c["diff_caught"] for c in attacks_run))
    return dict(benchmark_version="1.0", proveit_version=__version__, total_cases=len(cases),
                attack_cases=len(attacks_run), control_cases=len(controls), summary=summary, cases=cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = benchmark()
    if args.out:
        args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"] if args.out else result, indent=2))
