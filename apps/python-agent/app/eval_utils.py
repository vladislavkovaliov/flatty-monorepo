import re

_NUMBER_RE = re.compile(
    r"(?<![\d.,])(?:\d{1,3}(?:[\s\u00a0]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)(?![\d.,])"
)


def extract_number(text: str) -> float | None:
    """Extract the largest non-year number from an answer.

    Handles ``130,00``, ``130.0`` and thousands separated by spaces/nbsp.
    Four-digit integers in the 1900..2100 range are treated as years and
    ignored, so "в январе 2099 потрачено 130.00 BYN" yields 130.0.
    """
    values: list[float] = []

    for raw in _NUMBER_RE.findall(text):
        cleaned = (
            raw.replace("\u00a0", "")
            .replace(" ", "")
            .replace(",", ".")
            .rstrip(".")
        )
        try:
            value = float(cleaned)
        except ValueError:
            continue

        if 1900 <= value <= 2100 and value.is_integer():
            continue

        values.append(value)

    return max(values) if values else None
