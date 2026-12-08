"""Command-line entry point."""

from pathlib import Path
from typing import Annotated

import typer

from prlconv.doctor import check_environment
from prlconv.tex2docx import convert_tex_to_docx
from prlconv.tex_in.source import ConversionError

app = typer.Typer(help="Offline manuscript tools for Physical Review Letters.")


@app.callback()
def main() -> None:
    """Run a prlconv command."""


@app.command()
def doctor() -> None:
    """Check the local Pandoc and TeX toolchain."""
    checks = check_environment()
    for check in checks:
        status = "FAIL" if check.hint else "OK"
        typer.echo(f"[{status}] {check.name}  {check.detail}")
        if check.hint:
            typer.echo(f"       {check.hint}")
    if any(check.hint for check in checks):
        raise typer.Exit(1)


@app.command()
def tex2docx(
    manuscript: Annotated[Path, typer.Argument(help="Main LaTeX source file.")],
    output_dir: Annotated[
        Path | None,
        typer.Option("--output-dir", "-o", help="New or empty output directory."),
    ] = None,
    reference_doc: Annotated[
        Path | None, typer.Option("--reference-doc", help="Local APS Word template.")
    ] = None,
) -> None:
    """Convert a LaTeX manuscript to single-column Word."""
    try:
        output = convert_tex_to_docx(manuscript, output_dir, reference_doc)
    except ConversionError as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(1) from error
    typer.echo(f"Wrote {output / 'paper.docx'}")
    typer.echo(f"Conversion reports in {output}")
