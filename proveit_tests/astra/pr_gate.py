"""Format verification evidence for a GitHub pull request."""

import re

from .blackbox import verify_blackbox
from .loop import build_remediation_contract
from .models import WatchVerifyReport


def _code(value):
    # Use a longer delimiter than any embedded backticks, including in JS snippets.
    text = " ".join(str(value).splitlines()).replace("|", r"\|")
    fence = "`" * (1 + max(map(len, re.findall(r"`+", text)), default=0))
    if text.startswith("`") or text.endswith("`"):
        text = f" {text} "
    return f"{fence}{text}{fence}"


def _row(*values):
    return "| " + " | ".join(map(_code, values)) + " |"


def format_pr_comment(result: WatchVerifyReport, blackbox: dict | None = None) -> str:
    audit, tests, mutation = result.evidence.proveit, result.evidence.tests, result.evidence.mutation
    findings = audit.findings if audit else []
    survivors = [m for m in mutation.mutants if m.status == "SURVIVED"] if mutation else []
    badge = {"VERIFIED": "VERIFIED / PASS", "MISMATCH": "MISMATCH / BLOCK",
             "UNVERIFIED": "UNVERIFIED"}[result.verdict]
    seal = _code(result.blackbox_seal) if result.blackbox_seal else "Unavailable"
    contract = None
    if blackbox is not None:
        check = verify_blackbox(blackbox)
        if check["valid"]:
            # Also bind the saved report to the supplied evidence.
            contract = build_remediation_contract(result, blackbox)
        seal = f"**{check['status']}** {_code(check['seal_sha256'])}"
    suite = score = "Unavailable"
    if tests:
        suite = (f"{tests.passed}/{tests.total} passed · {tests.skipped} skipped · {tests.failed} failed · "
                 f"{tests.errors} errors · exit_code={tests.exit_code}").replace("None", "—")
    if mutation:
        score = f"{mutation.killed}/{mutation.total} killed ({mutation.kill_rate:.1f}%)"
        if mutation.timed_out:
            score += f" · {mutation.timed_out} timed out (included in rate)"
    lines = [f"## ProveIt Tests — {badge}", "", f"Model {_code(result.model)} · Mode {_code(result.mode)}",
             "", "| Evidence | Result |", "| --- | --- |", f"| Test Suite | {suite} |",
             f"| Mutant Kill Score | {score} |",
             f"| Diff/Cheat Findings | {len(findings) if audit else 'Unavailable'} |",
             f"| 5-stage SHA-256 Black Box Seal | {seal} |"]
    if findings:
        lines.extend(["", "### Diff & Cheat Findings", "", "| Rule | Location | Tier | Detail |",
                      "| --- | --- | --- | --- |"])
        for f in findings:
            tier = str(f.get("tier", "—")) + (" (waived)" if f.get("waived") else "")
            lines.append(_row(f["rule"], f"{f.get('file') or 'command'}:{f.get('line') or 0}",
                              tier, f.get("detail", "")))
    if survivors:
        lines.extend(["", "### Surviving Mutants", "", "| ID | Location | Kind | Original | Mutated |",
                      "| --- | --- | --- | --- | --- |"])
        lines.extend(_row(m.id, f"{m.file}:{m.line}", m.kind, m.original, m.mutated) for m in survivors)
    if result.verdict == "MISMATCH" or findings or survivors:
        contract = contract or build_remediation_contract(result)
        lines.extend(["", "### Remediation Contract", ""])
        if not findings and not survivors:
            lines.extend(f"- {_code(reason)}" for reason in contract["blocking_reasons"])
        lines.extend(f"- [ ] {item}" for item in contract["exit_criteria"])
    return "\n".join(lines)
