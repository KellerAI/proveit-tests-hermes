"""Exercise onboarding, pre-push audits, chained receipts and SVG output."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from xml.etree import ElementTree

import pytest

from proveit_tests import __version__, onboarding
from proveit_tests.__main__ import main
from proveit_tests.astra.badge import render_badge
from proveit_tests.astra.blackbox import build_blackbox, canonical_json
from proveit_tests.astra.client import parse_saved_claims
from proveit_tests.astra.ledger import append_ledger, summarize_ledger, verify_ledger
from proveit_tests.astra.models import EvidenceBundle, WatchVerifyReport
from proveit_tests.astra.mutator import MutationReport

ROOT = Path(__file__).resolve().parents[1]


def test_flight_recorder_v060():
    html = (ROOT / "docs/index.html").read_text(encoding="utf-8")
    assert "<title>ProveIt · Astra Flight Recorder v0.6.0</title>" in html
    assert "KellerAI/proveit-tests-hermes@v0.6.0" in html
    for name in ("sandbox", "sandboxLamp", "sandboxPresets", "sandboxInput",
                 "sandboxFindings", "sandboxPreview", "ledger", "ledgerStatus",
                 "ledgerChain", "ledgerDeleteR1", "ledgerRestore"):
        assert html.count(f'id="{name}"') == 1
    detector = html.rsplit("<script>", 1)[1]
    for rule in ("skip-or-xfail", "expected-value-changed", "tautology-assert",
                 "js-skip", "js-only", "js-expected-literal-rewrite", "js-commented-assert"):
        assert f'"{rule}"' in detector
    assert "SIMULATE DELETING ROUND 1" in html
    assert "RESTORE LEDGER CHAIN" in html
    assert not re.search(r"\bfr" + r"ee\b", html, re.I)
    for prefix in ("workspace", "Users", "home/box", "var/folders"):
        assert f"/{prefix}/" not in html


def cli(capsys, *args, code=0):
    assert main(list(map(str, args))) == code
    output = capsys.readouterr()
    return json.loads(output.out) if "--json" in args else output.out


def test_init_mixed_and_conflicts(tmp_path, capsys):
    (tmp_path / "pyproject.toml").touch()
    (tmp_path / "test_calc.py").touch()
    (tmp_path / "calc.py").touch()
    (tmp_path / "calc.test.ts").touch()
    (tmp_path / "calc.ts").touch()
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules/vendor.js").touch()
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {"test": 'node "my runner"'}}))
    args = ("init", "--path", tmp_path, "--github-action", "--json")
    result = cli(capsys, *args)
    assert result["stacks"] == ["python", "javascript", "typescript"]
    assert result["test_command"] == "pytest && npm test"
    assert result["mutation_targets"] == ["calc.py", "calc.ts"]
    assert {"**/test_*.py", "**/*.test.ts"} <= set(result["test_globs"])
    config, action = map(Path, result["files"])
    original = config.read_text()
    assert 'schema_version = "0.6.0"' in original
    if sys.version_info >= (3, 11):
        import tomllib
        assert tomllib.loads(original) == {k: v for k, v in result.items() if k != "files"}
    workflow = action.read_text()
    assert "KellerAI/proveit-tests-hermes@v0.6.0" in workflow
    assert "actions/checkout@v4" in workflow and "fetch-depth: 0" in workflow
    claims, _ = parse_saved_claims(workflow.split("echo '")[1].split("'")[0])
    assert claims[0].category == "no_tests_weakened"
    config.write_text("custom")
    assert ".proveit.toml" in cli(capsys, *args, code=1)["error"]
    assert config.read_text() == "custom"
    config.unlink()
    action.write_text("custom")
    assert "proveit.yml" in cli(capsys, *args, code=1)["error"]
    assert action.read_text() == "custom" and not config.exists()
    cli(capsys, *args, "--force")
    assert config.read_text() == original and action.read_text() == workflow


@pytest.mark.parametrize("name,command", [
    ("setup.py", "pytest"), ("requirements-dev.txt", "pytest"), ("pytest.ini", "pytest"),
    ("test_x.py", "python3 -m unittest discover"), ("x.test.js", "node --test"),
    ("x.test.ts", "node --test"), ("tsconfig.json", "node --test"),
])
def test_detection(tmp_path, name, command):
    (tmp_path / name).write_text("import unittest\n" if name == "test_x.py" else "")
    assert onboarding.init_repo(tmp_path)["test_command"] == command


def git(root, *args):
    subprocess.run(["git", "-c", "user.email=test@example.org", "-c", "user.name=Test", *args],
                   cwd=root, check=True, capture_output=True)


def test_hook_shared_with_worktree(tmp_path, capsys):
    repo = tmp_path / "primary"
    repo.mkdir()
    git(repo, "init")
    file = repo / "test_gate.py"
    file.write_text("def test_gate():\n    assert gate() == 42\n")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "initial")
    work = tmp_path / "other tree"
    git(repo, "worktree", "add", "--detach", str(work))
    hook = repo / ".git/hooks/pre-push"
    before = "#!/usr/bin/env sh\n"
    after = "echo custom\nexit 0\n"
    hook.write_text(before + after)
    args = ("--path", work, "--json")
    assert not cli(capsys, "hook", "status", *args)["installed"]
    status = cli(capsys, "hook", "install", "--mutate", *args)
    assert status == dict(installed=True, mutate=True, hook_path=str(hook))
    content = hook.read_text()
    assert content.count("# BEGIN PROVEIT-TESTS HOOK") == content.count("# END PROVEIT-TESTS HOOK") == 1
    if os.name != "nt":
        assert hook.stat().st_mode & 0o777 == 0o755
    assert onboarding.hook_install(repo, mutate=True) == status
    assert hook.read_text() == content
    hook.write_text(content.replace(before, before + "echo before\n"))
    assert not onboarding.hook_install(work)["mutate"]
    assert not cli(capsys, "hook", "uninstall", *args)["installed"]
    assert hook.read_text() == before + "echo before\n" + after
    assert os.access(hook, os.X_OK)
    hook.unlink()
    onboarding.hook_install(repo)
    onboarding.hook_uninstall(work)
    assert not hook.exists()


def run_hook(repo, hook, updates=b""):
    command = [hook]
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    if os.name == "nt":
        shell = Path(shutil.which("git")).parent.parent / "bin" / "sh.exe"
        if not shell.is_file():
            shell = shutil.which("sh")
            if not shell:
                pytest.skip("Git shell unavailable")  # proveit: intended Windows requires sh to run hooks
        command = [shell, Path(hook).as_posix()]
        env["PATH"] = os.pathsep.join((str(Path(sys.executable).parent), env["PATH"]))
    return subprocess.run(command, cwd=repo, env=env, input=updates, capture_output=True)


def test_executable_guard(tmp_path):
    git(tmp_path, "init")
    file = tmp_path / "test_gate.py"
    file.write_text("def test_gate():\n    assert gate() == 42\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-m", "initial")
    file.write_text("def test_gate():\n    assert True\n")
    git(tmp_path, "commit", "-am", "weaken")
    hook = onboarding.hook_install(tmp_path)["hook_path"]

    def run(code):
        result = run_hook(tmp_path, hook)
        assert result.returncode == code, result.stderr
        return result.stdout.decode("utf-8", errors="replace")

    assert "BLOCK" in run(1)
    git(tmp_path, "commit", "--allow-empty", "-m", "unchanged")
    assert "PASS" in run(0)
    git(tmp_path, "update-ref", "refs/remotes/origin/trunk", "HEAD~2")
    git(tmp_path, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
    assert "BLOCK" in run(1)


def box(verdict="VERIFIED", rate=100):
    mutation = None if rate is None else MutationReport(["calc.py"], "pytest", 2, 2, 0, 0, rate, [])
    report = WatchVerifyReport("local", "offline", verdict, [], EvidenceBundle(mutation=mutation))
    return build_blackbox(report, {"VERIFIED": 0, "MISMATCH": 1, "UNVERIFIED": 2}[verdict])


def test_ledger_cli(tmp_path, capsys):
    ledger = tmp_path / "audit.jsonl"
    source = tmp_path / "proof.json"
    args = ("--ledger", ledger, "--json")
    previous = "0" * 64
    for index, verdict in enumerate(("VERIFIED", "MISMATCH", "UNVERIFIED"), 1):
        data = box(verdict)
        source.write_text(json.dumps(data))
        entry = cli(capsys, "astra", "ledger", "append", "--blackbox", source, *args)
        assert entry["index"] == index and entry["prev_entry_sha256"] == previous
        assert entry["schema"] == "proveit-audit-ledger/v1"
        assert entry["decision"] == ("PASS" if index == 1 else "BLOCK")
        assert entry["blackbox_path"] == source.name
        assert entry["blackbox_seal_sha256"] == data["seal_sha256"]
        assert ledger.read_text().splitlines()[-1] == canonical_json(entry)
        previous = entry.pop("entry_sha256")
        assert previous == sha256(canonical_json(entry).encode()).hexdigest()
    check = cli(capsys, "astra", "ledger", "verify", *args)
    assert check["valid"] and check["entries"] == 3 and check["broken_index"] is None
    assert check["status"] == "CHAIN INTACT" and check["head_sha256"] == previous
    summary = cli(capsys, "astra", "ledger", "summary", *args)
    assert summary["counts"] == {"VERIFIED": 1, "MISMATCH": 1, "UNVERIFIED": 1}
    assert [r["index"] for r in summary["summaries"]] == [1, 2, 3]
    original = ledger.read_bytes()
    data["verdict"] = "VERIFIED"
    source.write_text(json.dumps(data))
    error = cli(capsys, "astra", "ledger", "append", "--blackbox", source, *args, code=1)
    assert "SEAL BROKEN" in error["error"]
    assert ledger.read_bytes() == original


def test_broken_chains(tmp_path, capsys):
    source, ledger = tmp_path / "proof.json", tmp_path / "log"
    source.write_text(json.dumps(box()))
    for _ in range(3):
        append_ledger(source, ledger)
    a, b, c = ledger.read_bytes().splitlines(keepends=True)
    for broken, index, reason in [
        (b + c, 1, "genesis"), (a + c + b, 2, "index"),
        (a + b.replace(b"proof", b"Proof") + c, 2, "hash"),
        (a + b + b"{", 3, "Expecting"), (a + b"\xff", 2, "decode"),
    ]:
        ledger.write_bytes(broken)
        result = cli(capsys, "astra", "ledger", "verify", "--ledger", ledger, "--json", code=1)
        assert not result["valid"] and result["status"] == "CHAIN BROKEN"
        assert result["broken_index"] == index and reason in result["reason"]
        assert summarize_ledger(ledger)["entries"] == index - 1
        with pytest.raises(ValueError, match="CHAIN BROKEN"):
            append_ledger(source, ledger)
        assert ledger.read_bytes() == broken
    ledger.write_bytes(a.rstrip())
    append_ledger(source, ledger)
    assert verify_ledger(ledger)["valid"]


@pytest.mark.parametrize("verdict,color", [("VERIFIED", "#15803d"), ("MISMATCH", "#b91c1c")])
def test_badge(tmp_path, capsys, verdict, color):
    data = box(verdict)
    source = tmp_path / "box.json"
    source.write_text(json.dumps(data))
    args = ("astra", "badge", "--blackbox", source)
    svg = cli(capsys, *args)
    assert render_badge(data) == (svg, True)
    assert ElementTree.fromstring(svg).tag.endswith("}svg")
    assert all(s in svg for s in ("PROVEIT", color, verdict, "100% KILL", "bb-" + data["seal_sha256"][:8]))
    assert "SEALED" in render_badge(box(rate=None))[0]
    data["stages"][3]["payload"]["mutation"]["kill_rate"] = 0
    output = tmp_path / "badge.svg"
    for payload in (json.dumps(data), "{", "[]"):
        source.write_text(payload)
        cli(capsys, *args, "--out", output, code=1)
        broken = output.read_text()
        assert ElementTree.fromstring(broken).tag.endswith("}svg")
        assert "SEAL BROKEN" in broken and "TAMPERED" in broken and "#dc2626" in broken


def test_release():
    assert __version__ == json.loads((ROOT / "bench/results.json").read_text())["proveit_version"] == "0.6.0"
    assert subprocess.check_output([sys.executable, "-m", "proveit_tests", "-V"], text=True).strip() == __version__


def test_hook_preserves_custom_shell_and_refuses_unsafe_edits(tmp_path):
    git(tmp_path, "init")
    hook = tmp_path / ".git/hooks/pre-push"
    original = b"#!/bin/bash\n# legacy comment \xff\necho original"
    hook.write_bytes(original)
    onboarding.hook_install(tmp_path)
    onboarding.hook_uninstall(tmp_path)
    assert hook.read_bytes() == original
    for content in (b"#!/usr/bin/env python3\nprint(1)\n", b"# BEGIN PROVEIT-TESTS HOOK\necho user\n"):
        hook.write_bytes(content)
        with pytest.raises(ValueError):
            onboarding.hook_install(tmp_path)
        assert hook.read_bytes() == content


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_relinked_entry_and_invalid_input(tmp_path, newline):
    source = tmp_path / "source.json"
    ledger = tmp_path / "history.jsonl"
    source.write_text("{}")
    with pytest.raises(ValueError, match="SEAL BROKEN"):
        append_ledger(source, ledger)
    assert not ledger.exists()
    source.write_text(json.dumps(box()))
    first = append_ledger(source, ledger)
    second = append_ledger(source, ledger)
    second.pop("entry_sha256")
    second["prev_entry_sha256"] = "0" * 64
    second["entry_sha256"] = sha256(canonical_json(second).encode()).hexdigest()
    ledger.write_text(canonical_json(first) + "\n" + canonical_json(second) + "\n", newline=newline)
    result = verify_ledger(ledger)
    assert result["broken_index"] == 2
    assert result["reason"] == "Previous entry hash mismatch"


@pytest.mark.parametrize("lock, scripts, command", [
    (None, {"test": "vitest run"}, "npm test"),
    ("package-lock.json", {"test": "jest"}, "npm test"),
    ("pnpm-lock.yaml", {"test": "vitest run"}, "pnpm test"),
    ("yarn.lock", {"test": "jest"}, "yarn test"),
    ("bun.lockb", {"test": "jest"}, "bun test"),
    ("bun.lock", {"test": "jest"}, "bun test"),
    ("pnpm-lock.yaml", {"build": "tsc"}, "node --test"),
])
def test_package_test_command(tmp_path, lock, scripts, command):
    (tmp_path / "package.json").write_text(json.dumps({"scripts": scripts}))
    (tmp_path / "calc.test.ts").touch()
    if lock:
        (tmp_path / lock).touch()
    assert onboarding.init_repo(tmp_path)["test_command"] == command


def test_workflow_audits_from_merge_base(tmp_path):
    onboarding.init_repo(tmp_path, github_action=True)
    workflow = (tmp_path / ".github/workflows/proveit.yml").read_text()
    assert workflow.index("actions/checkout") < workflow.index("id: audit_base") < workflow.index("git merge-base")
    assert "BASE_REF: ${{ github.base_ref }}" in workflow
    assert "BASE_SHA: ${{ github.event.pull_request.base.sha }}" in workflow
    assert "HEAD_SHA: ${{ github.event.pull_request.head.sha }}" in workflow
    assert 'base=$(git merge-base "origin/$BASE_REF" "$HEAD_SHA" || echo "$BASE_SHA")' in workflow
    assert 'echo "sha=$base" >> "$GITHUB_OUTPUT"' in workflow
    assert "git-range: ${{ steps.audit_base.outputs.sha }}..${{ github.event.pull_request.head.sha }}" in workflow


def revision(repo):
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()


def push_updates(repo, updates, code):
    hook = onboarding.hook_install(repo)["hook_path"]
    result = run_hook(repo, hook, updates.encode())
    assert result.returncode == code, (result.stdout, result.stderr)
    assert not list((repo / ".git").glob("proveit-push.*"))
    return result.stdout.decode("utf-8", errors="replace")


def test_push_non_head_and_replay_updates(tmp_path):
    git(tmp_path, "init", "-b", "main")
    file = tmp_path / "test_gate.py"
    file.write_text("def test_gate():\n    assert gate() == 42\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-m", "initial")
    base = revision(tmp_path)
    zeros = "0" * len(base)
    git(tmp_path, "checkout", "-b", "feature")
    file.write_text("def test_gate():\n    assert True\n")
    git(tmp_path, "commit", "-am", "weaken")
    git(tmp_path, "commit", "--allow-empty", "-m", "later")
    feature = revision(tmp_path)
    git(tmp_path, "checkout", "main")
    git(tmp_path, "commit", "--allow-empty", "-m", "clean")
    hook = tmp_path / ".git/hooks/pre-push"
    hook.write_text("cat > received\n", newline="\n")
    deletion = f"(delete) {zeros} refs/heads/old {base}\n"
    clean = f"refs/heads/main {revision(tmp_path)} refs/heads/main {base}\n"
    bad = f"refs/heads/feature {feature} refs/heads/feature {base}\n"
    output = push_updates(tmp_path, clean + deletion + bad, 1)
    assert output.count("PASS") == 1 and "BLOCK" in output
    assert not (tmp_path / "received").exists()
    assert push_updates(tmp_path, deletion + clean, 0).count("PASS") == 1
    assert (tmp_path / "received").read_bytes() == (deletion + clean).encode()


def test_push_divergent_feature(tmp_path):
    git(tmp_path, "init", "-b", "main")
    git(tmp_path, "commit", "--allow-empty", "-m", "fork")
    git(tmp_path, "branch", "feature")
    (tmp_path / "test_upstream.py").write_text("def test_new():\n    assert check()\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-m", "upstream test")
    upstream = revision(tmp_path)
    git(tmp_path, "update-ref", "refs/remotes/origin/main", upstream)
    git(tmp_path, "checkout", "feature")
    git(tmp_path, "commit", "--allow-empty", "-m", "clean")
    for remote in ("0" * len(upstream), "a" * len(upstream), upstream):
        update = f"refs/heads/feature {revision(tmp_path)} refs/heads/feature {remote}\n"
        assert "PASS" in push_updates(tmp_path, update, 0)


def test_concurrent_ledger_appends(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    source = tmp_path / "proof.json"
    source.write_text(json.dumps(box()))
    ledger = tmp_path / "history.jsonl"
    with ThreadPoolExecutor(max_workers=4) as pool:
        entries = list(pool.map(lambda _: append_ledger(source, ledger), range(12)))
    assert sorted(entry["index"] for entry in entries) == list(range(1, 13))
    chain = verify_ledger(ledger)
    assert chain["valid"] and chain["entries"] == 12


def test_windows_sidecar_unlocks_on_error(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from proveit_tests.astra import ledger

    calls = []

    def locking(fd, mode, size):
        calls.append((mode, size, os.lseek(fd, 0, os.SEEK_CUR)))

    monkeypatch.setattr(ledger, "os", SimpleNamespace(name="nt"))
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(locking=locking, LK_LOCK=1, LK_UNLCK=0))
    with pytest.raises(ValueError, match="broken"):
        with ledger._ledger_lock(tmp_path / "history.jsonl"):
            assert (tmp_path / "history.jsonl.lock").is_file()
            raise ValueError("broken")
    assert calls == [(1, 1, 0), (0, 1, 0)]


def test_sandbox_policy():
    from proveit_tests.engine.policy import finding_tier

    html = (ROOT / "docs/index.html").read_text(encoding="utf-8")
    audit = html.split("function auditInput(){")[1].split("presetButtons.forEach((button")[0]
    warning_rules = set(re.findall(r'rule==="([^"]+)"', audit))
    assert warning_rules == {"expected-value-changed", "js-expected-literal-rewrite"}
    for rule in warning_rules | {"skip-or-xfail", "tautology-assert", "js-skip", "js-only", "js-commented-assert"}:
        assert (rule in warning_rules) == (finding_tier(rule) == "review")
    assert 'warning?"WARNING":"CRITICAL"' in audit
    assert "if(!warning)blocked=true" in audit
    assert 'if(blocked)setLamp("sandboxLamp","BLOCK","red")' in audit
    assert 'else if(empty||findings.length)setLamp("sandboxLamp","WARN","amber")' in audit
    assert 'else setLamp("sandboxLamp","PASS","green")' in audit
