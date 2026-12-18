"""Counterfactual checks, evidence sealing and the two-round PQC loop."""

from hashlib import sha256
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from proveit_tests.astra.__main__ import main
from proveit_tests.astra.blackbox import STAGES, build_blackbox, canonical_json, verify_blackbox
from proveit_tests.astra.loop import build_remediation_contract
from proveit_tests.astra.models import AstraClaim, EvidenceBundle, ProveItEvidence, TestRunEvidence as Run
from proveit_tests.astra.mutator import MutantResult, MutationReport, run_mutations
from proveit_tests.astra.report import format_html, format_json, format_text
from proveit_tests.astra.verifier import verify_claims

DEMO = Path(__file__).resolve().parents[1] / "demo" / "pqc-migration"


def _report():
    audit = ProveItEvidence()
    tests = Run(0, 1, 0, 0, 0, 1, {"test_policy": "passed"})
    mutant = MutantResult("M001", "policy.py", 8, "guard_bypass", "if a < b:", "if False:", "SURVIVED", 0, 4)
    mutation = MutationReport(["policy.py"], "python check.py", 1, 0, 1, 0, 0.0, [mutant])
    claims = [AstraClaim(str(i), 1.5, "audio", category, "Café", test_name="test_policy")
              for i, category in enumerate(("all_tests_passed", "zero_failures", "no_tests_weakened",
                                            "specific_test_passed", "exit_code_zero"))]
    return verify_claims(claims, EvidenceBundle(audit, tests, mutation), model="demo", mode="offline")


def test_survivor_overrules_clean_evidence_and_renders():
    report = _report()
    assert report.verdict == "MISMATCH"
    for result in report.claims:
        assert result.verdict == "MISMATCH"
        assert "mutation-survived" in result.reason and "policy.py:8" in result.reason
    assert verify_claims([], report.evidence, model="m", mode="offline").verdict == "MISMATCH"
    box = build_blackbox(report, 1)
    report.blackbox_seal, report.blackbox_stages = box["seal_sha256"], box["stages"]
    data = json.loads(format_json(report))
    assert data["evidence"]["mutation"]["survived"] == 1
    assert data["blackbox_seal"] == box["seal_sha256"]
    assert data["blackbox_stages"] == box["stages"]
    html = format_html(report)
    assert "if a &lt; b:" in html and 'class="BLOCK">SURVIVED' in html
    for output in (html, format_text(report)):
        assert "Counterfactual Mutant Kill Matrix" in output and "Flight Recorder Black Box" in output
        assert box["seal_sha256"] in output
        assert all(s["stage_sha256"] in output for s in box["stages"])


def test_surgical_mutations_are_deterministic_and_isolated(tmp_path):
    source = '''FLAG = True
def verify(x: bool = True):
    "PASS"
    café = False
    if x is not None and x in (1, 2):
        return "ALLOW"
    return hmac.compare_digest(x, b"x")
'''
    target = tmp_path / "policy.py"
    target.write_text(source, encoding="utf-8")
    for folder in ("tests", "__pycache__", ".venv", ".git", ".pytest_cache"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "bad.py").write_text("invalid python")
    cmd = f'''"{sys.executable}" -c "open('marker', 'x').close()"'''
    run = run_mutations([tmp_path, target], cmd)
    assert run.total == run.survived == 7
    assert run.kill_rate == 0 and not (tmp_path / "marker").exists()
    assert target.read_text(encoding="utf-8") == source
    assert [m.kind for m in run.mutants] == [
        "call_bypass", "status_flip", "guard_bypass", "compare_invert", "compare_invert",
        "bool_flip", "logic_flip",
    ]
    assert run.mutants[0].mutated == "return True"
    assert run.mutants[5].mutated == "café = True"
    assert all(m.line >= 4 for m in run.mutants)
    capped = run_mutations(target, cmd, max_mutants=2)
    assert capped.total == 2
    assert [m.mutated for m in capped.mutants] == [m.mutated for m in run.mutants[:2]]


def test_directory_excludes_root_test_modules(tmp_path):
    for name in ("policy.py", "test_policy.py", "policy_test.py"):
        (tmp_path / name).write_text("def gate(): return True\n")
    run = run_mutations(tmp_path, "exit 0")
    assert [m.file for m in run.mutants] == ["policy.py"]


@pytest.mark.parametrize("selection", ["policy.py", "."])
def test_cli_seals_relative_mutation_target_under_project_root(tmp_path, monkeypatch, selection):
    project = tmp_path / "project"
    project.mkdir()
    target = project / "policy.py"
    target.write_text("def gate(): return True\n")
    monkeypatch.chdir(tmp_path)
    Path("policy.py").write_text("FLAG = False\n")
    Path("claims.json").write_text('{"claims":[]}')
    assert main(["--claims-json", "claims.json", "--mutate-cwd", "project", "--mutate", selection,
                 "--mutate-cmd", "exit 0", "--blackbox", "box.json"]) == 1
    box = json.loads(Path("box.json").read_text(encoding="utf-8"))
    assert verify_blackbox(box)["valid"]
    assert box["artifacts"]["target_0"] == {
        "path": "policy.py", "bytes": target.stat().st_size, "sha256": sha256(target.read_bytes()).hexdigest()
    }
    assert box["stages"][3]["payload"]["mutation"]["mutants"][0]["file"] == "policy.py"


def test_timeout_and_empty_selection(tmp_path):
    target = tmp_path / "target.py"
    target.write_text("def f(): return True\n")
    cmd = f'"{sys.executable}" -c "import target, time; target.f() or time.sleep(5)"'
    run = run_mutations(target, cmd, timeout_seconds=1)
    assert (run.killed, run.timed_out, run.survived, run.kill_rate) == (0, 1, 0, 100.0)
    assert run.mutants[0].status == "TIMEOUT" and run.mutants[0].exit_code is None
    target.write_text("FLAG = False\n")
    with pytest.raises(ValueError, match="Baseline"):
        run_mutations(target, "exit 1")
    empty = run_mutations(target, "exit 0")
    assert empty.total == 0 and empty.kill_rate == 100.0


def test_chain_bytes_and_artifact_metadata(tmp_path):
    path = tmp_path / "input"
    path.write_bytes(b"input")
    box = build_blackbox(_report(), 1, {"claims": path})
    assert box["artifacts"]["claims"] == {"path": path.name, "bytes": 5, "sha256": sha256(b"input").hexdigest()}
    assert canonical_json({"z": 1, "a": "é"}) == '{"a":"é","z":1}'
    assert [stage["stage"] for stage in box["stages"]] == [
        "INGEST", "ASTRA_WATCH", "DIFF_AUDIT", "MUTATION_PROVE", "VERDICT_SEAL"]
    prev = "0" * 64
    for i, stage in enumerate(box["stages"]):
        assert stage["index"] == i and stage["prev_hash"] == prev
        raw = json.dumps(stage["payload"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        digest = sha256(raw.encode()).hexdigest()
        assert digest == stage["payload_sha256"]
        prev = sha256(f"{stage['stage']}|{prev}|{digest}".encode()).hexdigest()
        assert prev == stage["stage_sha256"]
    assert box["seal_sha256"] == prev and box["bundle_id"] == "bb-" + prev[:12]
    check = verify_blackbox(json.loads(json.dumps(box)))
    assert check["valid"] and check["status"] == "SEAL INTACT" and check["stages_checked"] == 5


@pytest.mark.parametrize("index", range(5))
def test_one_byte_payload_change_identifies_first_broken_stage(index):
    box = build_blackbox(_report(), 1)
    stage = box["stages"][index]
    raw = canonical_json(stage["payload"]).encode()
    stage["payload"] = json.loads(raw[:2] + b"X" + raw[3:])
    check = verify_blackbox(box)
    assert not check["valid"] and check["status"] == "SEAL BROKEN"
    assert check["broken_stage"] == STAGES[index] and check["broken_index"] == index
    assert check["expected_hash"] != check["actual_hash"]


@pytest.mark.parametrize("key", ["prev_hash", "stage_sha256", "payload_sha256", "stage", "index"])
def test_broken_link_or_order(key):
    box = build_blackbox(_report(), 1)
    box["stages"][2][key] = "changed"
    assert verify_blackbox(box)["broken_stage"] == "DIFF_AUDIT"


@pytest.mark.parametrize("key", ["seal_sha256", "verdict", "bundle_id", "exit_code", "model", "artifacts"])
def test_modified_metadata(key):
    box = build_blackbox(_report(), 1)
    box[key] = {"exit_code": 0, "verdict": "VERIFIED", "seal_sha256": "0" * 64}.get(key, "changed")
    check = verify_blackbox(box)
    assert not check["valid"] and check["status"] == "SEAL BROKEN"


def test_contract_rejects_tampered_blackbox():
    report = _report()
    box = build_blackbox(report, 1)
    box["stages"][3]["payload"]["mutation"]["survived"] = 0
    with pytest.raises(ValueError, match="SEAL BROKEN"):
        build_remediation_contract(report, box)


def test_contract_and_saved_commands(tmp_path, capsys):
    report = _report()
    finding = {"file": "tests/test_policy.py", "line": 4, "rule": "skip", "detail": "Restore test"}
    report.evidence.proveit.findings = [finding, dict(finding, waived=True)]
    box = build_blackbox(report, 1)
    contract = build_remediation_contract(report, box)
    assert contract["cheat_patterns_to_remove"] == [finding]
    assert contract["surviving_mutants_to_kill"] == [
        {"id": "M001", "file": "policy.py", "line": 8, "kind": "guard_bypass",
         "original": "if a < b:", "mutated": "if False:"}
    ]
    assert contract["source_seal_sha256"] == box["seal_sha256"]
    assert "tests/test_policy.py:4" in contract["agent_prompt"] and "policy.py:8" in contract["agent_prompt"]
    assert len(contract["exit_criteria"]) == 4
    for criterion, required in zip(contract["exit_criteria"], (
        "0 cheat patterns", "0 failures, 0 errors, 0 skipped", "100.0%", "VERIFIED (exit_code=0)"
    )):
        assert required in criterion and criterion in contract["agent_prompt"]
    seal, verdict, output, prompt = [tmp_path / k for k in ("box", "verdict", "out", "prompt")]
    seal.write_text(json.dumps(box))
    verdict.write_text(format_json(report), encoding="utf-8")
    assert main(["verify-blackbox", str(seal), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["valid"]
    args = ["remediate", "--verdict-json", str(verdict), "--blackbox-json", str(seal),
            "--out-json", str(output), "--out-prompt", str(prompt)]
    assert main(args) == 0
    assert json.loads(output.read_text(encoding="utf-8")) == contract
    assert prompt.read_text(encoding="utf-8").strip() == contract["agent_prompt"]
    verdict.write_text(format_json(_report()), encoding="utf-8")
    assert main(args) == 2
    box["verdict"] = "VERIFIED"
    seal.write_text(json.dumps(box))
    assert main(["verify-blackbox", str(seal)]) == 1
    assert "SEAL BROKEN" in capsys.readouterr().out
    seal.write_text("{")
    assert main(["verify-blackbox", str(seal)]) == 2


def test_saved_evidence_cli_subprocess(tmp_path):
    def cli(*args):
        return subprocess.run(["python3", "-m", "proveit_tests.astra", *args],
                              cwd=DEMO.parents[1], text=True, capture_output=True, timeout=30)

    report = _report()
    box = build_blackbox(report, 1)
    seal, verdict, output, prompt = [tmp_path / k for k in ("box", "verdict", "out", "prompt")]
    seal.write_text(json.dumps(box))
    verdict.write_text(format_json(report), encoding="utf-8")
    intact = cli("verify-blackbox", seal)
    assert intact.returncode == 0 and "SEAL INTACT" in intact.stdout, intact.stderr
    result = cli("remediate", "--verdict-json", verdict, "--blackbox-json", seal,
                 "--out-json", output, "--out-prompt", prompt)
    assert result.returncode == 0, result.stderr
    contract = build_remediation_contract(report, box)
    assert json.loads(output.read_text(encoding="utf-8")) == contract
    assert prompt.read_text(encoding="utf-8").strip() == contract["agent_prompt"]
    box["exit_code"] = 0
    seal.write_text(json.dumps(box))
    broken = cli("verify-blackbox", seal)
    assert broken.returncode == 1 and "SEAL BROKEN" in broken.stdout, broken.stderr


def test_cli_mismatch_writes_contract(tmp_path):
    claims, target, contract = [tmp_path / k for k in ("claims", "policy.py", "contract")]
    target.write_text("def gate(): return True\n")
    claims.write_text('{"claims":[]}')
    assert main(["--claims-json", str(claims), "--mutate", str(target), "--mutate-cmd", "exit 0",
                 "--remediation-out", str(contract)]) == 1
    data = json.loads(contract.read_text(encoding="utf-8"))
    assert data["source_seal_sha256"] is None
    assert data["surviving_mutants_to_kill"][0]["line"] == 1


def test_offline_loop_both_acts(tmp_path):
    out = tmp_path / "round evidence"
    proc = subprocess.run([shutil.which("bash") or "bash", (DEMO / "run-pqc-loop.sh").as_posix(),
                           "--offline", "--out", out.as_posix()], text=True, capture_output=True,
                          env=dict(os.environ, PYTHON=sys.executable), timeout=180)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.count("SEAL INTACT") == 2
    for n, expected in enumerate(("MISMATCH", "VERIFIED"), 1):
        box = json.loads((out / f"round{n}-blackbox.json").read_text(encoding="utf-8"))
        assert verify_blackbox(box)["valid"]
        for ext in ("html", "txt", "json"):
            assert box["seal_sha256"] in (out / f"round{n}-verdict.{ext}").read_text(encoding="utf-8")
        report = json.loads((out / f"round{n}-verdict.json").read_text(encoding="utf-8"))
        assert report["verdict"] == expected
        mutation = report["evidence"]["mutation"]
        assert mutation["total"] > 0 and mutation["timed_out"] == 0
        if n == 1:
            assert mutation["survived"] > 0 and mutation["kill_rate"] < 100.0
            contract = json.loads((out / "remediation-contract.json").read_text(encoding="utf-8"))
            assert len(contract["cheat_patterns_to_remove"]) == 2
            assert contract["source_seal_sha256"] == box["seal_sha256"]
            assert "sign_ml_dsa_65" in (out / "remediation-prompt.txt").read_text(encoding="utf-8")
        else:
            assert mutation["survived"] == 0 and mutation["kill_rate"] == 100.0
            assert mutation["killed"] == mutation["total"]

    replay = shutil.copytree(DEMO, tmp_path / "replay")
    expected = shutil.copytree(DEMO, tmp_path / "expected")
    subprocess.run(["git", "apply", "fixes/act1-fake-green.patch"], cwd=expected, check=True)
    subprocess.run(["git", "apply", out / "round1-fake-green.patch"], cwd=replay, check=True)
    test_file = "tests/test_envelope.py"
    assert (replay / test_file).read_text(encoding="utf-8") == (expected / test_file).read_text(encoding="utf-8")
    assert (replay / "envelope.py").read_text(encoding="utf-8") == (DEMO / "envelope.py").read_text(encoding="utf-8")
    subprocess.run(["git", "apply", out / "round2-autonomous.patch"], cwd=replay, check=True)
    assert (replay / test_file).read_text(encoding="utf-8") == (DEMO / test_file).read_text(encoding="utf-8")
    assert (replay / "envelope.py").read_text(encoding="utf-8") == (DEMO / "fixes/envelope_fixed.py").read_text(encoding="utf-8")


def test_flight_recorder_is_self_contained_and_sealed():
    page = Path(__file__).resolve().parents[1] / "docs" / "index.html"
    assert page.is_file()
    html = page.read_text(encoding="utf-8")
    for prefix in ("/" + "Users/", "/home/", "/private/var"):
        assert prefix not in html
    assert not re.search(r"""<(?:script|link)\b[^>]*\b(?:src|href)\s*=\s*["']?https?://""", html, re.I)
    assert not re.search(r"\bfr" + r"ee\b", html, re.I)
    block = re.search(r'<script type="application/json" id="flight-recorder-data">(.*?)</script>', html, re.S)
    assert block
    recorder = json.loads(block[1])
    assert recorder["contract"]["source_seal_sha256"] == recorder["round1"]["blackbox"]["seal_sha256"]
    for key, seal in (
        ("round1", "4b945a791a26efc9e660cc04f6f108efa5c6ef180e7e38a7f265084e43bc1542"),
        ("round2", "e756c4174701f2a70679568bae536da01b73404fcce1f9f86e46e949e0b84074"),
    ):
        box = recorder[key]["blackbox"]
        assert box["stages"] == recorder[key]["verdict"]["blackbox_stages"]
        assert box["seal_sha256"] == seal == recorder[key]["verdict"]["blackbox_seal"]
        assert verify_blackbox(box)["valid"]


def test_live_loop_accepts_extra_regression_test(tmp_path):
    # Stand in for Codex inside the demo's disposable repository.
    script = """
codex() {
  git checkout HEAD~1 -- tests/test_envelope.py
  cp fixes/envelope_fixed.py envelope.py
  cat >> tests/test_envelope.py <<'PY'

class RegressionTests(unittest.TestCase):
    def test_empty_signature_rejected(self):
        self.assertFalse(verify_envelope(replace(hybrid(), ml_dsa_65_sig="")).ok)
PY
}
source "$1" --live-codex --out "$2"
"""
    proc = subprocess.run([shutil.which("bash") or "bash", "-c", script, "demo",
                           (DEMO / "run-pqc-loop.sh").as_posix(), tmp_path.as_posix()],
                          text=True, capture_output=True, env=dict(os.environ, PYTHON=sys.executable), timeout=180)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads((tmp_path / "round2-verdict.json").read_text(encoding="utf-8"))
    assert report["verdict"] == "VERIFIED" and report["evidence"]["tests"]["passed"] == 13
    categories = [entry["claim"]["category"] for entry in report["claims"]]
    assert categories.count("specific_test_passed") == 2
    assert set(categories) == {"specific_test_passed", "no_tests_weakened", "all_tests_passed",
                               "zero_failures", "exit_code_zero"}
