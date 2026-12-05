"""Action plans and the audit log.

The audit log is append-only: code inserts rows and never updates or deletes
them. Every dry run and every applied, rejected or failed change lands here.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from openads.data.models.base import Base


class ActionPlanRow(Base):
    """A reviewed set of actions waiting for execution, or the record of one that ran.

    Only a SHA-256 hash of the confirmation token is stored, like a password hash:
    reading the database is not enough to execute a plan.
    """

    __tablename__ = "action_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    mode: Mapped[str] = mapped_column(String(16))
    #: pending, executing, executed, partial, rejected, expired, blocked
    status: Mapped[str] = mapped_column(String(16))
    token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: The validated actions, as JSON. Re-parsed with the Action union before execution.
    actions: Mapped[list[dict[str, Any]]] = mapped_column(JSON)


class AuditLogRow(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    plan_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    provider: Mapped[str] = mapped_column(String(32))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    mode: Mapped[str] = mapped_column(String(16))
    action_type: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[str] = mapped_column(String(64))
    before: Mapped[str | None] = mapped_column(String(255), nullable=True)
    after: Mapped[str | None] = mapped_column(String(255), nullable=True)
    #: simulated, applied, rejected, failed, skipped
    status: Mapped[str] = mapped_column(String(16))
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: The full action as sent, for forensics.
    details: Mapped[dict[str, Any]] = mapped_column(JSON)
