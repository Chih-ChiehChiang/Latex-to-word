# SPEC.md: prl-convert

A local, offline tool that converts physics manuscripts between LaTeX, Word (.docx) and PDF, targeting Physical Review Letters (PRL). Read this whole file before starting any milestone.

## 1. Scope

Target machine: MacBook Pro M1, 16 GB RAM, macOS. Everything runs locally.

Conversion directions, in priority order:

1. **TeX → DOCX (PRL Word layout).** Primary path, highest fidelity.
2. **DOCX → TeX (REVTeX 4.2, `prl` option).** Output must compile with `latexmk`.
3. **PRL check.** Length report and structure checks on any `.tex` or `.docx`.
4. **Round-trip merge (optional, M5).** Edits made in Word (including tracked changes) to a DOCX produced by direction 1 are applied back onto the original `.tex` files instead of regenerating them.
5. **PDF import (optional, M6).** Best-effort PDF → TeX/DOCX using a local layout/OCR model. Output is a draft that needs human review.

Input TeX may use any common class, not only REVTeX: `revtex4-1`, `revtex4-2`, `article`, Science and Nature author templates, `elsarticle`, `authblk`. A key use case is retargeting a manuscript written for another journal into PRL format.

Non-goals: reproducing the typeset journal PDF pixel for pixel in Word; converting MathType/Equation Editor 3.0 OLE equations (detect and flag them only); any network service; shortening text (the tool reports length, the author cuts).

## 2. Hard constraints

- **Offline at runtime.** No HTTP calls, telemetry, cloud OCR (no Mathpix), or LLM/API calls anywhere in `prlconv/`. Add a test that blocks `socket.socket.connect` and runs every converter on fixtures.
- **Inputs are read-only.** Write only to the output directory (default `<input-stem>_prlconv/`).
- **Deterministic.** Same input, same output (timestamps excepted).
- **Every lossy step is reported.** Each run writes `report.md` and `report.json` listing every warning with its source location (file:line for TeX, paragraph index and a text snippet for DOCX).
- **Never compile with shell escape.** `latexmk -pdf -interaction=nonstopmode -halt-on-error`, in a temp dir.
- **Stack.** Python 3.11+, managed with `uv`. External tools: pandoc ≥ 3.10, TeX Live/MacTeX with `revtex4-2` (4.2f), `latexmk`, `latexpand`. `prlconv doctor` checks all of them and prints install hints (Homebrew: `brew install pandoc`, `brew install --cask mactex-no-gui`).
- **Optional heavy dependencies** (PDF import) live behind an extra: `uv pip install -e ".[pdf]"`. The core must work without them.
- **APS Word template.** The user downloads the Physical Review Word template from the APS PRL author page and places it at `templates/PhysRev-template.docx`. Do not commit it, do not download it in code. If missing, fall back to a built-in reference.docx and warn.

## 3. Architecture

Pandoc is the conversion engine; Python filters (panflute) and direct OOXML/aux parsing fill the gaps Pandoc cannot cover.

```
prlconv/
  cli.py          # Typer: tex2docx, docx2tex, check, merge, pdf2tex, pdf2docx, doctor
  model.py        # Manuscript model: FrontMatter, body (Pandoc AST JSON), References,
                  #   Floats, Acknowledgments, EndMatter, SupplementalRefs, Warnings
  tex_in/         # flatten, compile, .aux/.bbl parsing, macro expansion, front-matter extraction
  docx_out/       # pandoc writer, reference.docx builder, python-docx post-processing
  docx_in/        # OOXML inspection (fields, OLE objects, tracked changes, comments, styles) + pandoc reader
  tex_out/        # REVTeX emitter (Jinja2 template), bibliography writer, compile check
  prl/            # rules.toml, length calculator, structure checks
  merge/          # anchors, sidecar map, patcher (M5)
  pdf_in/         # adapter interface + Marker adapter (M6)
  report.py
templates/        # revtex_prl.tex.j2, built-in reference.docx (APS template NOT committed)
tests/
fixtures/         # public test documents only (see section 9)
```

## 4. TeX → DOCX

1. **Flatten.** Run `latexpand` on the main file. Keep a source map from flattened line to original file:line.
2. **Compile once** with latexmk to obtain `.aux` and `.bbl`. On failure continue in degraded mode (unresolved numbers shown as `[?label]`) and warn.
3. **Resolve numbering from `.aux`.** Build label → number maps for equations, figures, tables, sections and appendices. Replace `\ref`, `\eqref`, `\autoref`, `\cref` with the resolved text ("Fig. 2", "Eq. (3)" as written in the source; only the number is substituted).
4. **References from `.bbl`.** Parse apsrev4-2 (or any natbib/numeric) `.bbl` output into an ordered list and convert each `\bibitem` body to Pandoc inlines. Render citations as PRL bracketed numbers, compress ranges (`[3–5]`), handle `\onlinecite` and REVTeX 4.2 combined citations (`\cite{a,*b}`) without crashing. Footnotes that REVTeX moves into the reference list stay there.
5. **Front matter.** Extract title, authors, affiliations (REVTeX `\affiliation`, authblk `\affil`, Science/Nature patterns), `\email`, `\thanks`, collaboration, abstract. Emit with template styles. Support superscript-number affiliations.
6. **Macros.** Expand user `\newcommand`, `\renewcommand`, `\def`, `\DeclareMathOperator` in text and math before Pandoc. Cover packages common in condensed matter papers: amsmath, amssymb, bm, siunitx (`\SI`, `\si`, `\qty`, `\unit`, `\num`, `\ang`), physics (`\ket`, `\bra`, `\abs`, `\order`), textcomp, upgreek. Unknown commands: keep their arguments as text and warn.
7. **Math as native Word equations (OMML)** so co-authors can edit them. Numbered display equations show a right-aligned "(n)": use a borderless two-cell table or Word's native equation numbering, whichever survives a round trip through Word for Mac; document the choice. Multi-line environments (`align`, `eqnarray`, `gather`, `split`) become equation arrays with one number per numbered row.
8. **Figures.** Convert PDF/EPS figures to PNG at 600 dpi (PyMuPDF or pdftoppm), crop whitespace, size by `\includegraphics` width. Record single column (`figure`) or double column (`figure*`) and the aspect ratio for the length check. Subfigures become one combined image or consecutive images with (a), (b) labels; warn.
9. **APS caption style.** "FIG. 1." for figures, "TABLE I." (Roman numerals) for tables.
10. **Sections in order:** front matter, body, acknowledgments, references, End Matter (PRL places End Matter after the references), Supplemental Material citations preserved as text.
11. **Layout options.** `--layout preprint` (single column, default) or `--layout twocolumn` (Word section with two columns after the front matter, `figure*` in full-width sections; approximate and warn).
12. **Output.** `paper.docx`, `figures/`, `report.md`, `report.json`, plus the PRL check of the result.

## 5. DOCX → TeX

1. **Inspect OOXML before Pandoc** (lxml on `word/document.xml`) and classify content:
   - Equations: OMML (`m:oMath`, `m:oMathPara`) is supported. OLE equations (ProgID `Equation.DSMT*` for MathType, `Equation.3`) are not: insert `\fbox{MATHTYPE EQUATION n: retype}` as a placeholder, export the preview image to `unconverted/`, and tell the user in the report that MathType's own "Convert Equations" to Office Math fixes this before conversion. Equations pasted as images: same treatment.
   - Citations: Zotero (`ADDIN ZOTERO_ITEM CSL_CITATION {json}`) and Mendeley (`ADDIN CSL_CITATION {json}`) fields carry CSL-JSON; collect items, write `refs.bib` via `pandoc -f csljson -t bibtex`, emit `\cite{}` keys. EndNote (`ADDIN EN.CITE`) records: parse the XML when present, else fall back. Plain-text citations ("[1,2]", "[3–5]", superscripts) map to the numbered reference list; emit `thebibliography` with `\bibitem{refN}` holding the formatted text. Never invent BibTeX fields that are not in the document.
   - Cross references: `REF`/`SEQ` fields and bookmarks become `\label`/`\ref`. Plain text "Fig. 2"/"Eq. (3)" stays text unless the mapping is unambiguous; then convert and log it.
   - Tracked changes: `--track-changes accept|reject|markup` (default `accept`). `markup` uses the `changes` package. Comments become `% COMMENT [author]: text` lines.
   - Styles: map APS template style names (title, author, affiliation, abstract, headings, caption, acknowledgment, reference) to structure. Fallback heuristics (first centered bold paragraph is the title, etc.) must warn.
2. **Pandoc** `-f docx+styles` to AST, then filters.
3. **Emit REVTeX** from a Jinja2 template: `\documentclass[aps,prl,reprint,amsmath,amssymb,superscriptaddress]{revtex4-2}` (`--preprint` switches to `preprint`). Display equations: one row → `equation`, several → `align`; labels `eq:1`, `eq:2`… Figures: extract media; wider than a column → `figure*`; `\includegraphics[width=\columnwidth]`. EMF/WMF media need conversion (warn if no converter installed). Tables → `table` + `tabular`, warn on merged cells. Acknowledgments in the `acknowledgments` environment. End Matter after the bibliography.
4. **Normalize text.** Escape `% & # _ $ { }`, curly quotes → ``` `` '' ```, number ranges → `--`, non-breaking space → `~`, common Unicode (µ, Å, °, ±, ×, Greek letters, superscript digits) → LaTeX commands that compile with pdflatex.
5. **Compile check** with latexmk; parse the log for errors, undefined references/citations and overfull boxes; add to the report.
6. **Output.** `main.tex`, `refs.bib` (if any), `figures/`, `unconverted/`, report, and `--zip` for an Overleaf-ready archive.

## 6. PRL check (`prlconv check <file>`)

All numbers live in `prl/rules.toml`, editable, with a comment giving the APS source page and the date checked (December 2026). Current values:

- Letter limit: 3750 words. Total = text + displayed math + figures + tables.
- Text counted: body text, figure and table captions, footnotes/endnotes. Excluded: title, author and affiliation list, abstract, dates, keywords, references, byline footnotes, acknowledgments. Each inline math expression counts as one word (a convention of this tool, not an APS rule; keep it configurable).
- End Matter: up to two pages after the references, not counted toward the limit. Report it separately with an estimated page count.
- Displayed math: 16 words per row for single-column equations, 32 per row for two-column (full-width) equations.
- Figures, aspect = width/height: single column `150/aspect + 20`; double column `300/(0.5*aspect) + 40`.
- Tables: single column `13 + 6.5 * lines`; double column `26 + 13 * lines`.
- Structure checks: abstract present without citations or displayed equations; references numbered in order of first citation; references and endnotes in one list; if any reference includes an article title, all must; Supplemental Material cited as "See Supplemental Material at [URL will be inserted by publisher] for …" and every reference cited in the supplement also appears in the main list (warn only; the supplement may be absent); acknowledgments before references; End Matter after references.
- Abstract length: configurable threshold, disabled by default (the PRL author page states no number). The user sets it from the current APS style guide.
- Aspect ratio sources: TeX from figure file size and `\includegraphics` width; DOCX from `wp:extent` (cx, cy). Display math rows: TeX from row separators in multi-line environments; DOCX from `m:eqArr` rows.
- Output: a table of every element and its word equivalent, total, margin to 3750, PASS/OVER, and a note that APS staff make their own count.

## 7. Round-trip merge (M5, optional)

Use case: draft in LaTeX/Overleaf, send DOCX to a co-author who edits in Word with tracked changes, pull the edits back into the original `.tex` without losing macros, comments, labels or figure options.

- `tex2docx --anchors` wraps each source paragraph in a hidden Word bookmark whose name encodes a short ID; `paper.map.json` maps ID → original file, line span and the generated plain text.
- `prlconv merge original_dir edited.docx` diffs each anchored paragraph at word level against the generated text, translates insertions and deletions into edits of the original TeX paragraph, leaves commands intact, and never auto-applies changes inside math (list them for manual editing).
- Writes a patched copy (never overwrites originals), runs `latexdiff` between old and new main files, and reports unapplied edits.
- Acceptance: a fixture with 20 scripted tracked-change edits made with python-docx; at least 19 applied automatically, the rest listed with location.

## 8. PDF import (M6, optional extra)

- If a `.tex` source sits next to the PDF, stop and tell the user to convert the TeX instead.
- Define a `LayoutExtractor` interface. First adapter: Marker (`marker-pdf`), run locally on CPU/MPS. Marker's code and model weights carry their own licenses; keep it an optional dependency, never vendored. A MinerU adapter can be added later behind the same interface.
- Map extracted blocks into the manuscript model: title/author heuristics, two-column reading order, running headers and page numbers removed, captions detected by "FIG. n"/"TABLE N", reference list split into items.
- Every OCR'd equation is marked "verify" in the report; per-page confidence is reported.
- Models download once at install time with explicit user consent; conversion itself stays offline.

## 9. Testing

Fixtures are public documents only. Never commit unpublished manuscripts; `.gitignore` excludes `private/` and any `.tex`, `.docx`, `.pdf` outside `fixtures/`.

- REVTeX samples (`apssamp.tex`, `apstemplate.tex`) from the TeX Live REVTeX docs: `find "$(kpsewhich -var-value TEXMFDIST)/doc/latex/revtex" -name 'aps*.tex'`, or the zip on the APS REVTeX page.
- 3 to 5 public arXiv REVTeX sources the user places in `fixtures/arxiv/` (the user downloads them; code does not).
- Synthetic DOCX built in tests with python-docx: OMML equations, a Zotero field citation, tracked changes, a comment, an OLE-object stand-in for MathType, a table with merged cells.

Required tests:

- tex2docx: file opens with python-docx; OMML equation count equals TeX display equation count; citation numbers follow `.bbl` order; figure and table counts match; captions start "FIG. n." / "TABLE I.".
- docx2tex: output compiles (skip with a clear reason if TeX is not installed); no undefined references or citations.
- Round trip tex → docx → tex: compiles; normalized text similarity ≥ 0.98; per-equation math token similarity ≥ 0.95; same counts of floats and references.
- Length calculator: unit tests with hand-computed examples for each formula.
- Offline test (section 2).
- `uv run pytest -q` and `uv run ruff check .` pass on every milestone.

## 10. Milestones

Stop after each milestone: run tests, summarize what works, list known gaps, wait for the user.

- **M0** Scaffold, `doctor`, fixtures layout, `rules.toml`, length calculator with unit tests.
- **M1** tex2docx MVP: front matter, body text, math as OMML, citations from `.bbl`, figures, APS captions.
- **M2** tex2docx polish: equation numbering, cross-references, tables, End Matter, two-column option; `check` on `.tex`.
- **M3** docx2tex MVP: styles, OMML math, figures, plain-text references → `thebibliography`, compile check; `check` on `.docx`.
- **M4** docx2tex: Zotero/Mendeley/EndNote fields, tracked changes, comments, MathType detection, Unicode normalization.
- **M5** Round-trip merge (only if the user confirms it fits their workflow).
- **M6** PDF import (optional extra).
- **M7** Interface: ask the user to choose between a macOS Quick Action/Shortcut calling the CLI, a PySide6 window, or a localhost-only web page (bind 127.0.0.1). Default suggestion: Quick Action plus CLI.
