"""Small lexical scanner shared by JS/TS checks and mutation generation."""

import re

_TOKEN = re.compile(
    r"\d+\.\d+|[\w$\u0080-\U0010ffff]+|>>>=|>>>|<<=?|>>=?|===|!==|=>|==|!=|[<>]=|"
    r"&&=?|\|\|=?|\?\.|\+\+|--|\?\?=?|.", re.S
)
_LINE_END = re.compile(r"[\r\n\u2028\u2029]|$")
_PREFIX = {"return", "throw", "case", "delete", "void", "typeof", "new", "yield", "await",
           "in", "of", "instanceof", "else", "do", "default"}
_CONTROL = {"if", "while", "for", "with", "switch", "catch"}


def _literal_end(text, start):
    delimiter = text[start]
    i = start + 1
    in_class = False
    while i < len(text):
        char = text[i]
        if char == "\\":
            i += 2
            continue
        if delimiter == "`" and text.startswith("${", i):
            # Consume balanced expressions, including their own nested templates.
            nested = tokens(text, i + 2, interpolation=True)
            while True:
                try:
                    next(nested)
                except StopIteration as end:
                    i = end.value
                    break
            continue
        if delimiter == "/":
            if char == "[":
                in_class = True
            elif char == "]":
                in_class = False
        i += 1
        if char == delimiter and not in_class:
            if delimiter == "/":
                while i < len(text) and text[i].isalpha():
                    i += 1
            return i
    return len(text)


def _jsx(text, start):
    """Skip tag delimiters and child text, scanning braced JS expressions."""
    depth = 0
    tag = False
    i = start
    while i < len(text):
        char = text[i]
        if char == "{":
            i = yield from tokens(text, i + 1, interpolation=True, jsx=True)
            continue
        if tag and char in "'\"":
            i = _literal_end(text, i)
            continue
        if char == "<" and not tag:
            depth += -1 if text.startswith("</", i) else 1
            tag = True
        elif char == ">" and tag:
            if text[i - 1] == "/":
                depth -= 1
            if not depth:
                return i + 1
            tag = False
        i += 1
    return i


def tokens(text, start=0, *, interpolation=False, jsx=False):
    """Yield (token, character offset), leaving comments out and literals intact."""
    i, depth = start, 0
    previous, expression = "", True
    parens = []
    while i < len(text):
        char = text[i]
        if char.isspace():
            i += 1
            continue
        if text.startswith("//", i) or (i == 0 and text.startswith("#!")):
            i = _LINE_END.search(text, i).end()
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = len(text) if end < 0 else end + 2
            continue
        if jsx and expression and char == "<":
            i = yield from _jsx(text, i)
            previous, expression = "jsx", False
            continue
        left = i
        if char in "'\"`" or (char == "/" and expression):
            i = _literal_end(text, i)
            expression = False
        else:
            i = _TOKEN.match(text, i).end()
            word = text[left:i]
            if word == "{":
                depth += 1
            elif word == "}":
                if interpolation and not depth:
                    return i
                depth -= 1
            if word == "(":
                parens.append(previous in _CONTROL)
            if word == ")":
                expression = bool(parens and parens.pop())
            elif char.isalnum() or char in "_$":
                expression = word in _PREFIX and previous not in (".", "?.")
            else:
                expression = word not in ("]", "}", "++", "--", ".", "?.")
        previous = text[left:i]
        yield previous, left
    return len(text)
