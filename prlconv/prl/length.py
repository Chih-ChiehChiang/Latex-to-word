"""Calculate PRL word equivalents from classified manuscript elements."""

import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from importlib.resources import files
from math import fsum, isfinite
from pathlib import Path


@dataclass(frozen=True)
class LengthRules:
    """Coefficients and limits loaded from the PRL rules file."""

    letter_word_limit: int
    end_matter_page_limit: int
    single_column_math_words_per_row: int
    double_column_math_words_per_row: int
    single_column_figure_numerator: float
    single_column_figure_offset: float
    double_column_figure_numerator: float
    double_column_figure_aspect_scale: float
    double_column_figure_offset: float
    single_column_table_base: float
    single_column_table_words_per_line: float
    double_column_table_base: float
    double_column_table_words_per_line: float
    inline_math_words_per_expression: int
    end_matter_words_per_page: float
    abstract_word_limit: int | None = None

    def __post_init__(self) -> None:
        if (
            self.double_column_figure_aspect_scale <= 0
            or self.end_matter_words_per_page <= 0
        ):
            raise ValueError(
                "Figure aspect scale and End Matter words per page must be positive."
            )


def load_rules(path: Path | None = None) -> LengthRules:
    """Load the bundled rules or a complete replacement TOML file."""
    source = path if path is not None else files(__package__).joinpath("rules.toml")
    with source.open("rb") as stream:
        return LengthRules(**tomllib.load(stream))


@dataclass(frozen=True)
class Text:
    """Body, caption or note word count, excluding inline math from `words`."""

    words: int
    inline_math: int = 0


@dataclass(frozen=True)
class DisplayMath:
    """Count all rendered equation rows, including unnumbered rows."""

    rows: int
    full_width: bool = False


@dataclass(frozen=True)
class Figure:
    """A figure's rendered width divided by its height."""

    aspect_ratio: float
    full_width: bool = False


@dataclass(frozen=True)
class Table:
    """A table's line count. Supply its caption as a separate text element."""

    lines: int
    full_width: bool = False


Element = Text | DisplayMath | Figure | Table


@dataclass(frozen=True)
class LengthEntry:
    """The word equivalent of one element, in manuscript order."""

    element: Element
    words: float


@dataclass(frozen=True)
class LengthResult:
    """Letter length and a separate estimate for End Matter."""

    entries: tuple[LengthEntry, ...]
    total: float
    limit: int
    end_matter_entries: tuple[LengthEntry, ...]
    end_matter_pages: float
    end_matter_page_limit: int

    @property
    def margin(self) -> float:
        """Words remaining, with negative values for over-limit manuscripts."""
        return self.limit - self.total

    @property
    def status(self) -> str:
        """Compare the unrounded word equivalent with the Letter limit."""
        return "PASS" if self.margin >= 0 else "OVER"


def word_equivalent(element: Element, rules: LengthRules) -> float:
    """Apply the configured length formula to a single manuscript element."""
    if isinstance(element, Text):
        if element.words < 0 or element.inline_math < 0:
            raise ValueError("Word and inline math counts must be nonnegative.")
        return (
            element.words + element.inline_math * rules.inline_math_words_per_expression
        )
    if isinstance(element, DisplayMath):
        if element.rows < 1:
            raise ValueError("Displayed math must have at least one row.")
        per_row = (
            rules.double_column_math_words_per_row
            if element.full_width
            else rules.single_column_math_words_per_row
        )
        return element.rows * per_row
    if isinstance(element, Figure):
        if not isfinite(element.aspect_ratio) or element.aspect_ratio <= 0:
            raise ValueError("Figure aspect ratio must be positive and finite.")
        if element.full_width:
            aspect = rules.double_column_figure_aspect_scale * element.aspect_ratio
            return (
                rules.double_column_figure_numerator / aspect
                + rules.double_column_figure_offset
            )
        return (
            rules.single_column_figure_numerator / element.aspect_ratio
            + rules.single_column_figure_offset
        )
    if element.lines < 1:
        raise ValueError("A table must have at least one line.")
    if element.full_width:
        return (
            rules.double_column_table_base
            + rules.double_column_table_words_per_line * element.lines
        )
    return (
        rules.single_column_table_base
        + rules.single_column_table_words_per_line * element.lines
    )


def calculate_length(
    elements: Iterable[Element],
    *,
    end_matter: Iterable[Element] = (),
    rules: LengthRules | None = None,
) -> LengthResult:
    """Estimate length from countable content. Pass End Matter separately.

    Supply body text, captions, and footnotes or endnotes as `Text`. Omit
    front matter, references, byline notes and acknowledgments from `elements`.
    """
    if rules is None:
        rules = load_rules()
    entries = tuple(
        LengthEntry(element, word_equivalent(element, rules)) for element in elements
    )
    end_entries = tuple(
        LengthEntry(element, word_equivalent(element, rules)) for element in end_matter
    )
    return LengthResult(
        entries=entries,
        total=fsum(entry.words for entry in entries),
        limit=rules.letter_word_limit,
        end_matter_entries=end_entries,
        end_matter_pages=fsum(entry.words for entry in end_entries)
        / rules.end_matter_words_per_page,
        end_matter_page_limit=rules.end_matter_page_limit,
    )
