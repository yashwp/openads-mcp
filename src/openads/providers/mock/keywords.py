"""Sample keywords. The auto campaign (cmp-1001) has none, as on real platforms."""

from decimal import Decimal

from openads.core.models import Keyword, KeywordState, MatchType, Money, Provider

# (keyword_id, campaign_id, ad_group_id, text, match_type, state, bid)
_KEYWORDS = [
    ("kw-2001", "cmp-1002", "ag-1002", "toddler coloring book", MatchType.EXACT, KeywordState.ENABLED, "0.60"),
    ("kw-2002", "cmp-1002", "ag-1002", "first coloring book", MatchType.EXACT, KeywordState.ENABLED, "0.50"),
    ("kw-2003", "cmp-1002", "ag-1002", "jumbo coloring book toddler", MatchType.EXACT, KeywordState.ENABLED, "0.55"),
    ("kw-1301", "cmp-1003", "ag-1003", "halloween coloring book", MatchType.BROAD, KeywordState.ENABLED, "0.40"),
    ("kw-3001", "cmp-2001", "ag-2001", "septic log book", MatchType.PHRASE, KeywordState.ENABLED, "1.00"),
    ("kw-3002", "cmp-2001", "ag-2001", "septic tank maintenance log", MatchType.BROAD, KeywordState.ENABLED, "0.85"),
]


def build_keywords(account_id: str, currency: str) -> list[Keyword]:
    return [
        Keyword(
            id=kid,
            provider=Provider.MOCK,
            account_id=account_id,
            campaign_id=cid,
            ad_group_id=agid,
            text=text,
            match_type=match,
            state=state,
            bid=Money(amount=Decimal(bid), currency=currency),
        )
        for kid, cid, agid, text, match, state, bid in _KEYWORDS
    ]
