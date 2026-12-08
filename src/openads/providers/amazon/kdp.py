"""Kindle Direct Publishing report files: parse the workbook KDP Reports downloads.

KDP has no public API. Every download from kdpreports.amazon.com (Orders,
KENP, Royalties Estimator) is the same workbook with these sheets, verified
on real exports:

    Summary                     monthly totals (not imported: derived)
    Combined Sales              all royalty lines (not imported: duplicates the three below without ASINs)
    eBook / Paperback / Hardcover Royalty   royalty lines; print sheets carry order date and ASIN
    Orders Processed            orders per day per book per marketplace
    eBook Orders Placed         eBook orders per day
    KENP                        Kindle Unlimited pages read and listened

Only the selected range's rows are present, so an import covers the span
of dates found in it and replaces stored data for those days.
"""

import hashlib
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from openads.core.errors import InvalidRequestError
from openads.core.models import BookFormat, Money, OrderLine, PagesReadLine, RoyaltyLine, SalesImport
from openads.xlsx import read_workbook

REQUIRED_SHEETS = {"Orders Processed", "KENP", "Paperback Royalty"}

#: KDP marketplace names to the country codes used by ad accounts.
MARKETPLACES = {
    "Amazon.com": "US", "Amazon.co.uk": "UK", "Amazon.ca": "CA", "Amazon.com.au": "AU",
    "Amazon.de": "DE", "Amazon.fr": "FR", "Amazon.it": "IT", "Amazon.es": "ES", "Amazon.nl": "NL",
    "Amazon.co.jp": "JP", "Amazon.in": "IN", "Amazon.com.mx": "MX", "Amazon.com.br": "BR",
    "Amazon.pl": "PL", "Amazon.se": "SE", "Amazon.com.be": "BE", "Amazon.ie": "IE",
}
ROYALTY_SHEETS = {
    "eBook Royalty": BookFormat.EBOOK,
    "Paperback Royalty": BookFormat.PAPERBACK,
    "Hardcover Royalty": BookFormat.HARDCOVER,
}


def is_kdp_workbook(sheets: dict) -> bool:
    return REQUIRED_SHEETS <= set(sheets)


def _records(rows: list[list[str]]) -> list[dict[str, str]]:
    """Header row to dicts. Rows shorter than the header are padded."""
    if not rows:
        return []
    header = rows[0]
    return [dict(zip(header, r + [""] * (len(header) - len(r)), strict=True)) for r in rows[1:] if any(r)]


def _day(value: str) -> date:
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        try:  # an Excel serial day number, in case a future export stores real dates
            return date(1899, 12, 30) + timedelta(days=int(float(value)))
        except ValueError:
            raise InvalidRequestError(f"Unreadable date '{value}' in KDP report.") from None


def _int(value: str) -> int:
    try:
        return int(Decimal(value or "0"))
    except InvalidOperation:
        return 0  # "N/A"


def _money(value: str, currency: str) -> Money | None:
    try:
        return Money(amount=Decimal(value), currency=currency) if value not in ("", "N/A") else None
    except InvalidOperation:
        return None


def _na(value: str) -> str | None:
    return None if value in ("", "N/A") else value


def _royalties(sheets: dict) -> list[RoyaltyLine]:
    lines = []
    for sheet, fmt in ROYALTY_SHEETS.items():
        for r in _records(sheets.get(sheet, [])):
            currency = r["Currency"]
            ident = r.get("ASIN") if fmt == BookFormat.EBOOK else r.get("ISBN")
            royalty = _money(r["Royalty"], currency)
            if royalty is None:
                continue
            lines.append(RoyaltyLine(
                royalty_date=_day(r["Royalty Date"]),
                order_date=_day(r["Order Date"]) if _na(r.get("Order Date", "")) else None,
                title=r["Title"],
                author=r["Author Name"],
                asin=_na(r.get("ASIN", "")),
                isbn=None if fmt == BookFormat.EBOOK else _na(ident or ""),
                marketplace=r["Marketplace"],
                country_code=MARKETPLACES.get(r["Marketplace"]),
                format=fmt,
                royalty_rate=_na(r.get("Royalty Type", "")),
                transaction_type=_na(r.get("Transaction Type", "")),
                units_sold=_int(r["Units Sold"]),
                units_refunded=_int(r["Units Refunded"]),
                net_units=_int(r["Net Units Sold"]),
                list_price=_money(r.get("Avg. List Price without tax", ""), currency),
                offer_price=_money(r.get("Avg. Offer Price without tax", ""), currency),
                unit_cost=_money(
                    r.get("Avg. Manufacturing Cost") or r.get("Avg. Delivery Cost") or "", currency
                ),
                royalty=royalty,
            ))
    return lines


def _orders(sheets: dict) -> list[OrderLine]:
    lines = []
    for sheet, fmt in (("Orders Processed", None), ("eBook Orders Placed", BookFormat.EBOOK)):
        for r in _records(sheets.get(sheet, [])):
            lines.append(OrderLine(
                date=_day(r["Date"]), title=r["Title"], author=r["Author Name"], asin=r["ASIN"],
                marketplace=r["Marketplace"], country_code=MARKETPLACES.get(r["Marketplace"]), format=fmt,
                paid_units=_int(r["Paid Units"]), free_units=_int(r["Free Units"]),
            ))
    return lines


def _pages(sheets: dict) -> list[PagesReadLine]:
    return [
        PagesReadLine(
            date=_day(r["Date"]), title=r["Title"], author=r["Author Name"], asin=r["eBook ASIN"],
            marketplace=r["Marketplace"], country_code=MARKETPLACES.get(r["Marketplace"]),
            pages_read=_int(r["Kindle+ Pages Read"]), pages_listened=_int(r["Kindle+ Pages Listened"]),
        )
        for r in _records(sheets.get("KENP", []))
    ]


def _summary_month(sheets: dict) -> tuple[date, date] | None:
    """The Summary sheet names the month(s) covered, e.g. 'December 2026'. Used when a file has no rows."""
    from datetime import datetime

    months = []
    for r in _records(sheets.get("Summary", [])):
        try:
            months.append(datetime.strptime(r["Date"], "%B %Y").date())
        except (KeyError, ValueError):
            continue
    if not months:
        return None
    last = max(months)
    end = (last.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return min(months), end


def parse_kdp_file(path: Path) -> SalesImport:
    try:
        sheets = read_workbook(path)
    except (OSError, KeyError, ValueError, zipfile.BadZipFile, ET.ParseError) as exc:
        raise InvalidRequestError(f"'{path.name}' is not a readable .xlsx file ({type(exc).__name__}).") from None
    if not is_kdp_workbook(sheets):
        raise InvalidRequestError(f"'{path.name}' is not a KDP Reports download (expected sheets missing).")

    royalties, orders, pages = _royalties(sheets), _orders(sheets), _pages(sheets)
    days = [r.royalty_date for r in royalties] + [o.date for o in orders] + [p.date for p in pages]
    if days:
        start, end = min(days), max(days)
    elif span := _summary_month(sheets):
        start, end = span
    else:
        raise InvalidRequestError(f"'{path.name}' has no dated rows to import.")
    return SalesImport(
        source="kdp",
        file_name=path.name,
        file_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        start_date=start,
        end_date=end,
        royalties=royalties,
        orders=orders,
        pages_read=pages,
    )
