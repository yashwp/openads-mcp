"""Campaign tables. Mirrors openads.core.models.campaigns, adds snapshot bookkeeping."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from openads.data.models.base import Base


class CampaignSnapshot(Base):
    """One campaign as it looked on one UTC day.

    Re-syncing on the same day updates the row instead of duplicating it,
    which the unique constraint enforces. Week-over-week analysis compares
    rows with different snapshot_date values.
    """

    __tablename__ = "campaign_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "provider", "account_id", "campaign_id", "snapshot_date", name="uq_campaign_snapshot_day"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    snapshot_date: Mapped[date] = mapped_column(Date, index=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    provider: Mapped[str] = mapped_column(String(32))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    campaign_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    type: Mapped[str] = mapped_column(String(32))
    state: Mapped[str] = mapped_column(String(16))
    daily_budget_amount: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    daily_budget_currency: Mapped[str] = mapped_column(String(3))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
