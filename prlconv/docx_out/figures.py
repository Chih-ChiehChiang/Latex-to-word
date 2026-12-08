"""Prepare local figures for embedding by Pandoc."""

import re
import shutil
from pathlib import Path
from urllib.parse import unquote

import pymupdf
from docx.image.exceptions import (
    InvalidImageStreamError,
    UnexpectedEndOfFileError,
    UnrecognizedImageError,
)
from docx.image.image import Image

from prlconv.report import ConversionReport, FigureRecord, Location
from prlconv.tex_in.source import (
    ConversionError,
    Source,
    graphics_directories,
    local_file,
    run_tool,
)
from prlconv.tex_in.syntax import Command, commands

RASTER = (".png", ".jpg", ".jpeg")
VECTOR = (".pdf", ".eps")
INK = re.compile(rb"[^\xff]")
FIGURE_ENV = re.compile(r"\\(begin|end)\s*\{(figure\*?)\}")


def _ink_bounds(page: pymupdf.Page) -> pymupdf.Rect:
    probe = page.get_pixmap(dpi=150, colorspace=pymupdf.csGRAY)
    pixels = probe.samples
    left, right = probe.width, 0
    top, bottom = probe.height, 0
    for row in range(probe.height):
        scan = pixels[row * probe.stride : row * probe.stride + probe.width]
        first = INK.search(scan)
        if first:
            last = INK.search(scan[::-1])
            left = min(left, first.start())
            right = max(right, probe.width - last.start())
            top, bottom = min(top, row), row + 1
    if right <= left:
        return page.rect
    scale = 72 / 150
    return page.rect & pymupdf.Rect(
        (left - 4) * scale, (top - 4) * scale, (right + 4) * scale, (bottom + 4) * scale
    )


def _rasterize(
    source: Path,
    destination: Path,
    scratch: Path,
    report: ConversionReport,
    location: Location,
) -> float:
    pdf = source
    if source.suffix.lower() == ".eps":
        eps = scratch / destination.with_suffix(".eps").name
        pdf = eps.with_suffix(".pdf")
        shutil.copyfile(source, eps)
        result = run_tool(["epstopdf", "--outfile=" + pdf.name, eps.name], scratch)
        if result.returncode:
            raise ConversionError(result.stderr.strip() or "epstopdf failed.")
    try:
        with pymupdf.open(pdf) as document:
            if len(document) == 0:
                raise ConversionError("The figure has no pages.")
            if len(document) > 1:
                report.warn(
                    "multipage-figure",
                    "Embedded the first page of a multipage figure.",
                    location,
                )
            page = document[0]
            clip = _ink_bounds(page)
            image = page.get_pixmap(dpi=600, colorspace=pymupdf.csRGB, clip=clip)
            image.save(destination)
            return image.width / image.height
    except (RuntimeError, ValueError) as error:
        raise ConversionError(f"Could not rasterize the figure: {error}") from error


class FigureAssets:
    """Resolve TeX figures and give the DOCX writer only prepared local paths."""

    def __init__(
        self, root: Path, source: Source, scratch: Path, report: ConversionReport
    ) -> None:
        self.root = root
        self.source = source
        self.scratch = scratch
        self.report = report
        self.output = scratch / "figures"
        self.output.mkdir()
        self.graphics = list(
            commands(source.text, {"includegraphics": 1, "includegraphics*": 1})
        )
        self.graphic_dirs = graphics_directories(source, root)

    def _graphics_command(self, name: str) -> Command | None:
        for index, command in enumerate(self.graphics):
            if command.args[0].strip().strip('"') == name:
                return self.graphics.pop(index)
        return None

    def embed(self, name: str, location: Location) -> str | None:
        """Prepare the requested image and return its path relative to scratch."""
        name = unquote(name)
        command = self._graphics_command(name)
        offset = command.start if command else 0
        if command:
            location = self.source.at(offset)
            for option in command.options:
                if re.search(
                    r"\b(?:trim|viewport|angle|clip|page|scale|keepaspectratio)(?:\s*=|\s*,|\s*$)",
                    option,
                ):
                    self.report.warn(
                        "graphic-options",
                        "Check figure transformations in includegraphics options.",
                        location,
                    )
        environments = list(FIGURE_ENV.finditer(self.source.text, 0, offset))
        full_width = bool(
            environments and environments[-1].groups() == ("begin", "figure*")
        )
        parent = self.root / Path(location.file).parent
        source = local_file(
            name, self.root, [self.root, parent, *self.graphic_dirs], RASTER + VECTOR
        )
        if source is None or source.suffix.lower() not in RASTER + VECTOR:
            self.report.warn(
                "figure-unavailable",
                f"Image missing or unsupported: {name!r}.",
                location,
            )
            return None
        extension = source.suffix.lower()
        vector = extension in VECTOR
        stem = f"figure-{len(self.report.figures) + 1:03d}"
        target = self.output / (stem + (".png" if vector else extension))
        try:
            if vector:
                ratio = _rasterize(source, target, self.scratch, self.report, location)
            else:
                image = Image.from_file(str(source))
                if not image.px_height or not image.px_width:
                    raise ConversionError("The image has an invalid size.")
                ratio = image.px_width / image.px_height
                shutil.copyfile(source, target)
        except (
            ConversionError,
            OSError,
            UnrecognizedImageError,
            InvalidImageStreamError,
            UnexpectedEndOfFileError,
        ) as error:
            target.unlink(missing_ok=True)
            self.report.warn(
                "figure-unavailable", f"Could not embed {name!r}: {error}", location
            )
            return None
        relative = target.relative_to(self.scratch).as_posix()
        self.report.figures.append(FigureRecord(relative, ratio, full_width, location))
        if vector:
            self.report.warn(
                "figure-rasterized",
                f"Converted {name!r} from vector artwork to 600 dpi PNG.",
                location,
            )
        return relative
