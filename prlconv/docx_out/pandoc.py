"""Pandoc's TeX reader, PRL AST filters, and native Word writer."""

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

from prlconv.docx_out.figures import FigureAssets
from prlconv.report import ConversionReport, Location
from prlconv.tex_in.bibliography import (
    BIBLIOGRAPHY,
    CITATIONS,
    Reference,
    render_citation,
)
from prlconv.tex_in.frontmatter import Fragment
from prlconv.tex_in.source import ConversionError, Source, run_tool
from prlconv.tex_in.syntax import commands, group, replace_spans

Node = dict[str, Any]
PRELUDE = r"""
\providecommand{\bm}[1]{\boldsymbol{#1}}
\providecommand{\ket}[1]{\left\lvert #1\right\rangle}
\providecommand{\bra}[1]{\left\langle #1\right\rvert}
\providecommand{\abs}[1]{\left\lvert #1\right\rvert}
\providecommand{\order}[1]{\mathcal{O}\left(#1\right)}
\providecommand{\upalpha}{\mathrm{\alpha}}
\providecommand{\upbeta}{\mathrm{\beta}}
\providecommand{\upmu}{\mathrm{\mu}}
\providecommand{\uppi}{\mathrm{\pi}}
"""
DOCUMENT_START = re.compile(r"\\begin\s*\{document\}")
ACKNOWLEDGMENTS = re.compile(
    r"\\begin\s*\{acknowledgments?\}(.*?)\\end\s*\{acknowledgments?\}", re.DOTALL
)
RAW_COMMAND = re.compile(r"\\([A-Za-z@]+\*?)")
CROSS_REFS = dict.fromkeys(("ref", "eqref", "autoref", "cref", "Cref", "pageref"), 1)
IGNORED = set(
    (
        "maketitle",
        "bibliography",
        "bibliographystyle",
        "nocite",
        "label",
        "documentclass",
        "usepackage",
        "graphicspath",
        "protect",
        "relax",
        "hypersetup",
        "keywords",
        "pacs",
    )
)
SUBFIGURE = re.compile(r"\\(?:begin\s*\{subfigure\}|subfloat\b|subfigure\b)")
EQUATION = re.compile(
    r"^\s*\\begin\s*\{equation\*?\}(.*?)\\end\s*\{equation\*?\}\s*$", re.DOTALL
)
ROW_ENV = re.compile(
    r"\\(begin|end)\s*\{(align|alignat|alignedat|eqnarray|aligned|split|gather|multline)\*?\}"
)
MATH_TOKEN = re.compile(r"\\(begin|end)\s*\{[^{}]+\}|\\[^\n]|[{}&]")
RELATIVE_SIZE = re.compile(r"(\d*(?:\.\d+)?)\\(?:line|text|column)width")


def _word_dimension(value: str) -> str:
    match = RELATIVE_SIZE.fullmatch(value)
    return f"{100 * float(match[1] or '1'):g}%" if match else value


def node(kind: str, contents: Any) -> Node:
    """Create a Pandoc AST node."""
    return {"t": kind, "c": contents}


def styled(style: str, blocks: list[Node]) -> Node:
    """Apply a named Word paragraph style to Pandoc blocks."""
    return node("Div", [["", [], [["custom-style", style]]], blocks])


def read_tex(text: str, work: Path, report: ConversionReport) -> Node:
    """Read TeX into Pandoc JSON using its macro-aware LaTeX reader."""
    result = run_tool(
        ["pandoc", "--sandbox", "-f", "latex+raw_tex", "-t", "json"], work, data=text
    )
    if result.returncode:
        raise ConversionError("Pandoc could not read TeX: " + result.stderr.strip())
    for line in result.stderr.splitlines():
        if line.startswith("[WARNING]"):
            report.warn("pandoc-reader", line.removeprefix("[WARNING]").strip())
    return json.loads(result.stdout)


def prepare_body(text: str) -> str:
    """Keep the reader focused on manuscript blocks and metadata."""
    text = BIBLIOGRAPHY.sub(lambda match: "\n" * match[0].count("\n"), text)
    text = ACKNOWLEDGMENTS.sub(
        lambda match: r"\section*{Acknowledgments}" + match[1], text
    )
    subfigures = []
    for command in commands(text, {"subfloat": 1, "subfigure": 1}):
        caption = r"\caption{" + command.options[-1] + "}" if command.options else ""
        replacement = (
            r"\begin{subfigure}{\linewidth}"
            + command.args[0]
            + caption
            + r"\end{subfigure}"
        )
        subfigures.append((command, replacement))
    text = replace_spans(text, subfigures)
    # The compatibility commands follow the author's preamble, so user definitions win.
    if begin := DOCUMENT_START.search(text):
        return text[: begin.start()] + PRELUDE + text[begin.start() :]
    return PRELUDE + text


def read_fragments(
    fragments: list[Fragment],
    document: str,
    work: Path,
    report: ConversionReport,
) -> list[list[Node]]:
    """Parse bibliography and byline fragments in one Pandoc reader invocation."""
    if not fragments:
        return []
    preamble = (
        document[: begin.start()] if (begin := DOCUMENT_START.search(document)) else ""
    )
    separator = "prlconvfragmentmarker"
    grouped = "".join(
        f"\n\\section{{{separator}{index}}}\n{fragment.tex}\n"
        for index, fragment in enumerate(fragments)
    )
    ast = read_tex(
        preamble + PRELUDE + r"\begin{document}" + grouped + r"\end{document}",
        work,
        report,
    )
    result: list[list[Node]] = [[] for _ in fragments]
    index = None
    for block in ast["blocks"]:
        if block["t"] == "Header":
            marker = block["c"][1][0]
            suffix = marker.removeprefix(separator)
            if (
                marker.startswith(separator)
                and suffix.isdigit()
                and int(suffix) < len(result)
            ):
                index = int(suffix)
                continue
        if index is not None:
            result[index].append(block)
    return result


def _display_rows(tex: str) -> tuple[str, bool]:
    if equation := EQUATION.fullmatch(tex):
        tex = equation[1].strip()
    tex = tex.strip()
    opening = ROW_ENV.match(tex)
    if opening is None or opening[1] != "begin":
        return tex, False
    closing = re.search(r"\\end\s*\{" + opening[2] + r"\*?\}$", tex)
    if closing is None:
        return tex, False
    start = opening.end()
    if opening[2] in {"alignat", "alignedat"} and (columns := group(tex, start)):
        start = columns[1]
    contents = tex[start : closing.start()]
    depth = 0
    positions = set()
    for token in MATH_TOKEN.finditer(contents):
        if token[1] == "begin" or token[0] == "{":
            depth += 1
        elif token[1] == "end" or token[0] == "}":
            depth -= 1
        elif token[0] == "&" and depth == 0:
            positions.add(token.start())
    contents = "".join(
        " " if index in positions else char for index, char in enumerate(contents)
    )
    return r"\begin{aligned}" + contents + r"\end{aligned}", bool(positions)


class WordFilter:
    """Convert unsupported TeX constructs into Word-safe Pandoc nodes."""

    def __init__(
        self,
        source: Source,
        assets: FigureAssets,
        references: list[Reference],
        report: ConversionReport,
    ) -> None:
        self.source = source
        self.assets = assets
        self.numbers = {reference.key: reference.number for reference in references}
        self.report = report
        self.caption = 0
        self.raw_positions: dict[str, int] = {}
        self.math_locations: dict[str, list[Location]] = {}
        self.subfigures = iter(SUBFIGURE.finditer(source.text))

    def _figure(self, item: Node, context: Location, label: str) -> Node:
        attrs, (_, caption), content = item["c"]
        converted = []
        nested = 0
        for block in content:
            if block["t"] == "Figure":
                original = next(self.subfigures, None)
                if not nested:
                    location = self.source.at(original.start()) if original else context
                    self.report.warn(
                        "subfigure-layout",
                        "Grouped the labelled subfigures in Word. Review the relative widths.",
                        location,
                    )
                marker = ""
                nested += 1
                index = nested
                while index:
                    index, digit = divmod(index - 1, 26)
                    marker = chr(ord("a") + digit) + marker
                converted.append(self._figure(block, context, f"({marker})"))
            else:
                converted.append(self.walk(block, context))
        blocks = self.walk(caption, context)
        prefix = [node("Str", label)]
        if blocks and blocks[0]["t"] in {"Plain", "Para"}:
            blocks[0]["c"] = prefix + [{"t": "Space"}] + blocks[0]["c"]
        else:
            blocks.insert(0, node("Plain", prefix))
        return node("Figure", [attrs, [None, blocks], converted])

    def _location(self, raw: str, fallback: Location) -> Location:
        raw = raw.strip()
        if not raw:
            return fallback
        previous = self.raw_positions.get(raw, 0)
        offset = self.source.text.find(raw, previous)
        if offset < 0:
            return self.source.find(raw, fallback)
        self.raw_positions[raw] = offset + len(raw)
        return self.source.at(offset)

    def _raw(self, raw: str, context: Location, *, block: bool = False) -> Node:
        location = self._location(raw, context)
        citation = next(commands(raw, CITATIONS), None)
        cross_ref = next(commands(raw, CROSS_REFS), None)
        command = RAW_COMMAND.match(raw.lstrip())
        name = command[1] if command else ""
        if citation and citation.start == 0:
            text = render_citation(citation, self.numbers, self.report, location)
        elif cross_ref and cross_ref.start == 0:
            text = f"[?{cross_ref.args[0]}]"
            self.report.warn(
                "unresolved-cross-reference",
                f"Review cross-reference {cross_ref.args[0]!r}.",
                location,
            )
        elif name in IGNORED or raw.strip() in {
            r"\clearpage",
            r"\clearpage{}",
            r"\newpage",
        }:
            text = ""
        else:
            nested = re.fullmatch(
                r"\\begin\s*\{([^{}]+)\}(.*)\\end\s*\{\1\}\s*", raw.strip(), re.DOTALL
            )
            if nested:
                text = nested[2].strip()
            else:
                args = next(commands(raw, {name: 1}), None) if name else None
                text = args.args[0] if args else ""
            self.report.warn(
                "unsupported-tex",
                f"Review unsupported TeX {name or raw[:60]!r}.",
                location,
            )
        if block:
            return node("Para", [node("Str", text)]) if text else {"t": "Null"}
        return node("Str", text)

    def walk(self, item: Any, context: Location) -> Any:
        """Walk blocks and inlines recursively, updating citations and figures."""
        if isinstance(item, list):
            return [self.walk(value, context) for value in item]
        if not isinstance(item, dict):
            return item
        kind = item.get("t")
        if kind in {"RawBlock", "RawInline"}:
            return self._raw(item["c"][1], context, block=kind == "RawBlock")
        if kind == "Cite":
            citations, inlines = item["c"]
            if inlines and inlines[0].get("t") == "RawInline":
                return self._raw(inlines[0]["c"][1], context)
            keys = ",".join(citation["citationId"] for citation in citations)
            return self._raw(r"\cite{" + keys + "}", context)
        if kind == "Image":
            attrs, alt, target = item["c"]
            local = self.assets.embed(target[0], context)
            if local is None:
                return node("Str", f"[Figure unavailable: {target[0]}]")
            attrs[2] = [
                [key, _word_dimension(value) if key in {"width", "height"} else value]
                for key, value in attrs[2]
            ]
            return node("Image", [attrs, self.walk(alt, context), [local, target[1]]])
        if kind == "Figure":
            self.caption += 1
            return self._figure(item, context, f"FIG. {self.caption}.")
        if kind == "Table":
            self.report.warn(
                "table-layout",
                "Review Pandoc's table layout. PRL table captions and layout are deferred to M2.",
                self.source.find(r"\begin{table", context),
            )
        if kind == "Math":
            mode, tex = item["c"]
            environment = re.match(r"\\begin\s*\{[^}]+\}", tex.strip())
            location = self._location(environment[0] if environment else tex, context)
            tex = re.sub(
                r"\\(?:label|tag\*?)\s*\{[^}]*\}|\\(?:notag|nonumber)\b", "", tex
            )
            if mode["t"] == "DisplayMath":
                if (
                    re.search(
                        r"\\begin\s*\{(?:equation|align|alignat|eqnarray|gather|multline)\}",
                        tex,
                    )
                    or r"\tag" in item["c"][1]
                ):
                    self.report.warn(
                        "equation-numbering",
                        "Display numbering is deferred to M2.",
                        location,
                    )
                tex, changed_alignment = _display_rows(tex)
                if changed_alignment:
                    self.report.warn(
                        "equation-alignment",
                        "Preserved equation rows. Review alignment at the original TeX column markers.",
                        location,
                    )
            self.math_locations.setdefault(tex, []).append(location)
            return node("Math", [mode, tex])
        return {key: self.walk(value, context) for key, value in item.items()}


def _reference_doc(template: Path | None, work: Path) -> Path:
    if template is None:
        default = work / "pandoc-reference.docx"
        try:
            with default.open("wb") as output:
                result = subprocess.run(
                    ["pandoc", "--print-default-data-file=reference.docx"],
                    cwd=work,
                    stdout=output,
                    stderr=subprocess.PIPE,
                    timeout=30,
                    check=False,
                )
        except subprocess.TimeoutExpired as error:
            raise ConversionError(
                "Pandoc timed out while providing its reference document."
            ) from error
        if result.returncode:
            raise ConversionError(
                "Pandoc could not provide the built-in Word reference document."
            )
        reference = Document(default)
    else:
        reference = Document(template)
    if template is None:
        for name, size in (("Title", 18), ("Heading 1", 14), ("Heading 2", 12)):
            style = reference.styles[name]
            style.font.color.rgb = RGBColor(0, 0, 0)
            style.font.size = Pt(size)
        if "Figure" in reference.styles:
            reference.styles[
                "Figure"
            ].paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for name in ("Author", "Affiliation", "Abstract", "Bibliography"):
        if name not in reference.styles:
            style = reference.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
            style.base_style = reference.styles["Normal"]
        if template is None:
            style = reference.styles[name]
            if name in {"Author", "Affiliation"}:
                style.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
                style.paragraph_format.space_after = Pt(4)
                style.font.size = Pt(11 if name == "Author" else 10)
            elif name == "Abstract":
                style.paragraph_format.space_before = Pt(8)
                style.paragraph_format.space_after = Pt(8)
            elif name == "Bibliography":
                style.paragraph_format.space_after = Pt(4)
    path = work / "reference.docx"
    reference.save(path)
    return path


def _write(ast: Node, reference: Path, work: Path) -> list[Node]:
    result = run_tool(
        [
            "pandoc",
            "-f",
            "json",
            "-t",
            "docx",
            "--reference-doc",
            str(reference),
            "--log=writer.json",
            "-o",
            "paper.docx",
        ],
        work,
        data=json.dumps(ast, ensure_ascii=False),
        env={**os.environ, "SOURCE_DATE_EPOCH": "1"},
    )
    if result.returncode:
        raise ConversionError("Pandoc could not write Word: " + result.stderr.strip())
    return json.loads((work / "writer.json").read_text(encoding="utf-8"))


def _rewrite_math(item: Any, replacements: dict[str, str | None]) -> Any:
    if isinstance(item, list):
        return [_rewrite_math(value, replacements) for value in item]
    if not isinstance(item, dict):
        return item
    if item.get("t") == "Math" and item["c"][1] in replacements:
        mode, tex = item["c"]
        replacement = replacements[tex]
        if replacement:
            return node("Math", [mode, replacement])
        return node(
            "Str",
            "[Equation needs review]"
            if mode["t"] == "DisplayMath"
            else "[Math needs review]",
        )
    return {key: _rewrite_math(value, replacements) for key, value in item.items()}


def _math_fallback(tex: str, detail: str) -> str | None:
    match = re.search(r"unexpected control sequence \\([A-Za-z]+)", detail)
    if not match:
        return None

    def retain_argument(command: re.Match[str]) -> str:
        return "" if group(tex, command.end()) else rf"\text{{[?{match[1]}]}}"

    return re.sub(r"\\" + match[1] + r"(?![A-Za-z])", retain_argument, tex)


def write_docx(
    ast: Node,
    template: Path | None,
    work: Path,
    filters: WordFilter,
    report: ConversionReport,
) -> None:
    """Write native math and warn before substituting unsupported equations."""
    reference = _reference_doc(template, work)
    substitutions = {}
    warnings = _write(ast, reference, work)
    for warning in warnings:
        if warning["type"] == "CouldNotConvertTeXMath":
            tex = warning["contents"]
            substitutions[tex] = _math_fallback(tex, warning["message"])
            for location in filters.math_locations.get(tex, [report.source]):
                report.warn(
                    "math-fallback",
                    "Unsupported equation syntax. Review " + tex,
                    location,
                )
    if substitutions:
        ast = _rewrite_math(ast, substitutions)
        warnings = _write(ast, reference, work)
        unresolved = {
            warning["contents"]: None
            for warning in warnings
            if warning["type"] == "CouldNotConvertTeXMath"
        }
        if unresolved:
            warnings = _write(_rewrite_math(ast, unresolved), reference, work)
    for warning in warnings:
        if warning["verbosity"] == "WARNING":
            detail = warning["pretty"]
            report.warn(
                "pandoc-writer", detail, filters.source.find(detail, report.source)
            )
