"""Extract byline relationships that Pandoc's LaTeX reader omits."""

from dataclasses import dataclass, field

from prlconv.report import Location
from prlconv.tex_in.source import Source
from prlconv.tex_in.syntax import commands, replace_spans, without_comments

FRONT_COMMANDS = {
    "author": 1,
    "affiliation": 1,
    "affil": 1,
    "address": 1,
    "email": 1,
    "thanks": 1,
    "altaffiliation": 1,
    "collaboration": 1,
    "noaffiliation": 0,
    "maketitle": 0,
}


@dataclass(frozen=True)
class Fragment:
    """A TeX fragment to parse into a styled Pandoc block."""

    style: str
    tex: str
    location: Location


@dataclass
class Author:
    """A byline entry and its linked affiliation identifiers."""

    tex: str
    location: Location
    affiliations: list[str] = field(default_factory=list)


def _tex_text(text: str) -> str:
    return "".join("\\" + char if char in "_%&#{}$" else char for char in text)


def extract_byline(source: Source) -> tuple[str, list[Fragment]]:
    """Separate author, affiliation and byline note commands from the main input."""
    authors: list[Author] = []
    pending: list[Author] = []
    last_group: list[Author] = []
    affiliations: dict[str, Fragment] = {}
    implicit: dict[str, str] = {}
    notes: list[Fragment] = []
    replacements = []
    for command in commands(source.text, FRONT_COMMANDS):
        location = source.at(command.start)
        replacements.append((command, ""))
        value = without_comments(command.args[0]).strip() if command.args else ""
        if command.name in {"author", "collaboration"}:
            nested = list(commands(value, {"thanks": 1, "email": 1}))
            for note in nested:
                content = (
                    "Email: " + _tex_text(note.args[0])
                    if note.name == "email"
                    else note.args[0]
                )
                notes.append(Fragment("Affiliation", content, location))
            name = replace_spans(value, [(note, "") for note in nested]).strip()
            name = replace_spans(
                name, [(split, ", ") for split in commands(name, {"and": 0})]
            )
            author = Author(name, location)
            if command.options:
                author.affiliations.extend(
                    key.strip() for key in command.options[0].split(",")
                )
            authors.append(author)
            pending.append(author)
        elif command.name in {"affiliation", "affil", "address"} and value:
            if command.options and command.name in {"affil", "address"}:
                key = command.options[0].strip()
            else:
                key = implicit.setdefault(value, f"implicit-{len(implicit) + 1}")
                last_group = pending or last_group
                for author in last_group:
                    if key not in author.affiliations:
                        author.affiliations.append(key)
                pending = []
            affiliations.setdefault(key, Fragment("Affiliation", value, location))
        elif command.name in {"email", "thanks", "altaffiliation"}:
            if command.name == "email":
                value = (
                    command.options[0] if command.options else "Email: "
                ) + _tex_text(value)
            if command.name == "altaffiliation" and command.options:
                value = command.options[0] + value
            notes.append(Fragment("Affiliation", value, location))
        elif command.name == "noaffiliation":
            pending = []
            last_group = []
    indices = {key: number for number, key in enumerate(affiliations, 1)}
    byline = []
    for author in authors:
        ids = [
            str(indices.get(key, key))
            for key in dict.fromkeys(author.affiliations)
            if key
        ]
        marker = (
            r"\textsuperscript{" + ",".join(_tex_text(key) for key in ids) + "}"
            if ids
            else ""
        )
        byline.append(author.tex + marker)
    front = (
        [Fragment("Author", ", ".join(byline), authors[0].location)] if authors else []
    )
    for key, affiliation in affiliations.items():
        tag = rf"\textsuperscript{{{indices[key]}}} "
        front.append(
            Fragment(affiliation.style, tag + affiliation.tex, affiliation.location)
        )
    return replace_spans(source.text, replacements), [*front, *notes]
