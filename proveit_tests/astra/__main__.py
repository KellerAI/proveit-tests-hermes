"""Compare a recording or saved Astra claims with local test evidence."""

import argparse
from pathlib import Path
import sys
from xml.etree.ElementTree import ParseError

from ..engine.gitdiff import InspectionError
from . import evidence, report
from .client import DEFAULT_MODEL, AstraClient, extract_video_read_calls, parse_saved_claims
from .models import EvidenceBundle
from .verifier import verify_claims


_EPILOG = """\
Quickstart (runnable PQC migration demo, no network):
  bash demo/pqc-migration/run-pqc-demo.sh --offline

Examples:
  python3 -m proveit_tests.astra --claims-json demo/pqc-migration/fixtures/act1_claims.json \\
      --git-range BASE..HEAD --test-summary summary.json
  python3 -m proveit_tests.astra --live --video demo.mp4 --audio narration.wav \\
      --git-range main..HEAD --test-summary summary.json --html-out report.html

--test-summary takes the runner JSON written by demo/pqc-migration/run_tests.py.
The demo's --live-codex mode instead sends sampled video frames plus the
narration transcript to gpt-6.3-astra through the Codex CLI.

Exit codes:
  0  all claims VERIFIED, or UNVERIFIED results without --strict
  1  MISMATCH: a claim contradicts the evidence or ProveIt blocked the change
  2  input or API error, usage error, or UNVERIFIED results with --strict
"""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m proveit_tests.astra", description=__doc__, epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--live", action="store_true",
                        help="Upload the recording to the OpenAI API and extract claims (needs OPENAI_API_KEY)")
    source.add_argument("--claims-json", type=Path, metavar="FILE",
                        help="Analyze a saved claims JSON file offline (a claims array or an object with 'claims')")
    parser.add_argument("--claims-source", metavar="LABEL",
                        help="Override the saved claims source label (with --claims-json only)")
    parser.add_argument("--video", type=Path, metavar="FILE",
                        help="Recording to upload for claim extraction (with --live)")
    parser.add_argument("--audio", type=Path, metavar="FILE",
                        help="Narration audio to send as input_audio (with --live)")
    parser.add_argument("--model", default=DEFAULT_MODEL,
                        help="Model for --live analysis and the report header (default: %(default)s)")
    parser.add_argument("--keep-files", action="store_true",
                        help="Retain uploaded files on the server instead of deleting them (with --live)")
    audit = parser.add_mutually_exclusive_group()
    audit.add_argument("--proveit-json", type=Path, metavar="FILE",
                       help="ProveIt CI JSON audit to use as test-integrity evidence")
    audit.add_argument("--git-range", metavar="BASE..HEAD",
                       help="Run the ProveIt audit on this Git range in the current repository")
    parser.add_argument("--junit-xml", type=Path, metavar="FILE",
                        help="Optional XML test report with counts and per-test results")
    parser.add_argument("--test-summary", type=Path, metavar="FILE",
                        help="Runner JSON with exit_code, passed, failed, errors, skipped, total "
                             "and optional test_cases; must agree with --junit-xml when both are given")
    formats = {"text": report.format_text, "json": report.format_json, "html": report.format_html}
    parser.add_argument("--format", choices=formats, default="text",
                        help="Report format printed to stdout (default: %(default)s)")
    parser.add_argument("--json-out", type=Path, metavar="FILE", help="Also write the JSON report to FILE")
    parser.add_argument("--html-out", type=Path, metavar="FILE", help="Also write the HTML report to FILE")
    parser.add_argument("--strict", action="store_true", help="Exit 2 instead of 0 on unverified results")
    args = parser.parse_args(argv)
    if args.claims_source is not None and args.claims_json is None:
        parser.error("--claims-source requires --claims-json")
    if args.live and not (args.video or args.audio):
        parser.error("--live requires --video or --audio")
    if not args.live and (args.video or args.audio or args.keep_files):
        parser.error("--video, --audio and --keep-files require --live")

    try:
        bundle = EvidenceBundle()
        if args.proveit_json:
            bundle.proveit = evidence.load_proveit_json(args.proveit_json)
        elif args.git_range is not None:
            bundle.proveit = evidence.load_git_range(args.git_range)
        if args.junit_xml:
            bundle.tests = evidence.load_junit_xml(args.junit_xml)
        if args.test_summary:
            summary = evidence.load_test_summary(args.test_summary)
            bundle.tests = evidence.merge_runs(bundle.tests, summary) if bundle.tests else summary

        calls = []
        claims_source = None
        if args.live:
            claims, response = AstraClient(args.model).analyze_recording(
                args.video, args.audio, keep_files=args.keep_files)
            calls = extract_video_read_calls(response)
        else:
            claims, claims_source = parse_saved_claims(
                args.claims_json.read_text(encoding="utf-8"), args.claims_source)
        result = verify_claims(claims, bundle, model=args.model,
                               mode="live" if args.live else "offline", video_read_calls=calls,
                               claims_source=claims_source)
        if args.json_out:
            args.json_out.write_text(report.format_json(result) + "\n", encoding="utf-8")
        if args.html_out:
            args.html_out.write_text(report.format_html(result), encoding="utf-8")
        print(formats[args.format](result))
    except (OSError, InspectionError, ParseError, ValueError, LookupError, OverflowError) as error:
        print(f"Astra Watch & Verify: {error}", file=sys.stderr)
        return 2
    return {"VERIFIED": 0, "MISMATCH": 1, "UNVERIFIED": 2 if args.strict else 0}[result.verdict]


if __name__ == "__main__":
    sys.exit(main())
