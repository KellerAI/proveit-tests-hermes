"""Command line entry point for ProveIt Tests."""

import argparse
import sys

from . import __version__


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] in ("init", "hook"):
        from .onboarding import main as onboard
        return onboard(args)
    if args and args[0] == "mcp":
        from .mcp_server import main as run
    elif args and args[0] == "astra":
        from .astra.__main__ import main as run
    elif args and args[0] == "ci":
        from .ci import main as run
    else:
        parser = argparse.ArgumentParser(prog="proveit-tests", description=__doc__)
        parser.add_argument("-V", "--version", action="version", version=__version__)
        commands = parser.add_subparsers(title="commands")
        commands.add_parser("mcp", help="Run the local MCP server over stdio")
        commands.add_parser("astra", help="Verify evidence, manage reports or serve the Flight Deck")
        commands.add_parser("ci", help="Audit a Git range")
        commands.add_parser("init", help="Discover tests and write project settings")
        commands.add_parser("hook", help="Manage the Git pre-push guard")
        parser.parse_args(args)
        parser.print_help()
        return 0
    return run(args[1:])


if __name__ == "__main__":
    raise SystemExit(main())
