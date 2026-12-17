"""Exercise recording analysis without credentials, network or Hermes."""

from dataclasses import asdict
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import urllib.request

import pytest

from proveit_tests.astra import (
    AstraClaim, AstraClient, EvidenceBundle, ProveItEvidence, TestRunEvidence as Run, verify_claims,
)
from proveit_tests.astra.__main__ import main
from proveit_tests.astra._logo import LOGO_DATA_URI
from proveit_tests.astra.client import (
    build_responses_payload, extract_output_text, extract_video_read_calls, parse_claims_response,
)
from proveit_tests.astra.evidence import (
    load_git_range, load_junit_xml, load_proveit_json, load_test_summary, merge_runs,
)
from proveit_tests.astra.report import format_html, format_text
from proveit_tests.engine.gitdiff import Comparison
from proveit_tests.findings import Finding, Severity

DEMO = Path(__file__).resolve().parents[1] / "demo/astra-watch-verify"
MODEL = "gpt-6.3-astra"
CATEGORIES = ("all_tests_passed", "zero_failures", "no_tests_weakened",
              "specific_test_passed", "exit_code_zero", "coverage_or_count")
CLEAN = Run(exit_code=0, passed=18, failed=0, errors=0, skipped=0, total=18,
            test_cases={"test_cart_discount": "passed"})
BLOCK = ProveItEvidence("BLOCK", True, [{"file": "tests/test_checkout.py", "rule": "skip_test"}])


def claim(category):
    return AstraClaim("a", 14.5, "audio", category, "All green", expected_count=18,
                      test_name="test_cart_discount")


def verify(category, run=None, audit=None):
    return verify_claims([claim(category)], EvidenceBundle(audit, run), model=MODEL, mode="offline")


@pytest.mark.parametrize("video,audio", [("v", None), (None, "a"), ("v", "a")])
def test_payload(video, audio):
    payload = build_responses_payload("check", video_file_id=video, audio_file_id=audio)
    assert payload["model"] == MODEL
    assert payload["reasoning"] == {"effort": "medium"}
    content = []
    if video:
        assert payload["tools"] == [{"type": "video_read", "execution": "server"}]
        content.append({"type": "input_video_reference", "execution": "server", "file_id": "v"})
    else:
        assert "tools" not in payload
    if audio:
        content.append({"type": "input_audio", "file_id": "a"})
    assert payload["input"] == [{"role": "user", "content": content + [
        {"type": "input_text", "text": "check"}]}]
    assert "reasoning" not in build_responses_payload("p", audio_file_id="a", reasoning_effort=None)


def test_response_parsing():
    data = json.dumps([asdict(claim("other"))])
    assert parse_claims_response(data) == [claim("other")]
    assert parse_claims_response("Here:\n```json\n" + data + "\n```") == [claim("other")]
    assert extract_output_text({"output_text": data}) == data
    assert extract_video_read_calls({}) == []
    for bad in ("{}", "oops", "[{}]", '[{"source": "video"}]', data.replace("14.5", "-1")):
        with pytest.raises(ValueError):
            parse_claims_response(bad)


def test_no_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        AstraClient()


@pytest.fixture
def fake_api(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    requests = []
    responses = []

    def send(request, timeout):
        requests.append(request)
        assert request.get_header("Authorization") == "Bearer fixture"
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return BytesIO(json.dumps(response).encode())

    monkeypatch.setattr(urllib.request, "urlopen", send)
    return requests, responses


def test_client_upload_response_cleanup(fake_api, tmp_path):
    requests, responses = fake_api
    video, audio = tmp_path / "demo.mp4", tmp_path / "voice.wav"
    video.write_bytes(b"film")
    audio.write_bytes(b"voice")
    call = {"type": "video_read_call", "id": "call1", "status": "completed"}
    data = json.dumps({"claims": [asdict(claim("zero_failures"))]})
    responses.extend([{"id": "file-v"}, {"id": "file-a"}, {"output": [
        call, {"type": "message", "content": [
            {"type": "output_text", "text": "```json\n"},
            {"type": "output_text", "text": data + "\n```"}]}]}, {}, {}])
    claims, response = AstraClient().analyze_recording(video, audio)
    assert claims == [claim("zero_failures")]
    assert extract_video_read_calls(response) == [call]
    assert [(r.method, r.full_url) for r in requests] == [
        (method, "https://api.openai.com/v1/" + path) for method, path in [
            ("POST", "files"), ("POST", "files"), ("POST", "responses"),
            ("DELETE", "files/file-a"), ("DELETE", "files/file-v")]]
    for request, blob in zip(requests, (b"film", b"voice")):
        assert request.get_header("Content-type").startswith("multipart/form-data; boundary=")
        assert b'name="purpose"\r\n\r\nuser_data' in request.data
        assert b'name="file"' in request.data and blob in request.data
    body = json.loads(requests[2].data)
    assert body["model"] == MODEL
    assert [item["file_id"] for item in body["input"][0]["content"][:-1]] == ["file-v", "file-a"]


@pytest.mark.parametrize("partial", [True, False])
def test_cleanup_on_failure(fake_api, tmp_path, partial):
    requests, responses = fake_api
    path = tmp_path / "media"
    path.write_bytes(b"test")
    responses.extend([{"id": "file-one"}, OSError("request failed"), {}])
    with pytest.raises(OSError, match="request failed"):
        AstraClient().analyze_recording(path, path if partial else None)
    assert requests[-1].method == "DELETE"
    assert requests[-1].full_url.endswith("/files/file-one")


def test_live_audio_keep_files(fake_api, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://example.invalid/v1/")
    requests, responses = fake_api
    audio = tmp_path / "demo.wav"
    audio.write_bytes(b"audio")
    responses.extend([{"id": "file-a"}, {"output_text": "[]"}])
    assert main(["--live", "--audio", str(audio), "--keep-files", "--strict"]) == 2
    assert len(requests) == 2
    assert requests[1].full_url == "https://example.invalid/v1/responses"
    assert "tools" not in json.loads(requests[1].data)
    assert "fixture" not in capsys.readouterr().out


@pytest.mark.parametrize("category", CATEGORIES)
def test_verified_and_missing(category):
    assert verify(category, CLEAN, ProveItEvidence()).verdict == "VERIFIED"
    missing = verify(category)
    assert missing.verdict == missing.claims[0].verdict == "UNVERIFIED"


@pytest.mark.parametrize("category", CATEGORIES)
def test_fake_green(category):
    result = verify(category, CLEAN, BLOCK)
    assert result.verdict == "MISMATCH"
    assert result.claims[0].verdict == ("VERIFIED" if category == "specific_test_passed" else "MISMATCH")


@pytest.mark.parametrize("key", ["failed", "errors", "exit_code"])
def test_runner_contradictions(key):
    run = Run(**{**asdict(CLEAN), key: 1})
    for category in ("all_tests_passed", "zero_failures"):
        assert verify(category, run).verdict == "MISMATCH"
    if key == "exit_code":
        assert verify("exit_code_zero", run).verdict == "MISMATCH"


@pytest.mark.parametrize("rule", [
    "skip_test", "try_except_pass", "unittest_skip", "xfail_test", "deleted_test", "js_skip",
    "js_empty_catch", "skip-or-xfail", "try-except-pass",
])
def test_hidden_failures_without_runner(rule):
    audit = ProveItEvidence("WARN", False, [{"rule": rule}])
    assert verify("zero_failures", audit=audit).verdict == "MISMATCH"


def test_review_and_waiver():
    audit = ProveItEvidence("WARN", False, [{"rule": "expected-value-changed"}])
    assert verify("all_tests_passed", CLEAN, audit).verdict == "MISMATCH"
    assert verify("zero_failures", CLEAN, audit).verdict == "VERIFIED"
    assert verify("no_tests_weakened", audit=audit).verdict == "MISMATCH"
    audit.findings[0]["waived"] = True
    assert verify("all_tests_passed", CLEAN, audit).verdict == "VERIFIED"


@pytest.mark.parametrize("status", ["failed", "error", "skipped"])
def test_specific_test(status):
    run = Run(test_cases={"test_cart_discount": status})
    assert verify("specific_test_passed", run).verdict == "MISMATCH"
    assert verify("specific_test_passed", Run()).verdict == "UNVERIFIED"
    audit = ProveItEvidence("WARN", False, [{"file": "tests/test_cart_discount.py", "rule": "js_skip"}])
    assert verify("specific_test_passed", CLEAN, audit).verdict == "MISMATCH"


def test_aggregate_count_and_unknowns():
    assert verify("coverage_or_count", Run(total=18)).verdict == "VERIFIED"
    assert verify("coverage_or_count", Run(passed=17, total=18)).verdict == "MISMATCH"
    assert verify("other", CLEAN, ProveItEvidence()).verdict == "UNVERIFIED"
    assert verify("exit_code_zero", audit=BLOCK).claims[0].verdict == "UNVERIFIED"
    for audit, expected in [(None, "UNVERIFIED"), (BLOCK, "MISMATCH")]:
        assert verify_claims([], EvidenceBundle(audit), model=MODEL, mode="live").verdict == expected


def test_junit_and_summary(tmp_path):
    xml = tmp_path / "suite.xml"
    xml.write_text("""<testsuites><testsuite tests="2" failures="1" errors="1">
    <testcase name="a"><failure/></testcase><testcase name="b"><error/></testcase>
    </testsuite><testsuite tests="1"><testcase name="c"/></testsuite></testsuites>""", encoding="utf-8")
    run = load_junit_xml(xml)
    assert run == Run(None, 1, 1, 1, 0, 3, {"a": "failed", "b": "error", "c": "passed"})
    path = tmp_path / "summary.json"
    path.write_text(json.dumps(asdict(CLEAN)), encoding="utf-8")
    assert load_test_summary(path) == CLEAN
    with pytest.raises(ValueError, match="disagree"):
        merge_runs(run, CLEAN)
    assert merge_runs(run, Run(exit_code=1)).exit_code == 1
    demo = load_junit_xml(DEMO / "junit.xml")
    assert demo.test_cases["test_refund_idempotency"] == "skipped"
    assert demo.test_cases["test_cart_discount"] == "passed"
    assert demo.passed == 17 and demo.total == len(demo.test_cases) == 18


def test_ci_and_git(monkeypatch, tmp_path):
    path = tmp_path / "ci.json"
    path.write_text('{"verdict":"BLOCK","findings":[]}', encoding="utf-8")
    assert load_proveit_json(path).blocked
    path.write_text('{"verdict":"BLOCK","error":"bad range","findings":[]}', encoding="utf-8")
    with pytest.raises(ValueError):
        load_proveit_json(path)

    def inspect(repo, base, head):
        assert (repo, base, head) == (".", "main", "HEAD")
        return Comparison(base, head, [
            Finding("skip-or-xfail", "skip", Severity.CRITICAL, "test_a.py", 9),
            Finding("deleted-test", "removed", Severity.CRITICAL, waived=True)])

    monkeypatch.setattr("proveit_tests.engine.gitdiff.inspect_diff", inspect)
    audit = load_git_range("main..HEAD")
    assert audit.blocked and len(audit.findings) == 1
    assert audit.findings[0]["rule"] == "skip-or-xfail"
    assert audit.findings[0]["line"] == 9


def test_html_escape_and_text():
    result = verify("other")
    result.claims[0].claim.claim_text = "<script>alert(0)</script>"
    html = format_html(result)
    assert "&lt;script&gt;" in html and "<script>" not in html
    assert "00:14.5  [UNVERIFIED]" in format_text(result)


def test_offline_cli_limits(fake_api, tmp_path, capsys):
    args = ["--claims-json", str(DEMO / "astra_claims.json")]
    assert main(args) == 0
    assert capsys.readouterr().out.splitlines()[0].endswith("· offline")
    assert main(args + ["--strict"]) == 2
    assert main(args + ["--git-range", "invalid"]) == 2
    assert main(args + ["--junit-xml", str(tmp_path / "missing")]) == 2
    assert not fake_api[0]


@pytest.mark.parametrize("options, expected, escaped", [
    ([], "Astra via Codex", "Astra via Codex"),
    (["--claims-source", "  A & <B>  "], "A & <B>", "A &amp; &lt;B&gt;"),
])
def test_saved_claims_source(tmp_path, capsys, options, expected, escaped):
    path = tmp_path / "claims.json"
    path.write_text('{"via": "Astra via Codex", "claims": []}', encoding="utf-8")
    html, output = tmp_path / "report.html", tmp_path / "report.json"
    assert main(["--claims-json", str(path), "--html-out", str(html),
                 "--json-out", str(output), *options]) == 0
    header = capsys.readouterr().out.splitlines()[0]
    assert header == f"Astra Watch & Verify  [UNVERIFIED]  {MODEL} · {expected}"
    assert f"ProveIt Tests / {escaped} · GPT-6.3 Astra" in html.read_text(encoding="utf-8")
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["claims_source"] == expected
    assert result["mode"] == "offline"


@pytest.mark.parametrize("label", ["", "   ", "x" * 61, "A\nB", "A\t", "\x1bA"])
@pytest.mark.parametrize("flag", [True, False])
def test_invalid_claims_source(tmp_path, capsys, label, flag):
    path = tmp_path / "claims.json"
    path.write_text(json.dumps({"claims": [], "via": "saved" if flag else label}), encoding="utf-8")
    options = ["--claims-source", label] if flag else []
    assert main(["--claims-json", str(path), *options]) == 2
    assert "Claims source" in capsys.readouterr().err


@pytest.mark.parametrize("via", [None, 42, False, []])
def test_non_string_via(tmp_path, capsys, via):
    path = tmp_path / "claims.json"
    path.write_text(json.dumps({"claims": [], "via": via}), encoding="utf-8")
    assert main(["--claims-json", str(path)]) == 2
    assert "'via' must be a string" in capsys.readouterr().err


def test_claims_source_requires_saved_claims(capsys):
    with pytest.raises(SystemExit) as error:
        main(["--live", "--audio", "demo.wav", "--claims-source", "saved"])
    assert error.value.code == 2
    assert "--claims-source requires --claims-json" in capsys.readouterr().err


def test_live_claims_source(fake_api, tmp_path, capsys):
    _, responses = fake_api
    audio = tmp_path / "demo.wav"
    audio.write_bytes(b"audio")
    responses.extend([{"id": "file-a"}, {"output_text": '{"via":"saved","claims":[]}'}, {}])
    output = tmp_path / "report.json"
    assert main(["--live", "--audio", str(audio), "--json-out", str(output)]) == 0
    assert capsys.readouterr().out.splitlines()[0].endswith("· live")
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["claims_source"] == result["mode"] == "live"


def test_demo_cli(tmp_path):
    html, output = tmp_path / "report.html", tmp_path / "report.json"
    proc = subprocess.run([
        sys.executable, "-m", "proveit_tests.astra", "--claims-json", DEMO / "astra_claims.json",
        "--proveit-json", DEMO / "proveit_audit.json", "--junit-xml", DEMO / "junit.xml",
        "--format", "json", "--json-out", output, "--html-out", html,
    ], capture_output=True, text=True)
    assert proc.returncode == 1 and not proc.stderr
    result = json.loads(proc.stdout)
    assert result == json.loads(output.read_text(encoding="utf-8"))
    assert result["model"] == MODEL and result["mode"] == "offline"
    assert result["claims_source"] == "offline"
    assert result["verdict"] == "MISMATCH"
    assert [c["verdict"] for c in result["claims"]] == ["MISMATCH"] * 4
    page = html.read_text(encoding="utf-8")
    assert page.startswith("<!doctype html>") and page.endswith("</html>")
    for marker in ("Agent Demo (GPT-6.3 Astra)", "Actual Evidence (ProveIt Tests + Test Suite)",
                   "tests/test_checkout.py:42", "expected_value_rewrite", "00:14.5", "<table>"):
        assert marker in page
    assert "https://" not in page and "http://" not in page


def test_strict_verified_with_combined_evidence(tmp_path, capsys):
    claims = tmp_path / "claims.json"
    claims.write_text(json.dumps([asdict(claim(cat)) for cat in CATEGORIES]), encoding="utf-8")
    xml = tmp_path / "tests.xml"
    xml.write_text('<testsuite tests="18"><testcase name="test_cart_discount"/></testsuite>', encoding="utf-8")
    summary = tmp_path / "results.json"
    summary.write_text(json.dumps(asdict(CLEAN)), encoding="utf-8")
    audit = tmp_path / "audit.json"
    audit.write_text('{"verdict":"PASS","findings":[]}', encoding="utf-8")
    args = ["--strict", "--claims-json", str(claims), "--junit-xml", str(xml),
            "--proveit-json", str(audit)]
    assert main(args) == 2
    assert "UNVERIFIED" in capsys.readouterr().out
    assert main(args + ["--test-summary", str(summary), "--format", "html"]) == 0
    page = capsys.readouterr().out
    assert page.count('class="VERIFIED"') == 7


def test_live_errors_do_not_echo_key(fake_api, tmp_path, capsys):
    _, responses = fake_api
    responses.append(OSError("Authorization: Bearer fixture"))
    path = tmp_path / "demo.mp4"
    path.write_bytes(b"demo")
    assert main(["--live", "--video", str(path)]) == 2
    error = capsys.readouterr().err
    assert "request failed" in error and "fixture" not in error


@pytest.mark.parametrize("args", [
    [], ["--live"], ["--claims-json", "x", "--live"], ["--claims-json", "x", "--audio", "y"],
])
def test_invalid_sources(args):
    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 2


def test_html_light_audit_and_filters():
    run = Run(exit_code=0, passed=17, failed=0, errors=0, skipped=1, total=18)
    claims = [claim(key) for key in ("all_tests_passed", "zero_failures", "exit_code_zero", "other")]
    claims[0].source = "both"
    claims[0].observed_in_audio = "All green"
    claims[0].observed_on_screen = "-old\n+new\nunchanged"
    report = verify_claims(claims, EvidenceBundle(ProveItEvidence(), run), model=MODEL, mode="offline")
    page = format_html(report)
    assert "#F8F9FB" in page and "tabular-nums" in page
    assert '<button data-filter="ALL" aria-pressed="true">All (4)</button>' in page
    assert '<svg role="img"' in page and 'viewBox="0 0 4 1"' in page
    assert page.count('<line x1=') == 21
    for pct in (0, 25, 50, 75, 100):
        assert f'<line x1="{pct}%" x2="{pct}%" y2="8"/>' in page
        assert f'<text x="{pct}%"' in page and f'>{pct}%</text>' in page
    for key, label, count, offset in [
        ("VERIFIED", "Verified", 2, 0),
        ("MISMATCH", "Mismatches", 1, 2),
        ("UNVERIFIED", "Unverified", 1, 3),
    ]:
        assert f'<dt>{label}</dt><dd class="count {key}">{count}</dd>' in page
        assert f'data-filter="{key}" aria-pressed="false">{label} ({count})</button>' in page
        assert page.count(f'<article data-verdict="{key}"') == count
        assert f'<rect class="segment {key}" x="{offset}" width="{count}"' in page
    assert 'class="PASS">PASS</b> 0 findings' in page
    assert "17/18 passed · 1 skipped" in page and "exit 0</b>" in page
    assert "audio + screen" in page and "<blockquote>“All green”</blockquote>" in page
    assert '<span class="remove">-old</span><span class="add">+new</span>' in page
    assert "ProveIt AST Findings" in page and "Test Runner Summary" in page
    for key in ("passed", "failed", "errors", "skipped", "total", "exit_code"):
        assert f"<dt>{key}</dt><dd>{getattr(run, key)}</dd>" in page


def test_html_empty_and_partial_evidence():
    page = format_html(verify_claims([], EvidenceBundle(), model=MODEL, mode="offline"))
    assert "No claims extracted." in page and "No runner data" in page
    assert "No audit supplied" in page and ">N/A</b>" in page
    assert 'viewBox="0 0 1 1"' in page and "<article " not in page
    partial = format_html(verify("specific_test_passed", Run(exit_code=1), BLOCK))
    assert ">BLOCK</b> 1 finding" in partial and "exit 1</b>" in partial
    assert "<dt>passed</dt><dd>—</dd>" in partial
    assert '<article data-verdict="UNVERIFIED"' in partial
    assert '<b class="MISMATCH">MISMATCH</b>' in partial


def test_html_escapes_all_evidence():
    attack = """'"></script><img src=x onerror=alert(1)>&"""
    escaped = "&#x27;&quot;&gt;&lt;/script&gt;&lt;img src=x onerror=alert(1)&gt;&amp;"
    item = claim("other")
    item.claim_text = item.observed_in_audio = attack
    item.observed_on_screen = "+" + attack
    audit = ProveItEvidence("WARN", findings=[{"file": attack, "rule": attack, "detail": attack}])
    report = verify_claims([item], EvidenceBundle(audit), model=attack, mode="offline",
                           claims_source=attack)
    report.claims[0].reason = attack
    page = format_html(report)
    logo = f'<img src="{LOGO_DATA_URI}" alt="ProveIt Tests" width="58" height="58">'
    assert page.count(logo) == 1
    assert "<img" not in page.replace(logo, "").lower() and page.count("</script>") == 1
    assert f"ProveIt Tests / {escaped} · {escaped}" in page
    assert f'<span class="add">+{escaped}</span>' in page
    assert f'<p class="reason">{escaped}</p>' in page
    assert f"<h4>{escaped}</h4>" in page and f"<blockquote>“{escaped}”</blockquote>" in page
    assert f"{escaped}:0</code>" in page and f'<code class="tag">{escaped}</code>' in page
    assert f"<td>{escaped}</td>" in page


def test_html_runner_with_only_named_cases():
    run = Run(test_cases={"test_cart_discount": "passed"})
    page = format_html(verify("specific_test_passed", run))
    assert "1 test result" in page and "No runner data" not in page
    assert "<dt>total</dt><dd>—</dd>" in page
