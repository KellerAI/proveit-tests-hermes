"""Compare a recording or saved Astra claims with local test evidence."""

import argparse
import json
from pathlib import Path
import sys
from xml.etree.ElementTree import ParseError

from ..engine.gitdiff import InspectionError
from . import evidence, report
from .blackbox import build_blackbox, verify_blackbox
from .client import DEFAULT_MODEL, AstraClient, extract_video_read_calls, parse_saved_claims
from .loop import build_remediation_contract, load_report
from .models import EvidenceBundle
from .mutator import mutation_root, reporting_root, resolve_mutation_targets, run_mutations
from .pr_gate import format_pr_comment
from .sarif import format_sarif
from .verifier import verify_claims


_EPILOG = """\
Quickstart (runnable PQC migration demo, no network):
  bash demo/pqc-migration/run-pqc-demo.sh --offline

Local services:
  proveit-tests astra serve [--open]
  proveit-tests astra mcp

Saved reports:
  proveit-tests astra badge --blackbox FILE [--out badge.svg]
  proveit-tests astra ledger append|verify|summary --ledger FILE [--blackbox FILE] [--json]
  python3 -m proveit_tests.astra verify-blackbox FILE [--json]
  python3 -m proveit_tests.astra pr-comment --verdict-json FILE [--blackbox FILE] [--out FILE]
  python3 -m proveit_tests.astra remediate --verdict-json FILE [--blackbox-json FILE]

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
  1  MISMATCH: a claim contradicts the evidence or the audit or mutation check failed
  2  input or API error, usage error, or UNVERIFIED results with --strict
"""


def _write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _ledger(argv):
    from .ledger import append_ledger, summarize_ledger, verify_ledger

    parser = argparse.ArgumentParser(prog="proveit-tests astra ledger")
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("append", "verify", "summary"):
        command = commands.add_parser(name)
        command.add_argument("--ledger", type=Path, required=True)
        command.add_argument("--json", action="store_true")
        if name == "append":
            command.add_argument("--blackbox", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "append":
            result = append_ledger(args.blackbox, args.ledger)
        elif args.action == "summary":
            result = summarize_ledger(args.ledger)
        else:
            result = verify_ledger(args.ledger)
    except (ValueError, OSError, RecursionError) as error:
        if args.json:
            print(json.dumps({"error": str(error)}))
        else:
            print(error, file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result))
    elif args.action == "append":
        print(f"Appended #{result['index']} {result['verdict']} {result['decision']} {result['entry_sha256']}")
    else:
        print(result["status"], result["entries"], "entries", result["head_sha256"] or "")
        if not result["valid"]:
            print("Broken at", result["broken_index"], result["reason"])
        if args.action == "summary":
            print("  ".join(f"{key} {value}" for key, value in result["counts"].items()))
            for row in result["summaries"]:
                print(row["index"], row["verdict"], row["decision"], row["blackbox_path"])
    return int(not result.get("valid", True))


def _saved(argv):
    parser = argparse.ArgumentParser(prog="python3 -m proveit_tests.astra " + argv[0])
    if argv[0] == "badge":
        from .badge import render_badge

        parser.add_argument("--blackbox", type=Path, required=True)
        parser.add_argument("--out", type=Path)
        args = parser.parse_args(argv[1:])
        try:
            box = evidence._object(args.blackbox)
        except (ValueError, RecursionError):
            box = {}
        svg, valid = render_badge(box)
        if args.out:
            args.out.write_text(svg, encoding="utf-8")
        else:
            print(svg, end="")
        return int(not valid)
    if argv[0] == "verify-blackbox":
        parser.add_argument("file", type=Path)
        parser.add_argument("--json", action="store_true")
        args = parser.parse_args(argv[1:])
        check = verify_blackbox(evidence._object(args.file))
        if args.json:
            print(json.dumps(check))
        else:
            print(check["status"], check["broken_stage"] or check["seal_sha256"], check["reason"])
        return 0 if check["valid"] else 1

    parser.add_argument("--verdict-json", type=Path, required=True)
    if argv[0] == "pr-comment":
        parser.add_argument("--blackbox", "--blackbox-json", type=Path)
        parser.add_argument("--out", type=Path)
        args = parser.parse_args(argv[1:])
        result = load_report(evidence._object(args.verdict_json))
        comment = format_pr_comment(result, evidence._object(args.blackbox) if args.blackbox else None)
        if args.out:
            args.out.write_text(comment + "\n", encoding="utf-8")
        print(comment)
        return 0

    parser.add_argument("--blackbox-json", type=Path)
    parser.add_argument("--out-json", type=Path)
    parser.add_argument("--out-prompt", type=Path)
    args = parser.parse_args(argv[1:])
    result = load_report(evidence._object(args.verdict_json))
    box = evidence._object(args.blackbox_json) if args.blackbox_json else None
    contract = build_remediation_contract(result, box)
    if args.out_json:
        _write_json(args.out_json, contract)
    if args.out_prompt:
        args.out_prompt.write_text(contract["agent_prompt"] + "\n", encoding="utf-8")
    print(f"{result.verdict} · {len(contract['cheat_patterns_to_remove'])} findings · "
          f"{len(contract['surviving_mutants_to_kill'])} surviving mutant(s)")
    if not (args.out_json or args.out_prompt):
        print(contract["agent_prompt"])
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "serve":
        from .serve import main as serve
        return serve(argv[1:])
    if argv and argv[0] == "mcp":
        from ..mcp_server import main as mcp
        return mcp(argv[1:])
    if argv and argv[0] == "ledger":
        return _ledger(argv[1:])
    if argv and argv[0] in ("badge", "verify-blackbox", "remediate", "pr-comment"):
        try:
            return _saved(argv)
        except (OSError, ValueError, TypeError, LookupError, AttributeError) as error:
            print(f"{argv[0]}: {error}", file=sys.stderr)
            return 2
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
    parser.add_argument("--mutate", type=Path, action="append", help="Python or JS/TS file or directory (repeatable)")
    parser.add_argument("--mutate-cmd", help="Trusted test command to run in each project copy")
    parser.add_argument("--mutate-cwd", type=Path, help="Project root to copy (default: common target root)")
    parser.add_argument("--max-mutants", type=int, default=24, help="Mutation cap (default: %(default)s)")
    parser.add_argument("--mutate-timeout", type=float, default=15.0,
                        help="Seconds per mutant (default: %(default)s)")
    parser.add_argument("--blackbox", type=Path, help="Write the five-stage Black Box JSON")
    parser.add_argument("--remediation-out", type=Path, help="Write a repair contract on MISMATCH")
    formats = {"text": report.format_text, "json": report.format_json, "html": report.format_html,
               "sarif": format_sarif}
    parser.add_argument("--format", choices=formats, default="text",
                        help="Report format printed to stdout (default: %(default)s)")
    parser.add_argument("--json-out", type=Path, metavar="FILE", help="Also write the JSON report to FILE")
    parser.add_argument("--sarif-out", type=Path, metavar="FILE", help="Also write SARIF 2.1.0 to FILE")
    parser.add_argument("--html-out", type=Path, metavar="FILE", help="Also write the HTML report to FILE")
    parser.add_argument("--strict", action="store_true", help="Exit 2 instead of 0 on unverified results")
    args = parser.parse_args(argv)
    if bool(args.mutate) != bool(args.mutate_cmd):
        parser.error("--mutate and --mutate-cmd are required together")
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
        targets = resolve_mutation_targets(args.mutate or [], args.mutate_cwd)
        if targets:
            bundle.mutation = run_mutations(targets, args.mutate_cmd, cwd=args.mutate_cwd,
                                            max_mutants=args.max_mutants, timeout_seconds=args.mutate_timeout)
        result = verify_claims(claims, bundle, model=args.model,
                               mode="live" if args.live else "offline", video_read_calls=calls,
                               claims_source=claims_source)
        code = {"VERIFIED": 0, "MISMATCH": 1, "UNVERIFIED": 2 if args.strict else 0}[result.verdict]
        box = None
        if args.blackbox:
            inputs = ("claims_json", "video", "audio", "proveit_json", "junit_xml", "test_summary")
            artifacts = {k: getattr(args, k) for k in inputs if getattr(args, k)}
            if bundle.mutation:
                root = reporting_root(mutation_root(targets, args.mutate_cwd), args.mutate_cwd)
                files = dict.fromkeys(p for p in targets if p.is_file())
                for mutant in bundle.mutation.mutants:
                    files[root / mutant.file] = None
                artifacts.update({f"target_{i}": p for i, p in enumerate(files)})
            box = build_blackbox(result, code, artifacts)
            result.blackbox_seal = box["seal_sha256"]
            result.blackbox_stages = box["stages"]
            _write_json(args.blackbox, box)
        if args.remediation_out and result.verdict == "MISMATCH":
            _write_json(args.remediation_out, build_remediation_contract(result, box))
        if args.json_out:
            args.json_out.write_text(report.format_json(result) + "\n", encoding="utf-8")
        if args.sarif_out:
            args.sarif_out.write_text(format_sarif(result) + "\n", encoding="utf-8")
        if args.html_out:
            args.html_out.write_text(report.format_html(result), encoding="utf-8")
        print(formats[args.format](result))
    except (OSError, SyntaxError, InspectionError, ParseError, ValueError, LookupError, OverflowError) as error:
        print(f"Astra Watch & Verify: {error}", file=sys.stderr)
        return 2
    return code


if __name__ == "__main__":
    sys.exit(main())
