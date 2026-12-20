"""Daily snapshots of every campaign budget, state and keyword or target bid, and the changes between them.

The advertiser edits bids in the ad platform's own console, so the server cannot be told
when something changed. It finds out by comparing each snapshot with the one before.
That makes "one bid change per campaign every 3 days" checkable, and it lets a report
say what was changed last week.

A change is dated by the day it was first seen. If snapshots are taken daily that is at
most one day late, which is the safe side for "days since the last change".
New campaigns and new keywords are not changes: the first snapshot of anything is its baseline.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from openads.core.models import CampaignChanges, ChangeEvent, Keyword, Target
from openads.data.models import CampaignSnapshot, ChangeEventRow, TargetSnapshot
from openads.data.repositories import CampaignSnapshotRepository
from openads.providers.base import AdProvider


class SnapshotResult(BaseModel):
    """What one snapshot run did. Returned to Claude as structured output."""

    account_id: str
    snapshot_date: date
    campaigns: int
    targets: int
    #: Changes found against the previous snapshot (recomputed, not added, when run again the same day).
    new_events: int


def money_text(amount: Decimal) -> str:
    """'0.7000' -> '0.70', '3' -> '3.00', '0.575' stays '0.575'. Exact, never rounded."""
    amount = amount.normalize()
    return str(amount.quantize(Decimal("0.01"))) if amount.as_tuple().exponent > -2 else str(amount)


def _target_rows(targets: list[Target], keywords: list[Keyword]) -> list[dict]:
    rows = [
        {"provider": t.provider.value, "campaign_id": t.campaign_id, "ad_group_id": t.ad_group_id, "target_id": t.id,
         "kind": t.kind.value, "text": t.expression, "state": t.state.value,
         "bid_amount": t.bid.amount if t.bid else None, "bid_currency": t.bid.currency if t.bid else None,
         "bid_is_default": t.bid_is_default}
        for t in targets
    ]
    rows += [
        {"provider": k.provider.value, "campaign_id": k.campaign_id, "ad_group_id": k.ad_group_id, "target_id": k.id,
         "kind": "keyword", "text": k.text, "state": k.state.value, "bid_amount": k.bid.amount,
         "bid_currency": k.bid.currency, "bid_is_default": False}
        for k in keywords
    ]
    return rows


def _previous_day(session: Session, model, account_id: str, before: date) -> date | None:
    return session.scalar(
        select(func.max(model.snapshot_date)).where(model.account_id == account_id, model.snapshot_date < before)
    )


async def snapshot_account(
    session_factory: sessionmaker[Session],
    provider: AdProvider,
    account_id: str,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> SnapshotResult:
    """Store today's snapshot for one account and record what differs from the previous one.

    All provider reads happen first, so no database transaction stays open while waiting on a
    slow ad platform API. One transaction writes everything: all rows or none.
    """
    campaigns = await provider.get_campaigns(account_id)
    targets = _target_rows(await provider.get_targets(account_id), await provider.get_keywords(account_id))
    synced_at = now()
    day = synced_at.date()
    names = {c.id: c.name for c in campaigns}
    events: list[ChangeEventRow] = []

    def event(provider_name: str, campaign_id: str, subject: str, old: str, new: str, previous_on: date, *,
              target_id: str | None = None, target_text: str | None = None, currency: str | None = None) -> None:
        events.append(ChangeEventRow(
            provider=provider_name, account_id=account_id, campaign_id=campaign_id,
            campaign_name=names.get(campaign_id, campaign_id), subject=subject, target_id=target_id,
            target_text=target_text, old_value=old, new_value=new, currency=currency, detected_on=day,
            previous_snapshot_on=previous_on, created_at=synced_at))

    with session_factory.begin() as session:
        # Read the previous snapshots before today's are written.
        prev_campaign_day = _previous_day(session, CampaignSnapshot, account_id, day)
        prev_campaigns = {}
        if prev_campaign_day:
            prev_campaigns = {r.campaign_id: r for r in session.scalars(select(CampaignSnapshot).where(
                CampaignSnapshot.account_id == account_id, CampaignSnapshot.snapshot_date == prev_campaign_day))}
        prev_target_day = _previous_day(session, TargetSnapshot, account_id, day)
        prev_targets = {}
        if prev_target_day:
            prev_targets = {r.target_id: r for r in session.scalars(select(TargetSnapshot).where(
                TargetSnapshot.account_id == account_id, TargetSnapshot.snapshot_date == prev_target_day))}

        campaign_repo = CampaignSnapshotRepository(session)
        for c in campaigns:
            before = prev_campaigns.get(c.id)
            if before is not None:
                if before.daily_budget_currency == c.daily_budget.currency and before.daily_budget_amount != c.daily_budget.amount:
                    event(c.provider.value, c.id, "budget", money_text(before.daily_budget_amount),
                          money_text(c.daily_budget.amount), prev_campaign_day, currency=c.daily_budget.currency)
                if before.state != c.state.value:
                    event(c.provider.value, c.id, "campaign_state", before.state, c.state.value, prev_campaign_day)
            campaign_repo.upsert(c, day, synced_at)

        existing = {r.target_id: r for r in session.scalars(select(TargetSnapshot).where(
            TargetSnapshot.account_id == account_id, TargetSnapshot.snapshot_date == day))}
        for t in targets:
            before = prev_targets.get(t["target_id"])
            if before is not None:
                if (before.bid_amount is not None and t["bid_amount"] is not None
                        and before.bid_currency == t["bid_currency"] and before.bid_amount != t["bid_amount"]):
                    event(t["provider"], t["campaign_id"], "bid", money_text(before.bid_amount),
                          money_text(t["bid_amount"]), prev_target_day, target_id=t["target_id"],
                          target_text=t["text"], currency=t["bid_currency"])
                if before.state != t["state"]:
                    event(t["provider"], t["campaign_id"], "target_state", before.state, t["state"], prev_target_day,
                          target_id=t["target_id"], target_text=t["text"])
            row = existing.get(t["target_id"])
            if row is None:
                row = TargetSnapshot(account_id=account_id, snapshot_date=day, target_id=t["target_id"])
                session.add(row)
            row.synced_at = synced_at
            for key in ("provider", "campaign_id", "ad_group_id", "kind", "text", "state", "bid_amount",
                        "bid_currency", "bid_is_default"):
                setattr(row, key, t[key])

        # Running again the same day recomputes that day's events instead of adding to them.
        session.execute(delete(ChangeEventRow).where(
            ChangeEventRow.account_id == account_id, ChangeEventRow.detected_on == day))
        session.add_all(events)

    return SnapshotResult(account_id=account_id, snapshot_date=day, campaigns=len(campaigns),
                          targets=len(targets), new_events=len(events))


def _event(row: ChangeEventRow) -> ChangeEvent:
    return ChangeEvent(
        account_id=row.account_id, campaign_id=row.campaign_id, campaign_name=row.campaign_name,
        subject=row.subject, target_id=row.target_id, target_text=row.target_text, old_value=row.old_value,
        new_value=row.new_value, currency=row.currency, detected_on=row.detected_on,
        previous_snapshot_on=row.previous_snapshot_on)


class HistoryStore:
    """Reads the recorded changes. Writing happens only in snapshot_account."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def events(self, account_id: str, since: date, campaign_id: str | None = None) -> list[ChangeEvent]:
        """Changes first seen on or after `since`, newest first."""
        query = select(ChangeEventRow).where(ChangeEventRow.account_id == account_id,
                                             ChangeEventRow.detected_on >= since)
        if campaign_id:
            query = query.where(ChangeEventRow.campaign_id == campaign_id)
        with self._sf() as session:
            rows = session.scalars(query.order_by(ChangeEventRow.detected_on.desc(), ChangeEventRow.id))
            return [_event(r) for r in rows]

    def last_changes(self, account_id: str) -> dict[str, CampaignChanges]:
        """Per campaign, the latest day a bid, the budget, or a state change was seen. Only campaigns with changes."""
        out: dict[str, CampaignChanges] = {}
        with self._sf() as session:
            rows = session.scalars(select(ChangeEventRow).where(ChangeEventRow.account_id == account_id)
                                   .order_by(ChangeEventRow.detected_on, ChangeEventRow.id))
            for r in rows:
                entry = out.setdefault(r.campaign_id, CampaignChanges(campaign_id=r.campaign_id,
                                                                      campaign_name=r.campaign_name))
                entry.campaign_name = r.campaign_name
                field = {"bid": "last_bid_change", "budget": "last_budget_change"}.get(r.subject, "last_state_change")
                setattr(entry, field, r.detected_on)
        return out
