"""Command-line entry point."""

import typer

from prlconv.doctor import check_environment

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
