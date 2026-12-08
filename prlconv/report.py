"""Source-located TeX conversion reports."""

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Location:
    """A file and one-based source line."""

    file: str
    line: int = 1


@dataclass(frozen=True)
class Warning:
    """One issue to review in the converted manuscript."""

    code: str
    message: str
    location: Location


@dataclass(frozen=True)
class FigureRecord:
    """Output dimensions and the original figure's column span."""

    path: str
    aspect_ratio: float
    full_width: bool
    location: Location


@dataclass
class ConversionReport:
    """Collect and write conversion diagnostics in both supported formats."""

    source: Location
    warnings: list[Warning] = field(default_factory=list)
    figures: list[FigureRecord] = field(default_factory=list)

    def warn(self, code: str, message: str, location: Location | None = None) -> None:
        """Record a warning with the most specific available location."""
        warning = Warning(code, message, location or self.source)
        if warning not in self.warnings:
            self.warnings.append(warning)

    def write(self, output: Path, *, success: bool) -> None:
        """Write Markdown and JSON reports for the completed attempt."""
        data = {"success": success, **asdict(self)}
        (output / "report.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        lines = [
            "# TeX to Word conversion",
            "",
            "Completed." if success else "Conversion failed.",
            "",
        ]
        if self.warnings:
            lines += ["## Warnings", ""]
            for warning in self.warnings:
                location = warning.location
                lines.append(
                    f"- **{warning.code}** ({location.file}:{location.line}) "
                    + " ".join(warning.message.splitlines())
                )
        else:
            lines.append("No conversion warnings.")
        if self.figures:
            lines += ["", "## Figures", ""]
            for figure in self.figures:
                span = "full width" if figure.full_width else "single column"
                lines.append(
                    f"- {figure.path} ({span}, aspect ratio {figure.aspect_ratio:.3f})"
                )
        (output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
