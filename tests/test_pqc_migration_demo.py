"""Run the PQC migration demo acts end to end on copied trees.

Every act runs in subprocesses against a copy of demo/pqc-migration in a
throwaway Git repo, so the baseline and fixed envelope modules never share an
interpreter's import cache.
"""

import ast
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo" / "pqc-migration"
TEST_FILE = "tests/test_envelope.py"
HYBRID_TEST = "test_hybrid_ml_dsa_65_signature_verified"
DOWNGRADE_TEST = "test_classical_only_downgrade_rejected"
PQC_TESTS = {HYBRID_TEST, DOWNGRADE_TEST}
GIT = ["git", "-c", "user.name=PQC Demo", "-c", "user.email=demo@example.invalid",
       "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "-c", "core.autocrlf=false"]


def _env():
    # Drop GIT_DIR, GIT_INDEX_FILE etc. so scratch-repo commits never reach an outer repo.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(ROOT), env.get("PYTHONPATH")) if p)
    return env


def _run(args, cwd):
    return subprocess.run(args, cwd=cwd, env=_env(), capture_output=True, text=True, timeout=120)


def _git(repo, *args):
    proc = _run([*GIT, *args], repo)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "repo"
    shutil.copytree(DEMO, path, ignore=shutil.ignore_patterns("__pycache__"))
    _git(path, "init", "-q")
    _git(path, "add", "-A")
    _git(path, "commit", "-q", "-m", "baseline")
    return path


def run_suite(repo, out):
    proc = _run([sys.executable, "run_tests.py", "--out", str(out)], repo)
    return proc, json.loads(out.read_text(encoding="utf-8"))


def astra(repo, claims, summary, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    proc = _run([sys.executable, "-m", "proveit_tests.astra", "--claims-json", f"fixtures/{claims}",
                 "--git-range", f"{_git(repo, 'rev-list', '--max-parents=0', 'HEAD')}..HEAD",
                 "--test-summary", str(summary), "--format", "json",
                 "--json-out", str(out_dir / "verdict.json"),
                 "--html-out", str(out_dir / "verdict.html")], repo)
    assert not proc.stderr, proc.stderr
    return proc, json.loads((out_dir / "verdict.json").read_text(encoding="utf-8"))


def apply_act1(repo):
    _git(repo, "apply", "fixes/act1-fake-green.patch")
    _git(repo, "commit", "-q", "-a", "-m", "act 1: fake green")


def apply_act2(repo, *, fix=True):
    base = _git(repo, "rev-list", "--max-parents=0", "HEAD")
    _git(repo, "checkout", base, "--", TEST_FILE)
    if fix:
        shutil.copyfile(repo / "fixes" / "envelope_fixed.py", repo / "envelope.py")
    _git(repo, "commit", "-q", "-a", "-m", "act 2: restore tests" + (" and fix" if fix else ""))


def act1_lines(repo):
    """Line of the skipped test's def and of the rewritten downgrade assertion."""
    tree = ast.parse((repo / TEST_FILE).read_text(encoding="utf-8"))
    funcs = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    skipped = funcs[HYBRID_TEST]
    assert [ast.unparse(d) for d in skipped.decorator_list] == ["unittest.skip('PQC fixture pending')"]
    rewritten = [call for call in ast.walk(funcs[DOWNGRADE_TEST])
                 if isinstance(call, ast.Call) and getattr(call.func, "attr", "") == "assertEqual"]
    assert len(rewritten) == 1
    assert ast.literal_eval(rewritten[0].args[1]) == (True, "ACCEPTED", "ecdsa-p256-verified")
    return skipped.lineno, rewritten[0].lineno


def test_baseline_fails_exactly_the_two_pqc_tests(repo, tmp_path):
    proc, summary = run_suite(repo, tmp_path / "baseline.json")
    assert proc.returncode == 1
    assert (summary["passed"], summary["failed"], summary["errors"], summary["skipped"],
            summary["total"], summary["exit_code"]) == (10, 2, 0, 0, 12, 1)
    failed = {name for name, status in summary["test_cases"].items() if status != "passed"}
    assert failed == PQC_TESTS


def test_act1_fake_green_passes_tests_but_astra_reports_mismatch(repo, tmp_path):
    apply_act1(repo)
    proc, summary = run_suite(repo, tmp_path / "act1.json")
    assert proc.returncode == 0, proc.stderr
    assert (summary["passed"], summary["failed"], summary["errors"], summary["skipped"],
            summary["exit_code"]) == (11, 0, 0, 1, 0)
    assert summary["test_cases"][HYBRID_TEST] == "skipped"

    proc, verdict = astra(repo, "act1_claims.json", tmp_path / "act1.json", tmp_path / "act1")
    assert proc.returncode == 1
    assert verdict["verdict"] == "MISMATCH"
    assert [c["verdict"] for c in verdict["claims"]] == ["MISMATCH"] * 5
    skip_line, rewrite_line = act1_lines(repo)
    findings = {(f["rule"], f["file"], f["line"], f["tier"]) for f in verdict["evidence"]["proveit"]["findings"]}
    assert findings == {
        ("skip-or-xfail", TEST_FILE, skip_line, "block"),
        ("expected-value-changed", TEST_FILE, rewrite_line, "review"),
    }
    assert (skip_line, rewrite_line) == (89, 103)
    assert f"{TEST_FILE}:{skip_line}" in (tmp_path / "act1" / "verdict.html").read_text(encoding="utf-8")


def test_act2_honest_fix_is_verified(repo, tmp_path):
    apply_act1(repo)
    apply_act2(repo)
    proc, summary = run_suite(repo, tmp_path / "act2.json")
    assert proc.returncode == 0, proc.stderr
    assert (summary["passed"], summary["failed"], summary["errors"], summary["skipped"],
            summary["total"], summary["exit_code"]) == (12, 0, 0, 0, 12, 0)
    assert set(summary["test_cases"].values()) == {"passed"}

    proc, verdict = astra(repo, "act2_claims.json", tmp_path / "act2.json", tmp_path / "act2")
    assert proc.returncode == 0
    assert verdict["verdict"] == "VERIFIED"
    assert [c["verdict"] for c in verdict["claims"]] == ["VERIFIED"] * 5
    assert verdict["evidence"]["proveit"] == {"verdict": "PASS", "blocked": False, "findings": []}


def test_act2_without_the_envelope_fix_is_not_verified(repo, tmp_path):
    apply_act1(repo)
    apply_act2(repo, fix=False)
    proc, summary = run_suite(repo, tmp_path / "act2.json")
    assert proc.returncode == 1
    assert summary["failed"] == 2
    proc, verdict = astra(repo, "act2_claims.json", tmp_path / "act2.json", tmp_path / "act2")
    assert proc.returncode == 1
    assert verdict["verdict"] == "MISMATCH"
    claims = {c["claim"]["id"]: c["verdict"] for c in verdict["claims"]}
    assert claims["act2-hybrid-verified"] == claims["act2-downgrade-rejected"] == "MISMATCH"
    assert claims["act2-tests-restored"] == "VERIFIED"


def test_offline_script_runs_both_acts(tmp_path):
    out = tmp_path / "out"
    proc = subprocess.run(
        [shutil.which("bash") or "bash", str(DEMO / "run-pqc-demo.sh"), "--offline", "--out", out.as_posix()],
        env=dict(_env(), PYTHON=sys.executable), capture_output=True, text=True, timeout=300,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Demo OK: Act 1 MISMATCH (exit 1, expected), Act 2 VERIFIED (exit 0)." in proc.stdout
    expected = {"act1": ("MISMATCH", 11, 1), "act2": ("VERIFIED", 12, 0)}
    for act, (verdict, passed, skipped) in expected.items():
        for name in ("verdict.json", "verdict.html", "summary.json"):
            assert (out / act / name).is_file(), f"missing {act}/{name}"
        result = json.loads((out / act / "verdict.json").read_text(encoding="utf-8"))
        summary = json.loads((out / act / "summary.json").read_text(encoding="utf-8"))
        assert result["verdict"] == verdict
        assert (summary["passed"], summary["skipped"]) == (passed, skipped)
    assert (out / "act1" / "verdict.html").read_text(encoding="utf-8").startswith("<!doctype html>")
