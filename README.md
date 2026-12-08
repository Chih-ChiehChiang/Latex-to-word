# prl-convert

`prlconv` is an offline manuscript toolkit for Physical Review Letters. M0 provides
an environment diagnostic and a Python API for estimating manuscript length.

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
