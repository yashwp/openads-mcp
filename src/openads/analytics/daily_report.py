"""The one-call daily report: month totals in dollars, pace to the goal, campaign verdicts, at most 7 actions.

Pure functions over plain inputs, so every rule is testable without a platform or a database.
The rules are the advertiser's runbook:

- A campaign is judged by ACoS (ad spend / ad sales) against its book's break-even ACoS.
- Bids move in 0.05 steps. A campaign changed in the last 3 days is left alone.
- A book with many clicks and no sales gets its page audited. It is never paused on counts alone.
- Royalties and ad numbers in other currencies are converted with the configured rates.
"""

import calendar
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel

from openads.core.models import Money
from openads.core.rates import money_text, parse_break_even, parse_rates

__all__ = ["BidInput", "CampaignInput", "ReportInputs", "DailyReport", "build_daily_report", "parse_rates",
           "parse_break_even"]

BID_STEP = Decimal("0.05")
MIN_BID = Decimal("0.01")
#: Clicks needed before ACoS is judged.
MIN_CLICKS = 5
#: Clicks with no sale before the book page is audited.
AUDIT_CLICKS = 15
#: ACoS above this multiple of break-even is Bad, not just Watch.
BAD_MULTIPLE = Decimal("1.5")
#: A winner whose ACoS is above this share of break-even is too close to raise.
NEAR_BREAK_EVEN = Decimal("0.9")
#: A campaign changed fewer than this many days ago is left alone.
HOLD_DAYS = 3
MAX_ACTIONS = 7
MAX_SEND_ME = 2
BEST_ROWS, WORST_ROWS = 3, 5

Call = Literal["Good", "Watch", "Bad", "Idle"]


class BidInput(BaseModel):
    target_id: str
    #: Keyword text or target expression, for example "close-match".
    text: str
    #: "keyword" or a target kind such as close_match.
    kind: str
    bid: Decimal


class CampaignInput(BaseModel):
    """One campaign's month to date, in its own currency."""

    account_id: str
    campaign_id: str
    name: str
    country: str | None = None
    currency: str
    spend: Decimal
    sales: Decimal
    clicks: int
    impressions: int = 0
    orders: int
    daily_budget: Decimal | None = None
    state: str = "enabled"
    bids: list[BidInput] = []
    last_bid_change: date | None = None
    last_budget_change: date | None = None


class ReportInputs(BaseModel):
    today: date
    #: KDP royalties this month, per currency.
    royalties: list[Money]
    royalty_orders: int = 0
    #: Last day the imported KDP reports cover. None: nothing imported.
    royalty_through: date | None = None
    #: The earliest last day among the accounts read. Each account's own day is in ads_through_by_account.
    ads_through: date | None = None
    ads_through_by_account: dict[str, date] = {}
    #: Royalties cut at ads_through, so net after ads compares like with like. None: use royalties.
    net_royalties: list[Money] | None = None
    campaigns: list[CampaignInput]
    #: Royalty goal for the month, in dollars.
    goal: Decimal
    usd_inr: Decimal
    #: Dollars per one unit of each currency. Must include USD.
    fx: dict[str, Decimal]
    #: Break-even ACoS per book, optionally per market ("Tonsil-US").
    break_even: dict[str, Decimal]
    #: Accounts whose platform is still building a report, or could not be read.
    pending_accounts: list[str] = []
    failed_accounts: list[str] = []


class Standing(BaseModel):
    goal: Decimal
    royalties_usd: Decimal
    royalty_orders: int
    ad_spend_usd: Decimal
    ad_sales_usd: Decimal
    net_usd: Decimal
    net_inr: Decimal
    roas: Decimal | None
    acos: Decimal | None
    pace_per_day: Decimal | None
    needed_per_day: Decimal | None
    likely_finish: Decimal | None
    royalty_through: date | None
    ads_through: date | None
    ads_through_by_account: dict[str, date] = {}
    #: Plain-language notes about how the numbers were cut.
    notes: list[str] = []


class CampaignRow(BaseModel):
    campaign_id: str
    name: str
    acos: Decimal | None
    break_even: Decimal | None
    call: Call
    spend_usd: Decimal
    sales_usd: Decimal
    clicks: int
    orders: int


class ActionPoint(BaseModel):
    campaign: str
    campaign_id: str
    account_id: str
    #: The keyword or target to change. None for a book-page audit.
    target: str | None = None
    target_id: str | None = None
    #: Whether `target_id` is a keyword or a target (auto group, ASIN). None for a book-page audit.
    target_type: Literal["keyword", "target"] | None = None
    #: "bid" or "book page".
    field: str
    old: str | None = None
    new: str | None = None
    currency: str | None = None
    reason: str
    #: Dollars spent above break-even. How the actions are ranked.
    waste: Decimal


class DailyReport(BaseModel):
    verdict: str
    standing: Standing
    campaigns: list[CampaignRow]
    actions: list[ActionPoint]
    #: Actions that did not fit in the top 7. They are not lost: ask again after the next change.
    queued: int = 0
    #: Campaigns that would get a bid change but were changed in the last 3 days.
    held_back: list[str] = []
    #: What the user needs to send or do, at most two lines.
    send_me: list[str] = []


def _q(value: Decimal, places: str = "0.01") -> Decimal:
    return value.quantize(Decimal(places), rounding=ROUND_HALF_UP)


def _dollars(x: Decimal) -> str:
    return f"-${-x}" if x < 0 else f"${x}"


def _day(d: date) -> str:
    return f"{d:%b} {d.day}"


def book_of(name: str) -> str:
    return name.split("-")[0].strip()


def break_even_for(name: str, country: str | None, table: dict[str, Decimal]) -> Decimal | None:
    book = book_of(name)
    if country and (v := table.get(f"{book}-{country.upper()}")) is not None:
        return v
    return table.get(book)


def _judge(c: CampaignInput, be: Decimal | None) -> tuple[Call, Decimal | None]:
    acos = c.spend / c.sales if c.sales > 0 else None
    if c.spend == 0 and c.clicks == 0:
        return "Idle", acos
    if c.orders == 0 or c.sales == 0:
        return ("Bad" if c.clicks >= AUDIT_CLICKS else "Watch"), acos
    if be is None or c.clicks < MIN_CLICKS:
        return "Watch", acos
    if acos <= be:
        return "Good", acos
    return ("Bad" if acos > be * BAD_MULTIPLE else "Watch"), acos


def _bid_action(c: CampaignInput, usd: Decimal, kind: str, acos: Decimal, be: Decimal, waste: Decimal) -> ActionPoint | None:
    enabled = [b for b in c.bids if b.bid > 0]
    if not enabled:
        return None
    if kind == "lower":
        target = max(enabled, key=lambda b: b.bid)
        new = max(target.bid - BID_STEP, MIN_BID)
        reason = f"ACoS {acos:.0%} against break-even {be:.0%}. Lower the highest bid by 0.05."
    else:
        target = next((b for b in enabled if b.kind == "close_match"), max(enabled, key=lambda b: b.bid))
        new = target.bid + BID_STEP
        reason = f"ACoS {acos:.0%} is under break-even {be:.0%}. Raise the bid by 0.05."
    return ActionPoint(campaign=c.name, campaign_id=c.campaign_id, account_id=c.account_id, target=target.text,
                       target_id=target.target_id,
                       target_type="keyword" if target.kind == "keyword" else "target", field="bid", old=money_text(target.bid), new=money_text(new),
                       currency=c.currency, reason=reason, waste=waste)


def build_daily_report(inp: ReportInputs) -> DailyReport:
    fx, notes_currencies = inp.fx, []

    def usd(amount: Decimal, currency: str) -> Decimal | None:
        rate = fx.get(currency.upper())
        if rate is None:
            if currency.upper() not in notes_currencies:
                notes_currencies.append(currency.upper())
            return None
        return amount * rate

    # Royalties in dollars.
    royalties_usd = Decimal(0)
    for m in inp.royalties:
        if (v := usd(m.amount, m.currency)) is not None:
            royalties_usd += v
    royalties_usd = _q(royalties_usd)
    net_royalties_usd = royalties_usd
    if inp.net_royalties is not None:
        net_royalties_usd = _q(sum((v for m in inp.net_royalties if (v := usd(m.amount, m.currency)) is not None),
                                   Decimal(0)))

    # Campaigns in dollars, judged against break-even.
    judged, spend_total, sales_total = [], Decimal(0), Decimal(0)
    unknown_books: list[str] = []
    for c in inp.campaigns:
        spend, sales = usd(c.spend, c.currency), usd(c.sales, c.currency)
        if spend is None or sales is None:
            continue
        be = break_even_for(c.name, c.country, inp.break_even)
        if be is None:
            # Name the market too: "Septic" alone would read as if no Septic market had a value.
            label = f"{book_of(c.name)}-{c.country.upper()}" if c.country else book_of(c.name)
            if label not in unknown_books:
                unknown_books.append(label)
        call, acos = _judge(c, be)
        # Money lost above break-even. With no break-even to judge by, the whole spend is shown so it is not hidden.
        waste = _q(spend - sales * be) if be is not None else _q(spend)
        spend_total, sales_total = spend_total + spend, sales_total + sales
        judged.append((c, spend, sales, be, call, acos, waste))
    spend_total, sales_total = _q(spend_total), _q(sales_total)

    # Pace.
    through, today = inp.royalty_through, inp.today
    days_in_month = calendar.monthrange(today.year, today.month)[1]
    pace = needed = finish = None
    if through is not None and royalties_usd >= 0:
        pace = _q(royalties_usd / through.day)
        days_left = days_in_month - today.day + 1
        needed = _q(max(inp.goal - royalties_usd, Decimal(0)) / days_left)
        finish = _q(royalties_usd + (royalties_usd / through.day) * (days_in_month - through.day))
    net = _q(net_royalties_usd - spend_total)
    standing = Standing(
        goal=inp.goal, royalties_usd=royalties_usd, royalty_orders=inp.royalty_orders, ad_spend_usd=spend_total,
        ad_sales_usd=sales_total, net_usd=net, net_inr=_q(net * inp.usd_inr, "1"),
        roas=_q(sales_total / spend_total) if spend_total > 0 else None,
        acos=_q(spend_total / sales_total, "0.0001") if sales_total > 0 else None,
        pace_per_day=pace, needed_per_day=needed, likely_finish=finish,
        royalty_through=through, ads_through=inp.ads_through, ads_through_by_account=inp.ads_through_by_account,
        notes=([f"Net uses KDP to {inp.ads_through:%b} {inp.ads_through.day} so it matches the ads."]
               if inp.net_royalties is not None and inp.ads_through else []))

    # Campaign table: best three, then the worst five by money lost.
    rows = {c.campaign_id: CampaignRow(campaign_id=c.campaign_id, name=c.name, acos=acos, break_even=be, call=call,
                                       spend_usd=_q(spend), sales_usd=_q(sales), clicks=c.clicks, orders=c.orders)
            for c, spend, sales, be, call, acos, waste in judged if call != "Idle"}
    good = sorted((r for r in rows.values() if r.call == "Good"), key=lambda r: r.acos)[:BEST_ROWS]
    taken = {r.campaign_id for r in good}
    wastes = {c.campaign_id: waste for c, _, _, _, _, _, waste in judged}
    worst = sorted((r for r in rows.values() if r.campaign_id not in taken and wastes[r.campaign_id] > 0),
                   key=lambda r: wastes[r.campaign_id], reverse=True)[:WORST_ROWS]
    table = good + worst

    # Actions: losers by money lost, then page audits, then winners by sales.
    losers, audits, winners, held = [], [], [], []
    for c, spend, sales, be, call, acos, waste in judged:
        if c.state != "enabled" or call == "Idle":
            continue
        if c.orders == 0 and c.clicks >= AUDIT_CLICKS:
            audits.append(ActionPoint(
                campaign=c.name, campaign_id=c.campaign_id, account_id=c.account_id, field="book page",
                reason=f"{c.clicks} clicks and no sale. Audit the book page first (price, ratings, page count, "
                       "cover, title). Do not pause on clicks alone.", waste=_q(spend)))
            continue
        if be is None or c.orders == 0 or c.clicks < MIN_CLICKS or acos is None:
            continue
        if acos > be:
            kind = "lower"
        elif acos <= be * NEAR_BREAK_EVEN:
            kind = "raise"
        else:
            continue
        if c.last_bid_change is not None and (today - c.last_bid_change).days < HOLD_DAYS:
            held.append(c.name)
            continue
        action = _bid_action(c, spend, kind, acos, be, waste if kind == "lower" else Decimal(0))
        if action is not None:
            (losers if kind == "lower" else winners).append((action, sales))
    ordered = ([a for a, _ in sorted(losers, key=lambda x: x[0].waste, reverse=True)]
               + sorted(audits, key=lambda a: a.waste, reverse=True)
               + [a for a, _ in sorted(winners, key=lambda x: x[1], reverse=True)])
    actions, queued = ordered[:MAX_ACTIONS], max(len(ordered) - MAX_ACTIONS, 0)

    # What the user needs to send.
    wants = []
    if through is None:
        wants.append("No KDP royalties imported yet. In KDP: Reports, Royalties Estimator, This month, Download, "
                     "save it in Downloads.")
    elif (today - through).days > 1:
        wants.append(f"KDP royalties end {_day(through)}. Download a fresh report (Reports, Royalties Estimator, "
                     "This month) into Downloads.")
    if notes_currencies:
        wants.append(f"No rate for {', '.join(notes_currencies)}; those amounts are left out. Add it to FX_TO_USD.")
    if unknown_books:
        wants.append(f"No break-even for {', '.join(unknown_books)}; add it to BOOK_BREAK_EVEN to judge them.")

    # One-line verdict.
    parts = []
    if pace is not None:
        parts.append(f"Pace {_dollars(pace)}/day against {_dollars(needed)} needed for the ${inp.goal:.0f} goal, "
                     f"likely finish {_dollars(finish)}.")
    else:
        parts.append("No KDP data, so no pace yet.")
    if spend_total > 0:
        parts.append(f"Ads net {_dollars(net)} after {_dollars(spend_total)} spend.")
    if inp.pending_accounts:
        parts.append(f"Ads for {', '.join(inp.pending_accounts)} are still being built, ask again later.")
    if inp.failed_accounts:
        parts.append(f"Could not read {', '.join(inp.failed_accounts)}.")

    return DailyReport(verdict=" ".join(parts), standing=standing, campaigns=table, actions=actions, queued=queued,
                       held_back=held, send_me=wants[:MAX_SEND_ME])
