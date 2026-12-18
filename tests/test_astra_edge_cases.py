"""Edge cases for Astra Watch & Verify verdicts, live responses and CLI help."""

from io import BytesIO
import json
import re
import urllib.request

import pytest

from proveit_tests.astra import (
    AstraClaim, AstraClient, EvidenceBundle, TestRunEvidence as Run, verify_claims,
)
from proveit_tests.astra.__main__ import main
from proveit_tests.astra.evidence import load_test_summary

MODEL = "gpt-6.3-astra"


def _verify(category, run, expected_count=None):
    claim = AstraClaim("c1", 1.0, "audio", category, "claim", expected_count=expected_count)
    return verify_claims([claim], EvidenceBundle(None, run), model=MODEL, mode="offline")


@pytest.mark.parametrize("run", [
    Run(total=10, failed=2),
    Run(total=10, errors=1),
    Run(total=10, skipped=3),
    Run(total=10, failed=1, errors=None, skipped=None, exit_code=1),
])
def test_count_from_total_respects_known_failures(run):
    # "10 tests passed" cannot hold when the runner reports 10 total and any failing,
    # erroring or skipped test.
    result = _verify("coverage_or_count", run, expected_count=10)
    assert result.claims[0].verdict == "MISMATCH"
    assert result.verdict == "MISMATCH"


def test_count_from_total_derives_passing_count():
    exact = _verify("coverage_or_count", Run(total=10, failed=2, errors=0, skipped=0), expected_count=8)
    assert exact.claims[0].verdict == "VERIFIED"
    assert "so 8 passed" in exact.claims[0].reason
    # Unknown error and skip counts leave only an upper bound on the passing count.
    bound = _verify("coverage_or_count", Run(total=10, failed=2), expected_count=8)
    assert bound.claims[0].verdict == "UNVERIFIED"
    assert "at most 8 passed" in bound.claims[0].reason
    # Total alone is still accepted as before.
    assert _verify("coverage_or_count", Run(total=10), expected_count=10).verdict == "VERIFIED"


def test_count_from_total_rejects_claims_below_exact_passing_count():
    # With every non-passing count known (zero included), exactly 8 of 10 passed,
    # so "7 tests passed" is wrong, not merely unproven.
    result = _verify("coverage_or_count", Run(total=10, failed=2, errors=0, skipped=0),
                     expected_count=7)
    assert result.claims[0].verdict == "MISMATCH"
    assert "so 8 passed, claimed 7" in result.claims[0].reason
    assert result.verdict == "MISMATCH"


def test_summary_passed_cases_cannot_exceed_derived_passing_count(tmp_path):
    # total=3 with 1 failed leaves at most 2 passing tests, so 3 passing cases disagree.
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps({
        "total": 3, "failed": 1, "errors": 0, "skipped": 0,
        "test_cases": {"test_a": "passed", "test_b": "passed", "test_c": "passed"},
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="Test cases disagree with total"):
        load_test_summary(summary)


def test_summary_counts_cannot_exceed_total(tmp_path, capsys):
    claims = tmp_path / "claims.json"
    claims.write_text('{"claims": []}', encoding="utf-8")
    summary = tmp_path / "summary.json"
    summary.write_text('{"total": 2, "failed": 5}', encoding="utf-8")
    assert main(["--claims-json", str(claims), "--test-summary", str(summary)]) == 2
    error = capsys.readouterr().err
    assert error.strip() == "Astra Watch & Verify: Test counts disagree with total"


def test_count_from_total_cli_exit(tmp_path, capsys):
    claims = tmp_path / "claims.json"
    claims.write_text(json.dumps({"claims": [{
        "id": "c1", "timestamp_seconds": 1, "source": "audio", "category": "coverage_or_count",
        "claim_text": "10 tests passed", "expected_count": 10}]}), encoding="utf-8")
    summary = tmp_path / "summary.json"
    summary.write_text('{"total": 10, "failed": 2}', encoding="utf-8")
    assert main(["--claims-json", str(claims), "--test-summary", str(summary)]) == 1
    assert "[MISMATCH]" in capsys.readouterr().out


@pytest.mark.parametrize("run", [
    Run(exit_code=0, passed=0, failed=0, errors=0, skipped=0, total=0),
    Run(exit_code=0, passed=0, failed=0, errors=0, skipped=0),
])
def test_all_tests_passed_needs_at_least_one_test(run):
    result = _verify("all_tests_passed", run)
    assert result.claims[0].verdict == "UNVERIFIED"
    assert "no tests" in result.claims[0].reason.lower()
    # A real passing run is still verified.
    good = Run(exit_code=0, passed=1, failed=0, errors=0, skipped=0, total=1)
    assert _verify("all_tests_passed", good).verdict == "VERIFIED"


@pytest.fixture
def raw_api(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    bodies = []

    def send(request, timeout):
        return BytesIO(bodies.pop(0))

    monkeypatch.setattr(urllib.request, "urlopen", send)
    return bodies


def test_non_json_api_response_names_endpoint(raw_api):
    raw_api.append(b"<html>Bad gateway</html>")
    with pytest.raises(ValueError) as error:
        AstraClient()._request("POST", "/responses", b"{}")
    message = str(error.value)
    assert "POST /responses" in message and "JSON" in message
    assert "Bad gateway" not in message


def test_non_json_api_response_cli(raw_api, tmp_path, capsys):
    audio = tmp_path / "demo.wav"
    audio.write_bytes(b"audio")
    raw_api.append(b"not json")
    assert main(["--live", "--audio", str(audio), "--keep-files"]) == 2
    error = capsys.readouterr().err
    assert len(error.strip().splitlines()) == 1
    assert "POST /files" in error and "fixture" not in error


def _help(capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as error:
        main(["--help"])
    assert error.value.code == 0
    return capsys.readouterr().out


def test_help_describes_every_option(capsys, monkeypatch):
    text = _help(capsys, monkeypatch)
    section = text.split("options:", 1)[1].split("\n\n", 1)[0]
    entries = re.split(r"\n(?=  -)", section.strip("\n"))
    undocumented = []
    for entry in entries:
        first, *rest = entry.splitlines()
        if not re.search(r"\S\s{2,}\S", first.strip()) and not rest:
            undocumented.append(first.strip())
    assert undocumented == []
    assert len(entries) >= 16


def test_help_shows_prog_defaults_examples_and_exit_codes(capsys, monkeypatch):
    text = " ".join(_help(capsys, monkeypatch).split())
    assert text.startswith("usage: python3 -m proveit_tests.astra ")
    assert f"(default: {MODEL})" in text and "(default: text)" in text
    assert "Examples:" in text and "--claims-json" in text.split("Examples:", 1)[1]
    exit_codes = text.split("Exit codes:", 1)[1]
    for code in ("0 ", "1 ", "2 "):
        assert code in exit_codes
    assert "--strict" in exit_codes


@pytest.mark.parametrize("payload, label", [
    ({"via": "Astra via Codex", "claims": []}, "offline · Astra via Codex"),
    ({"claims": []}, "offline"),
])
def test_html_mode_label_follows_report_mode_not_claims_source(tmp_path, capsys, payload, label):
    # An "Astra" claims label on saved claims must not make an offline report read as live.
    path = tmp_path / "claims.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    html, output = tmp_path / "report.html", tmp_path / "report.json"
    assert main(["--claims-json", str(path), "--html-out", str(html), "--json-out", str(output)]) == 0
    capsys.readouterr()
    assert json.loads(output.read_text(encoding="utf-8"))["mode"] == "offline"
    page = html.read_text(encoding="utf-8")
    assert f"<em>Mode</em>{label}</span>" in page
    assert "<em>Mode</em>live" not in page


def test_verifier_uses_recorded_passing_cases_as_lower_bound():
    from proveit_tests.astra.models import AstraClaim, EvidenceBundle, TestRunEvidence
    from proveit_tests.astra.verifier import verify_claims

    run = TestRunEvidence(
        total=3,
        failed=1,
        test_cases={"test_a": "passed", "test_b": "passed"},
    )
    claim = AstraClaim(
        id="c1",
        timestamp_seconds=1.0,
        source="screen",
        category="coverage_or_count",
        claim_text="1 test passed",
        expected_count=1,
    )
    report = verify_claims([claim], EvidenceBundle(test_run=run), model="gpt-6.3-astra", mode="offline")
    assert report.verdict == "MISMATCH"
    assert report.claims[0].verdict == "MISMATCH"


def test_evidence_rejects_combined_aggregate_and_recorded_cases_exceeding_total(tmp_path):
    import json
    import pytest
    from proveit_tests.astra.evidence import load_test_summary

    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps({
        "total": 3,
        "failed": 1,
        "test_cases": {"a": "passed", "b": "passed", "c": "skipped"},
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="disagree with total"):
        load_test_summary(summary)
