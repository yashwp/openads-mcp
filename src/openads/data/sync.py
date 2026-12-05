"""Fetch campaigns from the source and store today's snapshot.

Milestone 3 swaps mock_campaigns for the configured provider. The
persistence half stays as is.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime

from pydantic import BaseModel, computed_field
from sqlalchemy.orm import Session, sessionmaker

from openads.core.models import Campaign
from openads.data.repositories import CampaignSnapshotRepository
from openads.providers.mock_data import mock_campaigns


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


def sync_campaigns(
    session_factory: sessionmaker[Session],
    account_id: str,
    fetch: Callable[[str], list[Campaign]] = mock_campaigns,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> SyncResult:
    """Snapshot every campaign for one account. One transaction: all rows or none.

    `fetch` and `now` are injectable so tests can fake the source and the clock.
    """
    synced_at = now()
    snapshot_date = synced_at.date()
    inserted = updated = 0

    with session_factory.begin() as session:
        repo = CampaignSnapshotRepository(session)
        for campaign in fetch(account_id):
            if repo.upsert(campaign, snapshot_date, synced_at):
                inserted += 1
            else:
                updated += 1

    return SyncResult(
        account_id=account_id, snapshot_date=snapshot_date, inserted=inserted, updated=updated
    )
