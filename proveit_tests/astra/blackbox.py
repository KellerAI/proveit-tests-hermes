"""Seal and check an ordered record of local verification evidence."""

from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

from .models import WatchVerifyReport

STAGES = ("INGEST", "ASTRA_WATCH", "DIFF_AUDIT", "MUTATION_PROVE", "VERDICT_SEAL")


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def _artifact(path):
    path = Path(path)
    data = path.read_bytes()
    portable = path.name if path.is_absolute() else path.as_posix()
    return {"path": portable, "sha256": sha256(data).hexdigest(), "bytes": len(data)}


def _portable(obj):
    # JSON.stringify renders 100.0 as 100. Store decimals as text to avoid
    # differences in exponent formatting and rounding across JS and Python.
    if isinstance(obj, float):
        return int(obj) if obj.is_integer() else str(obj)
    if isinstance(obj, list):
        return [_portable(item) for item in obj]
    if isinstance(obj, dict):
        return {k: _portable(v) for k, v in obj.items()}
    return obj


def _payloads(report, box):
    yield {key: box[key] for key in ("schema_version", "tool", "created_at_utc", "artifacts")}
    yield _portable({"model": report.model, "mode": report.mode,
                     "claims_source": report.claims_source or report.mode,
                     "claims": [asdict(c.claim) for c in report.claims],
                     "video_read_calls": report.video_read_calls})
    evidence = _portable(asdict(report.evidence))
    yield {"proveit": evidence["proveit"], "tests": evidence["tests"]}
    yield {"mutation": evidence["mutation"]}
    yield {"verdict": report.verdict, "exit_code": box["exit_code"],
           "results": [{"id": c.claim.id, "verdict": c.verdict, "reason": c.reason} for c in report.claims]}


def build_blackbox(report: WatchVerifyReport, exit_code: int, artifacts=None) -> dict:
    box = {
        "schema_version": "1.0", "tool": "proveit-tests.astra",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "model": report.model, "verdict": report.verdict, "exit_code": exit_code,
        "artifacts": {label: _artifact(path) for label, path in (artifacts or {}).items()},
        "stages": [],
    }
    prev = "0" * 64
    for index, (name, payload) in enumerate(zip(STAGES, _payloads(report, box), strict=True)):
        digest = _digest(canonical_json(payload))
        seal = _digest(f"{name}|{prev}|{digest}")
        box["stages"].append({"index": index, "stage": name, "prev_hash": prev, "payload": payload,
                              "payload_sha256": digest, "stage_sha256": seal})
        prev = seal
    box.update(seal_sha256=prev, bundle_id="bb-" + prev[:12])
    return box


def verify_blackbox(data: dict) -> dict:
    seal = data.get("seal_sha256", "")
    stages = data.get("stages")
    result = {"valid": False, "status": "SEAL BROKEN", "seal_sha256": seal,
              "stages_checked": 0, "broken_stage": None, "broken_index": None,
              "expected_hash": None, "actual_hash": None, "reason": ""}

    def broken(reason, expected=None, actual=None):
        return dict(result, broken_stage=name, broken_index=i, reason=reason,
                    expected_hash=expected, actual_hash=actual)

    prev = "0" * 64
    for i, name in enumerate(STAGES):
        if not isinstance(stages, list) or i >= len(stages) or not isinstance(stages[i], dict):
            return broken("Missing stage")
        stage = stages[i]
        result["stages_checked"] += 1
        if stage.get("stage") != name or type(stage.get("index")) is not int or stage["index"] != i:
            return broken("Stage order or index mismatch")
        if stage.get("prev_hash") != prev:
            return broken("Previous hash mismatch", prev, stage.get("prev_hash"))
        payload = stage.get("payload")
        if not isinstance(payload, dict):
            return broken("Missing or invalid payload")
        digest = _digest(canonical_json(payload))
        if stage.get("payload_sha256") != digest:
            return broken("Payload hash mismatch", digest, stage.get("payload_sha256"))
        prev = _digest(f"{name}|{prev}|{digest}")
        if stage.get("stage_sha256") != prev:
            return broken("Stage hash mismatch", prev, stage.get("stage_sha256"))
        if name == "INGEST" and (data.get("schema_version") != "1.0" or
                                 data.get("tool") != "proveit-tests.astra" or
                                 any(data.get(k) != payload.get(k) for k in
                                     ("schema_version", "tool", "created_at_utc", "artifacts"))):
            return broken("Ingest metadata mismatch")
        if name == "ASTRA_WATCH" and data.get("model") != payload.get("model"):
            return broken("Model mismatch")
    if len(stages) != len(STAGES):
        return broken("Unexpected extra stage")
    if seal != prev:
        return broken("Seal mismatch", prev, seal)
    if data.get("bundle_id") != "bb-" + prev[:12]:
        return broken("Bundle ID mismatch")
    if (data.get("verdict") != payload.get("verdict") or type(data.get("exit_code")) is not int
            or data["exit_code"] != payload.get("exit_code")
            or data["exit_code"] not in {"VERIFIED": (0,), "MISMATCH": (1,), "UNVERIFIED": (0, 2)}.get(
                str(data.get("verdict")), ())):
        return broken("Verdict or exit code mismatch")
    return dict(result, valid=True, status="SEAL INTACT", reason="All five stages verified.")
