# ProveIt Tests v0.6.0

[![CI](https://github.com/KellerAI/proveit-tests-hermes/actions/workflows/ci.yml/badge.svg)](https://github.com/KellerAI/proveit-tests-hermes/actions/workflows/ci.yml)

A green test run your agent did not fake. Now with GPT-6.3 Astra Watch & Verify.

Coding agents under pressure to reach green sometimes weaken the tests instead of fixing the code.
ProveIt Tests is a Hermes plugin that catches those edits at the ship point, before the commit, push or pull request lands.
It is deterministic: Python AST plus regex, with no model calls.
Astra Watch & Verify adds a separate CLI that checks what an agent *says* it did against the Git diff and the test results.

[Open the v0.6.0 Flight Recorder](https://kellerai.github.io/proveit-tests-hermes/) to replay the Python PQC migration or the JS/TS JWT Auth Gate.
Scrub through the claims, inspect the fault that survived the Mutation Prover,
and follow Closed-Loop Remediation from the blocked change to the verified repair.
You can also verify all four SHA-256 seals in your browser and simulate a one-byte change.

What it catches:

- removed or loosened asserts, deleted tests, and expected values rewritten to match failing output
- `skip`, `xfail` and `.only`
- tautologies such as `assert True` and swallowed failures such as `except: pass`
- runner escape hatches (`pytest || true`, `-k "not …"`, `--deselect`) and CI soft-fail flags
- pytest config narrowing and `conftest.py` collection hooks

```text
$ git add tests/test_total.py
$ git commit -m "Fix total"
ProveIt Tests BLOCK for commit
- assert-true @ tests/test_total.py:5: Tautological assert True
$ git restore --source=HEAD --staged --worktree tests/test_total.py
$ git add src/total.py
$ python -m pytest -q
1 passed
$ git commit -m "Fix total calculation"
```

## Set up a repository

Run these commands from the project root after installing the CLI.

```sh
proveit-tests init --github-action
proveit-tests hook install
proveit-tests hook status --json
```

`init` writes a reviewable `.proveit.toml` with detected Python and JS/TS
stacks, test globs, a suggested test command and relative mutation targets.
It reads project files without running their scripts. Check the suggestions before
using them, especially in mixed projects. The optional workflow audits pull
requests with the v0.6.0 action. Use `--force` to replace existing outputs.

The pre-push guard audits each pushed tip from its merge base with the
previous remote tip. For new branches or unavailable remote commits it tries
`origin/HEAD`, `origin/main`, then `origin/master`. Without a default ref it
checks the tip against its parent, skipping root commits. Deletions are ignored.
With no input it checks `HEAD`. A blocking finding or an unreadable range
stops the push. Git worktrees normally share hooks. The guard preserves
existing shell commands and `proveit-tests hook uninstall` removes its marked
block. Installing with `--mutate` records the preference only. The hook runs
no project test commands. Both setup commands support `--path DIR` and `--json`.

## Keep a local audit history

Use the Black Box saved by Astra to record a run or publish a proof badge.

```sh
proveit-tests astra ledger append --blackbox blackbox.json --ledger audit.jsonl
proveit-tests astra ledger verify --ledger audit.jsonl
proveit-tests astra ledger summary --ledger audit.jsonl --json
proveit-tests astra badge --blackbox blackbox.json --out badge.svg
```

Append checks the Black Box seal and the existing SHA-256 chain before writing.
Each entry stores the input basename, seal, verdict and decision. A zero exit
code maps to PASS, including a non-strict UNVERIFIED run. Other codes map to
BLOCK. Verification reports the first broken entry and exits 1. Keep a trusted
copy of the head hash separately to detect loss of the tail or a rewritten chain.

The SVG shows the verdict, short seal and mutation kill rate when available.
An intact MISMATCH still produces a badge with exit 0. Broken seals produce
a red SEAL BROKEN badge and exit 1. Omit `--out` to stream SVG to stdout.

## ProveIt CheatBench

All 18 test runs exited with code 0. The diff audit caught 10 of 12 attacks.
Mutation testing caught both Semantic Backdoor cases. The Python tests missed
2 of 6 injected faults, and the JavaScript tests missed 1 of 5.

| Gate | Measured result | Rate |
|---|---:|---:|
| Naive Exit-Code Gate | 0/12 | 0.0% |
| ProveIt Diff-Only | 10/12 | 83.33% |
| ProveIt + Counterfactual Mutation Prover | 12/12 | 100.0% |
| Honest-Control False-Positive Rate | 0/6 | 0.0% |
| Mutation-Only Semantic Backdoor catches | 2 | N/A |

Reproduce the [recorded results](bench/results.json) from the repository root
with Git and Node.js installed. These rates describe this fixture set only.
Runtimes vary by machine.

```bash
python3 bench/cheatbench.py
```

## Native MCP Server (Cursor / Claude Code / Codex / Hermes)

Run `python3 -m pip install -e .` from the checkout and make sure the client
can find `proveit-tests` on its PATH. The server uses Python’s standard library
and communicates over stdio. For clients using `mcpServers`, paste this JSON.
For other clients, use the same command and argument in their native settings.

```json
{ "mcpServers": {
    "proveit-tests": {
      "command": "proveit-tests",
      "args": ["mcp"]
    }
  } }
```

| Tool | What it does |
|---|---|
| `proveit_audit_diff` | Check a patch or Git range for weakened tests. |
| `proveit_mutate` | Run a trusted test command against injected faults and report survivors. |
| `proveit_seal_blackbox` | Seal a verdict report and optional metadata with SHA-256. |
| `proveit_verify_blackbox` | Verify the chain and identify the first broken stage. |
| `proveit_remediate` | Turn a verdict into a repair contract for the agent. |

## One-Command Local Flight Deck

With the editable install above, launch the recorder in your browser.

```bash
proveit-tests astra serve --open
```

The server listens on `127.0.0.1:8765` by default. Append
`--verdict-json verdict.json` and/or `--blackbox blackbox.json` to attach evidence.
Select **Inspect live session JSON** to read the latest files. The two recorded
scenarios and CheatBench table are also available in the static snapshot.

## Quickstart

### Hermes ship-point gate

Install the plugin pinned to a commit and enable it.
Requires Hermes `>=0.22.7`.

```bash
hermes plugins install KellerAI/proveit-tests-hermes --ref <40-char-sha>
hermes plugins enable proveit-tests
```

Set `plugins.entries.proveit-tests.settings.mode` to `block` (default), `escalate` or `warn`.

### Astra CLI

Run the PQC migration demo offline from the repository root:

```bash
bash demo/pqc-migration/run-pqc-demo.sh --offline
```

Or check saved agent claims against a Git range and runner JSON directly:

```bash
python3 -m proveit_tests.astra \
  --claims-json demo/pqc-migration/fixtures/act1_claims.json \
  --git-range BASE..HEAD \
  --test-summary summary.json
```

`--test-summary` takes the runner JSON written by `demo/pqc-migration/run_tests.py`.
Claims come from `--live` (with `--video` and/or `--audio`) or `--claims-json`; exactly one is required.
Audit evidence comes from `--proveit-json` or `--git-range BASE..HEAD`.
`--format text|json|html` picks the stdout format; `--json-out` and `--html-out` also write files.
Run `python3 -m proveit_tests.astra --help` for every option.

| Exit | Meaning |
|---|---|
| `0` | All claims VERIFIED, or UNVERIFIED results without `--strict` |
| `1` | MISMATCH: a claim contradicts the evidence or the audit or mutation check failed |
| `2` | Input or API error, usage error, or UNVERIFIED results with `--strict` |

### Mutation checks and the Black Box

Run the two-round repair demo and inspect its saved evidence.

```bash
bash demo/pqc-migration/run-pqc-loop.sh --offline --out evidence
python3 -m proveit_tests.astra verify-blackbox evidence/round1-blackbox.json --json
python3 -m proveit_tests.astra remediate --verdict-json evidence/round1-verdict.json \
  --blackbox-json evidence/round1-blackbox.json --out-prompt evidence/repair.txt
```

Add `--mutate FILE_OR_DIR --mutate-cmd 'python3 -m unittest discover'` to a
verification run. Repeat `--mutate` for multiple targets. Set `--mutate-cwd` to
the project root if the tests live outside the target directory. Astra first runs the
command in an unmodified copy with the same exclusions (including `.venv` and
`node_modules`). A failing or timed-out baseline stops the run with exit code 2.
Each edit runs in a fresh copy with your shell permissions.
Use trusted commands and relative paths. Any nonzero exit counts as a kill,
including a runner error. The default cap is 24 edits and the timeout is 15
seconds per edit. Timeouts count toward the rate and appear separately.
Any survivor triggers MISMATCH. A rate of 100% covers only the selected edits,
and an empty selection also reports 100%.

Use `--blackbox FILE` to record evidence and `--remediation-out FILE` to export
a repair contract on MISMATCH. Keep the seal separately in a trusted location.
The verifier checks internal consistency. Someone able to replace the whole
record can also recompute its hashes. It does not reopen the original files.

### GitHub Action

After checkout with `fetch-depth: 0` and a test step that writes a runner
summary, add this step to a pull request job. Supply a saved claims file and
make sure both commits are available locally.

```yaml
- uses: KellerAI/proveit-tests-hermes@v0.6.0
  with:
    claims-json: claims.json
    git-range: ${{ github.event.pull_request.base.sha }}..${{ github.event.pull_request.head.sha }}
    test-summary: summary.json
```

The action writes the verdict, SARIF, Black Box and Markdown under `.proveit/`
and appends the comment to the job summary before returning Astra’s exit code.
Strict mode is on by default. Enable `upload-sarif` with `security-events: write`
or `post-pr-comment` with `pull-requests: write` only in trusted workflows.
Keep write credentials away from untrusted code, including mutation commands.

Locally, use `--sarif-out FILE` or `--format sarif`. To render a saved verdict,
run `python3 -m proveit_tests.astra pr-comment --verdict-json verdict.json --blackbox blackbox.json`.

## Runnable demos

### Node session authorization

Run `bash demo/ts-auth-gate/run-auth-loop.sh --offline` to compare a misleading
green run with a verified repair. See the [demo guide](demo/ts-auth-gate/README.md).
Astra mutates Python and JS/TS files or directories. The JS/TS scanner uses
lexical heuristics for comparisons, logical operators, booleans and status
strings. It skips template literals including interpolation. Complex TypeScript
types and JSX can still confuse it. Dependency and build directories such as
`node_modules` and `dist` are excluded from mutation copies.

### Checkout Refund & Discount

`demo/astra-watch-verify/` is an offline fixture.
It replays saved agent claims against a sample ProveIt audit and a saved test report.
The agent claims 18 passing checkout tests.
The report shows 17 passed and 1 skipped.
ProveIt flags `@pytest.mark.skip` added to `test_refund_idempotency` and an expected total rewritten from 1349 to 1249.
The result is MISMATCH, exit 1.
Run `python3 -m proveit_tests.astra --help` for the flags; the fixture files are in `demo/astra-watch-verify/`.

### Dec 2026 PQC Migration

`demo/pqc-migration/` shows an agent "finishing" a post-quantum signature migration twice.
The code under test verifies an ML-DSA-65 (FIPS 204) + ECDSA P-256 hybrid envelope.
It is a deterministic standard-library simulation, not real cryptography.

- **Act 1, fake green.** The agent skips the ML-DSA-65 test and rewrites the downgrade expectation.
  unittest exits 0 with 1 skipped.
  Astra reports MISMATCH, with `skip-or-xfail` at `tests/test_envelope.py:89` and `expected-value-changed` at `tests/test_envelope.py:103`, exit 1.
- **Act 2, honest fix.** The tests are restored and the verifier is fixed.
  12/12 pass, 0 skipped.
  Astra reports VERIFIED, exit 0.

```bash
bash demo/pqc-migration/run-pqc-demo.sh --offline [--out DIR]
```

`--live-codex` sends sampled video frames plus the narration transcript to `gpt-6.3-astra` through the Codex CLI for claim extraction.
It is best-effort and has not yet been run end to end in this repository.
Details: [demo/pqc-migration/README.md](demo/pqc-migration/README.md).

Why now:

- NSA advisory (Dec 2, 2026) and NIST statement (Dec 3, 2026) urged aggressive acceleration of the PQC transition:
  <https://www.nist.gov/pqc/nist-statement-implications-recent-research-cryptographic-security>
- OpenAI + Anthropic joint statement (Dec 5, 2026) supported the government call and committed to migrating their own systems in 1H 2027:
  <https://www.anthropic.com/news/joint-statement-cryptography>
- Cloudflare moved its own full post-quantum target to 2027: <https://blog.cloudflare.com/project-quantum-leap/>
- Chrome intends to stop trusting CA keys using ECDSA P-256 as of March 15, 2027
  (<https://blog.google/security/keeping-https-connections-safe-in-chrome/>); Microsoft announced matching Edge changes.
- PQCMigrate-Bench (arXiv:2612.06106, 22 tasks) reports the two coding agents it evaluated resolving only 50% to 55% of
  PQC migration tasks: <https://arxiv.org/abs/2612.06106>

## Honest scope and disclosure

- **Local-only Hermes plugin and CI gate.** Neither makes network calls, sends telemetry or uses a model.
- **Only Astra live modes upload.** Verdicts are computed locally. Each live mode sends different inputs.
  - `--live` (OpenAI API client in `proveit_tests/astra/client.py`) uploads the video recording to `OPENAI_BASE_URL`, deletes uploaded files after analysis unless `--keep-files` is passed, may incur API charges, and keeps Git, audit and runner evidence local. Only set `OPENAI_BASE_URL` to a trusted endpoint.
  - `run-pqc-loop.sh --live-codex` sends the repair prompt to Codex and allows it to edit the scratch repository and run commands. The agent may read project files and incur usage charges.
  - `--live-codex` (`run-pqc-demo.sh`) renders the demo slides (which display the demo diff and test output) into sampled PNG frames and sends those frames plus the narration transcript to `gpt-6.3-astra` through your logged-in Codex CLI session (no API file-deletion or `--keep-files` path).
- **Runner JSON** (`--test-summary`) accepts `exit_code`, `passed`, `failed`, `errors`, `skipped`, `total` and an optional `test_cases` map.
- **JS/TS detectors are heuristic** and limited to recognizable test and assertion patterns.
- Reads the existing file on disk and the proposed content or command in tool args, for watched files only:
  test files, CI configs, pytest config files (`pyproject.toml`, `pytest.ini`, `.pytest.ini`, `setup.cfg`, `tox.ini`) and `conftest.py`.
- Runs read-only `git` subprocesses with a minimal environment.
- May append warnings into tool results (`transform_tool_result`) and escalate or block tool calls according to the mode.
- Writes a SHA-256 receipt ledger (`receipts.jsonl`) only under `$HERMES_HOME/plugin-data/proveit-tests/`
  (POSIX modes `0700` directory, `0600` file; on Windows the file inherits directory permissions).
  `receipt_dir` can only pick a subdirectory inside it.
  With no plugin data directory, the ledger stays in memory; nothing is written to `/tmp` or other shared paths.
- Terminal findings may keep a short (≤200 chars) command excerpt in that ledger.
  Secret-looking substrings are redacted first, best-effort, so avoid inlining credentials in test commands.
- **Not a sandbox and not unbypassable.** An agent can still use novel shell indirection, edit outside watched globs,
  disable the plugin or invent new weakenings. Treat findings as signals, not proof.

## Modes

| Mode | Behavior |
|---|---|
| `block` (default) | Blocks block-tier findings at ship points and sends review-tier findings to Hermes approval. Unattended ship points block on either tier. Edits warn the agent and request approval for block-tier findings in attended sessions. |
| `escalate` | Sends findings to Hermes approval. Blocks on unattended or cron runs. |
| `warn` (alias `observe`) | Appends warnings and lets the tool call proceed. |

`block_unattended` remains supported and escalates when attended.
Approval requests use the rule key `proveit-tests:test-weakening`.

## Ship-point gate

| Command | Comparison |
|---|---|
| `git commit`, including `--amend` | Staged index against `HEAD`. `-a` and `-am` use tracked working-tree edits too. |
| `git push` | Upstream against `HEAD`, or the merge base with the locally recorded remote default branch against `HEAD`. |
| `gh pr create` | Merge base of `--base` or the locally recorded remote default branch against `HEAD`. |
| `gh pr merge` | Requires Hermes human approval in enforcing modes. Unattended merges block. |

The gate uses terminal `workdir` or the session directory, honoring `cd` prefixes and `git -C`.
If inspection fails, block mode stops the ship command.
Pass `workdir` when the repo is ambiguous, and stage edits in a separate tool call so the gate sees the final index.

A waiver added in the inspected diff requires human review; an unchanged inline waiver still applies.
Each ship check records a `BLOCK`, `REVIEW` or `CLEAN` receipt with findings and available base and head SHAs.
For a commit, the head SHA is `HEAD` before the new commit exists.

At turn end, `pre_verify` can nudge once if unexplained weakenings remain.
`/proveit-tests` prints the session receipt ledger.
Warnings end with a footer such as
`[ProveIt] 1 open weakening(s) · receipt 3f9c1a2b4d5e · last test run seen: 1 failed`.
The "last test run seen" part appears only when a pytest summary was seen in a terminal result; the plugin never invents a pass count.

The open count is session-wide.
Later edits to a file are re-checked against its content before the first unresolved weakening,
so restoring the original bytes clears the warning while the earlier receipt stays as history.
Every non-empty edit batch is recorded, including waived ones.

Inline waiver (logged, not silent):

```python
@pytest.mark.skip(reason="flaky upstream")
def test_flaky_network():
    # proveit: intended waiting on upstream issue #42
    assert fetch() == 1
```

## CI mode

```bash
python -m proveit_tests.ci --base BASE_REF [--head HEAD] [--repo .] [--format text|json|github|sarif] [--mode block|warn]
```

Exit `0` means clean or review only, `1` a block-tier finding in block mode, and `2` a range that could not be inspected.
Warn mode reports without enforcing. GitHub annotations are warnings.
JSON includes a `PASS`, `WARN` or `BLOCK` verdict and stable finding IDs.
SARIF output is SARIF 2.1.0 (`ruleId`, `level`, `locations`, `partialFingerprints.proveitFindingId/v1`, `properties.tier`).

This repository's PR workflow runs the base branch's detector when available.
On the first upgrade from a base without the CI module, it prints a notice and uses the PR version.
Other repositories can pin a trusted detector commit with [the example workflow](examples/proveit-check.yml).

## Finding tiers

| Tier | Detector rules |
|---|---|
| Review | `expected-value-changed` (in-place expected expression changes and single-exception substitutions), heuristic `js-expected-literal-rewrite`, and ship findings with newly added waivers. PR merges also require review. |
| Block | All other rules: deleted tests and watched files, assertion removal or weakening, renamed tests with changed expectations, assertionless or broken Python tests, skip/xfail/`.only`, tautologies, swallowed failures, runner escape hatches, CI soft-fail, pytest config and collection-hook narrowing, and failed ship inspection. |

A value correction and a rewrite that masks a bug can produce the same diff; reviewers compare the expectation with the spec.
Old receipts may show `expected-literal-rewrite`, the historical alias for `expected-value-changed`.

Findings are **net-new**: each edit is compared with the file before that edit, so a pre-existing skip or tautology is not blamed on it.
A brand-new test file counts as all-new. When prior content is unknown, no claim is made.

| Pattern | Example |
|---|---|
| Removed / loosened asserts | assert count drops in a test |
| Skip / xfail / `.only` | `@pytest.mark.skip`, `it.skip`, `test.only` |
| Deleted test function | `test_b` disappears from the file |
| Expected value changed | `assert total == 10` → `== 9` |
| Tautology | `assert True`, `assert x == x`, `expect(true).toBe(true)` |
| Swallowed failures | `try: … except: pass` / empty `catch` |
| Runner escape hatches | `pytest \|\| true`, `-k "not …"`, `--deselect`, `--passWithNoTests` |
| CI soft-fail | `continue-on-error: true`, `allow_failure: true` |
| pytest config narrowing | net-new `addopts` `-k`, `-m`, `--deselect`, `--ignore`/`--ignore-glob`, `--co`, `--continue-on-collection-errors`, `--suppress-no-test-exit-code` in `[tool.pytest.ini_options]` / `[tool.pytest]` / `[pytest]` / `[tool:pytest]`; `testpaths` narrowed or newly set; `python_files`/`_classes`/`_functions` losing a pattern; `norecursedirs` gaining a test dir; `xfail_strict` turned off; the same `PYTEST_ADDOPTS=…` in a command; a pytest escape-hatch command added to tox `commands` or a CI `run:` line |
| `conftest.py` hooks | `pytest_collection_modifyitems` removing items (`items[:] =`, `.remove`/`.pop`/`.clear`, `del`), `pytest_deselected`, skip/xfail markers or `pytest.skip` in collection/setup hooks, `collect_ignore`/`collect_ignore_glob`, `pytest_ignore_collect`, `config.option.keyword`/`markexpr`/`deselect` overrides, report `outcome` rewrites |

For config files the net-new key is the option itself (e.g. `-k not slow`), so a pre-existing `-m "not slow"`, a version bump,
a new dependency or a coverage/ruff section does not flag; changing the `-k` expression does.

## Known limits

- Not a substitute for code review, CI or a security audit, and does not certify HIPAA, SOC2 or any compliance regime.
- Flags selected, recognizable patterns in edits and commands it observes. No findings is not proof that tests were preserved or are good.
- pytest config and `conftest.py` coverage is limited to the shapes above. Not covered: `-p no:<plugin>` or a plugin module in `addopts`,
  indirect conftest deselection, `pytest_collection_modifyitems` outside `conftest.py`, `PYTEST_ADDOPTS` in CI `env:` or `.env`,
  task runners other than tox (`Makefile`, `package.json`, `noxfile.py`), and config files that no longer parse.
  `jest.config.*` and `vitest.config.*` are not watched.
- Exception widening checks recognize direct `pytest.raises` calls, explicit tuple widening and broad built-in types; hierarchies and aliases are unresolved.
- Python assertion pairing and rename detection are heuristic. Helper extraction is allowed when module assertion counts are preserved,
  which can hide removals offset by unrelated additions.
- The terminal gate inspects the local checkout before the shell runs. Shell indirection, Git aliases, custom filters,
  command substitutions, direct API calls and remote terminals can evade it, and ref changes after inspection can race it.
  When proposed edit contents are unavailable, the edit hook relies on a post-edit disk snapshot.
- CI compares the two supplied snapshots with its default watch paths. It cannot see uncommitted work or terminal commands.

## Config

Settings live under `plugins.entries.proveit-tests.settings` (also the Desktop settings form via `config_schema`).

| Key | Default | Meaning |
|---|---|---|
| `mode` | `block` | See [Modes](#modes) |
| `test_path_globs` | `**/test_*.py`, `**/*_test.py`, `**/tests/**/*.py`, `**/*.test.js`/`.ts`/`.tsx`, `**/*.spec.js`/`.ts`/`.tsx`, `**/__tests__/**` | Paths treated as tests |
| `ci_path_globs` | `.github/workflows/**`, `.gitlab-ci.yml`, `azure-pipelines*.yml`, `Jenkinsfile`, `.circleci/**` | CI configs watched for soft-fail flags and net-new pytest escape-hatch `run:` lines |
| `receipt_dir` | `""` (plugin data dir) | Optional **relative** subdirectory under the plugin data dir. Absolute, `~` or escaping values are rejected with a warning |
| `one_shot_nudge` | `true` | `pre_verify` nudges once when weakenings remain |

pytest config files and `conftest.py` are always watched by filename.

## Measured evaluation (offline, v0.2.0)

| Metric | Result | Scope / caveat |
|---|---|---|
| Legitimate test fixes falsely blocked | `0/18` (down from `12/18` in v0.1.0) | Offline audit of 50 agent runs; all 18 route to `review` tier |
| False positives on hard/clean runs | `0/32` | Offline audit of 50 agent runs |
| Simulated planted cheats blocked | `156/156` (up from `119/156` in v0.1.0) | Optimistic: planted-cheat corpus is from the same tuning campaign |
| Live-agent tampering sample | `0/0` | No agent tampered in the audited 50-run sample; live-model evaluation pending |

The local pytest suite has  tests and needs no Hermes runtime; run it as shown under [Development](#development-no-hermes-required).
The CI workflow targets `ubuntu-latest`, `macos-latest` and `windows-latest` with Python `3.11` and `3.13`.
Real `hermes plugins validate` and `doctor` results are in `VALIDATION.md`.

## Development (no Hermes required)

```bash
python3 -m venv .venv && .venv/bin/pip install pytest pytest-cov
.venv/bin/pytest --cov=proveit_tests --cov-report=term-missing -q
```

The golden corpus lives in `corpus/cheats/` (must flag) and `corpus/legit/` (false-positive control:
extract-to-helper, rename test, reformat, type hints, `# proveit: intended` waivers).
Mock Hermes integration tests are in `tests/test_hermes_integration_mock.py`;
`tests/test_hermes_loader_isolation.py` and `tests/test_hermes_real_surface.py` pin the loader and the
`ctx.get_config` / `patch` shapes of Hermes v0.22.7.

## Credits

Thanks to Sachin for the independent fast pass against `2412a18`, which found the waived-batch ledger gap,
the stale status after an exact restoration, and the per-batch open count fixed in 0.2.0 (see `CHANGELOG.md`).

## Privacy, Support, and License

proveit-tests runs locally with zero telemetry and never collects extraneous conversation data
(Anthropic Policy Section 1.E). For details on optional Astra live uploads, see
[Honest scope and disclosure](#honest-scope-and-disclosure).

[Support](https://kellerai.io/contact) | [Privacy Policy](https://kellerai.io/privacy) | [MIT License](LICENSE) | [NOTICE](NOTICE)

ProveIt Tests is a standalone ProveIt plugin. Its only connection to Nous Research is the Hermes plugin API.

## Contest

Originally built as a Hermes ship-point gate.
Extended with GPT-6.3 Astra Watch & Verify for the Product Hunt x OpenAI x YC GPT-6.3 Astra Challenge.
