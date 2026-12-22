"""Exact rows for the "Parallel Tree" dashboard: one month row, one daily row, one row per book.

The dashboard keeps these in a file the chat rewrites. Doing the arithmetic here means the chat only
uploads numbers, and a wrong figure cannot slip in through mental maths. Book rows always add up to
the month row: whatever KDP titles or campaigns do not match a known book land in "All other books".
"""

import calendar
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel

from openads.analytics.daily_report import CampaignInput, book_of
from openads.core.models import Money
from openads.core.rates import parse_book_names

__all__ = ["BookInput", "DashboardInputs", "DashboardNumbers", "build_dashboard_numbers", "parse_book_names"]

OTHER_BOOKS = "All other books"
#: Book rows may differ from the month row by this much from rounding.
TOLERANCE = Decimal("0.05")


class BookInput(BaseModel):
    """One KDP title's royalties and orders for the month, as imported."""

    title: str
    royalties: list[Money]
    orders: int


class DashboardInputs(BaseModel):
    today: date
    royalties: list[Money]
    orders: int
    royalty_through: date | None = None
    ads_through: date | None = None
    #: Each account's own last ad day. A note is added when they differ.
    ads_through_by_account: dict[str, date] = {}
    kdp_books: list[BookInput]
    campaigns: list[CampaignInput]
    usd_inr: Decimal
    fx: dict[str, Decimal]
    #: Campaign-name prefix -> name shown on the dashboard: {"BrokenArm": "Broken Arm"}.
    book_names: dict[str, str]


class MonthRow(BaseModel):
    month: str
    through: str
    orders: int
    royalties: Decimal
    ad_spend: Decimal
    ad_sales: Decimal
    ad_orders: int
    usd_inr: Decimal
    as_of: str
    days_in_month: int


class DailyRow(BaseModel):
    date: str
    royalties_mtd: Decimal
    ad_spend_mtd: Decimal
    orders_mtd: int
    ad_orders_mtd: int


class BookRow(BaseModel):
    month: str
    book: str
    orders: int
    royalties: Decimal
    ad_spend: Decimal
    ad_orders: int


class DashboardNumbers(BaseModel):
    months: MonthRow
    daily: DailyRow
    #: One row per book, "All other books" last. Add up to the month row.
    books: list[BookRow]
    #: False when the book rows could not be made to add up (see notes).
    checks_ok: bool
    notes: list[str] = []


def _q(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _day(d: date) -> str:
    return f"{d:%b} {d.day}"


def _through(kdp: date | None, ads: date | None) -> str:
    if kdp and ads:
        return _day(kdp) if kdp == ads else f"{_day(kdp)} (ads to {_day(ads)})"
    if kdp:
        return _day(kdp)
    return f"ads to {_day(ads)}" if ads else ""


def build_dashboard_numbers(inp: DashboardInputs) -> DashboardNumbers:
    notes: list[str] = []
    if len(set(inp.ads_through_by_account.values())) > 1:
        notes.append("Ads end on different days: " + ", ".join(
            f"{a} to {_day(d)}" for a, d in sorted(inp.ads_through_by_account.items())) + ".")

    def usd(amount: Decimal, currency: str) -> Decimal:
        rate = inp.fx.get(currency.upper())
        if rate is None:
            if (msg := f"No rate for {currency.upper()}; those amounts are left out.") not in notes:
                notes.append(msg)
            return Decimal(0)
        return amount * rate

    month = f"{inp.today.year}-{inp.today.month:02d}"
    royalties = _q(sum((usd(m.amount, m.currency) for m in inp.royalties), Decimal(0)))
    spend = _q(sum((usd(c.spend, c.currency) for c in inp.campaigns), Decimal(0)))
    sales = _q(sum((usd(c.sales, c.currency) for c in inp.campaigns), Decimal(0)))
    ad_orders = sum(c.orders for c in inp.campaigns)

    months = MonthRow(
        month=month, through=_through(inp.royalty_through, inp.ads_through), orders=inp.orders, royalties=royalties,
        ad_spend=spend, ad_sales=sales, ad_orders=ad_orders, usd_inr=inp.usd_inr, as_of=inp.today.isoformat(),
        days_in_month=calendar.monthrange(inp.today.year, inp.today.month)[1])
    daily = DailyRow(date=inp.today.isoformat(), royalties_mtd=royalties, ad_spend_mtd=spend, orders_mtd=inp.orders,
                     ad_orders_mtd=ad_orders)

    rows: dict[str, dict] = {}

    def row(name: str) -> dict:
        return rows.setdefault(name, {"orders": 0, "royalties": Decimal(0), "ad_spend": Decimal(0), "ad_orders": 0})

    # Longest name first, so "Broken Arm Large Print" is not taken for "Broken Arm".
    by_length = sorted(set(inp.book_names.values()), key=len, reverse=True)
    for b in inp.kdp_books:
        title = _norm(b.title)
        name = next((n for n in by_length if _norm(n) in title), None)
        if name is None:
            continue
        r = row(name)
        r["orders"] += b.orders
        r["royalties"] += sum((usd(m.amount, m.currency) for m in b.royalties), Decimal(0))
    for c in inp.campaigns:
        token = book_of(c.name)
        r = row(inp.book_names.get(token, token))
        r["ad_spend"] += usd(c.spend, c.currency)
        r["ad_orders"] += c.orders

    books = []
    for name, r in rows.items():
        values = BookRow(month=month, book=name, orders=r["orders"], royalties=_q(r["royalties"]),
                         ad_spend=_q(r["ad_spend"]), ad_orders=r["ad_orders"])
        if values.orders or values.royalties or values.ad_spend or values.ad_orders:
            books.append(values)
    books.sort(key=lambda b: (-b.royalties, b.book))
    other = BookRow(
        month=month, book=OTHER_BOOKS, orders=months.orders - sum(b.orders for b in books),
        royalties=_q(months.royalties - sum((b.royalties for b in books), Decimal(0))),
        ad_spend=_q(months.ad_spend - sum((b.ad_spend for b in books), Decimal(0))),
        ad_orders=months.ad_orders - sum(b.ad_orders for b in books))
    books.append(other)

    checks_ok = (other.orders >= 0 and other.ad_orders >= 0 and other.royalties >= -TOLERANCE
                 and other.ad_spend >= -TOLERANCE)
    if not checks_ok:
        notes.append("The book rows add up to more than the month row. Check the imported KDP files for "
                     "overlapping downloads before using these numbers.")
    return DashboardNumbers(months=months, daily=daily, books=books, checks_ok=checks_ok, notes=notes)
