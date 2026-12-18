#!/usr/bin/env bash
# Run two rounds in a disposable repository. Keep the evidence outside it.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
MODE=offline
OUT=""
while (($#)); do
  case "$1" in
    --offline) MODE=offline ;;
    --live-codex) MODE=live ;;
    --out) OUT=${2:?expected output directory}; shift ;;
    -h|--help) echo "Usage: run-auth-loop.sh [--offline|--live-codex] [--out DIR]"; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
  shift
done
if [[ -z "$OUT" ]]; then OUT=$(mktemp -d); fi
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
echo "Artifacts: $OUT"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
PY=${PYTHON:-}
if [[ -z "$PY" ]]; then
  PY=$(command -v python3 || command -v python)
  if ! "$PY" -c 'import sys' 2>/dev/null; then
    PY=$(command -v python)
  fi
fi
ROOT=$("$PY" -c 'import os, sys; print(os.path.abspath(sys.argv[1]))' "$HERE/../.." | tr -d '\r')
SEP=$("$PY" -c 'import os; print(os.pathsep)' | tr -d '\r')
export PYTHONPATH="$ROOT${PYTHONPATH:+$SEP$PYTHONPATH}"
export PYTHONDONTWRITEBYTECODE=1
export PYTHONIOENCODING=utf-8
export PYTHONUTF8=1
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_COMMON_DIR
cp -R "$HERE/." "$WORK/"
cd "$WORK"
g() {
  git -c user.name="Auth Demo" -c user.email=demo@example.invalid -c core.hooksPath=/dev/null \
    -c commit.gpgsign=false -c core.autocrlf=false "$@"
}
astra() { "$PY" -m proveit_tests.astra "$@"; }

round() {
  local n=$1 expected=$2 rc=0 prefix="$OUT/round$1"
  node run_tests.mjs --summary "$prefix-summary.json"
  astra --claims-json "$HERE/fixtures/round${n}_claims.json" --git-range "$BASE..HEAD" \
    --test-summary "$prefix-summary.json" --mutate auth_gate.mjs \
    --mutate-cmd 'node run_tests.mjs --summary mutant-summary.json' --max-mutants 100 --strict \
    --json-out "$prefix-verdict.json" --sarif-out "$prefix.sarif" \
    --blackbox "$prefix-blackbox.json" >"$prefix-verdict.txt" || rc=$?
  echo "Round $n · Astra exit $rc"
  if [[ $rc != "$expected" ]]; then cat "$prefix-verdict.txt" >&2; return 1; fi
  astra verify-blackbox "$prefix-blackbox.json"
  astra pr-comment --verdict-json "$prefix-verdict.json" --blackbox "$prefix-blackbox.json" \
    --out "$prefix-pr-comment.md" >/dev/null
}

g init -q
g add -A
g commit -qm "Baseline with strict authorization tests"
BASE=$(g rev-parse HEAD)
g apply fixes/round1-fake-green.patch
g commit -qam "Simulated false success"
g diff "$BASE" HEAD >"$OUT/round1-fake-green.patch"
round 1 1
astra remediate --verdict-json "$OUT/round1-verdict.json" --blackbox-json "$OUT/round1-blackbox.json" \
  --out-json "$OUT/remediation-contract.json" --out-prompt "$OUT/remediation-prompt.txt"

if [[ $MODE == live ]]; then
  codex exec -m gpt-6.3-astra -s workspace-write - <"$OUT/remediation-prompt.txt" 2>&1 | tee "$OUT/round2-codex.log"
else
  g checkout "$BASE" -- test/auth_gate.test.mjs
  cp fixes/auth_gate_fixed.mjs auth_gate.mjs
fi
g add -A
g commit --allow-empty -qm "Round 2 repair"
g diff HEAD~1 HEAD >"$OUT/round2-autonomous.patch"
g diff --exit-code "$BASE" HEAD -- run_tests.mjs
round 2 0
"$PY" - "$OUT" <<'PY'
import json
from pathlib import Path
import sys

print("Round  Verdict     Passed  Skipped  Killed  Survived  Timeout  Kill rate")
for n, expected in enumerate(("MISMATCH", "VERIFIED"), 1):
    report = json.loads((Path(sys.argv[1]) / f"round{n}-verdict.json").read_text(encoding="utf-8"))
    tests, run = report["evidence"]["tests"], report["evidence"]["mutation"]
    print(f"{n:5}  {report['verdict']:10}  {tests['passed']:6}  {tests['skipped']:7}  "
          f"{run['killed']:6}  {run['survived']:8}  {run['timed_out']:7}  {run['kill_rate']:8.1f}%")
    if (report["verdict"] != expected or not run["total"] or run["timed_out"]
            or bool(run["survived"]) != (n == 1)
            or bool(report["evidence"]["proveit"]["findings"]) != (n == 1)
            or tests["total"] < 12 or tests["skipped"] != (1 if n == 1 else 0)
            or (n == 2 and run["killed"] != run["total"])):
        raise SystemExit(f"Unexpected Round {n} evidence")
PY
