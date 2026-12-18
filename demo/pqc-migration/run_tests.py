"""Run the envelope unittest suite and write a test summary for Astra Watch & Verify.

The summary is the JSON object ``python -m proveit_tests.astra --test-summary``
reads: passed, failed, errors, skipped, total, exit_code and test_cases, where
test_cases maps each test method name to passed, failed, error or skipped.
The script exits with the suite's status (0 only when every test passed or was
skipped, 5 when no tests ran).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
_ORDER = ("passed", "skipped", "failed", "error")


def case_name(test: unittest.TestCase) -> str:
    """Map a unittest id like ``test_envelope.Cls.test_x`` to a file::Cls::test name."""
    parts = test.id().split(".")
    if len(parts) == 3 and parts[0].startswith("test_"):
        module, cls, method = parts
        return f"tests/{module}.py::{cls}::{method}"
    return test.id()


class RecordingResult(unittest.TextTestResult):
    """Keep one status per test; the worst outcome (subtests included) wins."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.statuses: dict[str, str] = {}

    def _mark(self, test, status):
        name = case_name(test)
        self.statuses[name] = max(status, self.statuses.get(name, "passed"), key=_ORDER.index)

    def addSuccess(self, test):
        super().addSuccess(test)
        self._mark(test, "passed")

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._mark(test, "failed")

    def addError(self, test, err):
        super().addError(test, err)
        self._mark(test, "error")

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._mark(test, "skipped")

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self._mark(test, "skipped")

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self._mark(test, "failed")

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        exc_type = err[0] if err is not None else None
        if exc_type is not None:
            failed = issubclass(exc_type, test.failureException)
            self._mark(test, "failed" if failed else "error")


def summarize(result: RecordingResult) -> dict:
    statuses = result.statuses
    counts = {status: list(statuses.values()).count(status) for status in _ORDER}
    if not statuses:
        exit_code = 5
    else:
        exit_code = 0 if counts["failed"] == counts["error"] == 0 else 1
    # Astra matches a claimed test by its exact name or by the last segment
    # (``file::Class::test`` or ``module.Class.test`` -> ``test``), so key
    # cases by test method name. If two classes share a name, the worse wins.
    cases: dict[str, str] = {}
    for name, status in statuses.items():
        method = name.rsplit("::", 1)[-1].rsplit(".", 1)[-1]
        cases[method] = max(status, cases.get(method, "passed"), key=_ORDER.index)
    return {
        "passed": counts["passed"],
        "failed": counts["failed"],
        "errors": counts["error"],
        "skipped": counts["skipped"],
        "total": len(statuses),
        "exit_code": exit_code,
        "test_cases": dict(sorted(cases.items())),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", "--summary", dest="out", type=Path, required=True,
                        help="Where to write the JSON test summary")
    args = parser.parse_args(argv)

    sys.path.insert(0, str(HERE))
    suite = unittest.defaultTestLoader.discover(str(HERE / "tests"), top_level_dir=str(HERE / "tests"))
    runner = unittest.TextTestRunner(verbosity=2, resultclass=RecordingResult)
    result = runner.run(suite)
    if not isinstance(result, RecordingResult):
        raise TypeError("unittest runner ignored resultclass")
    summary = summarize(result)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"summary: {summary['passed']} passed, {summary['failed']} failed, {summary['errors']} errors, "
          f"{summary['skipped']} skipped -> {args.out}")
    return summary["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
