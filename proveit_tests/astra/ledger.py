"""A local JSON Lines chain of verified Black Box seals."""

from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re

from .blackbox import canonical_json, verify_blackbox
from .evidence import _object

_SCHEMA = "proveit-audit-ledger/v1"
_GENESIS = "0" * 64
_VERDICTS = ("VERIFIED", "MISMATCH", "UNVERIFIED")
_FIELDS = {"index", "schema", "appended_at", "verdict", "decision", "blackbox_seal_sha256",
           "blackbox_path", "prev_entry_sha256", "entry_sha256"}


def _hash(entry):
    payload = {k: v for k, v in entry.items() if k != "entry_sha256"}
    return sha256(canonical_json(payload).encode()).hexdigest()


def _validate(entry, index, previous):
    if not isinstance(entry, dict):
        raise ValueError("Expected a JSON object")
    if index == 1 and entry.get("prev_entry_sha256") != _GENESIS:
        raise ValueError("Missing genesis link")
    if type(entry.get("index")) is not int or entry["index"] != index:
        raise ValueError("Non-sequential index")
    if entry.get("prev_entry_sha256") != previous:
        raise ValueError("Previous entry hash mismatch")
    if entry.get("entry_sha256") != _hash(entry):
        raise ValueError("Entry hash mismatch")
    if entry.keys() != _FIELDS or entry["schema"] != _SCHEMA:
        raise ValueError("Invalid ledger schema")
    if entry["verdict"] not in _VERDICTS or entry["decision"] not in ("PASS", "BLOCK"):
        raise ValueError("Invalid verdict or decision")
    if not re.fullmatch("[0-9a-f]{64}", entry["blackbox_seal_sha256"]):
        raise ValueError("Invalid Black Box seal")
    name = entry["blackbox_path"]
    if not isinstance(name, str) or name in ("", ".", "..") or "/" in name or "\\" in name:
        raise ValueError("Expected a portable basename")
    timestamp = entry["appended_at"]
    if not isinstance(timestamp, str):
        raise ValueError("Invalid timestamp")
    stamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if stamp.tzinfo != timezone.utc:
        raise ValueError("Expected a UTC timestamp")


def _scan(stream, summaries=None):
    head = None
    count = 0
    for index, raw in enumerate(stream, 1):
        try:
            line = raw.decode("utf-8").removesuffix("\n").removesuffix("\r")
            entry = json.loads(line)
            _validate(entry, index, head or _GENESIS)
            if line != canonical_json(entry):
                raise ValueError("Non-canonical JSON")
        except (ValueError, TypeError, RecursionError) as error:
            return dict(valid=False, status="CHAIN BROKEN", entries=count,
                        broken_index=index, head_sha256=head, reason=str(error))
        head = entry["entry_sha256"]
        count += 1
        if summaries is not None:
            summaries.append({k: entry[k] for k in ("index", "verdict", "decision",
                                                    "blackbox_path", "entry_sha256")})
    return dict(valid=True, status="CHAIN INTACT", entries=count, broken_index=None,
                head_sha256=head, reason="All entries verified.")


def verify_ledger(ledger_path: Path) -> dict:
    with ledger_path.open("rb") as stream:
        return _scan(stream)


def summarize_ledger(ledger_path: Path) -> dict:
    summaries = []
    with ledger_path.open("rb") as stream:
        result = _scan(stream, summaries)
    counts = Counter(row["verdict"] for row in summaries)
    return dict(result, counts={v: counts[v] for v in _VERDICTS}, summaries=summaries)


@contextmanager
def _ledger_lock(ledger_path: Path):
    # Keep the sidecar in place so waiting writers always lock the same file.
    with ledger_path.with_name(ledger_path.name + ".lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)


def append_ledger(blackbox_path: Path, ledger_path: Path) -> dict:
    box = _object(blackbox_path)
    check = verify_blackbox(box)
    if not check["valid"]:
        raise ValueError("SEAL BROKEN: " + check["reason"])
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with _ledger_lock(ledger_path), ledger_path.open("a+b") as stream:
        stream.seek(0)
        chain = _scan(stream)
        if not chain["valid"]:
            raise ValueError(f"CHAIN BROKEN at {chain['broken_index']}: {chain['reason']}")
        entry = dict(index=chain["entries"] + 1, schema=_SCHEMA,
                     appended_at=datetime.now(timezone.utc).isoformat(),
                     verdict=box["verdict"], decision="PASS" if box["exit_code"] == 0 else "BLOCK",
                     blackbox_seal_sha256=check["seal_sha256"], blackbox_path=blackbox_path.name,
                     prev_entry_sha256=chain["head_sha256"] or _GENESIS)
        entry["entry_sha256"] = _hash(entry)
        _validate(entry, entry["index"], entry["prev_entry_sha256"])
        separator = b""
        if stream.tell():
            stream.seek(-1, os.SEEK_END)
            if stream.read(1) != b"\n":
                separator = b"\n"
        stream.write(separator + canonical_json(entry).encode() + b"\n")
    return entry
