"""Single-token JS/TS edits with byte ranges for the shared mutation runner."""

from itertools import islice
from pathlib import Path

from ..detectors.js_tokens import tokens

JS_TS_SUFFIXES = {".js", ".mjs", ".cjs", ".ts", ".tsx"}
_COMPARE = {"===": "!==", "==": "!=", "<": ">=", "<=": ">"}
_COMPARE.update({v: k for k, v in _COMPARE.items()})
_LOGIC = {"&&": "||", "||": "&&"}
_BOOL = {"true": "false", "false": "true"}
_STATUS = {"ALLOW": ("DENY",), "DENY": ("ALLOW",), "PASS": ("FAIL",), "FAIL": ("PASS",),
           "ACCEPTED": ("REJECTED",), "AUTHORIZED": ("REJECTED",),
           "REJECTED": ("ACCEPTED", "AUTHORIZED")}


def _edits(word, previous, following):
    if word in _COMPARE:
        yield "compare_invert", _COMPARE[word]
    elif word in _LOGIC:
        yield "logic_flip", _LOGIC[word]
    elif word in _BOOL and previous not in (".", "?.", "#") and not (
            previous in ("{", ",") and following in (":", "(")):
        yield "bool_flip", _BOOL[word]
    elif word[0] in "'\"" and word[-1] == word[0]:
        for value in _STATUS.get(word[1:-1], ()):
            yield "status_flip", word[0] + value + word[0]


def js_candidates(source: str, rel: str):
    """Stream character ranges, advancing through each source span only once."""
    stream = tokens(source, jsx=rel.endswith(".tsx"))
    previous = ""
    current = next(stream, None)
    line, left = 1, 0
    while current:
        word, offset = current
        current = next(stream, None)
        following = current[0] if current else ""
        for kind, replacement in _edits(word, previous, following):
            line += source.count("\n", left, offset)
            left = offset
            yield line, offset, offset + len(word), replacement, kind
        previous = word


def materialize_js(source, candidate):
    """Expand a selected token into the runner's UTF-8 line edit."""
    line, left, right, replacement, kind = candidate
    start = source.rfind("\n", 0, left) + 1
    end = source.find("\n", right)
    end = len(source) if end < 0 else end + 1
    original = source[start:end]
    changed = source[start:left] + replacement + source[right:end]
    offset = len(source[:start].encode())
    return kind, line, original.strip(), changed.strip(), offset, offset + len(original.encode()), changed.encode()


def generate_js_mutants(path: Path, rel: str, *, max_mutants=None):
    """Yield full edits in source order for direct callers."""
    source = path.read_bytes().decode()
    for candidate in islice(js_candidates(source, rel), max_mutants):
        yield materialize_js(source, candidate)
