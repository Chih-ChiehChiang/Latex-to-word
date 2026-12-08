"""Flatten local source files and compile in the conversion scratch directory."""

import os
import re
import shutil
import subprocess
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

from prlconv.report import ConversionReport, Location
from prlconv.tex_in.syntax import commands, group, replace_spans

INCLUDES = {"input": 1, "include": 1, "import": 2, "subimport": 2}
MARKER = re.compile(r"^[ \t]*% prlconv source (\d+) (\d+)[ \t]*$")
INCLUDE_BOUNDARY = re.compile(r"^[ \t]*% (start|end) input .+")


class ConversionError(RuntimeError):
    """An error that prevents a usable conversion."""


def run_tool(
    arguments: list[str],
    cwd: Path,
    *,
    data: str | None = None,
    env: dict[str, str] | None = None,
    timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    """Run a local tool without invoking a shell."""
    try:
        return subprocess.run(
            arguments,
            cwd=cwd,
            input=data,
            env=env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as error:
        raise ConversionError(f"{arguments[0]} is missing from PATH.") from error
    except subprocess.TimeoutExpired as error:
        raise ConversionError(
            f"{arguments[0]} timed out after {timeout} seconds."
        ) from error
    except OSError as error:
        raise ConversionError(f"Could not run {arguments[0]}: {error}") from error


@dataclass(frozen=True)
class Source:
    """Flattened TeX and its original line locations."""

    text: str
    locations: tuple[Location, ...]
    offsets: tuple[int, ...]

    @classmethod
    def from_lines(cls, lines: list[str], locations: list[Location]) -> "Source":
        """Build offset lookups for the flattened lines."""
        offsets = []
        offset = 0
        for line in lines:
            offsets.append(offset)
            offset += len(line) + 1
        return cls("\n".join(lines), tuple(locations), tuple(offsets))

    def at(self, offset: int) -> Location:
        """Return the input location of a flattened character."""
        return self.locations[max(0, bisect_right(self.offsets, offset) - 1)]

    def find(self, text: str, fallback: Location) -> Location:
        """Locate a TeX fragment reported by Pandoc where possible."""
        offset = self.text.find(text.strip()) if text.strip() else -1
        return self.at(offset) if offset >= 0 else fallback


def local_file(
    name: str, root: Path, directories: list[Path], suffixes: tuple[str, ...]
) -> Path | None:
    """Resolve a manuscript dependency within the project tree."""
    name = name.strip().strip('"')
    path = Path(name)
    if not name or path.is_absolute() or ":" in name or "\\" in name:
        return None
    names = [path]
    if not path.suffix:
        names.extend(path.with_suffix(suffix) for suffix in suffixes)
    for directory in directories:
        for item in names:
            candidate = (directory / item).resolve()
            if (
                candidate.is_relative_to(root)
                and "private" not in candidate.relative_to(root).parts
            ):
                if candidate.is_file():
                    return candidate
    return None


def flatten(main: Path, scratch: Path, report: ConversionReport) -> Source:
    """Use latexpand on a staged copy of the static input/include tree."""
    root = main.parent
    staged = scratch / "source"
    staged.mkdir()
    files: list[Path] = []
    active: set[Path] = set()

    def stage(path: Path) -> None:
        active.add(path)
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            raise ConversionError(
                f"Could not read {path.name} as UTF-8: {error}"
            ) from error
        index = len(files)
        files.append(path)
        replacements = []
        for command in commands(text, INCLUDES):
            target = Path(*command.args).as_posix()
            dependency = local_file(target, root, [root, path.parent], (".tex",))
            if dependency is None or dependency in active:
                report.warn(
                    "include-unavailable",
                    f"Could not expand \\{command.name}{{{target}}}; file is missing, outside the source tree, or recursive.",
                    Location(
                        path.relative_to(root).as_posix(),
                        text.count("\n", 0, command.start) + 1,
                    ),
                )
                replacements.append((command, ""))
                continue
            if dependency not in files:
                stage(dependency)
            relative = dependency.relative_to(root).as_posix()
            if " " in relative:
                relative = f'"{relative}"'
            replacements.append((command, rf"\input{{{relative}}}"))
        content = replace_spans(text, replacements)
        dest = staged / path.relative_to(root)
        dest.parent.mkdir(parents=True, exist_ok=True)
        marked = "".join(
            f"% prlconv source {index} {line_no}\n{line}\n"
            for line_no, line in enumerate(content.splitlines(), 1)
        )
        dest.write_text(marked, encoding="utf-8")
        active.remove(path)

    stage(main)
    result = run_tool(
        ["latexpand", "--keep-comments", "--explain", "--fatal", "./" + main.name],
        staged,
    )
    if result.returncode:
        raise ConversionError(f"latexpand failed: {result.stderr.strip()}")
    lines = []
    locations = []
    location = report.source
    parents = []
    for line in result.stdout.splitlines():
        if boundary := INCLUDE_BOUNDARY.fullmatch(line):
            if boundary[1] == "start":
                parents.append(location)
            elif parents:
                location = parents.pop()
            continue
        if match := MARKER.fullmatch(line):
            file_index, line_number = map(int, match.groups())
            if file_index < len(files):
                location = Location(
                    files[file_index].relative_to(root).as_posix(), line_number
                )
                continue
        lines.append(line)
        locations.append(location)
    if not lines:
        raise ConversionError("The LaTeX source is empty.")
    return Source.from_lines(lines, locations)


@dataclass(frozen=True)
class BibliographyFiles:
    """Bibliography text, numbering metadata, and its source location."""

    text: str
    aux: str
    location: Location


def graphics_directories(source: Source, root: Path) -> list[Path]:
    """Find the local directories listed in graphicspath."""
    directories = []
    for command in commands(source.text, {"graphicspath": 1}):
        paths = command.args[0]
        cursor = 0
        while item := group(paths, cursor):
            name, cursor = item
            path = (root / name).resolve()
            if (
                path.is_relative_to(root)
                and "private" not in path.relative_to(root).parts
            ):
                directories.append(path)
    return directories


def _copy_compile_inputs(source: Source, root: Path, directory: Path) -> None:
    """Stage referenced project assets while leaving the source tree read-only."""
    extensions = {
        "bibliography": (".bib",),
        "addbibresource": (".bib",),
        "bibliographystyle": (".bst",),
        "documentclass": (".cls",),
        "usepackage": (".sty",),
        "RequirePackage": (".sty",),
    }
    for cmd in commands(source.text, dict.fromkeys(extensions, 1)):
        parents = [root, root / Path(source.at(cmd.start).file).parent]
        for name in cmd.args[0].split(","):
            dependency = local_file(name, root, parents, extensions[cmd.name])
            if dependency:
                target = directory / dependency.relative_to(root)
                if target != directory / "manuscript.tex":
                    target.parent.mkdir(exist_ok=True, parents=True)
                    shutil.copyfile(dependency, target)


def compile_bibliography(
    main: Path, source: Source, scratch: Path, report: ConversionReport
) -> BibliographyFiles:
    """Run latexmk with shell escape disabled and recover any produced .bbl."""
    directory = scratch / "latex"
    directory.mkdir()
    _copy_compile_inputs(source, main.parent, directory)
    # Keep captions and labels while avoiding graphics conversion during the BibTeX pass.
    graphics = commands(source.text, {"includegraphics": 1, "includegraphics*": 1})
    compile_text = replace_spans(
        source.text, [(command, r"\relax{}") for command in graphics]
    )
    (directory / "manuscript.tex").write_text(compile_text, encoding="utf-8")
    env = {
        **os.environ,
        "TEXINPUTS": "",
        "BIBINPUTS": "",
        "BSTINPUTS": "",
        "openout_any": "p",
        "openin_any": "p",
        "SOURCE_DATE_EPOCH": "1",
    }
    args = [
        "latexmk",
        "-norc",
        "-pdf",
        "-interaction=nonstopmode",
        "-halt-on-error",
        "-latexoption=-no-shell-escape",
        "manuscript.tex",
    ]
    try:
        result = run_tool(args, directory, env=env)
        if result.returncode:
            error = re.search(r"^! (.+)", result.stdout, re.MULTILINE)
            line = re.search(r"^l\.(\d+)", result.stdout, re.MULTILINE)
            location = (
                source.locations[min(int(line[1]) - 1, len(source.locations) - 1)]
                if line
                else report.source
            )
            detail = error[1] if error else result.stderr.strip().split("\n")[-1]
            report.warn(
                "latexmk-failed", f"LaTeX compilation failed. {detail}", location
            )
    except ConversionError as error:
        report.warn("latexmk-failed", str(error))
    built = directory / "manuscript.bbl"
    aux_file = directory / "manuscript.aux"
    aux = (
        aux_file.read_text(encoding="utf-8", errors="replace")
        if aux_file.is_file()
        else ""
    )
    existing = main.with_suffix(".bbl")
    if built.is_file():
        return BibliographyFiles(
            built.read_text(encoding="utf-8", errors="replace"),
            aux,
            Location(built.name),
        )
    if existing.is_file():
        report.warn(
            "existing-bibliography",
            "Used the source's existing .bbl. Check that it is current.",
        )
        return BibliographyFiles(
            existing.read_text(encoding="utf-8", errors="replace"),
            aux,
            Location(existing.name),
        )
    return BibliographyFiles(source.text, aux, report.source)
