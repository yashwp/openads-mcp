"""Cached platform reports.

Platforms like Amazon build reports asynchronously, sometimes over 30
minutes. Rows are stored per day, so any date range inside what has been
fetched is answered from the database at once, and re-fetching a range
replaces those days (recent days change while sales are still attributed).
"""

from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, Date, DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from openads.data.models.base import Base


class ReportRequestRow(Base):
    __tablename__ = "report_requests"
    __table_args__ = (Index("ix_report_requests_lookup", "provider", "account_id", "kind", "status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32))
    account_id: Mapped[str] = mapped_column(String(64))
    #: Provider-neutral report kind: campaign_daily, targeting_daily, search_terms_daily, placement_daily.
    kind: Mapped[str] = mapped_column(String(32))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    #: The platform's id for the report job.
    remote_id: Mapped[str] = mapped_column(String(128))
    #: pending, completed, failed
    status: Mapped[str] = mapped_column(String(16))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)


class ReportDayRow(Base):
    """One raw report row for one day, as the platform sent it."""

    __tablename__ = "report_rows"
    __table_args__ = (Index("ix_report_rows_lookup", "provider", "account_id", "kind", "day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32))
    account_id: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(32))
    day: Mapped[date] = mapped_column(Date)
    request_id: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
