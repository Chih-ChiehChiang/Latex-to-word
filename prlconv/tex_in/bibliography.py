"""Recover formatted BibTeX entries and their numeric citation labels."""

import re
from dataclasses import dataclass

from prlconv.report import ConversionReport, Location
from prlconv.tex_in.source import BibliographyFiles, Source
from prlconv.tex_in.syntax import Command, commands, without_comments

CITATIONS = {
    name: 1
    for name in (
        "cite",
        "citep",
        "citet",
        "onlinecite",
        "citealp",
        "autocite",
        "parencite",
        "cite*",
        "citep*",
        "citet*",
        "nocite",
    )
}
BIBLIOGRAPHY = re.compile(
    r"\\begin\s*\{thebibliography\}.*?\\end\s*\{thebibliography\}", re.DOTALL
)
WRAPPERS = {
    "BibitemOpen": 0,
    "BibitemShut": 1,
    "bibinfo": 2,
    "bibfield": 2,
    "href@noop": 2,
    "bibnamefont": 1,
    "bibfnamefont": 1,
    "citenamefont": 1,
    "natexlab": 1,
    "selectlanguage": 1,
    "enquote": 1,
    "eprint": 1,
    "Eprint": 2,
    "doibase": 0,
    "newblock": 0,
}


@dataclass(frozen=True)
class Reference:
    """A formatted bibliography item in the order produced by BibTeX."""

    key: str
    number: int
    tex: str
    location: Location


def _unwrap(text: str) -> str:
    parts = []
    cursor = 0
    for cmd in commands(text, WRAPPERS):
        parts.append(text[cursor : cmd.start])
        value = _unwrap(cmd.args[-1]) if cmd.args else ""
        if cmd.name == "BibitemShut":
            value = "." if value == "NoStop" else ""
        elif cmd.name == "enquote":
            value = f"“{value}”"
        elif cmd.name == "Eprint":
            value = r"\href{" + _unwrap(cmd.args[0]) + "}{" + value + "}"
        elif cmd.name == "eprint":
            value = "arXiv:" + value
        elif cmd.name == "doibase":
            value = "https://doi.org/"
        elif cmd.name == "selectlanguage":
            value = ""
        elif cmd.name == "newblock":
            value = " "
        parts.append(value)
        cursor = cmd.end
    parts.append(text[cursor:])
    return "".join(parts)


def read_references(files: BibliographyFiles, source: Source) -> list[Reference]:
    """Parse BibTeX output or a manually written thebibliography environment."""
    numeric = {}
    for cmd in commands(files.aux, {"bibcite": 2}):
        match = re.match(r"\s*\{?\s*(\d+)(?:\}|$)", cmd.args[1])
        if match:
            numeric[cmd.args[0]] = int(match[1])
    combined = {
        key.strip()[1:]
        for cmd in commands(source.text, CITATIONS)
        for key in cmd.args[0].split(",")
        if key.strip().startswith("*")
    }
    references = []
    for env in BIBLIOGRAPHY.finditer(files.text):
        entries = list(commands(env[0], {"bibitem": 1}))
        previous = 0
        for index, cmd in enumerate(entries):
            key = cmd.args[0].strip()
            end = (
                entries[index + 1].start
                if index + 1 < len(entries)
                else env[0].rfind(r"\end")
            )
            number = numeric.get(
                key, previous if previous and key in combined else previous + 1
            )
            offset = env.start() + cmd.start
            location = (
                source.at(offset)
                if files.text == source.text
                else Location(
                    files.location.file, files.text.count("\n", 0, offset) + 1
                )
            )
            references.append(
                Reference(
                    key,
                    number,
                    _unwrap(without_comments(env[0][cmd.end : end])).strip(),
                    location,
                )
            )
            previous = number
    return references


def _ranges(numbers: set[int]) -> list[str]:
    groups: list[list[int]] = []
    for number in sorted(numbers):
        if groups and groups[-1][-1] + 1 == number:
            groups[-1].append(number)
        else:
            groups.append([number])
    return [
        label
        for group in groups
        for label in (
            [f"{group[0]}–{group[-1]}"] if len(group) >= 3 else list(map(str, group))
        )
    ]


def render_citation(
    command: Command,
    numbers: dict[str, int],
    report: ConversionReport,
    location: Location,
) -> str:
    """Render numeric citations, with a visible placeholder for every missing key."""
    if command.name == "nocite":
        return ""
    keys = [
        key.strip().lstrip("*") for key in command.args[0].split(",") if key.strip()
    ]
    missing = list(dict.fromkeys(key for key in keys if key not in numbers))
    for key in missing:
        report.warn(
            "unresolved-citation", f"No bibliography entry found for {key!r}.", location
        )
    labels = _ranges({numbers[key] for key in keys if key in numbers})
    labels.extend(f"?{key}" for key in missing)
    if not labels:
        return ""
    value = ",".join(labels)
    if command.options:
        suffix = command.options[-1].replace("~", "\u00a0")
        prefix = (
            command.options[0].replace("~", "\u00a0")
            if len(command.options) > 1
            else ""
        )
        if "\\" in suffix or "\\" in prefix:
            report.warn(
                "citation-note-format",
                "Check TeX formatting in the citation note.",
                location,
            )
        if suffix:
            value += ", " + suffix
        if prefix:
            value = prefix + " " + value
    return value if command.name in {"onlinecite", "citealp"} else f"[{value}]"
