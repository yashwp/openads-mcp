"""Fetch campaigns from the configured provider and store today's snapshot."""

from collections.abc import Callable
from datetime import UTC, date, datetime

from pydantic import BaseModel, computed_field
from sqlalchemy.orm import Session, sessionmaker

from openads.data.repositories import CampaignSnapshotRepository
from openads.providers.base import AdProvider


class SyncResult(BaseModel):
    """What one sync run did. Returned to Claude as structured output."""

    account_id: str
    snapshot_date: date
    inserted: int
    updated: int

    @computed_field
    @property
    def total(self) -> int:
        return self.inserted + self.updated


async def sync_campaigns(
    session_factory: sessionmaker[Session],
    provider: AdProvider,
    account_id: str,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> SyncResult:
    """Snapshot every campaign for one account. One transaction: all rows or none.

    The provider call is awaited first, so no database transaction stays open
    while waiting on a slow ad platform API. `now` is injectable so tests can
    fake the clock.
    """
    campaigns = await provider.get_campaigns(account_id)
    synced_at = now()
    snapshot_date = synced_at.date()
    inserted = updated = 0

    with session_factory.begin() as session:
        repo = CampaignSnapshotRepository(session)
        for campaign in campaigns:
            if repo.upsert(campaign, snapshot_date, synced_at):
                inserted += 1
            else:
                updated += 1

    return SyncResult(
        account_id=account_id, snapshot_date=snapshot_date, inserted=inserted, updated=updated
    )
