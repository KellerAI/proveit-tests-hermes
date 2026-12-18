"""Run deterministic, single-edit counterfactuals in disposable project copies."""

import ast
from dataclasses import dataclass
from heapq import nsmallest
import math
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
from typing import Literal

from ..detectors.paths import is_test_path
from .mutator_js import JS_TS_SUFFIXES, js_candidates, materialize_js


@dataclass
class MutantResult:
    id: str
    file: str
    line: int
    kind: str
    original: str
    mutated: str
    status: Literal["KILLED", "SURVIVED", "TIMEOUT"]
    exit_code: int | None
    duration_ms: int
    summary: str = ""


@dataclass
class MutationReport:
    target_paths: list[str]
    test_cmd: str
    total: int
    killed: int
    survived: int
    timed_out: int
    kill_rate: float
    mutants: list[MutantResult]


_IGNORE = {".git", "__pycache__", ".pytest_cache", ".venv", "node_modules", "dist", "build", ".next"}
_SUFFIXES = JS_TS_SUFFIXES | {".py"}
_PRIORITY = ("call_bypass", "status_flip", "guard_bypass", "compare_invert", "bool_flip", "logic_flip")
_STATUS = {"ACCEPTED": "REJECTED", "PASS": "FAIL", "ALLOW": "DENY"}
_STATUS.update({v: k for k, v in _STATUS.items()})
_INVERT = {ast.Eq: ast.NotEq, ast.Lt: ast.GtE, ast.Gt: ast.LtE, ast.In: ast.NotIn, ast.Is: ast.IsNot}
_INVERT.update({v: k for k, v in _INVERT.items()})


def _body_nodes(node, inside=False):
    # Visit executable bodies without descending into signatures or annotations.
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        for stmt in node.body:
            yield from _body_nodes(stmt, True)
    elif isinstance(node, (ast.Module, ast.ClassDef)):
        for stmt in node.body:
            yield from _body_nodes(stmt)
    elif isinstance(node, (ast.AnnAssign, ast.Lambda)):
        yield from _body_nodes(node.value if isinstance(node, ast.AnnAssign) else node.body, inside)
    elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
        # Docstrings and standalone literals are not behavioral decisions.
        return
    elif isinstance(node, ast.JoinedStr):
        return
    elif node is not None:
        if inside:
            yield node
        for child in ast.iter_child_nodes(node):
            yield from _body_nodes(child, inside)


def _edits(node):
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Attribute) and node.func.attr == "compare_digest" and (
                isinstance(node.func.value, ast.Name) and node.func.value.id == "hmac"):
            yield "call_bypass", node, "True"
        elif isinstance(node.func, ast.Name) and node.func.id.startswith("sign_"):
            # Omit a generated signature, including when verification is missing entirely.
            yield "call_bypass", node, '""'
    elif isinstance(node, ast.If) and not isinstance(node.test, ast.Constant):
        yield "guard_bypass", node.test, "False"
    elif isinstance(node, ast.Constant):
        if type(node.value) is bool:
            yield "bool_flip", node, str(not node.value)
        elif node.value in _STATUS:
            yield "status_flip", node, repr(_STATUS[node.value])
    elif isinstance(node, ast.Compare):
        for i, op in enumerate(node.ops):
            ops = node.ops.copy()
            ops[i] = _INVERT[type(op)]()
            yield "compare_invert", node, "(" + ast.unparse(ast.Compare(node.left, ops, node.comparators)) + ")"
    elif isinstance(node, ast.BoolOp):
        op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        yield "logic_flip", node, "(" + ast.unparse(ast.BoolOp(op, node.values)) + ")"


def _python_candidates(path):
    source = path.read_bytes()
    tree = ast.parse(source, filename=str(path))
    lines = source.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    for parent in _body_nodes(tree):
        for kind, node, replacement in _edits(parent):
            # AST columns are UTF-8 byte offsets, even for non-ASCII identifiers.
            start, end = offsets[node.lineno - 1], offsets[node.end_lineno]
            left, right = start + node.col_offset, offsets[node.end_lineno - 1] + node.end_col_offset
            modified = source[start:left] + replacement.encode() + source[right:end]
            original = source[start:end].decode().strip()
            mutated = modified.decode().strip()
            if original != mutated:
                yield kind, node.lineno, original, mutated, start, end, modified


def _execute(root, cmd, timeout, file=None, edit=None):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        copy = Path(tmp) / "project"
        if copy.is_relative_to(root):
            raise ValueError("Mutation temporary directory must be outside the project")
        shutil.copytree(root, copy, symlinks=True, ignore=shutil.ignore_patterns(*_IGNORE))
        if edit is not None:
            start, end, modified = edit
            target = copy / file
            source = target.read_bytes()
            changed = source[:start] + modified + source[end:]
            if target.suffix == ".py":
                compile(changed, file, "exec")
            target.write_bytes(changed)
        before = time.monotonic()
        proc = subprocess.Popen(cmd, shell=isinstance(cmd, str), cwd=copy, start_new_session=os.name == "posix",
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            code = proc.wait(timeout=timeout)
            status = "KILLED" if code else "SURVIVED"
        except subprocess.TimeoutExpired:
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGKILL)
            elif os.name == "nt":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
                )
            else:
                proc.kill()
            proc.wait()
            status, code = "TIMEOUT", None
        return status, code, round((time.monotonic() - before) * 1000)


def resolve_mutation_targets(target_paths, cwd=None):
    """Resolve relative mutation inputs against the project root."""
    if isinstance(target_paths, (str, Path)):
        target_paths = [target_paths]
    base = Path(cwd) if cwd is not None else Path.cwd()
    paths = [(base / item).resolve() for item in target_paths]
    for path in paths:
        if not path.is_dir() and (not path.is_file() or path.suffix not in _SUFFIXES):
            raise ValueError(f"Expected Python or JS/TS file or directory: {path}")
    return paths


def _sources(path):
    if path.is_file():
        yield path
        return
    for parent, dirs, names in os.walk(path):
        dirs[:] = [d for d in dirs if d not in _IGNORE and d not in {"test", "tests", "__tests__"}]
        for name in names:
            file = Path(parent) / name
            if file.suffix in _SUFFIXES and ".test." not in name and ".spec." not in name:
                yield file


def mutation_root(paths, cwd=None):
    """Return the project root to copy for isolated execution."""
    roots = [p if p.is_dir() else p.parent for p in paths]
    root = Path(cwd).resolve() if cwd else Path(os.path.commonpath(roots))
    if root == root.parent:
        raise ValueError("Specify a project root below the filesystem root")
    return root


def reporting_root(root, cwd):
    """Keep checkout prefixes without widening the directory copied for tests."""
    checkout = Path.cwd()
    return checkout if cwd is None and root.is_relative_to(checkout) else root


def _ranked_edits(root, files):
    for file in sorted(files):
        path = root / file
        if path.suffix in JS_TS_SUFFIXES:
            for candidate in js_candidates(path.read_bytes().decode(), file):
                line, _, _, _, kind = candidate
                yield (_PRIORITY.index(kind), file, line), candidate
        else:
            seen = set()
            for candidate in _python_candidates(path):
                kind, line, original, mutated, *_ = candidate
                if (line, mutated) in seen:
                    continue
                seen.add((line, mutated))
                digest_check = kind == "call_bypass" and "hmac.compare_digest" in original
                yield (-1 if digest_check else _PRIORITY.index(kind), file, line), candidate


def run_mutations(target_paths, test_cmd: str | list[str], *, cwd=None, max_mutants: int = 24,
                  timeout_seconds: float = 15.0) -> MutationReport:
    """Run trusted shell text or an argument vector for each selected fault."""
    if isinstance(test_cmd, list):
        if not test_cmd or not all(isinstance(item, str) for item in test_cmd) or not test_cmd[0].strip():
            raise ValueError("Expected a nonempty command vector")
        command_text = subprocess.list2cmdline(test_cmd) if os.name == "nt" else shlex.join(test_cmd)
    else:
        command_text = test_cmd
    paths = resolve_mutation_targets(target_paths, cwd)
    if not paths or not command_text.strip() or max_mutants < 0 or not (
            math.isfinite(timeout_seconds) and timeout_seconds > 0):
        raise ValueError("Expected targets, command, nonnegative cap and positive finite timeout")
    root = mutation_root(paths, cwd)
    files = set()
    for path in paths:
        path.relative_to(root)
        for file in _sources(path):
            rel = file.relative_to(root)
            if path.is_dir() and (is_test_path(rel.as_posix()) or path.name in {"test", "tests", "__tests__"}):
                continue
            if (not set(rel.parts).intersection(_IGNORE | {"tests"}) and root.name != "tests"
                    and not file.is_symlink() and file.is_file()):
                files.add(rel.as_posix())

    _, code, _ = _execute(root, test_cmd, timeout_seconds)
    if code != 0:
        reason = "timed out" if code is None else f"exit code {code}"
        raise ValueError(f"Baseline test command failed in the isolated copy ({reason}). "
                         "Check for missing dependencies in excluded directories such as .venv or node_modules.")

    base = reporting_root(root, cwd)
    selected = nsmallest(max_mutants, _ranked_edits(root, files), key=lambda item: item[0])
    mutants = []
    for (_, file, line), candidate in selected:
        path = root / file
        if path.suffix in JS_TS_SUFFIXES:
            candidate = materialize_js(path.read_bytes().decode(), candidate)
        kind, _, original, mutated, *edit = candidate
        result = _execute(root, test_cmd, timeout_seconds, file, edit)
        location = path.relative_to(base).as_posix()
        mutants.append(MutantResult(f"M{len(mutants) + 1:03}", location, line, kind, original, mutated, *result))
    total = len(mutants)
    killed = sum(m.status == "KILLED" for m in mutants)
    timed_out = sum(m.status == "TIMEOUT" for m in mutants)
    rate = round(100.0 * (killed + timed_out) / total, 1) if total else 100.0
    return MutationReport([p.relative_to(base).as_posix() for p in paths], command_text, total, killed,
                          total - killed - timed_out, timed_out, rate, mutants)
