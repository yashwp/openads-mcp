"""Sample search term performance, generated day by day and summed on request.

Deterministic: each term has a 7-day click and order pattern that repeats
across a fixed 30-day window. Seeded with the situations Milestone 5
analytics must find:

    winner to scale      "toddler coloring book" (exact): high orders, low ACOS
    harvest candidate    "coloring book for kids ages 2-4" (auto): converts, no keyword yet
    wasted spend         "adult coloring book", "jumbo coloring book toddler": clicks, zero orders
    negative candidates  "free coloring pages printable", "septic tank pump": irrelevant intent
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from openads.core.models import Money, Provider, SearchTerm

#: Mock data covers exactly these days. Fixed, so tests never depend on today's date.
WINDOW_START = date(2026, 11, 5)
WINDOW_END = date(2026, 12, 4)

#: Book price per order, by currency.
_PRICE = {"USD": Decimal("7.99"), "GBP": Decimal("6.99")}


@dataclass(frozen=True)
class _Term:
    campaign_id: str
    ad_group_id: str
    keyword_id: str | None
    query: str
    #: Auto target that matched, for terms with no keyword.
    target_id: str | None
    clicks: tuple[int, ...]  # one value per weekday position, repeats every 7 days
    orders: tuple[int, ...]
    cpc: Decimal
    impressions_per_click: int


def _t(cid, agid, kid, query, clicks, orders, cpc, ipc, target=None) -> _Term:
    return _Term(cid, agid, kid, query, target, tuple(clicks), tuple(orders), Decimal(cpc), ipc)


_ZERO = [0] * 7

_TERMS = [
    # cmp-1001 auto
    _t("cmp-1001", "ag-1001", None, "toddler coloring book", [3, 4, 2, 5, 3, 4, 6], [1, 0, 1, 1, 0, 1, 2], "0.45", 80, "tgt-1101"),
    _t("cmp-1001", "ag-1001", None, "coloring book for kids ages 2-4", [2, 2, 3, 1, 2, 3, 2], [0, 1, 0, 0, 1, 0, 1], "0.40", 90, "tgt-1102"),
    _t("cmp-1001", "ag-1001", None, "adult coloring book", [2, 3, 2, 2, 3, 2, 2], _ZERO, "0.55", 60, "tgt-1103"),
    _t("cmp-1001", "ag-1001", None, "free coloring pages printable", [1, 2, 1, 1, 2, 1, 1], _ZERO, "0.30", 120, "tgt-1104"),
    # cmp-1002 exact
    _t("cmp-1002", "ag-1002", "kw-2001", "toddler coloring book", [5, 6, 4, 7, 5, 6, 8], [2, 2, 1, 3, 2, 2, 3], "0.58", 40),
    _t("cmp-1002", "ag-1002", "kw-2002", "first coloring book", [1, 1, 2, 1, 1, 0, 1], [0, 0, 1, 0, 0, 0, 0], "0.48", 70),
    _t("cmp-1002", "ag-1002", "kw-2003", "jumbo coloring book toddler", [2, 1, 2, 2, 1, 2, 2], _ZERO, "0.52", 50),
    # cmp-1003 is paused: no traffic.
    # cmp-2001 brand
    _t("cmp-2001", "ag-2001", "kw-3001", "septic log book", [2, 3, 2, 2, 3, 2, 3], [1, 1, 0, 1, 1, 1, 1], "0.95", 30),
    _t("cmp-2001", "ag-2001", "kw-3002", "septic tank maintenance record book", [1, 1, 1, 2, 1, 1, 1], [0, 1, 0, 0, 0, 1, 0], "0.80", 45),
    _t("cmp-2001", "ag-2001", "kw-3002", "septic tank pump", [2, 2, 1, 2, 2, 1, 2], _ZERO, "0.78", 55),
]


#: What matched each term, as the platform would report it.
_MATCHED_BY = {
    "tgt-1101": "close-match", "tgt-1102": "loose-match", "tgt-1103": "substitutes", "tgt-1104": "complements",
    "kw-2001": "toddler coloring book", "kw-2002": "first coloring book", "kw-2003": "jumbo coloring book toddler",
    "kw-3001": "septic log book", "kw-3002": "septic tank maintenance log",
}


def build_search_terms(
    account_id: str,
    currency: str,
    start_date: date,
    end_date: date,
    campaign_id: str | None = None,
) -> list[SearchTerm]:
    """Sum each term's daily numbers over the requested range, clipped to the mock window."""
    first = max(start_date, WINDOW_START)
    last = min(end_date, WINDOW_END)
    if first > last:
        return []

    days = [first + timedelta(n) for n in range((last - first).days + 1)]
    price = _PRICE.get(currency, Decimal("7.99"))
    results: list[SearchTerm] = []

    for term in _TERMS:
        if campaign_id and term.campaign_id != campaign_id:
            continue
        slots = [(d - WINDOW_START).days % 7 for d in days]
        clicks = sum(term.clicks[s] for s in slots)
        orders = sum(term.orders[s] for s in slots)
        results.append(
            SearchTerm(
                provider=Provider.MOCK,
                account_id=account_id,
                campaign_id=term.campaign_id,
                ad_group_id=term.ad_group_id,
                keyword_id=term.keyword_id,
                matched_by=_MATCHED_BY.get(term.target_id or term.keyword_id),
                query=term.query,
                start_date=start_date,
                end_date=end_date,
                impressions=clicks * term.impressions_per_click,
                clicks=clicks,
                orders=orders,
                spend=Money(amount=term.cpc * clicks, currency=currency),
                sales=Money(amount=price * orders, currency=currency),
            )
        )
    return results


def build_targeting_totals(
    account_id: str, currency: str, start_date: date, end_date: date
) -> dict[str, tuple[str, str, int, int, int, Decimal, Decimal]]:
    """Totals per keyword or auto target id: (campaign_id, ad_group_id, impressions, clicks, orders, spend, sales)."""
    totals: dict[str, list] = {}
    terms = build_search_terms(account_id, currency, start_date, end_date)
    if not terms:
        return {}
    for spec, st in zip(_TERMS, terms, strict=True):
        key = spec.keyword_id or spec.target_id
        row = totals.setdefault(key, [st.campaign_id, st.ad_group_id, 0, 0, 0, Decimal(0), Decimal(0)])
        row[2] += st.impressions
        row[3] += st.clicks
        row[4] += st.orders
        row[5] += st.spend.amount
        row[6] += st.sales.amount
    return {k: tuple(v) for k, v in totals.items()}
