"""Render audit and counterfactual evidence as SARIF 2.1.0."""

from hashlib import sha256
import json
from pathlib import Path, PureWindowsPath
from urllib.parse import quote

from .. import __version__
from ..ci import _SARIF_SCHEMA
from .models import WatchVerifyReport


def _mutant_uri(file):
    """Keep relative locations and redact absolute directories in imported reports."""
    path = Path(file)
    if path.is_absolute() and path.is_relative_to(Path.cwd()):
        path = path.relative_to(Path.cwd())
    portable = PureWindowsPath(path)
    name = portable.name if portable.anchor or ".." in portable.parts else portable.as_posix()
    return quote(name)


def build_sarif(result: WatchVerifyReport) -> dict:
    rules, results = {}, []

    def add(rule, level, file, line, message, properties, fingerprint=None):
        rules.setdefault(rule, {"id": rule, "defaultConfiguration": {"level": level}})
        key = f"{file}:{line}:{rule}:{message}"
        item = {"ruleId": rule, "level": level, "message": {"text": message},
                "partialFingerprints": {"proveitFindingId/v1": fingerprint or sha256(key.encode()).hexdigest()},
                "properties": properties}
        if file:
            location = {"artifactLocation": {"uri": file}}
            if line > 0:
                location["region"] = {"startLine": line}
            item["locations"] = [{"physicalLocation": location}]
        results.append(item)

    audit, mutation = result.evidence.proveit, result.evidence.mutation
    properties = {"verdict": result.verdict, "model": result.model, "mode": result.mode,
                  "blackbox_seal": result.blackbox_seal}
    for finding in audit.findings if audit else []:
        level = "error" if finding.get("tier") == "block" else "warning"
        add(finding["rule"], level, finding.get("file"), int(finding.get("line") or 0),
            finding.get("detail") or finding["rule"], finding, finding.get("id"))
    if mutation:
        properties["mutation_kill_rate"] = mutation.kill_rate
        for m in mutation.mutants:
            if m.status == "SURVIVED":
                add("MUTATION_SURVIVED", "error", _mutant_uri(m.file), max(1, m.line),
                    f"{m.id} survived ({m.kind}): {m.original} → {m.mutated}",
                    {"mutant_id": m.id, "kind": m.kind, "original": m.original,
                     "mutated": m.mutated, "status": m.status})

    driver = {"name": "ProveIt Tests — Astra Watch & Verify", "version": __version__,
              "semanticVersion": __version__, "rules": list(rules.values())}
    run = {"tool": {"driver": driver}, "results": results, "properties": properties,
           "invocations": [{"executionSuccessful": True}]}
    return {"$schema": _SARIF_SCHEMA, "version": "2.1.0", "runs": [run]}


def format_sarif(result: WatchVerifyReport) -> str:
    return json.dumps(build_sarif(result), ensure_ascii=False, indent=2)
