"""Serve the local Flight Deck and latest saved evidence."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from urllib.parse import urlsplit
import webbrowser

from .. import __version__
from .blackbox import redact_paths

ROOT = Path(__file__).resolve().parents[2]
FALLBACK = b"""<!doctype html><meta charset="utf-8"><title>ProveIt Tests</title>
<h1>Local Flight Deck</h1><a href="/api/live-session">View live session JSON</a>"""


def _read(path):
    if path is not None:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, ValueError):
            # A running verification may still be writing this snapshot.
            return None
    return None


def create_server(host="127.0.0.1", port=8765, *, blackbox=None, verdict_json=None):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            if path in ("/", "/index.html"):
                try:
                    body = (ROOT / "docs/index.html").read_bytes()
                except OSError:
                    body = FALLBACK
                self.respond(body, "text/html; charset=utf-8")
                return
            if path == "/healthz":
                data = {"ok": True, "version": __version__}
            elif path == "/api/live-session":
                verdict, box = _read(verdict_json), _read(blackbox)
                data = dict(server_version=__version__, mode="local-flight-deck",
                            host=host, port=self.server.server_port,
                            has_verdict=verdict is not None, has_blackbox=box is not None,
                            verdict=verdict, blackbox=box, cheatbench=_read(ROOT / "bench/results.json"))
            else:
                self.send_error(404)
                return
            self.respond(json.dumps(redact_paths(data)).encode(), "application/json")

        def respond(self, body, mime):
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Server-Timing", "proveit")
            self.end_headers()
            self.wfile.write(body)

    return ThreadingHTTPServer((host, port), Handler)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="proveit-tests astra serve", description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--blackbox", type=Path)
    parser.add_argument("--verdict-json", type=Path)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args(argv)
    with create_server(args.host, args.port, blackbox=args.blackbox, verdict_json=args.verdict_json) as server:
        url = f"http://{args.host}:{server.server_port}/"
        print(f"Local Flight Deck at {url}", flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
