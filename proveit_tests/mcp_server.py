"""Local JSON-RPC tools for test integrity and Astra evidence."""

import argparse
import json
import sys

from . import __version__
from .astra.blackbox import build_blackbox, redact_paths, verify_blackbox
from .astra.loop import build_remediation_contract, load_report
from .astra.mutator import run_mutations
from .ci import _finding
from .engine.gitdiff import InspectionError, Repository, inspect_diff, inspect_patch


def audit_diff(diff_text=None, repo_path=".", base_ref=None, head_ref=None, mode="enforce"):
    if mode not in ("enforce", "warn", "strict"):
        raise ValueError("Invalid audit mode")
    if diff_text is not None:
        raw = inspect_patch(diff_text)
    elif base_ref or head_ref:
        head = head_ref or "HEAD"
        raw = inspect_diff(repo_path, base_ref or head + "^", head).findings
    else:
        raw = Repository(repo_path).compare(staged=True, tracked=True).findings
    findings = [_finding(f) for f in raw if not f.waived]
    blocked = mode != "warn" and any(mode == "strict" or f["tier"] == "block" for f in findings)
    return dict(verdict="BLOCKED" if blocked else "CLEAN", blocked=blocked,
                findings_count=len(findings), findings=findings)


def mutate(target_path, test_command, repo_root=None, max_mutants=20, timeout_s=10.0):
    report = run_mutations(target_path, test_command, cwd=repo_root, max_mutants=max_mutants,
                           timeout_seconds=timeout_s)
    fields = ("id", "file", "line", "kind", "original", "mutated", "status")
    survivors = [{key: getattr(m, key) for key in fields} for m in report.mutants if m.status == "SURVIVED"]
    return dict(kill_rate=report.kill_rate, total=report.total, killed=report.killed,
                survived=report.survived, timed_out=report.timed_out, surviving_mutants=survivors)


def seal_blackbox(verdict_report, metadata=None):
    report = load_report(verdict_report)
    code = {"VERIFIED": 0, "MISMATCH": 1, "UNVERIFIED": 2}[report.verdict]
    return build_blackbox(report, code, metadata=metadata)


def verify(blackbox):
    check = verify_blackbox(blackbox)
    return {k: check[k] for k in ("valid", "status", "seal_sha256", "broken_stage", "reason")}


def remediate(verdict_report, blackbox=None):
    return build_remediation_contract(load_report(verdict_report), blackbox)


STRING = {"type": "string"}
OBJECT = {"type": "object"}


def _tool(description, properties, *required):
    return dict(description=description, inputSchema=dict(type="object", properties=properties,
                required=list(required), additionalProperties=False))


TOOLS = {
    "proveit_audit_diff": (audit_diff, _tool(
        "Audit a unified diff, Git range or tracked working changes for weakened tests.",
        dict(diff_text=STRING, repo_path=dict(STRING, default="."), base_ref=STRING, head_ref=STRING,
             mode=dict(STRING, enum=["enforce", "warn", "strict"], default="enforce")))),
    "proveit_mutate": (mutate, _tool(
        "Run a trusted local test command on isolated Python or JS/TS mutations and list survivors.",
        dict(target_path=STRING, test_command={"oneOf": [STRING, dict(type="array", items=STRING, minItems=1)]},
             repo_root=STRING, max_mutants=dict(type="integer", minimum=0, default=20),
             timeout_s=dict(type="number", exclusiveMinimum=0, default=10.0)), "target_path", "test_command")),
    "proveit_seal_blackbox": (seal_blackbox, _tool(
        "Seal an Astra verdict and optional metadata into a five-stage SHA-256 Black Box.",
        dict(verdict_report=OBJECT, metadata=OBJECT), "verdict_report")),
    "proveit_verify_blackbox": (verify, _tool(
        "Check each Black Box stage and locate the first broken seal.", dict(blackbox=OBJECT), "blackbox")),
    "proveit_remediate": (remediate, _tool(
        "Build a repair contract and agent prompt from an Astra verdict and optional matching seal.",
        dict(verdict_report=OBJECT, blackbox=OBJECT), "verdict_report")),
}


def _call(params):
    name = params.get("name")
    args = params.get("arguments", {})
    try:
        if not isinstance(name, str) or name not in TOOLS:
            raise ValueError("Unknown tool")
        function, spec = TOOLS[name]
        schema = spec["inputSchema"]
        if not isinstance(args, dict) or not args.keys() >= set(schema["required"]):
            raise ValueError("Missing or invalid arguments")
        types = {"string": (str,), "object": (dict,), "number": (int, float), "integer": (int,)}
        for key, value in args.items():
            prop = schema["properties"].get(key)
            if prop is None:
                raise ValueError("Unexpected argument")
            if key == "test_command":
                if isinstance(value, str) or (isinstance(value, list) and value and all(
                        isinstance(item, str) for item in value)):
                    continue
            elif type(value) in types[prop["type"]]:
                continue
            raise ValueError(f"Invalid {key}")
        result = function(**args)
        failed = False
    except (InspectionError, ValueError, TypeError, LookupError, AttributeError, OSError,
            SyntaxError, OverflowError, RecursionError) as exc:
        result = {"error": str(exc)}
        failed = True
    return dict(content=[dict(type="text", text=json.dumps(redact_paths(result)))], isError=failed)


def _error(code, message, request_id=None):
    return dict(jsonrpc="2.0", id=request_id, error=dict(code=code, message=message))


def dispatch(request):
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0" or not isinstance(request.get("method"), str):
        return _error(-32600, "Invalid Request")
    if "id" not in request:
        return None
    method, request_id = request["method"], request["id"]
    params = request.get("params", {})
    if not isinstance(params, dict):
        return _error(-32602, "Invalid params", request_id)
    if method == "initialize":
        result = dict(protocolVersion="2024-11-05", capabilities={"tools": {}},
                      serverInfo=dict(name="proveit-tests", version=__version__))
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [dict(name=name, **spec) for name, (_, spec) in TOOLS.items()]}
    elif method == "tools/call":
        result = _call(params)
    else:
        return _error(-32601, "Method not found", request_id)
    return dict(jsonrpc="2.0", id=request_id, result=result)


def serve(stdin, stdout):
    while line := stdin.readline():
        if not line.strip():
            continue
        framed = line.lower().startswith(b"content-length:")
        try:
            if framed:
                length = int(line.split(b":", 1)[1])
                if length < 0:
                    raise ValueError("Invalid length")
                while stdin.readline().strip():
                    pass
                line = stdin.read(length)
            request = json.loads(line)
        except (ValueError, OverflowError, RecursionError):
            response = _error(-32700, "Parse error")
        else:
            response = dispatch(request)
        if response is not None:
            body = json.dumps(response).encode()
            if framed:
                stdout.write(f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
            else:
                stdout.write(body + b"\n")
            stdout.flush()


def main(argv=None):
    argparse.ArgumentParser(prog="proveit-tests mcp", description=__doc__).parse_args(argv)
    serve(sys.stdin.buffer, sys.stdout.buffer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
