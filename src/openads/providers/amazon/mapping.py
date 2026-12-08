"""Amazon JSON to OpenAds models. Pure functions: no HTTP, no database. Shapes verified on a live account.

Amazon sends numbers as floats and ids sometimes as numbers; money goes
through str() into Decimal so 0.55 stays 0.55, and ids become strings.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from openads.core.models import (
    AdvertisedProductPerformance,
    BiddingStrategy,
    Campaign,
    CampaignMetrics,
    CampaignState,
    CampaignType,
    DailyCampaignMetrics,
    Keyword,
    KeywordState,
    MatchType,
    Money,
    NegativeKeyword,
    NegativeMatchType,
    Placement,
    PlacementAdjustment,
    PlacementPerformance,
    Provider,
    SearchTerm,
    Target,
    TargetingPerformance,
    TargetingType,
    TargetKind,
    TargetState,
)

AMAZON = Provider.AMAZON

STRATEGY = {
    "LEGACY_FOR_SALES": BiddingStrategy.DOWN_ONLY,
    "AUTO_FOR_SALES": BiddingStrategy.UP_AND_DOWN,
    "MANUAL": BiddingStrategy.FIXED,
}
PLACEMENT_SETTING = {
    "PLACEMENT_TOP": Placement.TOP_OF_SEARCH,
    "PLACEMENT_REST_OF_SEARCH": Placement.REST_OF_SEARCH,
    "PLACEMENT_PRODUCT_PAGE": Placement.PRODUCT_PAGES,
}
PLACEMENT_REPORT = {
    "Top of Search on-Amazon": Placement.TOP_OF_SEARCH,
    "Other on-Amazon": Placement.REST_OF_SEARCH,
    "Detail Page on-Amazon": Placement.PRODUCT_PAGES,
}
EXPRESSION_KIND = {
    "QUERY_HIGH_REL_MATCHES": (TargetKind.CLOSE_MATCH, "close-match"),
    "QUERY_BROAD_REL_MATCHES": (TargetKind.LOOSE_MATCH, "loose-match"),
    "ASIN_SUBSTITUTE_RELATED": (TargetKind.SUBSTITUTES, "substitutes"),
    "ASIN_ACCESSORY_RELATED": (TargetKind.COMPLEMENTS, "complements"),
    "ASIN_SAME_AS": (TargetKind.PRODUCT, "asin"),
    "ASIN_EXPANDED_FROM": (TargetKind.PRODUCT_EXPANDED, "asin-expanded"),
    "ASIN_CATEGORY_SAME_AS": (TargetKind.CATEGORY, "category"),
}
#: How the targeting report spells auto groups and target prefixes.
REPORT_TARGET_KIND = {
    "close-match": TargetKind.CLOSE_MATCH,
    "loose-match": TargetKind.LOOSE_MATCH,
    "substitutes": TargetKind.SUBSTITUTES,
    "complements": TargetKind.COMPLEMENTS,
    "asin-expanded": TargetKind.PRODUCT_EXPANDED,
    "asin": TargetKind.PRODUCT,
    "category": TargetKind.CATEGORY,
}
KEYWORD_MATCH = {"EXACT", "PHRASE", "BROAD"}


def dec(value: Any) -> Decimal:
    return Decimal(str(value)) if value not in (None, "") else Decimal(0)


def money(value: Any, currency: str) -> Money:
    return Money(amount=dec(value), currency=currency)


def _state[E](enum: type[E], raw: str | None, default: E) -> E:
    try:
        return enum((raw or "").lower())
    except ValueError:
        return default


# Entities ---------------------------------------------------------------------


def campaign(raw: dict, account_id: str, currency: str) -> Campaign:
    serving = raw.get("extendedData", {}).get("servingStatus")
    bidding = raw.get("dynamicBidding", {})
    return Campaign(
        id=str(raw["campaignId"]),
        provider=AMAZON,
        account_id=account_id,
        name=raw["name"],
        type=CampaignType.SPONSORED_PRODUCTS,
        state=_state(CampaignState, raw.get("state"), CampaignState.PAUSED),
        daily_budget=money(raw.get("budget", {}).get("budget"), currency),
        start_date=date.fromisoformat(raw["startDate"]),
        end_date=date.fromisoformat(raw["endDate"]) if raw.get("endDate") else None,
        targeting_type=_state(TargetingType, raw.get("targetingType"), None),
        bidding_strategy=STRATEGY.get(bidding.get("strategy")),
        placement_adjustments=[
            PlacementAdjustment(placement=PLACEMENT_SETTING[p["placement"]], percentage=int(p["percentage"]))
            for p in bidding.get("placementBidding", [])
            if p.get("placement") in PLACEMENT_SETTING
        ],
        delivering=None if serving is None else serving == "CAMPAIGN_STATUS_ENABLED",
        delivery_status=None if serving is None
        else serving.lower().removeprefix("campaign_status_").removeprefix("campaign_"),
    )


def keyword(raw: dict, account_id: str, currency: str, default_bids: dict[str, Decimal]) -> Keyword:
    ad_group = str(raw["adGroupId"])
    bid = raw.get("bid")
    return Keyword(
        id=str(raw["keywordId"]),
        provider=AMAZON,
        account_id=account_id,
        campaign_id=str(raw["campaignId"]),
        ad_group_id=ad_group,
        text=raw["keywordText"],
        match_type=_state(MatchType, raw.get("matchType"), MatchType.BROAD),
        state=_state(KeywordState, raw.get("state"), KeywordState.PAUSED),
        bid=Money(amount=dec(bid) if bid is not None else default_bids.get(ad_group, Decimal(0)), currency=currency),
    )


def negative(raw: dict, account_id: str, campaign_level: bool) -> NegativeKeyword | None:
    match = {"NEGATIVE_EXACT": NegativeMatchType.NEGATIVE_EXACT,
             "NEGATIVE_PHRASE": NegativeMatchType.NEGATIVE_PHRASE}.get(raw.get("matchType"))
    if match is None or raw.get("state") == "ARCHIVED":
        return None
    return NegativeKeyword(
        id=str(raw["keywordId"]),
        provider=AMAZON,
        account_id=account_id,
        campaign_id=str(raw["campaignId"]),
        ad_group_id=None if campaign_level else str(raw.get("adGroupId")),
        text=raw["keywordText"],
        match_type=match,
    )


def target(raw: dict, account_id: str, currency: str, default_bids: dict[str, Decimal]) -> Target | None:
    if raw.get("state") == "ARCHIVED":
        return None
    parts = raw.get("resolvedExpression") or raw.get("expression") or []
    first = parts[0] if parts else {}
    kind, label = EXPRESSION_KIND.get(first.get("type"), (TargetKind.OTHER, (first.get("type") or "").lower()))
    expression = " ".join(f'{label}="{p["value"]}"' if "value" in p else label for p in parts) or label
    ad_group = str(raw["adGroupId"])
    own_bid = raw.get("bid")
    return Target(
        id=str(raw["targetId"]),
        provider=AMAZON,
        account_id=account_id,
        campaign_id=str(raw["campaignId"]),
        ad_group_id=ad_group,
        kind=kind,
        expression=expression,
        state=_state(TargetState, raw.get("state"), TargetState.PAUSED),
        bid=Money(amount=dec(own_bid) if own_bid is not None else default_bids.get(ad_group, Decimal(0)),
                  currency=currency),
        bid_is_default=own_bid is None,
    )


# Reports ----------------------------------------------------------------------
# Rows are daily. Sales and orders use Amazon's 14-day attribution window.


def _counters(rows: list[dict], currency: str) -> dict:
    return {
        "impressions": sum(int(r.get("impressions") or 0) for r in rows),
        "clicks": sum(int(r.get("clicks") or 0) for r in rows),
        "orders": sum(int(r.get("purchases14d") or 0) for r in rows),
        "spend": Money(amount=sum((dec(r.get("cost")) for r in rows), Decimal(0)), currency=currency),
        "sales": Money(amount=sum((dec(r.get("sales14d")) for r in rows), Decimal(0)), currency=currency),
    }


def _kenp(rows: list[dict], currency: str) -> dict:
    royalties = sum((dec(r.get("kindleEditionNormalizedPagesRoyalties14d")) for r in rows), Decimal(0))
    return {
        "kenp_pages_read": sum(int(r.get("kindleEditionNormalizedPagesRead14d") or 0) for r in rows),
        "kenp_royalties": Money(amount=royalties, currency=currency),
    }


def daily_campaign_metrics(rows: list[dict], currency: str) -> list[DailyCampaignMetrics]:
    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows:
        grouped[(str(r["campaignId"]), r["date"])].append(r)
    return [
        DailyCampaignMetrics(campaign_id=cid, date=date.fromisoformat(day), **_counters(g, currency), **_kenp(g, currency))
        for (cid, day), g in sorted(grouped.items(), key=lambda kv: (kv[0][1], kv[0][0]))
    ]


def campaign_metrics(
    rows: list[dict], campaign_ids: list[str], currency: str, start: date, end: date
) -> list[CampaignMetrics]:
    """One entry per campaign, zeros for campaigns with no rows (paused ones have none)."""
    grouped: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        grouped[str(r["campaignId"])].append(r)
    ids = list(dict.fromkeys([*campaign_ids, *grouped]))
    return [
        CampaignMetrics(campaign_id=cid, start_date=start, end_date=end,
                        **_counters(grouped[cid], currency), **_kenp(grouped[cid], currency))
        for cid in ids
    ]


def _is_keyword(r: dict) -> bool:
    return (r.get("matchType") or "").upper() in KEYWORD_MATCH


def search_terms(rows: list[dict], account_id: str, currency: str, start: date, end: date) -> list[SearchTerm]:
    grouped: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        grouped[(str(r["campaignId"]), str(r["adGroupId"]), str(r.get("keywordId")), r["searchTerm"])].append(r)
    out = []
    for (cid, agid, kid, query), g in grouped.items():
        first = g[0]
        out.append(SearchTerm(
            provider=AMAZON, account_id=account_id, campaign_id=cid, ad_group_id=agid,
            keyword_id=kid if _is_keyword(first) else None,
            matched_by=first.get("keyword") if _is_keyword(first) else first.get("targeting"),
            query=query, start_date=start, end_date=end, **_counters(g, currency),
        ))
    return out


def _report_kind(r: dict) -> str:
    if _is_keyword(r):
        return "keyword"
    text = (r.get("targeting") or "").lower()
    for prefix, kind in REPORT_TARGET_KIND.items():  # "asin-expanded" is checked before "asin"
        if text == prefix or text.startswith(prefix + "="):
            return kind.value
    return TargetKind.OTHER.value


def targeting_performance(rows: list[dict], currency: str, start: date, end: date) -> list[TargetingPerformance]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        grouped[str(r["keywordId"])].append(r)
    out = []
    for tid, g in grouped.items():
        latest = max(g, key=lambda r: r.get("date", ""))
        bid = latest.get("keywordBid")
        out.append(TargetingPerformance(
            campaign_id=str(latest["campaignId"]), ad_group_id=str(latest["adGroupId"]), target_id=tid,
            kind=_report_kind(latest), text=latest.get("targeting") or latest.get("keyword") or "",
            match_type=latest["matchType"].lower() if _is_keyword(latest) else None,
            bid=money(bid, currency) if bid is not None else None,
            start_date=start, end_date=end, **_counters(g, currency),
        ))
    return out


def placement_performance(rows: list[dict], currency: str, start: date, end: date) -> list[PlacementPerformance]:
    grouped: dict[tuple[str, Placement], list[dict]] = defaultdict(list)
    for r in rows:
        grouped[(str(r["campaignId"]), PLACEMENT_REPORT.get(r.get("placementClassification"), Placement.OTHER))].append(r)
    return [
        PlacementPerformance(campaign_id=cid, placement=p, start_date=start, end_date=end, **_counters(g, currency))
        for (cid, p), g in grouped.items()
    ]


def advertised_products(rows: list[dict], currency: str, start: date, end: date) -> list[AdvertisedProductPerformance]:
    grouped: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for r in rows:
        grouped[(str(r["campaignId"]), str(r.get("adGroupId") or ""), r["advertisedAsin"])].append(r)
    return [
        AdvertisedProductPerformance(campaign_id=cid, ad_group_id=agid or None, asin=asin, start_date=start,
                                     end_date=end, **_counters(g, currency))
        for (cid, agid, asin), g in grouped.items()
    ]
