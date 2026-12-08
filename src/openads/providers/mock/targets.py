"""Sample non-keyword targets: the four auto groups in cmp-1001, one product target in cmp-2001."""

from decimal import Decimal

from openads.core.models import Money, Provider, Target, TargetKind, TargetState

#: Ad group default bids. Targets without their own bid use these.
AD_GROUP_DEFAULT_BIDS = {"ag-1001": "0.40", "ag-1002": "0.50", "ag-1003": "0.40", "ag-2001": "0.75"}

# (target_id, campaign_id, ad_group_id, kind, expression, own bid or None)
_TARGETS = [
    ("tgt-1101", "cmp-1001", "ag-1001", TargetKind.CLOSE_MATCH, "close-match", "0.45"),
    ("tgt-1102", "cmp-1001", "ag-1001", TargetKind.LOOSE_MATCH, "loose-match", None),
    ("tgt-1103", "cmp-1001", "ag-1001", TargetKind.SUBSTITUTES, "substitutes", "0.35"),
    ("tgt-1104", "cmp-1001", "ag-1001", TargetKind.COMPLEMENTS, "complements", None),
    ("tgt-2101", "cmp-2001", "ag-2001", TargetKind.PRODUCT, "asin=B0MOCK0001", "0.70"),
]


def build_targets(account_id: str, currency: str) -> list[Target]:
    return [
        Target(
            id=tid,
            provider=Provider.MOCK,
            account_id=account_id,
            campaign_id=cid,
            ad_group_id=agid,
            kind=kind,
            expression=expr,
            state=TargetState.ENABLED,
            bid=Money(amount=Decimal(bid or AD_GROUP_DEFAULT_BIDS[agid]), currency=currency),
            bid_is_default=bid is None,
        )
        for tid, cid, agid, kind, expr, bid in _TARGETS
    ]
