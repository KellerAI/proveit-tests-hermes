"""Data shared by recording extraction, local verification and rendering."""

from dataclasses import dataclass, field
from typing import Literal

from .mutator import MutationReport

Source = Literal["audio", "screen", "both"]
Category = Literal[
    "all_tests_passed", "zero_failures", "no_tests_weakened", "specific_test_passed",
    "exit_code_zero", "coverage_or_count", "other",
]
Verdict = Literal["VERIFIED", "MISMATCH", "UNVERIFIED"]


@dataclass
class AstraClaim:
    id: str
    timestamp_seconds: float
    source: Source
    category: Category
    claim_text: str
    observed_on_screen: str = ""
    observed_in_audio: str = ""
    expected_count: int | None = None
    test_name: str | None = None


@dataclass
class ProveItEvidence:
    verdict: str = "PASS"
    blocked: bool = False
    findings: list[dict] = field(default_factory=list)


@dataclass
class TestRunEvidence:
    exit_code: int | None = None
    passed: int | None = None
    failed: int | None = None
    errors: int | None = None
    skipped: int | None = None
    total: int | None = None
    test_cases: dict[str, str] = field(default_factory=dict)


@dataclass
class EvidenceBundle:
    proveit: ProveItEvidence | None = None
    tests: TestRunEvidence | None = None
    mutation: MutationReport | None = None


@dataclass
class ClaimVerdict:
    claim: AstraClaim
    verdict: Verdict
    reason: str


@dataclass
class WatchVerifyReport:
    model: str
    mode: str
    verdict: Verdict
    claims: list[ClaimVerdict]
    evidence: EvidenceBundle
    video_read_calls: list[dict] = field(default_factory=list)
    claims_source: str = ""
    blackbox_seal: str | None = None
    blackbox_stages: list[dict] = field(default_factory=list)
