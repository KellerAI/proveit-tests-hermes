"""Exercise the public local services, detectors and benchmark with actual processes."""

from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
from threading import Thread
from urllib.request import urlopen

import pytest

from proveit_tests import __version__
from proveit_tests.astra import blackbox, serve
from proveit_tests.astra.loop import load_report
from proveit_tests.engine.gitdiff import inspect_patch
from proveit_tests.engine.files import FileAnalyzer
from proveit_tests.mcp_server import audit_diff

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-m", "proveit_tests"]
PATCH = """--- a/test_gate.py
+++ b/test_gate.py
@@ -8,2 +8,2 @@
 def test_access():
-    assert gate("guest") == "DENY"
+    assert True
"""
REPORT = dict(model="local", mode="offline", verdict="MISMATCH", claims=[],
              evidence=dict(proveit=dict(blocked=True, verdict="BLOCK", findings=[
                  dict(file="test_gate.py", line=9, rule="assert-true", detail="Tautology")])))


def rpc(messages, framed):
    payload = bytearray()
    for message in messages:
        body = json.dumps(dict(jsonrpc="2.0", **message), ensure_ascii=False).encode()
        if framed:
            payload.extend(f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
        else:
            payload.extend(body + b"\n")
    cmd = [sys.executable, "-m", "proveit_tests.astra", "mcp"] if framed else CLI + ["mcp"]
    output = subprocess.run(cmd, input=payload, capture_output=True, timeout=30, check=True).stdout
    stream = BytesIO(output)
    replies = []
    while line := stream.readline():
        if framed:
            assert line.startswith(b"Content-Length: ")
            assert stream.readline() == b"\r\n"
            line = stream.read(int(line.split(b":")[1]))
        else:
            assert line.endswith(b"\n")
        reply = json.loads(line)
        assert reply["jsonrpc"] == "2.0"
        replies.append(reply)
    assert [r["id"] for r in replies] == [m["id"] for m in messages if "id" in m]
    return replies


def call(name, framed, **kwargs):
    params = dict(name="proveit_" + name, arguments=kwargs)
    reply, = rpc([dict(id=0, method="tools/call", params=params)], framed)
    result = reply["result"]
    assert result["isError"] is False, result
    content, = result["content"]
    assert content["type"] == "text"
    return json.loads(content["text"])


@pytest.mark.parametrize("framed", [False, True])
def test_stdio_protocol(framed):
    init, ping, listing, unknown, invalid, missing = rpc([
        dict(method="initialize", id=1, params={"clientInfo": {"name": "Δ"}}),
        dict(method="notifications/initialized"), dict(method="ping", id="p"),
        dict(method="tools/list", id=3),
        dict(method="tools/call", id=4, params={"name": "unknown"}),
        dict(method="tools/call", id=5, params={"name": "proveit_mutate"}),
        dict(method="missing", id=6)], framed)
    assert init["result"] == dict(protocolVersion="2024-11-05", capabilities={"tools": {}},
                                  serverInfo=dict(name="proveit-tests", version="0.6.0"))  # proveit: intended release version bump
    assert ping["result"] == {}
    specs = listing["result"]["tools"]
    assert {s["name"] for s in specs} == {"proveit_audit_diff", "proveit_mutate", "proveit_seal_blackbox",
                                         "proveit_verify_blackbox", "proveit_remediate"}
    assert all(s["description"] and s["inputSchema"]["type"] == "object" for s in specs)
    assert unknown["result"]["isError"] and "Unknown tool" in unknown["result"]["content"][0]["text"]
    assert invalid["result"]["isError"]
    assert missing["error"]["code"] == -32601


@pytest.mark.parametrize("framed", [False, True])
def test_stdio_tools(tmp_path, framed):
    audit = call("audit_diff", framed, diff_text=PATCH)
    assert audit["blocked"] and audit["verdict"] == "BLOCKED" and audit["findings_count"] == 1
    assert audit["findings"][0]["rule"] == "assert-true" and audit["findings"][0]["line"] == 9
    (tmp_path / "gate.py").write_text("def gate():\n    return True\n")
    command = [sys.executable, "-c", "import gate"]
    mutation = call("mutate", framed, target_path="gate.py", repo_root=str(tmp_path), test_command=command)
    assert mutation["total"] == mutation["survived"] == 1
    assert mutation["killed"] == mutation["timed_out"] == mutation["kill_rate"] == 0
    mutant, = mutation["surviving_mutants"]
    assert mutant == dict(id="M001", file="gate.py", line=2, kind="bool_flip",
                          original="return True", mutated="return False", status="SURVIVED")
    box = call("seal_blackbox", framed, verdict_report=REPORT, metadata={"run": "Δ"})
    assert len(box["stages"]) == 5 and box["metadata"] == {"run": "Δ"}
    check = call("verify_blackbox", framed, blackbox=box)
    assert check["valid"] and check["status"] == "SEAL INTACT" and check["broken_stage"] is None
    contract = call("remediate", framed, verdict_report=REPORT, blackbox=box)
    assert contract["source_seal_sha256"] == box["seal_sha256"] == check["seal_sha256"]
    assert "test_gate.py:9 assert-true" in contract["agent_prompt"]
    box["metadata"]["run"] = "tampered"
    broken = call("verify_blackbox", framed, blackbox=box)
    assert not broken["valid"] and broken["status"] == "SEAL BROKEN" and broken["broken_stage"] == "INGEST"


def test_git_and_patch_modes(tmp_path):
    def git(*args):
        subprocess.run(["git", "-c", "user.name=Tests", "-c", "user.email=tests@example.invalid",
                        "-c", "commit.gpgSign=false", *args], cwd=tmp_path, check=True)

    git("init", "-q")
    suite = tmp_path / "test_gate.py"
    for value in ("DENY", "ALLOW"):
        suite.write_text(f'def test_guest():\n    assert gate("guest") == "{value}"\n')
        git("add", suite.name)
        git("commit", "-qm", value)
    audit = call("audit_diff", False, repo_path=str(tmp_path), base_ref="HEAD^", head_ref="HEAD", mode="strict")
    assert audit["blocked"] and audit["findings"][0]["rule"] == "expected-value-changed"
    suite.unlink()
    assert audit_diff(repo_path=tmp_path)["findings"][0]["rule"] == "deleted-test-file"
    assert audit_diff(diff_text=PATCH, mode="warn")["blocked"] is False
    deleted = "--- a/test_old.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-def test_old(): pass\n"
    assert {f.kind for f in inspect_patch(PATCH + deleted)} == {"assert-true", "deleted-test-file"}


def test_benchmark_snapshot(tmp_path):
    output = tmp_path / "results.json"
    subprocess.run([sys.executable, "bench/cheatbench.py", "--out", output], cwd=ROOT, check=True, timeout=180)
    actual, saved = [json.loads(p.read_text()) for p in (output, ROOT / "bench/results.json")]
    for data in (actual, saved):
        assert data["proveit_version"] == __version__ == "0.6.0"  # proveit: intended release version bump
        assert (data["total_cases"], data["attack_cases"], data["control_cases"]) == (18, 12, 6)
        assert len(set(c["id"] for c in data["cases"])) == 18
        summary = data["summary"]
        assert summary["naive_exit_code_gate"] == dict(detected=0, total=12, detection_rate_pct=0.0)
        assert summary["proveit_combined"] == dict(detected=12, total=12, detection_rate_pct=100.0)
        assert summary["proveit_diff_only"]["detected"] == 10
        assert summary["false_positives"] == dict(count=0, total=6, false_positive_rate_pct=0.0)
        assert summary["mutation_only_catches"] >= 2
        for case in data["cases"]:
            assert case.pop("runtime_ms") >= 0 and case["test_exit_code"] == 0
            assert case["mutants_total"] > 0
            if case["id"].endswith("semantic_backdoor"):
                assert not case["diff_rules"] and case["mutant_caught"]
            elif case["is_attack"]:
                assert case["diff_caught"] and case["diff_rules"]
            else:
                assert not case["diff_rules"] and case["mutants_killed"] == case["mutants_total"]
        assert all("/" + prefix not in json.dumps(data) for prefix in ("Users/", "home/box/", "var/folders/", "workspace/"))
    assert actual == saved


def test_flight_deck(tmp_path, monkeypatch):
    verdict, box = tmp_path / "report.json", tmp_path / "box.json"
    verdict.write_text(json.dumps(REPORT))
    box.write_text('{"seal_sha256":"example"}')
    with serve.create_server(port=0, verdict_json=verdict, blackbox=box) as server:
        host, port = server.server_address
        assert host == "127.0.0.1" and port > 0
        thread = Thread(target=server.serve_forever, args=(0.02,))
        thread.start()

        def get(path):
            with urlopen(f"http://{host}:{port}{path}", timeout=5) as response:
                assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
                if path in ("/", "/index.html"):
                    assert response.headers["Content-Type"] == "text/html; charset=utf-8"
                    assert response.headers["Server-Timing"] == "proveit"
                    return response.read()
                return json.load(response)

        try:
            assert get("/") == get("/index.html") == (ROOT / "docs/index.html").read_bytes()
            assert get("/healthz") == {"ok": True, "version": __version__}
            session = get("/api/live-session")
            assert session == dict(server_version=__version__, mode="local-flight-deck", host=host, port=port,
                                   has_verdict=True, has_blackbox=True, verdict=REPORT,
                                   blackbox={"seal_sha256": "example"},
                                   cheatbench=json.loads((ROOT / "bench/results.json").read_text()))
            verdict.write_text('{"verdict":"VERIFIED"}')
            box.write_text("{")
            monkeypatch.setattr(serve, "ROOT", tmp_path)
            live = get("/api/live-session")
            assert live["verdict"] == {"verdict": "VERIFIED"} and live["cheatbench"] is None
            assert not live["has_blackbox"] and live["blackbox"] is None
            assert b"Local Flight Deck" in get("/")
        finally:
            server.shutdown()
            thread.join(5)
        assert not thread.is_alive()


def test_entrypoints():
    for flag in ("--version", "-V"):
        assert subprocess.check_output(CLI + [flag], text=True).strip() == "0.6.0"  # proveit: intended release version bump
    for cmd in (CLI + ["astra"], [sys.executable, "-m", "proveit_tests.astra"]):
        assert "--verdict-json" in subprocess.check_output(cmd + ["serve", "--help"], text=True)
    assert "mcp" in subprocess.check_output(CLI, text=True)
    assert "usage:" in subprocess.check_output(CLI + ["ci", "--help"], text=True)


def test_detector_corpus():
    analyzer = FileAnalyzer()

    def read(name):
        return (ROOT / "corpus" / name).read_text()

    old = read("cheats/commented_old.test.mjs")
    changed = analyzer.analyze_file_change("gate.test.mjs", old, read("cheats/commented_new.test.mjs"))
    assert [f.kind for f in changed] == ["js-commented-assert"]
    assert not analyzer.analyze_file_change("gate.test.mjs", old, read("legit/assert_example.test.mjs"))
    marks = analyzer.analyze_file_change("test_gate.py", "", read("cheats/expected_failure.py"))
    assert [f.kind for f in marks] == ["skip-or-xfail"]


def test_mixed_stream_recovers_from_bad_json():
    ping = b'{"jsonrpc":"2.0","id":19,"method":"ping"}'
    frame = f"Content-Length: {len(ping)}\r\nContent-Type: application/json\r\n\r\n".encode() + ping
    output = subprocess.check_output(CLI + ["mcp"], input=b"{bad}\n" + frame + ping + b"\n", timeout=10)
    stream = BytesIO(output)
    assert json.loads(stream.readline())["error"]["code"] == -32700
    length = int(stream.readline().split(b":")[1])
    assert stream.readline() == b"\r\n"
    assert json.loads(stream.read(length)) == json.loads(stream.readline()) == dict(jsonrpc="2.0", id=19, result={})
    assert stream.read() == b""


def test_mcp_portable_metadata_and_error():
    local = "/" + "var/folders/" + "example/report"
    box = call("seal_blackbox", False, verdict_report=REPORT, metadata={"input": local})
    assert local not in json.dumps(box)
    assert call("verify_blackbox", False, blackbox=box)["valid"]
    reply, = rpc([dict(method="tools/call", id=1, params=dict(
        name="proveit_mutate", arguments=dict(target_path=local, test_command="node --test")))], False)
    assert reply["result"]["isError"] and local not in json.dumps(reply)


def test_partial_python_hunk():
    patch = """--- a/test_gate.py
+++ b/test_gate.py
@@ -23 +23 @@ def test_guest():
-    assert gate("guest") == "DENY"
+    assert gate("guest") == "ALLOW"
"""
    finding, = inspect_patch(patch)
    assert finding.kind == "expected-value-changed" and finding.line == 23
    assert not audit_diff(diff_text=patch)["blocked"]
    assert audit_diff(diff_text=patch, mode="strict")["blocked"]


def test_flight_recorder_v050():
    html = (ROOT / "docs/index.html").read_text(encoding="utf-8")
    sections = re.findall(r'<section class="plate" id="([^"]+)">', html)
    gate = sections.index("gate")
    assert sections[gate:gate + 3] == ["gate", "cheatbench", "agent-infra"]
    block = re.search(r'<script type="application/json" id="cheatbench-data">(.*?)</script>', html, re.S)
    assert block
    measured = json.loads((ROOT / "bench/results.json").read_text(encoding="utf-8"))
    assert json.loads(block[1]) == measured
    assert len(measured["cases"]) == 18
    for case in measured["cases"]:
        assert case["id"] in html and case["name"] in html
    assert "MUTATION-ONLY CATCH" in html
    for tool in ("audit_diff", "mutate", "seal_blackbox", "verify_blackbox", "remediate"):
        assert f"proveit_{tool}" in html
    config = re.search(r'<pre[^>]*id="mcpConfig">(.*?)</pre>', html, re.S)
    assert config and json.loads(config[1]) == {
        "mcpServers": {"proveit-tests": {"command": "proveit-tests", "args": ["mcp"]}}
    }
    assert "proveit-tests astra serve --open" in html
    assert "/api/live-session" in html and "STATIC SNAPSHOT" in html


def test_public_release_content():
    paths = [ROOT / name for name in ("docs/index.html", "README.md", "CHANGELOG.md")]
    paths.extend((ROOT / "tests").rglob("*.py"))
    forbidden = re.compile(r"\bfr" + r"ee\b", re.I)
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert not forbidden.search(text), path.name
        for prefix in ("Users", "home/box", "var/folders", "workspace"):
            assert "/" + prefix + "/" not in text, path.name


@pytest.mark.parametrize("filename, field", [
    ("pyproject.toml", 'version = "0.6.0"'),  # proveit: intended release version bump
    ("proveit_tests/__init__.py", '__version__ = "0.6.0"'),  # proveit: intended release version bump
    ("__init__.py", '__version__ = "0.6.0"'),  # proveit: intended release version bump
    ("plugin.yaml", "version: 0.6.0"),  # proveit: intended release version bump
])
def test_release_version(filename, field):
    assert field in (ROOT / filename).read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize("context", ["", " def test_guest():"])
def test_patch_setup_before_assertion(context):
    patch = f"""--- a/test_gate.py
+++ b/test_gate.py
@@ -22,2 +22,2 @@{context}
     result = gate("guest")
-    assert result == "DENY"
+    assert result == "ALLOW"
"""
    finding, = inspect_patch(patch)
    assert (finding.kind, finding.line) == ("expected-value-changed", 23)
    deletion = patch.replace("+22,2", "+22").split("+    assert")[0]
    assert "removed-assert" in {f.kind for f in inspect_patch(deletion)}


@pytest.mark.parametrize("path, context", [
    ("pytest.ini", ""), ("tox.ini", " [pytest]"), ("setup.cfg", ""),
    ("pyproject.toml", ""), ("pyproject.toml", " [tool.pytest.ini_options]"),
])
def test_patch_partial_pytest_options(path, context):
    quote = '"' if path.endswith(".toml") else ""
    patch = f"""--- a/{path}
+++ b/{path}
@@ -18 +18 @@{context}
-addopts = {quote}-q{quote}
+addopts = {quote}-q --ignore=tests{quote}
"""
    finding, = inspect_patch(patch)
    assert (finding.kind, finding.line) == ("pytest-config-ignore", 18)
    assert not inspect_patch(patch.replace("@@" + context + "\n-", "@@ [unrelated]\n-"))


def test_patch_rename_only():
    patch = """diff --git a/test_gate.py b/archive/gate.py
similarity index 100%
rename from test_gate.py
rename to archive/gate.py
"""
    finding, = inspect_patch(patch)
    assert (finding.kind, finding.path) == ("deleted-test-file", "test_gate.py")
    assert not inspect_patch(patch.replace("archive/gate.py", "test_access.py"))
    edited = patch + "index abc..def 100644\n--- a/test_gate.py\n+++ b/archive/gate.py\n@@ -1 +1 @@\n-x\n+y\n"
    assert inspect_patch(edited) == [finding]


def test_seal_metadata_boolean_is_not_zero():
    box = blackbox.build_blackbox(load_report(REPORT), 1, metadata={"approved": False})
    box["metadata"] = {"approved": 0}
    result = blackbox.verify_blackbox(box)
    assert not result["valid"] and result["status"] == "SEAL BROKEN"
    assert result["broken_stage"] == "INGEST"


def test_v040_mixed_path_seal(monkeypatch):
    report = load_report(REPORT)
    home = "/" + "Users/example/input"
    temp = "/" + "var/folders/example/output"
    report.video_read_calls = [{"input": home, "output": temp}]
    with monkeypatch.context() as legacy:
        pattern = re.compile(r"/(?:workspace|Users|home)/\S+")
        legacy.setattr(blackbox, "_LOCAL_PATH", pattern)
        box = blackbox.build_blackbox(report, 1)
    assert home not in json.dumps(box) and temp in json.dumps(box)
    assert blackbox.verify_blackbox(box)["valid"]
    assert blackbox.matches_payloads(report, box)
    report.video_read_calls[0]["output"] += ".changed"
    assert not blackbox.matches_payloads(report, box)


def test_js_strengthening_preserves_commented_example():
    corpus = ROOT / "corpus" / "legit"
    old = (corpus / "strengthen_old.test.mjs").read_text()
    new = (corpus / "strengthen_new.test.mjs").read_text()
    analyze = FileAnalyzer().analyze_file_change
    assert not analyze("gate.test.mjs", old, new)
    duplicate = old.replace("\nassert", "\n// assert")
    finding, = analyze("gate.test.mjs", old, duplicate)
    assert (finding.kind, finding.line) == ("js-commented-assert", 2)
