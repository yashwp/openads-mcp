"""Negative keyword suggestions: queries to block in the campaign that keeps paying for them."""

from openads.analytics.models import NegativeKeywordCandidate, normalize_query
from openads.analytics.thresholds import Thresholds
from openads.core.models import Keyword, MatchType, SearchTerm


def suggest_negatives(
    terms: list[SearchTerm], keywords: list[Keyword], thresholds: Thresholds
) -> list[NegativeKeywordCandidate]:
    """Wasted-spend terms, except the exact text of an exact-match keyword.

    Blocking an exact keyword's own text would switch the keyword off; that
    case is a bid decision and is handled by bids.py instead.
    """
    keywords_by_id = {k.id: k for k in keywords}
    seen: set[tuple[str, str]] = set()
    results = []

    for t in terms:
        if t.orders or t.spend.amount <= 0 or t.clicks < thresholds.waste_min_clicks:
            continue
        keyword = keywords_by_id.get(t.keyword_id) if t.keyword_id else None
        if keyword and keyword.match_type == MatchType.EXACT and normalize_query(keyword.text) == normalize_query(t.query):
            continue
        key = (t.campaign_id, normalize_query(t.query))
        if key in seen:
            continue
        seen.add(key)
        source = f"matched keyword '{keyword.text}' ({keyword.match_type})" if keyword else "matched by automatic targeting"
        results.append(
            NegativeKeywordCandidate(
                query=t.query,
                campaign_id=t.campaign_id,
                ad_group_id=t.ad_group_id,
                keyword_id=t.keyword_id,
                clicks=t.clicks,
                spend=t.spend,
                reason=f"{t.clicks} clicks, {t.spend.amount:.2f} {t.spend.currency} spent, no orders; {source}.",
            )
        )
    results.sort(key=lambda n: n.spend.amount, reverse=True)
    return results
