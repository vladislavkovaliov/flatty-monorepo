import pytest

from app.eval_utils import extract_number


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("130 рублей", 130.0),
        ("130,00 BYN", 130.0),
        ("130.0", 130.0),
        ("1 234,50 BYN", 1234.5),
        ("1\u00a0234.50 BYN", 1234.5),
        ("В январе 2099 вы потратили 130.00 BYN.", 130.0),
        ("Средний расход 65 BYN, трат: 2.", 65.0),
        ("Нет данных за этот месяц.", None),
    ],
)
def test_extract_number(text: str, expected: float | None) -> None:
    assert extract_number(text) == expected
