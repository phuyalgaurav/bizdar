import pytest

from bizdar.platform.exports import safe_cell


@pytest.mark.parametrize(
    "value",
    [
        "=1+1",
        "+CMD()",
        "-2+3",
        "@SUM(1)",
        " \t=HYPERLINK()",
        "\ufeff=1+1",
        "\u2003=1+1",
        "\ufeff \ufeff@SUM()",
        "line\n=cmd",
        "hello\x00world",
    ],
)
def test_untrusted_spreadsheet_formulas_and_controls_are_forced_to_text(value):
    assert safe_cell(value) == "'" + value


@pytest.mark.parametrize(
    "value", ["Synthetic business", "ordinary@example.org", 'Quoted, "name"', "12.123456", ""]
)
def test_safe_text_retains_content(value):
    assert safe_cell(value) == value
