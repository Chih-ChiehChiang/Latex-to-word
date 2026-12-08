"""Inspect the local command-line tools without compiling a document."""

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

PANDOC_HINT = "Install or upgrade Pandoc with Homebrew (brew install pandoc)."
TEX_HINT = (
    "Install or update MacTeX (brew install --cask mactex-no-gui) "
    "and add /Library/TeX/texbin to PATH."
)
REVTEX_HINT = f"{TEX_HINT} REVTeX 4.2f or newer is required."


@dataclass(frozen=True)
class Check:
    """One tool's status and its install hint if action is needed."""

    name: str
    detail: str
    hint: str | None = None


def _probe(tool: str, argument: str) -> str:
    executable = shutil.which(tool)
    if executable is None:
        raise RuntimeError("Missing from PATH.")
    try:
        result = subprocess.run(
            [executable, argument],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Timed out after 10 seconds.") from error
    except (OSError, UnicodeError) as error:
        raise RuntimeError(str(error)) from error
    lines = result.stdout.strip().splitlines()
    if result.returncode != 0:
        error_lines = result.stderr.strip().splitlines()
        detail = f" {error_lines[-1]}" if error_lines else ""
        raise RuntimeError(f"Exited with status {result.returncode}.{detail}")
    if not lines:
        raise RuntimeError("Returned no output.")
    return lines[0]


def _check_pandoc() -> Check:
    try:
        version_line = _probe("pandoc", "--version")
    except RuntimeError as error:
        return Check("Pandoc", str(error), PANDOC_HINT)
    match = re.match(r"pandoc\s+(\d+)\.(\d+)\b", version_line, re.IGNORECASE)
    if match is None:
        return Check(
            "Pandoc", f"Could not read the version from {version_line!r}.", PANDOC_HINT
        )
    if tuple(map(int, match.groups())) < (3, 10):
        return Check(
            "Pandoc",
            f"{version_line} found. Version 3.10 or newer required.",
            PANDOC_HINT,
        )
    return Check("Pandoc", version_line)


def _check_revtex() -> Check:
    try:
        path = Path(_probe("kpsewhich", "revtex4-2.cls"))
        class_source = path.read_text(encoding="latin-1")
    except (RuntimeError, OSError) as error:
        return Check(
            "REVTeX", f"Could not locate or read revtex4-2.cls. {error}", REVTEX_HINT
        )
    match = re.search(
        r"\\ProvidesClass\s*\{revtex4-2\}\s*\[\s*\d{4}/\d{2}/\d{2}\s+4\.2([a-z])\b",
        class_source,
    )
    if match is None:
        return Check("REVTeX", f"Could not read the version from {path}.", REVTEX_HINT)
    release = match[1]
    detail = f"4.2{release} ({path})"
    return Check("REVTeX", detail, REVTEX_HINT if release < "f" else None)


def _check_tex_tool(tool: str, argument: str) -> Check:
    try:
        return Check(tool, _probe(tool, argument))
    except RuntimeError as error:
        return Check(tool, str(error), TEX_HINT)


def check_environment() -> tuple[Check, ...]:
    """Check the Pandoc version, TeX executables, and installed REVTeX release."""
    return (
        _check_pandoc(),
        _check_tex_tool("pdflatex", "--version"),
        _check_tex_tool("latexmk", "-v"),
        _check_tex_tool("latexpand", "--version"),
        _check_revtex(),
    )
