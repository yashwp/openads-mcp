"""Campaign snapshots: translate between domain models and table rows. Callers never touch ORM rows."""

from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from openads.core.models import Campaign, CampaignState, CampaignType, Money, Provider
from openads.data.models import CampaignSnapshot

#: Stored when a platform does not report a start date (the column predates that case).
UNKNOWN_START = date(1970, 1, 1)


class CampaignSnapshotRepository:
    """Reads and writes campaign snapshots through one Session."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def upsert(self, campaign: Campaign, snapshot_date: date, synced_at: datetime) -> bool:
        """Insert or update the snapshot for one campaign on one day. Returns True if inserted.

        Select-then-write instead of INSERT ... ON CONFLICT, because ON CONFLICT
        syntax differs per database. Fine at this volume.
        """
        row = self.session.scalar(
            select(CampaignSnapshot).where(
                CampaignSnapshot.provider == campaign.provider.value,
                CampaignSnapshot.account_id == campaign.account_id,
                CampaignSnapshot.campaign_id == campaign.id,
                CampaignSnapshot.snapshot_date == snapshot_date,
            )
        )
        inserted = row is None
        if row is None:
            row = CampaignSnapshot(
                provider=campaign.provider.value,
                account_id=campaign.account_id,
                campaign_id=campaign.id,
                snapshot_date=snapshot_date,
            )
            self.session.add(row)

        row.synced_at = synced_at
        row.name = campaign.name
        row.type = campaign.type.value
        row.state = campaign.state.value
        row.daily_budget_amount = campaign.daily_budget.amount
        row.daily_budget_currency = campaign.daily_budget.currency
        row.start_date = campaign.start_date or UNKNOWN_START
        row.end_date = campaign.end_date
        return inserted

    def latest(self, account_id: str) -> list[Campaign]:
        """Campaigns from the most recent snapshot day for an account."""
        latest_day = self.session.scalar(
            select(func.max(CampaignSnapshot.snapshot_date)).where(
                CampaignSnapshot.account_id == account_id
            )
        )
        if latest_day is None:
            return []
        rows = self.session.scalars(
            select(CampaignSnapshot)
            .where(
                CampaignSnapshot.account_id == account_id,
                CampaignSnapshot.snapshot_date == latest_day,
            )
            .order_by(CampaignSnapshot.campaign_id)
        )
        return [_to_domain(r) for r in rows]


def _to_domain(row: CampaignSnapshot) -> Campaign:
    """Row to provider-neutral Campaign. Leading underscore means module-private."""
    return Campaign(
        id=row.campaign_id,
        provider=Provider(row.provider),
        account_id=row.account_id,
        name=row.name,
        type=CampaignType(row.type),
        state=CampaignState(row.state),
        daily_budget=Money(amount=row.daily_budget_amount, currency=row.daily_budget_currency),
        start_date=None if row.start_date == UNKNOWN_START else row.start_date,
        end_date=row.end_date,
    )
