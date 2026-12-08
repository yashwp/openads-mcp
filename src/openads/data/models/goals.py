"""Per-account goal: what counts as a result. One row per (provider, account)."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, DateTime, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from openads.data.models.base import Base


class AccountGoalRow(Base):
    __tablename__ = "account_goals"
    __table_args__ = (UniqueConstraint("provider", "account_id", name="uq_account_goal"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32))
    #: The platform's own account id (not the "google:" prefixed one).
    account_id: Mapped[str] = mapped_column(String(64))
    measure: Mapped[str] = mapped_column(String(16))
    results: Mapped[list[Any]] = mapped_column(JSON)
    label: Mapped[str] = mapped_column(String(60))
    target_cpa: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
