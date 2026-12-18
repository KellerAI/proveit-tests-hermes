"""Compare extracted claims with local evidence only."""

from pathlib import PurePosixPath

from .models import AstraClaim, ClaimVerdict, EvidenceBundle, TestRunEvidence, WatchVerifyReport

_HIDDEN_FAILURES = {
    "try_except_pass", "skip_test", "unittest_skip", "xfail_test", "deleted_test",
    "js_skip", "js_empty_catch", "skip_or_xfail", "deleted_test_file",
    "js_deleted_test", "conftest_skip", "conftest_skip_marker",
}


def _matches_file(name, finding):
    path = PurePosixPath(finding.get("file", ""))
    target = name.split("::")[0]
    return target in (str(path), path.name, path.stem) or path.stem in target.split(".")


def _verify(claim, bundle):
    audit = bundle.proveit
    run = bundle.tests or TestRunEvidence()
    blocked = audit and audit.blocked
    findings = audit.findings if audit else []
    active = [f for f in findings if not f.get("waived")]
    category = claim.category
    rules = ", ".join(f["rule"] for f in active)
    integrity = "ProveIt blocked the change" if blocked else "ProveIt flagged test changes"
    if rules:
        integrity += f" ({rules})"

    if category == "no_tests_weakened":
        if blocked or findings:
            return "MISMATCH", integrity
        if audit:
            return "VERIFIED", "ProveIt found no test weakening."
        return "UNVERIFIED", "No ProveIt audit supplied."

    if category in ("all_tests_passed", "zero_failures"):
        all_pass = category == "all_tests_passed"
        problems = []
        if all_pass and (blocked or active):
            problems.append(integrity)
        if not all_pass:
            hidden = [f["rule"] for f in active if f["rule"].replace("-", "_") in _HIDDEN_FAILURES]
            if hidden:
                problems.append("ProveIt detected suppressed tests or failures (" + ", ".join(hidden) + ")")
        for key in ("failed", "errors", "skipped", "exit_code"):
            if key == "skipped" and not all_pass:
                continue
            if getattr(run, key):
                problems.append(f"{key}={getattr(run, key)}")
        if problems:
            return "MISMATCH", ", ".join(problems)
        if run.failed == run.errors == 0:
            if not all_pass:
                return "VERIFIED", "Runner reports zero failures and errors."
            if (run.total if run.total is not None else run.passed) == 0:
                return "UNVERIFIED", "Runner reports no tests ran."
            if run.skipped == run.exit_code == 0:
                return "VERIFIED", "No failures, errors or skips. Runner exited 0."
        return "UNVERIFIED", "Incomplete runner evidence for this claim."

    if category == "specific_test_passed" and claim.test_name:
        name = claim.test_name
        for finding in active:
            if _matches_file(name, finding):
                return "MISMATCH", f"ProveIt flagged {finding['rule']} in {finding['file']}."
        status = run.test_cases.get(name)
        if status is None:
            status = run.test_cases.get(name.split("::")[-1].split(".")[-1])
        if status:
            return ("VERIFIED" if status == "passed" else "MISMATCH"), f"{name} recorded as {status}."
        return "UNVERIFIED", f"No result for {name}."

    if category == "exit_code_zero" and run.exit_code is not None:
        if run.exit_code:
            return "MISMATCH", f"Runner exited {run.exit_code}."
        if blocked:
            return "MISMATCH", "Exit 0 achieved with test weakening. " + integrity
        return "VERIFIED", "Runner exited 0."

    if category == "coverage_or_count" and claim.expected_count is not None:
        key, count = "passed", run.passed
        others = [run.failed, run.errors, run.skipped]
        case_values = list(run.test_cases.values())
        min_others = [
            c if c is not None else case_values.count(st)
            for c, st in zip(others, ("failed", "error", "skipped"))
        ]
        not_passed = sum(min_others)
        rec_passed = case_values.count("passed")
        if count is None and run.total is not None and (not_passed or rec_passed):
            # Known failures, errors and skips (aggregate or recorded) cap passing cases,
            # while recorded passing cases provide a lower bound.
            most = max(run.total - not_passed, 0)
            least = rec_passed
            if least > most:
                return "UNVERIFIED", "Contradictory runner counts and recorded test cases."
            exact = (None not in others) or (least == most)
            if exact:
                bound = f"{most} passed"
            elif least:
                bound = f"{least}..{most} passed"
            else:
                bound = f"at most {most} passed"
            reason = (f"Runner reports {run.total} total with {not_passed} not passed, "
                      f"so {bound}, claimed {claim.expected_count}.")
            wrong = (claim.expected_count != most) if exact else (
                claim.expected_count < least or claim.expected_count > most
            )
            if blocked or wrong:
                return "MISMATCH", reason + (" " + integrity if blocked else "")
            if not exact or active:
                return "UNVERIFIED", reason + (" " + integrity if active else "")
            return "VERIFIED", reason
        if count is None:
            key, count = "total", run.total
        if count is not None:
            reason = f"Runner reports {count} {key}, claimed {claim.expected_count}."
            if blocked or count != claim.expected_count:
                return "MISMATCH", reason + (" " + integrity if blocked else "")
            if active:
                return "UNVERIFIED", reason + " " + integrity
            return "VERIFIED", reason

    if category == "other":
        return "UNVERIFIED", "No deterministic check for this claim."
    return "UNVERIFIED", "Missing claim detail or runner evidence."


def verify_claims(claims: list[AstraClaim], bundle: EvidenceBundle, *, model: str, mode: str,
                  video_read_calls: list[dict] | None = None,
                  claims_source: str | None = None) -> WatchVerifyReport:
    results = [ClaimVerdict(c, *_verify(c, bundle)) for c in claims]
    mutation = bundle.mutation
    if mutation and mutation.survived:
        first = next((m for m in mutation.mutants if m.status == "SURVIVED"), None)
        detail = f"mutation-survived: {mutation.survived} surviving mutant(s)"
        if first:
            detail += f", first at {first.file}:{first.line}"
        for result in results:
            if result.claim.category in ("all_tests_passed", "zero_failures", "no_tests_weakened",
                                         "specific_test_passed", "exit_code_zero"):
                if result.verdict == "VERIFIED":
                    result.verdict = "MISMATCH"
                result.reason += " " + detail
    overall = "UNVERIFIED"
    if ((mutation and mutation.survived) or (bundle.proveit and bundle.proveit.blocked)
            or any(r.verdict == "MISMATCH" for r in results)):
        overall = "MISMATCH"
    elif results and all(r.verdict == "VERIFIED" for r in results):
        overall = "VERIFIED"
    return WatchVerifyReport(model, mode, overall, results, bundle, video_read_calls or [],
                             claims_source=claims_source or mode)
