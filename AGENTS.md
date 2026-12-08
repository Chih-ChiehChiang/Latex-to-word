# AGENTS.md: prl-convert

Local, offline converter between LaTeX, Word and PDF for Physical Review Letters manuscripts. The full specification is in `SPEC.md`; read it before any task.

## How to work here

- Work one milestone at a time (SPEC.md section 10). Before coding a milestone, post a short plan: files, functions, tests. After it, run the checks below, summarize what works, list known gaps, and stop.
- Ask before adding a dependency that SPEC.md does not name, and say why it is needed.
- If an APS rule is unclear, do not guess. Read `prl/rules.toml`; if the value is missing, leave a `TODO(aps-rule)` and tell me.
- Prefer Pandoc plus Python filters. Parse OOXML, `.aux` and `.bbl` directly only where SPEC.md says to.

## Commands

- Setup: `uv sync`
- Tests: `uv run pytest -q`
- Lint: `uv run ruff check .`
- Environment check: `uv run prlconv doctor`

## Rules

- No network access in runtime code under `prlconv/`: no HTTP, telemetry, cloud OCR or LLM calls. The offline test must keep passing.
- Never modify input files. Write only into the output directory.
- Never compile LaTeX with shell escape.
- Never commit real manuscripts. Only files in `fixtures/` are test data; `private/` is git-ignored and must not be read.
- Do not commit or download the APS Word template; the user places it in `templates/`.
- Every lossy conversion step adds a warning with a source location to the report.
- Type hints on public functions; small, testable functions; no silent `except:`.

## Definition of done

- New behavior has a test; `pytest` and `ruff` pass.
- `report.md` covers any new warning type.
- `README.md` usage section updated for new CLI options.
