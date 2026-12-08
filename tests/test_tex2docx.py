import json
import shutil
import socket
from pathlib import Path

import pymupdf
import pytest
from docx import Document
from typer.testing import CliRunner

from prlconv.cli import app
from prlconv.tex2docx import convert_tex_to_docx
from prlconv.tex_in.source import ConversionError

FIXTURE = Path(__file__).parents[1] / "fixtures" / "revtex" / "m1"
requires_pandoc = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("pandoc", "latexpand")),
    reason="M1 Word integration requires Pandoc and latexpand",
)


def _require_revtex() -> None:
    from subprocess import run

    if not all(
        shutil.which(tool) for tool in ("latexmk", "pdflatex", "kpsewhich", "bibtex")
    ):
        pytest.skip("BibTeX integration requires the TeX toolchain")
    if run(["kpsewhich", "revtex4-2.cls"], capture_output=True, check=False).returncode:
        pytest.skip("BibTeX integration requires REVTeX")


@pytest.fixture
def manuscript(tmp_path: Path) -> Path:
    target = tmp_path / "synthetic"
    shutil.copytree(FIXTURE, target)
    with pymupdf.open() as document:
        page = document.new_page(width=288, height=216)
        page.draw_rect(
            pymupdf.Rect(66, 60, 216, 135), color=(0.05, 0.1, 0.3), fill=(0.7, 0.85, 1)
        )
        page.insert_text((84, 101), "Synthetic Figure", fontsize=13)
        document.save(target / "plot.pdf")
    return target / "main.tex"


@requires_pandoc
def test_revtex_conversion_works_offline(
    manuscript: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _require_revtex()

    def block_connect(*args: object) -> None:
        pytest.fail("The converter attempted a network connection.")

    monkeypatch.setattr(socket.socket, "connect", block_connect)
    original = {
        path: path.read_bytes()
        for path in manuscript.parent.rglob("*")
        if path.is_file()
    }
    result = CliRunner().invoke(app, ["tex2docx", str(manuscript)])
    assert result.exit_code == 0, result.output
    output = manuscript.parent / "main_prlconv"
    document = Document(output / "paper.docx")
    paragraphs = [paragraph.text for paragraph in document.paragraphs]
    assert paragraphs[0] == "A Synthetic PRL Manuscript"
    assert "Alice Example1, Bao Example2" in paragraphs
    assert "1 First Laboratory" in paragraphs
    assert "2 Second Laboratory" in paragraphs
    assert "Email: alice_example@example.org" in paragraphs
    assert "A short abstract with emphasis." in paragraphs
    assert any(
        "first citation is [1], followed by [2] and [3]" in text for text in paragraphs
    )
    assert any("range [1–3] is compressed" in text for text in paragraphs)
    assert any("online citation is 2." in text for text in paragraphs)
    assert len(document.element.xpath(".//m:oMathPara/m:oMath")) == 2
    assert len(document.element.xpath(".//m:oMath")) == 3
    assert len(document.element.xpath(".//m:oMathPara/m:oMath/m:m/m:mr")) == 2
    assert "&" not in [
        item.text for item in document.element.xpath(".//m:oMathPara//m:t")
    ]
    assert len(document.inline_shapes) == 1
    assert 2 < document.inline_shapes[0].width.inches < 4
    assert "FIG. 1. A cropped figure with a citation [1]." in paragraphs
    assert paragraphs.index("Acknowledgments") < paragraphs.index("References")
    reference_lines = [
        p.text for p in document.paragraphs if p.style.name == "Bibliography"
    ]
    assert len(reference_lines) == 4
    assert reference_lines[0].startswith("[1] B.")
    assert reference_lines[1].startswith("G.")
    assert reference_lines[2].startswith("[2] A.")
    assert reference_lines[3].startswith("[3] D.")
    report = json.loads((output / "report.json").read_text())
    assert report["success"]
    assert report["figures"][0]["full_width"]
    assert report["figures"][0]["location"] == {"file": "sections/body.tex", "line": 17}
    assert report["figures"][0]["aspect_ratio"] == pytest.approx(2, abs=0.15)
    image = pymupdf.Pixmap(output / "figures" / "figure-001.png")
    assert image.xres == 600
    assert image.width < 1500
    assert {warning["code"] for warning in report["warnings"]} == {
        "template-fallback",
        "equation-numbering",
        "equation-alignment",
        "figure-rasterized",
    }
    assert "template-fallback" in (output / "report.md").read_text()
    assert all(path.read_bytes() == contents for path, contents in original.items())
    assert not list(manuscript.parent.glob("*.aux"))


@requires_pandoc
def test_degraded_conversion_preserves_placeholders_and_locations(
    tmp_path: Path,
) -> None:
    manuscript = tmp_path / "article.tex"
    manuscript.write_text(
        r"\documentclass{article}"
        "\n"
        r"\begin{document}"
        "\n"
        r"\input{body}"
        "\n"
        r"\end{document}"
        "\n",
        encoding="utf-8",
    )
    (tmp_path / "body.tex").write_text(
        "Body\n\n"
        r"Missing \cite{missing} and \eqref{eq:unknown}."
        "\n"
        r"\unsupported{keep this text}"
        "\n"
        r"\includegraphics{https://example.org/image.png}"
        "\n",
        encoding="utf-8",
    )
    output = convert_tex_to_docx(manuscript, tmp_path / "out")
    text = "\n".join(
        paragraph.text for paragraph in Document(output / "paper.docx").paragraphs
    )
    assert "[?missing]" in text
    assert "[?eq:unknown]" in text
    assert "keep this text" in text
    assert "[Figure unavailable:" in text
    report = json.loads((output / "report.json").read_text())
    warnings = {warning["code"]: warning for warning in report["warnings"]}
    assert warnings["unresolved-citation"]["location"] == {
        "file": "body.tex",
        "line": 3,
    }
    assert warnings["unresolved-cross-reference"]["location"] == {
        "file": "body.tex",
        "line": 3,
    }
    assert warnings["unsupported-tex"]["location"] == {"file": "body.tex", "line": 4}
    assert warnings["figure-unavailable"]["location"] == {"file": "body.tex", "line": 5}
    assert not list((output / "figures").iterdir())


@requires_pandoc
def test_authblk_and_math_repair_with_manual_references(tmp_path: Path) -> None:
    manuscript = tmp_path / "article.tex"
    manuscript.write_text(
        r"""
\documentclass{article}
\usepackage{authblk}
\title{An article}
\author[1,2]{Tess Example\thanks{A note}}
\affil[1]{A Lab}
\affil[2]{B Lab}
\begin{document}
\maketitle
\begin{abstract}
Summary.
\end{abstract}
Body text and $x+\unknownMath{Z}$ \cite{ref}.

\begin{thebibliography}{1}
\bibitem{ref} T. Example, \emph{A paper} (2026).
\end{thebibliography}
\end{document}
""",
        encoding="utf-8",
    )
    template = tmp_path / "template.docx"
    reference = Document()
    reference.sections[0].left_margin = 1234560
    reference.save(template)
    output = convert_tex_to_docx(manuscript, tmp_path / "out", template)
    document = Document(output / "paper.docx")
    assert document.sections[0].left_margin == 1234440
    paragraphs = [paragraph.text for paragraph in document.paragraphs]
    assert "Tess Example1,2" in paragraphs
    assert "1 A Lab" in paragraphs and "2 B Lab" in paragraphs
    assert "A note" in paragraphs
    assert "[1] T. Example, A paper (2026)." in paragraphs
    assert "Z" in [item.text for item in document.element.xpath(".//m:oMath//m:t")]
    warnings = json.loads((output / "report.json").read_text())["warnings"]
    assert any(
        warning["code"] == "math-fallback"
        and warning["location"] == {"file": "article.tex", "line": 13}
        for warning in warnings
    )
    assert all(warning["code"] != "template-fallback" for warning in warnings)


@requires_pandoc
def test_eps_and_subfigures(manuscript: Path) -> None:
    if not shutil.which("epstopdf"):
        pytest.skip("EPS conversion requires TeX Live's epstopdf")
    (manuscript.parent / "second.eps").write_text(
        "%!PS-Adobe-3.0 EPSF-3.0\n"
        "%%BoundingBox: 0 0 120 75\n"
        "newpath 10 10 moveto 110 10 lineto 110 65 lineto 10 65 lineto closepath fill\n"
        "showpage\n%%EOF\n"
    )
    manuscript.write_text(
        r"""
\documentclass{article}
\usepackage{graphicx}
\usepackage{subfig}
\begin{document}
\begin{figure}
\subfloat[First panel]{\includegraphics[width=0.4\textwidth]{plot.pdf}}
\subfloat[Second panel]{\includegraphics[width=0.4\textwidth]{second.eps}}
\caption{Two panels}
\end{figure}
\end{document}
"""
    )
    output = convert_tex_to_docx(manuscript)
    document = Document(output / "paper.docx")
    assert len(document.inline_shapes) == 2
    paragraphs = [
        "".join(run.text for run in paragraph.xpath(".//w:t"))
        for paragraph in document.element.xpath(".//w:p")
    ]
    assert "(a) First panel" in paragraphs
    assert "(b) Second panel" in paragraphs
    assert "FIG. 1. Two panels" in paragraphs
    assert (output / "figures" / "figure-002.png").is_file()
    warnings = json.loads((output / "report.json").read_text())["warnings"]
    assert any(warning["code"] == "subfigure-layout" for warning in warnings)


def test_existing_output_is_protected(tmp_path: Path) -> None:
    source = tmp_path / "main.tex"
    source.write_text("test")
    output = tmp_path / "out"
    output.mkdir()
    existing = output / "paper.docx"
    existing.write_bytes(b"existing output")
    with pytest.raises(ConversionError, match="new or empty"):
        convert_tex_to_docx(source, output)
    assert existing.read_bytes() == b"existing output"
    assert list(output.iterdir()) == [existing]
