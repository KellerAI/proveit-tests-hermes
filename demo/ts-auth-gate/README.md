# Session authorization gate

Run from the repository root with Python 3.10+, Git, Bash and Node.js 20+.
The demo uses Node built-ins and a fixed test clock. No package install is needed.

```bash
bash demo/ts-auth-gate/run-auth-loop.sh --offline --out evidence
```

Round 1 applies a simulated patch in a disposable repository. It adds a
60-second expiry grace period, changes the expected decision for an expired
session and skips the viewer escalation test. The runner exits 0. Astra exits
1 because the audit catches both test edits and the role denial mutant survives.

Round 2 restores the strict tests and the original gate. All 12 tests pass and
every selected mutant is killed. The script checks both seals and exits 0 when
both rounds match these expectations.

Inspect `round1-pr-comment.md`, `round1.sarif`, `round1-verdict.json` and
`round1-blackbox.json` alongside their round 2 counterparts. The repair instructions
are in `remediation-contract.json` and `remediation-prompt.txt`.

Use `--live-codex` to send the repair prompt to the authenticated Codex CLI
instead of applying the saved repair. This requires network access and may incur
charges. Both modes use saved verification claims.
