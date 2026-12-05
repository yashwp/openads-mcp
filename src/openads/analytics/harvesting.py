"""Keyword harvesting: converting search terms that deserve their own exact keyword."""

from decimal import ROUND_HALF_UP, Decimal

from openads.analytics.models import HarvestCandidate, normalize_query
from openads.analytics.thresholds import Thresholds
from openads.core.models import Keyword, KeywordState, MatchType, Money, SearchTerm

CENT = Decimal("0.01")


def find_harvest_candidates(
    terms: list[SearchTerm], keywords: list[Keyword], thresholds: Thresholds
) -> list[HarvestCandidate]:
    """Terms with at least `min_orders` orders at or under target ACOS, not yet an exact keyword.

    The suggested bid is the term's actual CPC: it is what the traffic
    already costs, so the new keyword starts where performance was proven.
    """
    exact_texts = {
        normalize_query(k.text)
        for k in keywords
        if k.match_type == MatchType.EXACT and k.state != KeywordState.ARCHIVED
    }
    keywords_by_id = {k.id: k for k in keywords}
    best: dict[str, HarvestCandidate] = {}

    for t in terms:
        query = normalize_query(t.query)
        if t.orders < thresholds.min_orders or t.acos is None or t.acos > thresholds.target_acos:
            continue
        if query in exact_texts:
            continue
        keyword = keywords_by_id.get(t.keyword_id) if t.keyword_id else None
        bid = max(t.cpc.quantize(CENT, ROUND_HALF_UP), thresholds.min_bid)
        source = f"'{keyword.text}' ({keyword.match_type})" if keyword else "automatic targeting"
        candidate = HarvestCandidate(
            query=t.query,
            source_campaign_id=t.campaign_id,
            source_ad_group_id=t.ad_group_id,
            source_keyword_id=t.keyword_id,
            clicks=t.clicks,
            orders=t.orders,
            acos=t.acos,
            suggested_bid=Money(amount=bid, currency=t.spend.currency),
            reason=f"{t.orders} orders at {t.acos:.1%} ACOS via {source}; no exact keyword yet.",
        )
        # The same query can convert in several campaigns: keep the strongest evidence.
        if query not in best or candidate.orders > best[query].orders:
            best[query] = candidate

    return sorted(best.values(), key=lambda c: c.orders, reverse=True)
