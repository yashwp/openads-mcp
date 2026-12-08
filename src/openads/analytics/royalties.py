"""Book sales dashboard and book profit, from imported publisher reports plus ad spend.

Royalties come in the marketplace's currency and are never converted: totals
are listed per currency. Print royalties are credited on the day an order
ships, so royalty units and orders for a day can differ.
"""

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel

from openads.core.models import (
    Account,
    AdvertisedProductPerformance,
    Money,
    OptionalRatio,
    OrderLine,
    PagesReadLine,
    RoyaltyLine,
)


def _per_currency(amounts: Iterable[Money]) -> list[Money]:
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for m in amounts:
        totals[m.currency] += m.amount
    return [Money(amount=v, currency=c) for c, v in sorted(totals.items(), key=lambda kv: -kv[1])]


class BookSales(BaseModel):
    asin: str | None
    title: str
    royalties: list[Money]
    net_units: int
    orders: int
    pages_read: int


class MarketplaceSales(BaseModel):
    marketplace: str
    country_code: str | None
    royalties: list[Money]
    net_units: int
    orders: int
    pages_read: int


class RoyaltyDashboard(BaseModel):
    start_date: date
    end_date: date
    #: Latest day any imported report has data for. Download a newer report to move it.
    data_through: date | None
    last_imported_at: datetime | None
    #: Estimated royalties per currency, largest first.
    royalties: list[Money]
    net_units: int
    #: Paid orders (units) placed or processed, all formats.
    orders: int
    free_orders: int
    #: Kindle Unlimited pages read (KENP).
    pages_read: int
    last_day: date | None
    last_day_orders: int
    last_day_royalties: list[Money]
    books: list[BookSales]
    marketplaces: list[MarketplaceSales]


def build_royalty_dashboard(
    start: date,
    end: date,
    royalties: list[RoyaltyLine],
    orders: list[OrderLine],
    pages: list[PagesReadLine],
    data_through: date | None,
    last_imported_at: datetime | None,
) -> RoyaltyDashboard:
    # Royalty lines in eBook sheets can lack an ASIN; recover it from the title where orders have one.
    asin_by_title = {o.title: o.asin for o in orders} | {p.title: p.asin for p in pages}

    def book_key(asin: str | None, title: str) -> tuple[str | None, str]:
        return asin or asin_by_title.get(title), title

    books: dict[str | None, dict] = {}

    def book(asin: str | None, title: str) -> dict:
        key, title = book_key(asin, title)
        return books.setdefault(key or title, {"asin": key, "title": title, "money": [], "units": 0, "orders": 0,
                                               "pages": 0})

    markets: dict[str, dict] = {}

    def market(name: str, country: str | None) -> dict:
        return markets.setdefault(name, {"marketplace": name, "country_code": country, "money": [], "units": 0,
                                         "orders": 0, "pages": 0})

    for r in royalties:
        for bucket in (book(r.asin, r.title), market(r.marketplace, r.country_code)):
            bucket["money"].append(r.royalty)
            bucket["units"] += r.net_units
    for o in orders:
        for bucket in (book(o.asin, o.title), market(o.marketplace, o.country_code)):
            bucket["orders"] += o.paid_units
    for p in pages:
        for bucket in (book(p.asin, p.title), market(p.marketplace, p.country_code)):
            bucket["pages"] += p.pages_read

    last_day = max([o.date for o in orders] + [r.royalty_date for r in royalties], default=None)
    return RoyaltyDashboard(
        start_date=start,
        end_date=end,
        data_through=data_through,
        last_imported_at=last_imported_at,
        royalties=_per_currency(r.royalty for r in royalties),
        net_units=sum(r.net_units for r in royalties),
        orders=sum(o.paid_units for o in orders),
        free_orders=sum(o.free_units for o in orders),
        pages_read=sum(p.pages_read for p in pages),
        last_day=last_day,
        last_day_orders=sum(o.paid_units for o in orders if o.date == last_day),
        last_day_royalties=_per_currency(r.royalty for r in royalties if r.royalty_date == last_day),
        books=sorted(
            (BookSales(asin=b["asin"], title=b["title"], royalties=_per_currency(b["money"]), net_units=b["units"],
                       orders=b["orders"], pages_read=b["pages"]) for b in books.values()),
            key=lambda b: (-b.orders, -b.net_units, b.title),
        ),
        marketplaces=sorted(
            (MarketplaceSales(marketplace=m["marketplace"], country_code=m["country_code"],
                              royalties=_per_currency(m["money"]), net_units=m["units"], orders=m["orders"],
                              pages_read=m["pages"]) for m in markets.values()),
            key=lambda m: (-m.orders, -m.net_units, m.marketplace),
        ),
    )


class BookProfit(BaseModel):
    asin: str
    title: str | None
    #: Estimated KDP royalty in this account's marketplace, all sales (organic and from ads).
    royalty: Money
    net_units: int
    ad_spend: Money
    #: What Amazon attributes to ads (14-day window): list price revenue, not royalty.
    ad_sales: Money
    ad_orders: int
    #: royalty - ad_spend. Kindle Unlimited page royalties are not in KDP's export, so not counted.
    profit: Money
    #: ad_spend / royalty. Above 1.0 means ads cost more than the book earned.
    ad_cost_share: OptionalRatio


class BookProfitReport(BaseModel):
    account_id: str
    country_code: str | None
    start_date: date
    end_date: date
    currency: str
    royalty: Money
    ad_spend: Money
    profit: Money
    books: list[BookProfit]


def build_book_profit(
    account: Account,
    start: date,
    end: date,
    royalties: list[RoyaltyLine],
    ads: list[AdvertisedProductPerformance],
) -> BookProfitReport:
    """Royalty minus ad spend per book for one ad account's marketplace and currency."""
    cur = account.currency
    lines = [r for r in royalties if r.country_code == account.country_code and r.royalty.currency == cur]
    zero = Decimal(0)
    per: dict[str, dict] = defaultdict(lambda: {"title": None, "royalty": zero, "units": 0, "spend": zero,
                                                 "sales": zero, "orders": 0})
    titles = {r.asin: r.title for r in royalties if r.asin}
    for r in lines:
        if not r.asin:
            continue
        b = per[r.asin]
        b["title"], b["royalty"], b["units"] = r.title, b["royalty"] + r.royalty.amount, b["units"] + r.net_units
    for a in ads:
        b = per[a.asin]
        b["title"] = b["title"] or titles.get(a.asin)
        b["spend"] += a.spend.amount
        b["sales"] += a.sales.amount
        b["orders"] += a.orders

    def m(v: Decimal) -> Money:
        return Money(amount=v, currency=cur)

    books = sorted(
        (BookProfit(asin=asin, title=b["title"], royalty=m(b["royalty"]), net_units=b["units"],
                    ad_spend=m(b["spend"]), ad_sales=m(b["sales"]), ad_orders=b["orders"],
                    profit=m(b["royalty"] - b["spend"]),
                    ad_cost_share=b["spend"] / b["royalty"] if b["royalty"] else None)
         for asin, b in per.items()),
        key=lambda b: b.profit.amount,
    )
    royalty = sum((b.royalty.amount for b in books), zero)
    spend = sum((b.ad_spend.amount for b in books), zero)
    return BookProfitReport(
        account_id=account.id, country_code=account.country_code, start_date=start, end_date=end, currency=cur,
        royalty=m(royalty), ad_spend=m(spend), profit=m(royalty - spend), books=books,
    )
