"""Read the local CI audit and runner artifacts for one test run."""

import json
from dataclasses import fields
from pathlib import Path
from xml.etree import ElementTree as ET

from ..ci import _finding
from ..engine import gitdiff
from .models import ProveItEvidence, TestRunEvidence


def _object(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


def load_proveit_json(path) -> ProveItEvidence:
    data = _object(path)
    verdict = data.get("verdict")
    blocked = data.get("blocked", verdict == "BLOCK")
    findings = data.get("findings")
    if (data.get("error") or verdict not in ("BLOCK", "WARN", "PASS")
            or type(blocked) is not bool or not isinstance(findings, list)):
        raise ValueError("Expected a successful ProveIt CI JSON audit")
    for finding in findings:
        if (not isinstance(finding, dict) or not isinstance(finding.get("rule"), str)
                or not isinstance(finding.get("file", ""), str)
                or type(finding.get("waived", False)) is not bool):
            raise ValueError("Invalid ProveIt finding")
    return ProveItEvidence(verdict, blocked or verdict == "BLOCK", findings)


def load_git_range(git_range: str, repo=".") -> ProveItEvidence:
    base, sep, head = git_range.partition("..")
    if not (base and sep and head) or head.startswith(".") or ".." in head:
        raise ValueError("Expected a Git range BASE..HEAD")
    comparison = gitdiff.inspect_diff(repo, base, head)
    findings = [_finding(f) for f in comparison.findings if not f.waived]
    blocked = any(f["tier"] == "block" for f in findings)
    return ProveItEvidence("BLOCK" if blocked else "WARN" if findings else "PASS",
                           blocked, findings)


_STATUSES = ("passed", "skipped", "failed", "error")


def _record(cases, name, status):
    if not name or status not in _STATUSES:
        raise ValueError("Invalid test case name or status")
    # A duplicate passing name must never hide a failing case.
    cases[name] = max(status, cases.get(name, "passed"), key=_STATUSES.index)


def _validate(run):
    for key in ("exit_code", "passed", "failed", "errors", "skipped", "total"):
        value = getattr(run, key)
        if value is not None and (type(value) is not int or (key != "exit_code" and value < 0)):
            raise ValueError(f"Invalid test result for {key}")
    counts = (run.passed, run.failed, run.errors, run.skipped)
    known = sum(c for c in counts if c is not None)
    if run.total is not None and (known > run.total or None not in counts and known != run.total):
        raise ValueError("Test counts disagree with total")
    for status, count in zip(("passed", "failed", "error", "skipped"), counts):
        if count is not None and list(run.test_cases.values()).count(status) > count:
            raise ValueError(f"Test cases disagree with {status} count")
    if run.total is not None and run.passed is None:
        # Without a passed count, the total minus known non-passing counts caps passing cases.
        most = run.total - sum(c for c in counts[1:] if c is not None)
        if list(run.test_cases.values()).count("passed") > most:
            raise ValueError("Test cases disagree with total")
    return run


def load_test_summary(path) -> TestRunEvidence:
    data = _object(path)
    cases = data.pop("test_cases", {})
    if not isinstance(cases, dict):
        raise ValueError("test_cases must map test names to statuses")
    values = {f.name: data[f.name] for f in fields(TestRunEvidence) if f.name in data}
    if not values and not cases:
        raise ValueError("No test results in summary")
    run = TestRunEvidence(**values)
    for name, status in cases.items():
        _record(run.test_cases, name, status)
    return _validate(run)


def load_junit_xml(path) -> TestRunEvidence:
    root = ET.parse(path).getroot()
    for node in root.iter():
        node.tag = node.tag.split("}")[-1]
    if root.tag not in ("testsuites", "testsuite"):
        raise ValueError("Expected JUnit testsuite or testsuites")
    if not any("tests" in node.attrib or node.tag == "testcase" for node in root.iter()):
        raise ValueError("No test results in JUnit report")
    cases = {}
    tags = {"failure": "failed", "error": "error", "skipped": "skipped"}
    for case in root.iter("testcase"):
        status = next((value for tag, value in tags.items() if case.find(tag) is not None), "passed")
        _record(cases, case.get("name"), status)

    def counts(node):
        # Prefer suite totals over summing both parent and child attributes.
        direct = node.findall("testcase")
        values = [len(direct)] + [sum(c.find(tag) is not None for c in direct) for tag in tags]
        for child in node.findall("testsuite"):
            values = [a + b for a, b in zip(values, counts(child))]
        for i, key in enumerate(("tests", "failures", "errors", "skipped")):
            if key in node.attrib:
                reported = int(node.attrib[key])
                if reported < values[i]:
                    raise ValueError(f"JUnit underreports {key}")
                values[i] = reported
        return values

    total, failed, errors, skipped = counts(root)
    return _validate(TestRunEvidence(passed=total - failed - errors - skipped, failed=failed,
                                     errors=errors, skipped=skipped, total=total, test_cases=cases))


def merge_runs(junit: TestRunEvidence, summary: TestRunEvidence) -> TestRunEvidence:
    """Supplement JUnit with a matching runner summary, including the exit code."""
    for key in ("total", "passed", "failed", "errors", "skipped"):
        value = getattr(summary, key)
        if value is not None and value != getattr(junit, key):
            raise ValueError(f"Runner summary and JUnit disagree on {key}")
    for name, status in summary.test_cases.items():
        if junit.test_cases.get(name, status) != status:
            raise ValueError(f"Conflicting status for {name}")
    junit.test_cases.update(summary.test_cases)
    junit.exit_code = summary.exit_code
    return _validate(junit)
