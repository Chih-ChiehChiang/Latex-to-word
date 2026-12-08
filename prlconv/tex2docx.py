"""Coordinate one TeX-to-Word conversion."""

import shutil
from pathlib import Path
from zipfile import BadZipFile

from docx.opc.exceptions import PackageNotFoundError

from prlconv.docx_out.figures import FigureAssets
from prlconv.docx_out.pandoc import (
    WordFilter,
    node,
    prepare_body,
    read_fragments,
    read_tex,
    styled,
    write_docx,
)
from prlconv.report import ConversionReport, Location
from prlconv.tex_in.bibliography import read_references
from prlconv.tex_in.frontmatter import Fragment, extract_byline
from prlconv.tex_in.source import ConversionError, compile_bibliography, flatten


def _convert(
    main: Path, template: Path | None, work: Path, report: ConversionReport
) -> None:
    source = flatten(main, work, report)
    bibliography = compile_bibliography(main, source, work, report)
    references = read_references(bibliography, source)
    tex, byline = extract_byline(source)
    ast = read_tex(prepare_body(tex), work, report)
    abstract = ast["meta"].pop("abstract", None)
    ast["meta"].pop("author", None)
    ref_fragments = []
    previous = None
    for reference in references:
        tag = f"[{reference.number}] " if reference.number != previous else ""
        ref_fragments.append(
            Fragment("Bibliography", tag + reference.tex, reference.location)
        )
        previous = reference.number
    fragments = byline + ref_fragments
    parsed = read_fragments(fragments, tex, work, report)
    assets = FigureAssets(main.parent, source, work, report)
    filters = WordFilter(source, assets, references, report)
    ast["meta"] = filters.walk(ast["meta"], report.source)
    front = [
        styled(fragment.style, filters.walk(blocks, fragment.location))
        for fragment, blocks in zip(byline, parsed, strict=False)
    ]
    if abstract:
        blocks = filters.walk(
            abstract["c"], source.find(r"\begin{abstract}", report.source)
        )
        if abstract["t"] == "MetaInlines":
            blocks = [node("Para", blocks)]
        front.append(styled("Abstract", blocks))
    body = filters.walk(ast["blocks"], report.source)
    bibliography_blocks = []
    if ref_fragments:
        bibliography_blocks.append(
            node("Header", [1, ["references", [], []], [node("Str", "References")]])
        )
        bibliography_blocks.extend(
            styled(fragment.style, filters.walk(blocks, fragment.location))
            for fragment, blocks in zip(
                ref_fragments, parsed[len(byline) :], strict=True
            )
        )
    ast["blocks"] = front + body + bibliography_blocks
    write_docx(ast, template, work, filters, report)


def convert_tex_to_docx(
    manuscript: Path, output_dir: Path | None = None, reference_doc: Path | None = None
) -> Path:
    """Convert a local manuscript and publish a Word file, figures and reports."""
    main = manuscript.resolve()
    if not main.is_file() or main.suffix.lower() != ".tex":
        raise ConversionError("The manuscript must be an existing .tex file.")
    output = (
        output_dir.resolve()
        if output_dir is not None
        else main.with_name(main.stem + "_prlconv")
    )
    if reference_doc is not None:
        template = reference_doc.resolve()
        if not template.is_file():
            raise ConversionError(
                "The reference document must be an existing .docx file."
            )
    else:
        default = Path.cwd() / "templates" / "PhysRev-template.docx"
        template = default if default.is_file() else None
    report = ConversionReport(Location(main.name))
    if template is None:
        report.warn(
            "template-fallback",
            "APS Word template missing. Used the built-in reference.",
        )

    work = output / ".prlconv-work"
    try:
        output.mkdir(parents=True, exist_ok=True)
        work.mkdir()
    except OSError as error:
        raise ConversionError(
            f"Could not reserve the output directory {output}: {error}"
        ) from error
    try:
        if any(path != work for path in output.iterdir()):
            raise ConversionError(f"Use a new or empty output directory: {output}")
        try:
            _convert(main, template, work, report)
        except (
            ConversionError,
            OSError,
            ValueError,
            BadZipFile,
            PackageNotFoundError,
        ) as error:
            report.warn("conversion-failed", str(error))
            report.write(output, success=False)
            raise ConversionError(f"{error} See {output / 'report.md'}.") from error
        report.write(work, success=True)
        for name in ("figures", "report.md", "report.json", "paper.docx"):
            (work / name).rename(output / name)
    finally:
        shutil.rmtree(work)
    return output
