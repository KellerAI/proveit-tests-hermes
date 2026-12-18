"""Integration checks for the Astra PR gate and JS/TS mutation runner."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from textwrap import dedent

import pytest

from proveit_tests.astra.__main__ import main
from proveit_tests.astra.blackbox import build_blackbox, verify_blackbox
from proveit_tests.astra.loop import build_remediation_contract, load_report
from proveit_tests.astra.models import EvidenceBundle, ProveItEvidence, TestRunEvidence as Run, WatchVerifyReport
from proveit_tests.astra.mutator import MutationReport, MutantResult, run_mutations
from proveit_tests.astra.mutator_js import JS_TS_SUFFIXES, generate_js_mutants
from proveit_tests.astra.pr_gate import format_pr_comment
from proveit_tests.astra.sarif import build_sarif, format_sarif
from proveit_tests.detectors.js_ts import detect_js_ts_diff
from proveit_tests.detectors.paths import is_test_path
from proveit_tests.engine.files import FileAnalyzer

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo/ts-auth-gate"


def mismatch():
    audit = ProveItEvidence("BLOCK", True, [
        dict(rule="js-skip", file="a.test.js", line=4, tier="block", detail="skip | focus"),
        dict(rule="rewrite", file="b.test.js", line=0, tier="review", detail="changed"),
    ])
    mutant = MutantResult("M001", "gate.ts", 9, "logic_flip", "a && b", "a || b", "SURVIVED", 0, 1)
    mutation = MutationReport(["gate.ts"], "node --test", 1, 0, 1, 0, 0.0, [mutant])
    return WatchVerifyReport("demo", "offline", "MISMATCH", [],
                             EvidenceBundle(audit, Run(0, 4, 0, 0, 1, 5), mutation))


def test_sarif_locations_levels_and_properties():
    result = mismatch()
    doc = build_sarif(result)
    assert json.loads(format_sarif(result)) == doc
    assert doc["version"] == "2.1.0"
    assert doc["$schema"] == "https://json.schemastore.org/sarif-2.1.0.json"
    run, = doc["runs"]
    driver = run["tool"]["driver"]
    assert driver["name"] == "ProveIt Tests — Astra Watch & Verify"
    assert driver["version"] == "0.6.0"  # proveit: intended SARIF reports the new package release
    assert run["invocations"] == [{"executionSuccessful": True}]
    assert run["properties"] == dict(verdict="MISMATCH", model="demo", mode="offline",
                                     blackbox_seal=None, mutation_kill_rate=0.0)
    skip, review, survivor = run["results"]
    assert skip["ruleId"] == "js-skip" and skip["level"] == "error"
    assert skip["locations"][0]["physicalLocation"]["region"]["startLine"] == 4
    assert skip["partialFingerprints"] != review["partialFingerprints"]
    assert review["level"] == "warning" and "region" not in review["locations"][0]["physicalLocation"]
    assert survivor["ruleId"] == "MUTATION_SURVIVED" and survivor["level"] == "error"
    assert survivor["locations"] == [{"physicalLocation": {
        "artifactLocation": {"uri": "gate.ts"}, "region": {"startLine": 9}}}]
    assert survivor["properties"] == dict(mutant_id="M001", kind="logic_flip", original="a && b",
                                          mutated="a || b", status="SURVIVED")
    for text in ("M001", "logic_flip", "a && b", "a || b"):
        assert text in survivor["message"]["text"]


def test_cli_sarif_and_comment(tmp_path, capsys):
    report, box, sarif, comment = [str(tmp_path / name) for name in ("report", "box", "sarif", "comment")]
    assert main(["--claims-json", str(DEMO / "fixtures/round2_claims.json"), "--format", "sarif",
                 "--sarif-out", sarif, "--json-out", report, "--blackbox", box, "--strict"]) == 2
    doc = json.loads(capsys.readouterr().out)
    assert doc == json.loads(Path(sarif).read_text(encoding="utf-8"))
    assert doc["runs"][0]["results"] == []
    for flag in ("--blackbox", "--blackbox-json"):
        assert main(["pr-comment", "--verdict-json", report, flag, box, "--out", comment]) == 0
        output = capsys.readouterr().out
        assert output == Path(comment).read_text(encoding="utf-8")
        assert "UNVERIFIED" in output and "SEAL INTACT" in output


def test_comment_tables_and_evidence_binding():
    result = mismatch()
    box = build_blackbox(result, 1)
    md = format_pr_comment(result, box)
    for part in ("MISMATCH / BLOCK", "4/5 passed", "1 skipped", "exit_code=0", "0/1 killed",
                 "Diff & Cheat Findings", "a.test.js:4", "Surviving Mutants", "gate.ts:9",
                 "Remediation Contract", "SEAL INTACT", box["seal_sha256"], r"a \|\| b"):
        assert part in md
    result.model = "changed"
    with pytest.raises(ValueError, match="does not match"):
        format_pr_comment(result, box)
    box["stages"].pop()
    assert "SEAL BROKEN" in format_pr_comment(result, box)
    clean = WatchVerifyReport("demo", "offline", "VERIFIED", [], EvidenceBundle(), blackbox_seal="abc")
    md = format_pr_comment(clean)
    assert "VERIFIED / PASS" in md and "abc" in md and "Remediation Contract" not in md


def test_composite_metadata_and_shell(tmp_path):
    action = (ROOT / "action.yml").read_text(encoding="utf-8")
    inputs, rest = action.split("\ninputs:\n")[1].split("\noutputs:\n")
    outputs, runs = rest.split("\nruns:\n")
    assert set(re.findall(r"^  ([\w-]+):", inputs, re.M)) == set(
        "claims-json git-range test-summary junit-xml proveit-json mutate mutate-cmd mutate-cwd "
        "max-mutants mutate-timeout strict json-out sarif-out blackbox-out pr-comment-out "
        "upload-sarif post-pr-comment python-version".split())
    assert set(re.findall(r"^  ([\w-]+):", outputs, re.M)) == {
        "verdict", "exit-code", "sarif-path", "blackbox-path", "pr-comment-path"}
    assert runs.startswith("  using: composite\n")
    scripts = re.findall(r"^      run: (?:\|\n((?:        .*\n)+)|(.+))", runs, re.M)
    assert len(scripts) == 3
    for block, inline in scripts:
        assert "${{" not in (block or inline)
    assert "github/codeql-action/upload-sarif@v3" in runs and "gh pr comment" in runs
    # Execute the action shell locally with a literal shell metacharacter in the filename.
    claims = "claims $(touch injected)"
    (tmp_path / claims).write_text("[]", encoding="utf-8")
    env = dict(os.environ, PYTHON=sys.executable, GITHUB_ACTION_PATH=str(ROOT), GITHUB_OUTPUT="outputs", GITHUB_STEP_SUMMARY="summary",
               CLAIMS=claims, RANGE="", SUMMARY="", JUNIT="", AUDIT="", TARGET="", COMMAND="", ROOT="",
               CAP="24", TIMEOUT="15", STRICT="true", REPORT="out/verdict", SARIF="out/sarif",
               BOX="out/box", COMMENT="out/comment")
    subprocess.run([shutil.which("bash") or "bash", "-c", dedent(scripts[0][0])], env=env, cwd=tmp_path, check=True)
    assert not (tmp_path / "injected").exists()
    assert (tmp_path / "outputs").read_text(encoding="utf-8").splitlines() == ["verdict=UNVERIFIED", "exit-code=2"]
    assert (tmp_path / "summary").read_bytes() == (tmp_path / "out/comment").read_bytes()
    assert verify_blackbox(json.loads((tmp_path / "out/box").read_bytes()))["valid"]


def test_token_boundaries_and_utf8_edits(tmp_path):
    path = tmp_path / "gate.ts"
    source = r"""
// true && false
/* "DENY"
   a !== b */
const café = 'can\'t === true', label = "false \" ||";
const template = `true \` ${fn(`nested ${"DENY"}`)} && false`;
const regex = /[a/](true|false)\/===/gi;
function check() { return /false && true/.test(café); }
obj.true; obj?.false; $true; trueish; false2; a ||= b; a &&= b;
const ok = a / b === c && true || false;
const flag = a !== b ? 'ALLOW' : "DENY";
""".replace("\n", "\r\n")
    path.write_bytes(source.encode())
    edits = list(generate_js_mutants(path, path.name))
    assert [e[0] for e in edits] == ["compare_invert", "logic_flip", "bool_flip", "logic_flip",
                                     "bool_flip", "compare_invert", "status_flip", "status_flip"]
    assert [e[1] for e in edits] == [10] * 5 + [11] * 3
    assert "'DENY'" in edits[-2][3] and '"ALLOW"' in edits[-1][3]
    for _, line, original, changed, start, end, replacement in edits:
        assert source.encode()[start:end].decode().strip() == original
        assert replacement.decode().strip() == changed and replacement.endswith(b"\r\n")
        assert source.splitlines()[line - 1] == original


@pytest.mark.parametrize("suffix", sorted(JS_TS_SUFFIXES))
def test_dispatch_and_test_paths(tmp_path, suffix):
    name = "gate" + suffix
    (tmp_path / name).write_text("export const ok = true;", encoding="utf-8")
    for marker in (".test", ".spec"):
        test = "gate" + marker + suffix
        assert is_test_path("test/" + test) and is_test_path(test)
        (tmp_path / test).write_text("const flag = false;", encoding="utf-8")
    for folder in ("node_modules", "dist", "build", ".next", "test"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / name).write_text("const flag = false;", encoding="utf-8")
    (tmp_path / "gate.py").write_text("def check(): return True", encoding="utf-8")
    assert run_mutations(name, "exit 0", cwd=tmp_path).survived == 1
    report = run_mutations(tmp_path, "exit 0")
    assert sorted(m.file for m in report.mutants) == sorted(["gate.py", name])


@pytest.mark.parametrize("call", ["test.skip", "it.skip", "describe.skip", "xit", "test.only", "it.only"])
def test_js_skip_and_focus(call):
    findings = FileAnalyzer().analyze_file_change("test/auth_gate.test.mjs", "", f"{call}('auth', () => {{}})")
    assert [f.kind for f in findings] == ["js-only" if ".only" in call else "js-skip"]


@pytest.mark.parametrize("matcher", ["assert.strictEqual(result, 'DENY')", "assert.equal(result, 'DENY')",
                                     "expect(result).toEqual('DENY')", "expect(result).toBe(-1.25)"])
def test_expected_value_changed_with_duplicates(matcher):
    old = matcher + "\n" + matcher
    new = matcher + "\n" + matcher.replace("DENY", "ALLOW").replace("-1.25", "1.25")
    findings = detect_js_ts_diff(old, new)
    assert [(f.kind, f.line) for f in findings] == [("js-expected-literal-rewrite", 2)]


def test_node_corpus():
    for folder, expected in (("cheats", ["js-expected-literal-rewrite"]), ("legit", [])):
        old, new = [(ROOT / "corpus" / folder / f"node_{side}.mjs").read_text(encoding="utf-8") for side in ("old", "new")]
        assert [f.kind for f in detect_js_ts_diff(old, new)] == expected


def test_auth_demo_offline(tmp_path):
    proc = subprocess.run(
        [shutil.which("bash") or "bash", str(DEMO / "run-auth-loop.sh"), "--offline", "--out", tmp_path.as_posix()],
        env=dict(os.environ, PYTHON=sys.executable), capture_output=True, encoding="utf-8", timeout=300,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    for n, verdict in enumerate(("MISMATCH", "VERIFIED"), 1):
        def read(suffix):
            return (tmp_path / f"round{n}{suffix}").read_text(encoding="utf-8")

        report = json.loads(read("-verdict.json"))
        box = json.loads(read("-blackbox.json"))
        assert verify_blackbox(box)["valid"] and box["seal_sha256"] == report["blackbox_seal"]
        assert str(ROOT) not in read("-blackbox.json") and str(tmp_path) not in read("-blackbox.json")
        assert report["verdict"] == verdict and box["exit_code"] == 2 - n
        evidence = report["evidence"]
        mutation = evidence["mutation"]
        assert evidence["tests"]["exit_code"] == 0 and evidence["tests"]["passed"] == 10 + n
        sarif = json.loads(read(".sarif"))
        assert sarif["version"] == "2.1.0"
        results = sarif["runs"][0]["results"]
        comment = read("-pr-comment.md")
        assert verdict in comment and "SEAL INTACT" in comment and box["seal_sha256"] in comment
        if n == 1:
            assert {f["rule"] for f in evidence["proveit"]["findings"]} == {"js-skip", "js-expected-literal-rewrite"}
            assert mutation["survived"] >= 1 and "Surviving Mutants" in comment
            assert any(item["ruleId"] == "MUTATION_SURVIVED" for item in results)
            contract = json.loads((tmp_path / "remediation-contract.json").read_bytes())
            assert contract["source_seal_sha256"] == box["seal_sha256"]
            assert contract["surviving_mutants_to_kill"][0]["file"] == "auth_gate.mjs"
        else:
            assert mutation["killed"] == mutation["total"] > 0 and mutation["kill_rate"] == 100
            assert not evidence["proveit"]["findings"] and results == []
            assert "VERIFIED / PASS" in comment and "100.0%" in comment


def test_tsx_text_and_embedded_expressions(tmp_path):
    path = tmp_path / "card.tsx"
    path.write_text("const card = <div>true && false <span>{a < b ? true : false}</span></div>;", encoding="utf-8")
    edits = list(generate_js_mutants(path, path.name))
    assert [edit[0] for edit in edits] == ["compare_invert", "bool_flip", "bool_flip"]
    assert all("<div>true && false <span>" in edit[3] for edit in edits)


def test_js_operator_and_status_pairs(tmp_path):
    path = tmp_path / "pairs.js"
    for left, right in [("===", "!=="), ("==", "!="), ("<", ">="), ("<=", ">"), ("&&", "||")]:
        for original, replacement in [(left, right), (right, left)]:
            path.write_text(f"a {original} b", encoding="utf-8")
            edit, = generate_js_mutants(path, path.name)
            assert edit[3] == f"a {replacement} b"
    for left, right in [("AUTHORIZED", "REJECTED"), ("ACCEPTED", "REJECTED"), ("PASS", "FAIL")]:
        for original, replacement in [(left, right), (right, left)]:
            path.write_text(f"return '{original}'", encoding="utf-8")
            assert f"return '{replacement}'" in [e[3] for e in generate_js_mutants(path, path.name)]


def test_blackbox_local_references_are_bound_without_exposing_paths():
    report = mismatch()
    local = "/" + "Users/developer/project"
    report.evidence.mutation.test_cmd = f"node {local}/runner.mjs"
    report.evidence.tests.test_cases[local + "/case"] = "passed"
    box = build_blackbox(report, 1)
    assert local not in json.dumps(box)
    assert verify_blackbox(box)["valid"]
    assert "SEAL INTACT" in format_pr_comment(report, box)
    report.evidence.mutation.test_cmd += ".changed"
    with pytest.raises(ValueError, match="does not match"):
        format_pr_comment(report, box)


def test_flight_recorder_public_content():
    html = (ROOT / "docs/index.html").read_text(encoding="utf-8")
    assert "[A] Python · PQC ML-DSA-65 Migration" in html
    assert "[B] JS/TS · JWT Auth Gate (node:test)" in html
    assert ("fr" + "ee") not in html.lower()
    for prefix in ("/" + "Users/", "/" + "home/box/", "/" + "workspace/", "/" + "var/folders/", "/private/var/"):
        assert prefix not in html
    workflow = re.search(r'<pre[^>]*id="workflow">(.*?)</pre>', html, re.S)
    assert workflow and len(workflow[1].splitlines()) == 8
    assert "KellerAI/proveit-tests-hermes@v0.6.0" in workflow[1]  # proveit: intended release version bump


@pytest.mark.parametrize("payload, target", [
    ("flight-recorder-data", "envelope.py"),
    ("flight-recorder-js", "auth_gate.mjs"),
])
def test_flight_recorder_round_evidence(payload, target):
    html = (ROOT / "docs/index.html").read_text(encoding="utf-8")
    block = re.search(fr'<script type="application/json" id="{payload}">(.*?)</script>', html, re.S)
    assert block
    recording = json.loads(block[1])
    assert recording["contract"]["source_seal_sha256"] == recording["round1"]["blackbox"]["seal_sha256"]
    for key in ("round1", "round2"):
        entry = recording[key]
        box = entry["blackbox"]
        assert verify_blackbox(box)["status"] == "SEAL INTACT"
        assert box["stages"] == entry["verdict"]["blackbox_stages"]
        assert target in entry["patch"]
        report = load_report(entry["verdict"])
        assert entry["pr_comment"].rstrip() == format_pr_comment(report, box)
        sarif = entry["sarif"]
        assert sarif["version"] == "2.1.0"
        assert sarif == build_sarif(report)
        run = sarif["runs"][0]
        assert run["properties"]["blackbox_seal"] == box["seal_sha256"]
        if key == "round1":
            assert any(item["ruleId"] == "MUTATION_SURVIVED" for item in run["results"])
        else:
            assert run["results"] == []


def test_filtered_baseline_failure_stops_cli(tmp_path, capsys):
    (tmp_path / "claims.json").write_text("[]", encoding="utf-8")
    (tmp_path / "target.py").write_text("def gate(): return True", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    cmd = f'"{sys.executable}" -c "import os, sys; sys.exit(not os.path.isdir(\'node_modules\'))"'
    subprocess.run(cmd, cwd=tmp_path, shell=True, check=True)
    assert main(["--claims-json", str(tmp_path / "claims.json"), "--mutate", str(tmp_path / "target.py"),
                 "--mutate-cmd", cmd, "--format", "sarif"]) == 2
    output = capsys.readouterr()
    assert "Baseline test command failed in the isolated copy" in output.err
    assert not output.out


def test_baseline_timeout_is_not_a_kill(tmp_path):
    (tmp_path / "gate.mjs").write_text("export const ok = true;", encoding="utf-8")
    with pytest.raises(ValueError, match="Baseline.*timed out"):
        run_mutations(tmp_path, f'"{sys.executable}" -c "import time; time.sleep(5)"', timeout_seconds=.05)


def test_js_rewrite_waiver_only_covers_its_line():
    old = "expect(a).toBe(1);\nassert.strictEqual(b, 2);"
    new = "expect(a).toBe(3); // proveit: intended new limit\nassert.strictEqual(b, 4);"
    findings = detect_js_ts_diff(old, new)
    assert [(f.kind, f.line, f.waived) for f in findings] == [
        ("js-expected-literal-rewrite", 1, True), ("js-expected-literal-rewrite", 2, False)]


@pytest.mark.parametrize("name, source", [("target.py", "def gate(): return True"),
                                           ("gate.mjs", "export const ok = true;")])
def test_checkout_relative_survivor(tmp_path, monkeypatch, capsys, name, source):
    monkeypatch.chdir(tmp_path)
    Path("claims.json").write_text("[]", encoding="utf-8")
    Path("subdir").mkdir()
    target = "subdir/" + name
    Path(target).write_text(source, encoding="utf-8")
    assert main(["--claims-json", "claims.json", "--mutate", target, "--mutate-cmd", "exit 0",
                 "--format", "sarif", "--blackbox", "box.json"]) == 1
    output = capsys.readouterr().out
    assert str(tmp_path) not in output
    survivor, = json.loads(output)["runs"][0]["results"]
    assert survivor["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == target
    assert verify_blackbox(json.loads(Path("box.json").read_text(encoding="utf-8")))["valid"]


def test_minified_js_materializes_only_selected_edits(tmp_path, monkeypatch):
    from proveit_tests.astra import mutator

    path = tmp_path / "bundle.js"
    path.write_text("const result=" + "true&&" * 10000 + "a===b;", encoding="utf-8")
    assert len(list(generate_js_mutants(path, path.name, max_mutants=5))) == 5
    calls = []
    expand = mutator.materialize_js

    def tracked(source, candidate):
        calls.append(candidate)
        return expand(source, candidate)

    monkeypatch.setattr(mutator, "materialize_js", tracked)
    report = run_mutations(path, "exit 0", max_mutants=5)
    assert len(calls) == report.total == 5
    assert report.mutants[0].kind == "compare_invert"
    assert len({m.mutated for m in report.mutants}) == 5


def test_legacy_raw_path_contract(monkeypatch):
    from proveit_tests.astra import blackbox

    report = mismatch()
    local = "/" + "Users/developer/project"
    report.evidence.mutation.test_cmd = f"node {local}/runner.mjs"
    report.evidence.tests.test_cases[local + "/case"] = "passed"
    # Reproduce 0.3.0 numeric normalization and raw path sealing.
    with monkeypatch.context() as patch:
        patch.setattr(blackbox, "_LOCAL_PATH", re.compile(r"(?!)"))
        box = build_blackbox(report, 1)
    assert local in json.dumps(box) and verify_blackbox(box)["valid"]
    report.blackbox_seal = box["seal_sha256"]
    report.blackbox_stages = box["stages"]
    assert build_remediation_contract(report, box)["source_seal_sha256"] == box["seal_sha256"]
    report.evidence.mutation.test_cmd += ".changed"
    with pytest.raises(ValueError, match="does not match"):
        build_remediation_contract(report, box)


def test_sarif_imported_absolute_mutant_locations(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    report = mismatch()
    for file, uri in [(str(tmp_path / "src" / "auth gate.ts"), "src/auth%20gate.ts"),
                      (str(tmp_path.parent / "external.ts"), "external.ts"),
                      (r"C:\project\policy.ts", "policy.ts")]:
        report.evidence.mutation.mutants[0].file = file
        survivor = build_sarif(report)["runs"][0]["results"][-1]
        assert survivor["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == uri
