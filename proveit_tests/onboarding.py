"""Discover project defaults and manage a local Git pre-push guard."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from . import __version__
from .detectors.paths import DEFAULT_TEST_GLOBS, is_test_path

_WORKFLOW = """name: ProveIt
on: pull_request
permissions:
  contents: read
jobs:
  audit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - name: Find pull request merge base
        id: audit_base
        env:
          BASE_REF: ${{ github.base_ref }}
          BASE_SHA: ${{ github.event.pull_request.base.sha }}
          HEAD_SHA: ${{ github.event.pull_request.head.sha }}
        run: |
          base=$(git merge-base "origin/$BASE_REF" "$HEAD_SHA" || echo "$BASE_SHA")
          echo "sha=$base" >> "$GITHUB_OUTPUT"
      - name: Prepare audit claim
        run: |
          echo '[{"id":"audit","timestamp_seconds":0,"source":"screen","category":"no_tests_weakened","claim_text":"No tests were weakened."}]' > "$RUNNER_TEMP/claims.json"
      - uses: KellerAI/proveit-tests-hermes@v0.6.0
        with:
          claims-json: ${{ runner.temp }}/claims.json
          git-range: ${{ steps.audit_base.outputs.sha }}..${{ github.event.pull_request.head.sha }}
"""
_IGNORE = {"node_modules", "venv", "build", "dist", "__pycache__", "coverage"}
_JS = {".js", ".ts", ".jsx", ".tsx", ".mjs", ".cjs"}


def _detect(root):
    python = unittest = pytest = javascript = typescript = False
    targets = []
    for directory, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in _IGNORE]
        for name in files:
            file = Path(directory) / name
            if file.is_symlink() or not file.is_file():
                continue
            relative = file.relative_to(root).as_posix()
            if name in {"pyproject.toml", "setup.py", "pytest.ini"} or file.match("requirements*.txt"):
                python = True
                pytest |= name == "pytest.ini" or "pytest" in file.read_text(encoding="utf-8", errors="replace")
            javascript |= name == "package.json"
            typescript |= name == "tsconfig.json"
            if file.suffix not in _JS | {".py"}:
                continue
            if is_test_path(relative) or "test" in file.relative_to(root).parts[:-1]:
                if file.suffix == ".py":
                    python = True
                    source = file.read_text(encoding="utf-8", errors="replace")
                    unittest |= "import unittest" in source or "from unittest" in source
                    pytest |= "pytest" in source or bool(re.search(r"^def test_", source, re.M))
                elif file.suffix in {".ts", ".tsx"}:
                    typescript = True
                else:
                    javascript = True
            elif (name not in {"setup.py", "conftest.py", "__init__.py"}
                  and not name.endswith((".d.ts", ".jsx")) and ".config." not in name):
                targets.append(relative)
    stacks, commands, globs = [], [], []
    if python:
        stacks.append("python")
        commands.append("python3 -m unittest discover" if unittest and not pytest else "pytest")
        globs.extend(g for g in DEFAULT_TEST_GLOBS if g.endswith(".py"))
    if javascript or typescript:
        if javascript:
            stacks.append("javascript")
        if typescript:
            stacks.append("typescript")
        package = root / "package.json"
        script = None
        if package.is_file() and not package.is_symlink():
            data = json.loads(package.read_text(encoding="utf-8"))
            scripts = data.get("scripts") if isinstance(data, dict) else None
            if isinstance(scripts, dict):
                script = scripts.get("test")
        if isinstance(script, str):
            managers = (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"),
                        ("bun.lockb", "bun"), ("bun.lock", "bun"))
            manager = next((name for lock, name in managers if (root / lock).is_file()), "npm")
            commands.append(f"{manager} test")
        else:
            commands.append("node --test")
        globs.extend(g for g in DEFAULT_TEST_GLOBS if not g.endswith(".py"))
    return dict(schema_version=__version__, stacks=stacks, test_globs=globs,
                test_command=" && ".join(commands), mutation_targets=sorted(targets))


def init_repo(path: Path, *, github_action: bool = False, force: bool = False) -> dict:
    if not path.is_dir():
        raise ValueError(f"Expected a project directory: {path}")
    config = path / ".proveit.toml"
    workflow = path / ".github/workflows/proveit.yml"
    outputs = [config, workflow] if github_action else [config]
    for file in outputs:
        if not file.resolve().is_relative_to(path.resolve()) or file.is_symlink():
            raise ValueError(f"Unsafe output path: {file}")
        if file.exists() and not force:
            raise FileExistsError(f"{file} already exists. Use --force to overwrite.")
    settings = _detect(path)
    content = "".join(f"{key} = {json.dumps(value, ensure_ascii=False)}\n"
                      for key, value in settings.items())
    for file in outputs:
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("w" if force else "x", encoding="utf-8") as stream:
            stream.write(content if file == config else _WORKFLOW)
    return dict(settings, files=[str(file) for file in outputs])


_BEGIN = "# BEGIN PROVEIT-TESTS HOOK"
_END = "# END PROVEIT-TESTS HOOK"
_SHEBANG = "#!/usr/bin/env sh\n"
_GUARD = """proveit_git_dir=$(git rev-parse --absolute-git-dir) || exit 1
proveit_updates=$(mktemp "$proveit_git_dir/proveit-push.XXXXXXXX") || exit 1
trap 'rm -f "$proveit_updates"' EXIT
if [ ! -t 0 ]; then
    cat > "$proveit_updates" || exit 1
fi
(
    audit_push() {
        tip=$1
        remote=$2
        case "$tip" in
            *[!0]*) ;;
            *) return 0 ;;
        esac
        upstream=
        case "$remote" in
            *[!0]*)
                if git cat-file -e "$remote^{commit}" 2>/dev/null; then
                    upstream=$remote
                fi ;;
        esac
        if [ -z "$upstream" ]; then
            for ref in refs/remotes/origin/HEAD refs/remotes/origin/main refs/remotes/origin/master; do
                if git rev-parse --verify --quiet "$ref^{commit}" >/dev/null; then
                    upstream=$ref
                    break
                fi
            done
        fi
        if [ -n "$upstream" ]; then
            base=$(git merge-base "$upstream" "$tip") || return 1
        else
            git cat-file -e "$tip^{commit}" || return 1
            base=$(git rev-parse --verify --quiet "$tip~1") || return 0
        fi
        if command -v proveit-tests >/dev/null 2>&1; then
            proveit-tests ci --range "$base..$tip"
        elif python3 --version >/dev/null 2>&1; then
            python3 -m proveit_tests ci --range "$base..$tip"
        else
            python -m proveit_tests ci --range "$base..$tip"
        fi
    }
    if [ -s "$proveit_updates" ]; then
        while read -r local_ref local_sha remote_ref remote_sha; do
            audit_push "$local_sha" "$remote_sha" </dev/null || exit 1
        done < "$proveit_updates"
    else
        audit_push HEAD "" </dev/null || exit 1
    fi
) || exit 1
exec < "$proveit_updates"
"""


def _hook(path):
    result = subprocess.run(["git", "rev-parse", "--git-path", "hooks/pre-push"],
                            cwd=path, capture_output=True, text=True)
    if result.returncode:
        raise ValueError(result.stderr.strip())
    file = path.absolute() / result.stdout.rstrip("\n")
    if file.is_symlink():
        raise ValueError(f"Refusing to modify symbolic link: {file}")
    lines = file.read_bytes().decode("utf-8", errors="surrogateescape").splitlines(keepends=True) if file.exists() else []
    markers = [(i, line.rstrip("\r\n")) for i, line in enumerate(lines)
               if line.rstrip("\r\n") in (_BEGIN, _END)]
    if not markers:
        start = int(bool(lines and lines[0].startswith("#!")))
        end = start
    elif [m for _, m in markers] == [_BEGIN, _END]:
        start, end = markers[0][0], markers[1][0] + 1
    else:
        raise ValueError(f"Malformed ProveIt hook markers in {file}")
    return file, "".join(lines[:start]), "".join(lines[start:end]), "".join(lines[end:])


def hook_status(path: Path) -> dict:
    file, _, block, _ = _hook(path)
    return dict(installed=bool(block), hook_path=str(file),
                mutate="# --mutate" in block.splitlines())


def hook_install(path: Path, *, mutate: bool = False) -> dict:
    file, before, _, after = _hook(path)
    if before.startswith("#!") and not re.search(r"(?:/|\s)(?:ba|da|k|z)?sh(?:\s|$)", before.splitlines()[0]):
        raise ValueError(f"Cannot insert shell commands into non-shell hook: {file}")
    if not before.startswith("#!"):
        before = _SHEBANG + before
    elif not before.endswith("\n"):
        before += "\n"
    flag = "# --mutate\n" if mutate else ""
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(f"{before}{_BEGIN}\n{flag}{_GUARD}{_END}\n{after}".encode(errors="surrogateescape"))
    file.chmod(0o755)
    return hook_status(path)


def hook_uninstall(path: Path) -> dict:
    file, before, block, after = _hook(path)
    if block:
        remaining = before + after
        lines = remaining.splitlines()
        if any(line.strip() for line in lines[int(remaining.startswith("#!")):]):
            file.write_bytes(remaining.encode(errors="surrogateescape"))
        else:
            file.unlink()
    return hook_status(path)


def main(argv):
    parser = argparse.ArgumentParser(prog="proveit-tests " + argv[0])
    parser.add_argument("--path", type=Path, default=Path("."))
    parser.add_argument("--json", action="store_true")
    if argv[0] == "init":
        parser.add_argument("--github-action", action="store_true")
        parser.add_argument("--force", action="store_true")
    else:
        parser.add_argument("action", choices=("install", "uninstall", "status"))
        parser.add_argument("--mutate", action="store_true")
    args = parser.parse_args(argv[1:])
    try:
        if argv[0] == "init":
            result = init_repo(args.path, github_action=args.github_action, force=args.force)
            message = "Created " + ", ".join(result["files"])
        else:
            if args.action == "install":
                result = hook_install(args.path, mutate=args.mutate)
            elif args.action == "uninstall":
                result = hook_uninstall(args.path)
            else:
                result = hook_status(args.path)
            state = "installed" if result["installed"] else "not installed"
            message = f"{result['hook_path']} {state} (mutate={result['mutate']})"
    except (ValueError, OSError) as error:
        if args.json:
            print(json.dumps({"error": str(error)}))
        else:
            print(error, file=sys.stderr)
        return 1
    print(json.dumps(result) if args.json else message)
    return 0
