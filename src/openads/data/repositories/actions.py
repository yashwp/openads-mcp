"""Action plans and audit log access. The audit repository can only insert and read."""

from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from openads.data.models import ActionPlanRow, AuditLogRow


def as_utc(dt: datetime) -> datetime:
    """Everything is stored in UTC. SQLite hands datetimes back without a timezone (attach UTC);
    Postgres hands them back in the connection's timezone (convert to UTC, or messages say "UTC" over local time)."""
    return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)


class ActionPlanRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, row: ActionPlanRow) -> None:
        self.session.add(row)

    def get(self, plan_id: str) -> ActionPlanRow | None:
        return self.session.get(ActionPlanRow, plan_id)

    def claim(self, plan_id: str) -> bool:
        """Move a pending plan to executing in one statement.

        The WHERE status='pending' makes it atomic: if two calls race, the
        database lets exactly one of them update the row. That is what makes
        a confirmation token single use.
        """
        result = self.session.execute(
            update(ActionPlanRow)
            .where(ActionPlanRow.id == plan_id, ActionPlanRow.status == "pending")
            .values(status="executing")
        )
        return result.rowcount == 1

    def set_status(self, plan_id: str, status: str, executed_at: datetime | None = None) -> None:
        values: dict = {"status": status}
        if executed_at is not None:
            values["executed_at"] = executed_at
        self.session.execute(update(ActionPlanRow).where(ActionPlanRow.id == plan_id).values(**values))


class AuditLogRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def append(self, row: AuditLogRow) -> None:
        self.session.add(row)

    def recent(self, account_id: str, limit: int = 50, plan_id: str | None = None) -> list[AuditLogRow]:
        query = select(AuditLogRow).where(AuditLogRow.account_id == account_id)
        if plan_id:
            query = query.where(AuditLogRow.plan_id == plan_id)
        return list(self.session.scalars(query.order_by(AuditLogRow.id.desc()).limit(limit)))

    def applied_since(self, account_id: str, since: datetime) -> int:
        """Changes actually applied to the ad account since a moment. Feeds the daily cap."""
        return self.session.scalar(
            select(func.count()).select_from(AuditLogRow).where(
                AuditLogRow.account_id == account_id,
                AuditLogRow.status == "applied",
                AuditLogRow.created_at >= since,
            )
        ) or 0
