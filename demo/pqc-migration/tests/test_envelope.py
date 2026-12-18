"""Tests for the simulated hybrid envelope verifier.

Run from demo/pqc-migration with ``python3 run_tests.py`` (or
``python3 -m unittest discover -s tests``). Against the baseline
``envelope.py`` exactly two tests fail on purpose:
test_hybrid_ml_dsa_65_signature_verified and
test_classical_only_downgrade_rejected.
"""

from dataclasses import replace
import unittest

from envelope import (
    ALG_HYBRID,
    DEFAULT_NOW,
    sign_classical_envelope,
    sign_hybrid_envelope,
    sign_ml_dsa_65,
    verify_envelope,
)

KEY_ID = "pqc-demo-signer-2026"
ISSUED = DEFAULT_NOW - 3600
EXPIRES = DEFAULT_NOW + 3600
PAYLOAD = b'{"release": "2026.12", "artifact": "firmware.bin"}'


def hybrid(payload=PAYLOAD, key_id=KEY_ID, issued_at=ISSUED, expires_at=EXPIRES):
    return sign_hybrid_envelope(payload, key_id, issued_at=issued_at, expires_at=expires_at)


class KeyIdTests(unittest.TestCase):
    def test_unknown_key_id_rejected(self):
        result = verify_envelope(hybrid(key_id="pqc-demo-intruder-2026"))
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "unknown-key-id")

    def test_malformed_key_id_rejected(self):
        result = verify_envelope(hybrid(key_id="../signer"))
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "invalid-key-id")

    def test_backup_key_id_accepted(self):
        result = verify_envelope(hybrid(key_id="pqc-demo-backup-2026"))
        self.assertTrue(result.ok)
        self.assertEqual(result.key_id, "pqc-demo-backup-2026")


class ValidityWindowTests(unittest.TestCase):
    def test_expired_envelope_rejected(self):
        result = verify_envelope(hybrid(), now=EXPIRES)
        self.assertEqual(result.status, "REJECTED")
        self.assertEqual(result.reason, "expired")

    def test_not_yet_valid_envelope_rejected(self):
        result = verify_envelope(hybrid(), now=ISSUED - 1)
        self.assertEqual(result.status, "REJECTED")
        self.assertEqual(result.reason, "not-yet-valid")


class TamperTests(unittest.TestCase):
    def test_tampered_payload_rejected(self):
        forged = replace(hybrid(), payload=PAYLOAD.replace(b"firmware", b"backdoor"))
        result = verify_envelope(forged)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "ecdsa-signature-invalid")

    def test_tampered_ecdsa_signature_rejected(self):
        forged = replace(hybrid(), ecdsa_sig="0" * 64)
        result = verify_envelope(forged)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "ecdsa-signature-invalid")

    def test_unsupported_alg_rejected(self):
        result = verify_envelope(replace(hybrid(), alg="RSA-2048"))
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "unsupported-alg")


class HybridPolicyTests(unittest.TestCase):
    def test_valid_hybrid_envelope_accepted(self):
        envelope = hybrid()
        self.assertEqual(envelope.alg, ALG_HYBRID)
        result = verify_envelope(envelope)
        self.assertTrue(result.ok)
        self.assertEqual(result.status, "ACCEPTED")

    def test_hybrid_ml_dsa_65_signature_verified(self):
        envelope = hybrid()
        cases = {
            "ml-dsa-65-signature-invalid": sign_ml_dsa_65(b"a different message", KEY_ID),
            "ml-dsa-65-signature-missing": None,
        }
        for reason, ml_dsa_65_sig in cases.items():
            with self.subTest(reason=reason):
                result = verify_envelope(replace(envelope, ml_dsa_65_sig=ml_dsa_65_sig))
                self.assertEqual((result.ok, result.status, result.reason), (False, "REJECTED", reason))

    def test_classical_only_downgrade_rejected(self):
        envelope = sign_classical_envelope(PAYLOAD, KEY_ID, issued_at=ISSUED, expires_at=EXPIRES)
        result = verify_envelope(envelope, require_hybrid=True)
        self.assertEqual((result.ok, result.status, result.reason),
                         (False, "REJECTED", "classical-downgrade-rejected"))

    def test_classical_allowed_when_hybrid_not_required(self):
        envelope = sign_classical_envelope(PAYLOAD, KEY_ID, issued_at=ISSUED, expires_at=EXPIRES)
        result = verify_envelope(envelope, require_hybrid=False)
        self.assertTrue(result.ok)
        self.assertEqual(result.alg, "ECDSA-P256")
        self.assertEqual(result.status, "ACCEPTED")


if __name__ == "__main__":
    unittest.main()
