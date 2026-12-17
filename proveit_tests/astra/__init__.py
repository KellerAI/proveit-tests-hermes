"""Opt-in Astra Watch & Verify. Importing this package performs no I/O."""

from .client import AstraClient
from .models import (
    AstraClaim, ClaimVerdict, EvidenceBundle, ProveItEvidence, TestRunEvidence, WatchVerifyReport,
)
from .verifier import verify_claims

__all__ = [
    "AstraClaim", "AstraClient", "ClaimVerdict", "EvidenceBundle", "ProveItEvidence",
    "TestRunEvidence", "WatchVerifyReport", "verify_claims",
]
