"""Change history tables: daily bid snapshots per keyword or target, and the changes found between snapshots."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from openads.data.models.base import Base


class TargetSnapshot(Base):
    """One keyword or target as it looked on one UTC day. Re-running on the same day updates the row."""

    __tablename__ = "target_snapshots"
    __table_args__ = (
        UniqueConstraint("provider", "account_id", "target_id", "snapshot_date", name="uq_target_snapshot_day"),
        Index("ix_target_snapshots_account_day", "account_id", "snapshot_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    snapshot_date: Mapped[date] = mapped_column(Date)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    provider: Mapped[str] = mapped_column(String(32))
    account_id: Mapped[str] = mapped_column(String(64))
    campaign_id: Mapped[str] = mapped_column(String(64))
    ad_group_id: Mapped[str] = mapped_column(String(64))
    target_id: Mapped[str] = mapped_column(String(64))
    #: "keyword" or a TargetKind value.
    kind: Mapped[str] = mapped_column(String(32))
    text: Mapped[str] = mapped_column(String(255))
    state: Mapped[str] = mapped_column(String(16))
    bid_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    bid_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    bid_is_default: Mapped[bool] = mapped_column(Boolean, default=False)


class ChangeEventRow(Base):
    """A difference between two snapshots. Append-only except for the same-day recompute."""

    __tablename__ = "change_events"
    __table_args__ = (Index("ix_change_events_account_day", "account_id", "detected_on"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32))
    account_id: Mapped[str] = mapped_column(String(64))
    campaign_id: Mapped[str] = mapped_column(String(64))
    campaign_name: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_text: Mapped[str | None] = mapped_column(String(255), nullable=True)
    old_value: Mapped[str] = mapped_column(String(64))
    new_value: Mapped[str] = mapped_column(String(64))
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    detected_on: Mapped[date] = mapped_column(Date)
    previous_snapshot_on: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
