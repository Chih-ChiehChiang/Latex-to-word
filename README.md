# prl-convert

`prlconv` is an offline manuscript toolkit for Physical Review Letters. It provides
LaTeX-to-Word conversion, an environment diagnostic, and a Python API for length estimates.

## Setup

Install Python 3.11 or newer and `uv`, then run `uv sync` from this directory.
For the conversion toolchain on macOS, install Pandoc 3.10 or newer and a TeX Live
distribution with REVTeX 4.2f, `latexmk`, and `latexpand`.

```sh
brew install pandoc
brew install --cask mactex-no-gui
```

## Usage

Run `uv run prlconv doctor` to check Pandoc, `pdflatex`, `latexmk`, `latexpand`, and
the installed REVTeX class. The command reports all checks and exits with status 1
if a required tool is unavailable or below the minimum version.

### LaTeX to Word

```sh
uv run prlconv tex2docx path/to/main.tex
uv run prlconv tex2docx path/to/main.tex --output-dir word-draft
uv run prlconv tex2docx path/to/main.tex --reference-doc templates/PhysRev-template.docx
```

The default output directory is `<input-stem>_prlconv/` beside the main source.
Use `--output-dir` (or `-o`) to choose a new or empty directory. The output includes
`paper.docx`, `figures/`, and `report.md` and `report.json` with source-located warnings.
From the checkout, the CLI looks for `templates/PhysRev-template.docx`. It uses its
built-in reference document when the APS file is absent.

The converter creates a single-column Word manuscript with editable math, formatted
bylines, numeric BibTeX citations, and `FIG. n.` captions. It resolves static includes
and figure paths within the main source directory. PDF and EPS figures become cropped
600 dpi PNGs. EPS conversion uses TeX Live's `epstopdf`, which requires Ghostscript.

Review the report before sharing the draft. Multiline equation rows remain editable,
with simplified alignment. Equation numbering, cross-reference resolution, PRL table
formatting, End Matter placement, two-column layout, and the manuscript `check` command
are M2 work. The converter uses `[?key]` when a citation or cross-reference is unresolved.

### Length calculator

The M0 calculator accepts counts and dimensions supplied by the caller. Include
body text, captions, and footnotes or endnotes. Supply word counts without inline
math, then pass the number of inline expressions separately. Pass End Matter via
`end_matter` for its separate rough page estimate.

```python
from prlconv.prl.length import DisplayMath, Figure, Text, calculate_length

result = calculate_length(
    [Text(words=1200, inline_math=8), DisplayMath(rows=2), Figure(aspect_ratio=1.5)],
    end_matter=[Text(words=450)],
)
print(result.total, result.margin, result.status)  # 1360.0 2390.0 PASS
```

`prlconv/prl/rules.toml` contains the defaults. Use `load_rules(path)` and pass the
loaded rules to `calculate_length` to use a separate rules file. APS staff make
their own length count. See the [APS length guide](https://journals.aps.org/authors/length-guide)
and [PRL author instructions](https://journals.aps.org/prl/authors).

## Development

```sh
uv run pytest -q
uv run ruff check .
```

See `fixtures/README.md` for public test data and `SPEC.md` for the milestone scope.
