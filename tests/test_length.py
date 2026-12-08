from pathlib import Path

import pytest

from prlconv.prl.length import (
    DisplayMath,
    Element,
    Figure,
    Table,
    Text,
    calculate_length,
    load_rules,
    word_equivalent,
)


@pytest.mark.parametrize(
    ("element", "expected"),
    [
        (Text(100, inline_math=3), 103),
        (DisplayMath(3), 48),
        (DisplayMath(3, full_width=True), 96),
        (Figure(2), 95),
        (Figure(2, full_width=True), 340),
        (Table(3), 32.5),
        (Table(3, full_width=True), 65),
    ],
)
def test_word_equivalents(element: Element, expected: float) -> None:
    assert word_equivalent(element, load_rules()) == expected


def test_totals_and_end_matter() -> None:
    result = calculate_length(
        [Text(3000, 4), Text(20), Text(10), DisplayMath(2), Figure(2), Table(3)],
        end_matter=[Text(920), DisplayMath(1)],
    )
    assert [entry.words for entry in result.entries] == [3004, 20, 10, 32, 95, 32.5]
    assert result.total == 3193.5
    assert result.margin == 556.5
    assert result.status == "PASS"
    assert [entry.words for entry in result.end_matter_entries] == [920, 16]
    assert result.end_matter_pages == pytest.approx(0.9984)
    assert result.end_matter_page_limit == 2


def test_limit_uses_unrounded_total() -> None:
    at_limit = calculate_length([Text(3750)])
    assert at_limit.margin == 0
    assert at_limit.status == "PASS"
    over_limit = calculate_length([Text(3731), Table(1)])
    assert over_limit.margin == -0.5
    assert over_limit.status == "OVER"


def test_empty_manuscript() -> None:
    result = calculate_length([])
    assert result.total == result.end_matter_pages == 0
    assert result.entries == result.end_matter_entries == ()


@pytest.mark.parametrize(
    "element",
    [Text(-1), Text(0, -1), DisplayMath(0), Figure(0), Figure(float("nan")), Table(0)],
)
def test_invalid_elements(element: Element) -> None:
    with pytest.raises(ValueError):
        word_equivalent(element, load_rules())


def test_alternative_rules(tmp_path: Path) -> None:
    default_path = Path(__file__).parents[1] / "prlconv" / "prl" / "rules.toml"
    custom_path = tmp_path / "rules.toml"
    custom_path.write_text(
        default_path.read_text(encoding="utf-8").replace(
            "inline_math_words_per_expression = 1",
            "inline_math_words_per_expression = 2",
        )
        + "\nabstract_word_limit = 200\n",
        encoding="utf-8",
    )
    assert load_rules().abstract_word_limit is None
    rules = load_rules(custom_path)
    assert rules.abstract_word_limit == 200
    assert calculate_length([Text(10, 3)], rules=rules).total == 16
