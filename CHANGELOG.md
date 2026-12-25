# Changelog

## [Unreleased]

- Added the Claude Directory manifest, attribution notice, and links to support and the privacy policy.

## [0.6.0]

- Added `proveit-tests init` to detect Python and JS/TS projects, write
  `.proveit.toml` and optionally generate a pull request audit workflow.
  JS/TS commands use the package manager selected by the lockfile.
  Pull requests and pushed refs are audited from their merge bases.
- Added a worktree-aware Git pre-push guard with install, status and uninstall commands.
- Added `astra ledger` to append verified Black Box seals, check the hash chain
  and summarize verdicts. Writers use a sidecar lock on Windows and POSIX.
- Ledger verification accepts CRLF line endings. The pre-push guard falls back
  to `python` when neither `proveit-tests` nor a working `python3` is available.
- Added deterministic SVG proof badges with a visible warning for broken seals.
- Added a browser diff sandbox with seven heuristic checks and a hash-linked
  audit ledger for both Flight Recorder scenarios. Delete and restore the
  first round in memory to see how verification detects a missing link.
  Expectation rewrites alone produce a warning in the sandbox.
- Added `ci --range BASE..HEAD` as shorthand for `ci --base BASE --head HEAD`.

## [0.5.0]

- **Native Pure-Stdlib MCP Server** - `proveit-tests mcp` exposes 5 tools over
  stdio for diff audits, mutation testing, Black Box sealing, verification and remediation.
- **ProveIt CheatBench** - across 18 Python and JavaScript cases, the combined
  gate detected 12/12 attacks with 0/6 false positives (0.0% FPR). Mutation
  testing caught both Semantic Backdoors missed by the diff audit.
  Run `python3 bench/cheatbench.py` with Git and Node.js installed.
- **One-Command Local Flight Deck** - `proveit-tests astra serve --open` opens
  the recorder on 127.0.0.1:8765 by default. The session API rereads saved
  verdict and Black Box files on each request.
- **Web Flight Recorder v0.5.0** - filter measured CheatBench cases, inspect
  mutation-only catches, copy MCP settings and launch commands, and see
  whether the recorder is connected to the local server.
- Flag new unittest expected failures and detect commented JS/TS assertions
  with a line-based heuristic.
- Patch audits retain Python test and pytest configuration context in partial
  hunks and flag renames that move files outside watched paths.
- Ignore existing JS/TS assertion comments when checking for newly disabled assertions.
- Bind optional metadata and its JSON types to the first stage of a Black Box
  seal and preserve compatibility with 0.4.0 seals containing mixed local paths.

## 0.4.0

- Fix Windows Python discovery in the composite action and auth demo, and
  use UTF-8 for action output.
- Reject failing or timed-out isolated baselines before scoring mutations.
- Keep checkout-relative mutation locations, limit JS snippet generation to
  selected edits, and scope JS expected literal waivers to individual lines.
- Accept sealed 0.3.0 records with raw paths and keep rule and tier labels
  together in the PR preview.

- Add Python and Node recordings to the web flight recorder with verified Black
  Boxes, pull request previews and SARIF annotations.
- Add a composite GitHub Action, Astra SARIF 2.1.0 output and pull request
  summaries with Black Box verification and remediation criteria.
- Add token-based JS/TS mutations and a two-round Node session authorization demo.
- Detect Node assertion rewrites, including repeated expected values, and
  recognize `.mjs` and `.cjs` test and spec files.

## 0.3.0 (Alien-Tech)

### Fixed

- Stop timed-out mutation process groups on POSIX and exclude Python tests
  from directory discovery. Resolve relative targets against `--mutate-cwd`
  for both execution and sealing.
- Keep absolute artifact directories out of Black Boxes and the Flight Recorder.
- Allow additional passing regression tests in the live PQC repair round.

### Added

- Replay both rounds of the PQC simulation in the interactive Flight Recorder.
  Inspect claims, patches and mutants, then verify or tamper with a local
  Black Box in the browser.

- Astra can test Python mutations in project copies, block verification on
  surviving mutants and display each edit in the Counterfactual Mutant Kill Matrix.
- Record five SHA-256 stages with `--blackbox`, check them with `verify-blackbox`
  and export a repair contract with `remediate` or `--remediation-out`.
- Run `bash demo/pqc-migration/run-pqc-loop.sh --offline` to see both rounds.
  Both modes save the fake-green and repair patches. Live mode also saves
  Codex output in `round2-codex.log`.
  The strict suite also checks the status of an allowed classical envelope.

- Add `demo/pqc-migration/`, a two-act post-quantum migration demo. In Act 1 the
  agent fakes green and Astra reports MISMATCH with `skip-or-xfail` and
  `expected-value-changed`. In Act 2 the agent fixes the verifier and Astra
  reports VERIFIED. Run it with `run-pqc-demo.sh --offline`; `--live-codex` is
  best-effort. The crypto is simulated, not real ML-DSA or ECDSA.

### Changed

- Astra passing-count claims now account for known failures, errors and skips.
- An "all tests passed" claim with zero tests run is UNVERIFIED (exit 2 with
  `--strict`, 0 without).
- Astra rejects a test summary whose counts exceed its total.
- A non-JSON API response gives an error naming the endpoint.
- `--help` documents every option, defaults, examples and exit codes.
- The HTML report no longer labels offline runs as live.

- Redesign the offline Astra HTML report with the Prism Cube mark,
  frosted glass panels, a calibrated verdict gauge and filterable side-by-side
  evidence. The audit ledger includes AST findings and test runner counts.
- Show the source of saved Astra claims in text, HTML and JSON reports.
  `--claims-source` overrides the JSON `via` field and the default is `offline`.
- Add the standalone Astra Watch & Verify CLI with offline claim fixtures,
  opt-in live recording analysis, local Git and test evidence checks, and
  text, JSON and self-contained HTML reports.

### Docs

- Rewrite `README.md` with a quickstart for the Hermes gate and the Astra CLI,
  runnable demos and an honest-scope section.

## 0.2.0

- Classify in-place expected-value changes as review items and block recognizable
  assertion weakening, including direct exception widening and renamed tests
  with changed expectations.
- Gate commit, push and pull request commands against local Git changes. Block
  recognizable weakening by default and send new waivers to human review.

- Add a CI command with text, JSON, GitHub annotations, and SARIF 2.1.0 output,
  plus a pull request workflow that checks changes with the base branch's detector.
- Align `plugin.yaml` and `pyproject.toml` with the outcome-first headline and
  document offline evaluation metrics and caveats in `README.md` and `VALIDATION.md`.

### Repository

- Removed internal working notes (`STATUS.md`, `REMAINING-APPROVALS.md`, `drafts/`) and
  machine-specific paths from the public repo.
- Added `scripts/check_public_hygiene.py`, run by `tests/test_public_hygiene.py` and the
  `public-hygiene` workflow, so internal note files and markers fail the build.

Fixes from Sachin's independent fast pass against `2412a18` (169 passing, 4/4 sampled
patterns warned, three confirmed bugs). Thanks, Sachin.

### Fixed

- Detect expected-expression replacements in Python comparisons and unittest
  assertion calls. Renamed tests with a changed expectation are blocked, and
  in-place rewrites are sent for review.
- Make receipt confinement and persistence tests portable to Windows while
  retaining the POSIX permission checks.

- **Fully waived batches now reach the ledger.** `ProveItRuntime.decide` returned before
  `Ledger.record` when every finding was waived, which broke the "logged, not silent" promise.
  Every non-empty batch is now recorded; warn and escalate are still suppressed when nothing is
  open. A same-line `# proveit: intended` waiver on `assert True` was also dropped by the detector
  before it could be logged; it is now marked waived and recorded like other waivers.
- **An exact restoration clears the current warning.** After `assert True` was reverted to the
  original bytes, `pre_verify` still reported "unexplained weakening remains". Outstanding
  findings are now reconciled on every later edit to a watched file, including clean and
  strengthening edits, by re-checking against the content before the first unresolved
  weakening. Historical receipts are kept.
- **The open count spans files and batches.** `_unexplained` was overwritten per batch, so the
  footer only reflected the latest edit. Outstanding findings are now tracked per file (and for
  commands) with stable identities, so two unresolved edits in two files count as 2 and
  restoring one gives 1.
- **A failed restore no longer clears the warning.** For `write_file` and `patch`, the
  restoration check ran in `pre_tool_call`, before the write landed, so a restore that failed
  (for example `Error: permission denied`) dropped the open count to 0 while the weakening was
  still on disk. The pre-edit reconcile is now provisional, and `post_tool_call` undoes it and
  reconciles against what is actually on disk. Found by the Black Team's independent review.
  The same path also clears a weakening the human denies in escalate mode, since Hermes
  still emits `post_tool_call` for blocked calls and the disk is unchanged.

### Changed

- The slash command is renamed from `/proveit` to `/proveit-tests`.

### Known limitations

- Widened `pytest.raises(...)` expectations are not flagged yet (documented in the README).
