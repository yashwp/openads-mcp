"""Small text formats for settings: currency rates ("GBP=1.302,AUD=0.6634"), break-even ACoS per book, dashboard book names."""

import re
from decimal import Decimal, InvalidOperation

_CURRENCY = re.compile(r"^[A-Za-z]{3}$")
_BOOK = re.compile(r"^[A-Za-z0-9]+(-[A-Za-z]{2})?$")


def _pairs(text: str) -> list[tuple[str, Decimal]]:
    out = []
    for part in (text or "").split(","):
        if not part.strip():
            continue
        key, sep, value = part.partition("=")
        if not sep:
            raise ValueError(f"'{part.strip()}' needs the form NAME=number")
        try:
            number = Decimal(value.strip())
        except InvalidOperation:
            raise ValueError(f"'{part.strip()}': '{value.strip()}' is not a number") from None
        if not number.is_finite() or number <= 0:
            raise ValueError(f"'{part.strip()}': the number must be above 0")
        out.append((key.strip(), number))
    return out


def parse_rates(text: str) -> dict[str, Decimal]:
    """Dollars per one unit of each currency: "GBP=1.302,AUD=0.6634" -> {"GBP": 1.302, "AUD": 0.6634}."""
    rates = {}
    for key, number in _pairs(text):
        if not _CURRENCY.match(key):
            raise ValueError(f"'{key}' is not a 3-letter currency code")
        rates[key.upper()] = number
    return rates


def parse_break_even(text: str) -> dict[str, Decimal]:
    """Break-even ACoS per book, as fractions: "Tonsil-US=0.34,Knee=0.40".

    The key is the book name used at the start of the campaign name, optionally followed by a
    country code to differ by market. "BrokenArm-UK" beats "BrokenArm" for UK campaigns.
    """
    result = {}
    for key, number in _pairs(text):
        if not _BOOK.match(key):
            raise ValueError(f"'{key}' must be a book name, optionally followed by -US, -UK...")
        if number > 1:
            raise ValueError(f"'{key}': break-even ACoS is a fraction between 0 and 1, like 0.34")
        result[key] = number
    return result


def money_text(amount: Decimal) -> str:
    """'0.7000' -> '0.70', '3' -> '3.00', '0.575' stays '0.575'. Exact, never rounded."""
    amount = amount.normalize()
    return str(amount.quantize(Decimal("0.01"))) if amount.as_tuple().exponent > -2 else str(amount)


def parse_book_names(text: str) -> dict[str, str]:
    """"Tonsil=Tonsil,BrokenArm=Broken Arm" -> {"Tonsil": "Tonsil", "BrokenArm": "Broken Arm"}."""
    names = {}
    for part in (text or "").split(","):
        if not part.strip():
            continue
        key, sep, value = part.partition("=")
        if not sep or not key.strip() or not value.strip():
            raise ValueError(f"'{part.strip()}' needs the form CampaignPrefix=Name on the dashboard")
        names[key.strip()] = value.strip()
    return names
