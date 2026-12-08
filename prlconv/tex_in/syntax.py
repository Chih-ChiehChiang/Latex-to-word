"""Limited, brace-aware scanning for TeX commands handled outside Pandoc."""

import re
from collections.abc import Iterator
from dataclasses import dataclass

TOKEN = re.compile(r"\\verb\*?([^\s\w]).*?\1|\\[A-Za-z@]+\*?|\\[^\n]|%[^\n]*")
VERBATIM = {"verbatim", "verbatim*", "lstlisting", "minted", "comment"}


def skip_space(text: str, start: int) -> int:
    """Skip TeX whitespace and comments before an argument."""
    while start < len(text):
        if text[start].isspace():
            start += 1
        elif text[start] == "%":
            end = text.find("\n", start)
            start = end + 1 if end >= 0 else len(text)
        else:
            break
    return start


def group(text: str, start: int, opening: str = "{") -> tuple[str, int] | None:
    """Read a braced argument or a bracketed optional argument."""
    start = skip_space(text, start)
    if text[start : start + 1] != opening:
        return None
    closing = "}" if opening == "{" else "]"
    stack = [closing]
    cursor = start + 1
    while cursor < len(text):
        char = text[cursor]
        if char in "\\%":
            token = TOKEN.match(text, cursor)
            cursor = token.end() if token else cursor + 1
            continue
        if char == stack[-1]:
            stack.pop()
            if not stack:
                return text[start + 1 : cursor], cursor + 1
        elif char == "{":
            stack.append("}")
        cursor += 1
    return None


@dataclass(frozen=True)
class Command:
    """A recognized TeX command and its source span."""

    name: str
    args: tuple[str, ...]
    options: tuple[str, ...]
    start: int
    end: int


def commands(text: str, signatures: dict[str, int]) -> Iterator[Command]:
    """Yield selected commands with the specified number of mandatory arguments."""
    cursor = 0
    while match := TOKEN.search(text, cursor):
        cursor = match.end()
        name = match[0][1:]
        if name == "begin" and (environment := group(text, cursor)):
            if environment[0] in VERBATIM:
                end = re.search(
                    r"\\end\s*\{" + re.escape(environment[0]) + "}", text[cursor:]
                )
                cursor += end.end() if end else len(text) - cursor
                continue
        if name not in signatures or not match[0].startswith("\\"):
            continue
        args: list[str] = []
        options: list[str] = []
        end = cursor
        while option := group(text, end, "["):
            value, end = option
            options.append(value)
        for _ in range(signatures[name]):
            argument = group(text, end)
            if argument is None and name in {"input", "include"}:
                start = skip_space(text, end)
                literal = re.match(r'"([^"\r\n]+)"|([^{}\s%]+)', text[start:])
                if literal:
                    argument = literal[1] or literal[2], start + literal.end()
            if argument is None:
                break
            value, end = argument
            args.append(value)
        if len(args) == signatures[name]:
            yield Command(name, tuple(args), tuple(options), match.start(), end)
            cursor = end


def without_comments(text: str) -> str:
    """Remove TeX comments, preserving escaped percent signs."""
    return TOKEN.sub(lambda match: "" if match[0].startswith("%") else match[0], text)


def replace_spans(text: str, replacements: list[tuple[Command, str]]) -> str:
    """Replace nonoverlapping commands without changing source line numbers."""
    parts = []
    cursor = 0
    for command, value in replacements:
        original = text[command.start : command.end]
        parts.append(text[cursor : command.start])
        parts.append(value)
        parts.append("\n" * (original.count("\n") - value.count("\n")))
        cursor = command.end
    parts.append(text[cursor:])
    return "".join(parts)
