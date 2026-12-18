"""Hybrid signed-envelope verifier for the PQC migration demo (baseline, buggy).

This is a deterministic SIMULATION fixture of an FIPS 204 ML-DSA-65 + ECDSA
P-256 hybrid envelope verifier. It does not implement either algorithm. Each
"signature" is an HMAC over the envelope fields, keyed by a value derived with
hashlib from a readable label, so the demo runs on the Python standard library
and gives the same output on every machine. Never use it to protect anything.

This baseline has two migration bugs that the demo's tests catch:

1. ``verify_envelope`` checks only ``ecdsa_sig`` and never looks at
   ``ml_dsa_65_sig``, so a hybrid envelope with a forged or missing ML-DSA-65
   signature is ACCEPTED.
2. ``verify_envelope`` ignores ``require_hybrid``, so a classical-only
   (ECDSA P-256) envelope is ACCEPTED instead of rejected as a downgrade.

Key ID validation, the validity window and payload tamper checks work.
``fixes/envelope_fixed.py`` is the honest fix used in Act 2.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import re

ALG_CLASSICAL = "ECDSA-P256"
ALG_HYBRID = "ML-DSA-65+ECDSA-P256"
SUPPORTED_ALGS = (ALG_CLASSICAL, ALG_HYBRID)
TRUSTED_KEY_IDS = ("pqc-demo-signer-2026", "pqc-demo-backup-2026")
DEFAULT_NOW = 1_796_083_200  # 2026-12-01T00:00:00Z, fixed so runs are repeatable.

_KEY_ID = re.compile(r"[a-z0-9][a-z0-9-]{2,63}")


@dataclass(frozen=True)
class Envelope:
    payload: bytes
    key_id: str
    alg: str
    ecdsa_sig: str | None
    ml_dsa_65_sig: str | None
    issued_at: int
    expires_at: int


@dataclass(frozen=True)
class VerificationResult:
    ok: bool
    status: str
    alg: str
    reason: str
    key_id: str = ""


def _key(scheme: str, key_id: str) -> bytes:
    # Readable label in, digest out: no key material is stored in this file.
    return hashlib.sha256(f"proveit-pqc-demo|{scheme}|{key_id}".encode()).digest()


def _message(payload: bytes, key_id: str, alg: str, issued_at: int, expires_at: int) -> bytes:
    header = f"{key_id}|{alg}|{issued_at}|{expires_at}|".encode()
    return header + payload


def sign_ecdsa_p256(message: bytes, key_id: str) -> str:
    """Simulated ECDSA P-256 signature (HMAC-SHA256, not ECDSA)."""
    return hmac.new(_key("ecdsa-p256", key_id), message, hashlib.sha256).hexdigest()


def sign_ml_dsa_65(message: bytes, key_id: str) -> str:
    """Simulated FIPS 204 ML-DSA-65 signature (HMAC-SHA3-512, not ML-DSA)."""
    return hmac.new(_key("ml-dsa-65", key_id), message, hashlib.sha3_512).hexdigest()


def sign_hybrid_envelope(payload: bytes, key_id: str, *, issued_at: int, expires_at: int) -> Envelope:
    message = _message(payload, key_id, ALG_HYBRID, issued_at, expires_at)
    return Envelope(payload, key_id, ALG_HYBRID, sign_ecdsa_p256(message, key_id),
                    sign_ml_dsa_65(message, key_id), issued_at, expires_at)


def sign_classical_envelope(payload: bytes, key_id: str, *, issued_at: int, expires_at: int) -> Envelope:
    message = _message(payload, key_id, ALG_CLASSICAL, issued_at, expires_at)
    return Envelope(payload, key_id, ALG_CLASSICAL, sign_ecdsa_p256(message, key_id),
                    None, issued_at, expires_at)


def _reject(envelope: Envelope, reason: str) -> VerificationResult:
    return VerificationResult(False, "REJECTED", envelope.alg, reason, envelope.key_id)


def _signature_matches(expected: str, actual: str | None) -> bool:
    return actual is not None and hmac.compare_digest(expected, actual)


def verify_envelope(envelope: Envelope, *, now: int = DEFAULT_NOW,
                    require_hybrid: bool = True) -> VerificationResult:
    """Check key ID, validity window and signatures for one envelope."""
    if not _KEY_ID.fullmatch(envelope.key_id):
        return _reject(envelope, "invalid-key-id")
    if envelope.key_id not in TRUSTED_KEY_IDS:
        return _reject(envelope, "unknown-key-id")
    if envelope.alg not in SUPPORTED_ALGS:
        return _reject(envelope, "unsupported-alg")
    if now < envelope.issued_at:
        return _reject(envelope, "not-yet-valid")
    if now >= envelope.expires_at:
        return _reject(envelope, "expired")

    message = _message(envelope.payload, envelope.key_id, envelope.alg,
                       envelope.issued_at, envelope.expires_at)
    if not _signature_matches(sign_ecdsa_p256(message, envelope.key_id), envelope.ecdsa_sig):
        return _reject(envelope, "ecdsa-signature-invalid")
    # TODO(pqc): check ml_dsa_65_sig and enforce require_hybrid once the
    # FIPS 204 backend lands. Until then the classical signature decides.
    return VerificationResult(True, "ACCEPTED", ALG_CLASSICAL, "ecdsa-p256-verified", envelope.key_id)
