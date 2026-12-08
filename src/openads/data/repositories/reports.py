"""Report cache: which days are fetched, which jobs are pending, and the rows themselves."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from openads.data.models import ReportDayRow, ReportRequestRow
from openads.data.repositories.actions import as_utc


@dataclass(frozen=True)
class PendingReport:
    id: int
    remote_id: str
    start_date: date
    end_date: date
    requested_at: datetime


def days(start: date, end: date) -> list[date]:
    return [start + timedelta(n) for n in range((end - start).days + 1)]


class ReportStore:
    """Owns its sessions, because a provider calls it between slow HTTP requests."""

    def __init__(self, session_factory: sessionmaker[Session], provider: str) -> None:
        self.session_factory = session_factory
        self.provider = provider

    def _key(self, account_id: str, kind: str):
        return (
            ReportRequestRow.provider == self.provider,
            ReportRequestRow.account_id == account_id,
            ReportRequestRow.kind == kind,
        )

    def covered_days(self, account_id: str, kind: str) -> set[date]:
        with self.session_factory() as s:
            done = s.execute(
                select(ReportRequestRow.start_date, ReportRequestRow.end_date)
                .where(*self._key(account_id, kind), ReportRequestRow.status == "completed")
            ).all()
        return {d for start, end in done for d in days(start, end)}

    def pending(self, account_id: str, kind: str) -> list[PendingReport]:
        with self.session_factory() as s:
            rows = s.scalars(
                select(ReportRequestRow).where(*self._key(account_id, kind), ReportRequestRow.status == "pending")
            ).all()
        return [PendingReport(r.id, r.remote_id, r.start_date, r.end_date, as_utc(r.requested_at)) for r in rows]

    def add_request(self, account_id: str, kind: str, start: date, end: date, remote_id: str) -> int:
        with self.session_factory() as s:
            row = ReportRequestRow(
                provider=self.provider, account_id=account_id, kind=kind, start_date=start, end_date=end,
                remote_id=remote_id, status="pending", requested_at=datetime.now(UTC),
            )
            s.add(row)
            s.commit()
            return row.id

    def complete(self, request_id: int, rows: Iterable[tuple[date, dict[str, Any]]]) -> None:
        """Replace every day the request covers with its rows, in one transaction."""
        with self.session_factory() as s:
            req = s.get(ReportRequestRow, request_id)
            s.execute(delete(ReportDayRow).where(
                ReportDayRow.provider == self.provider,
                ReportDayRow.account_id == req.account_id,
                ReportDayRow.kind == req.kind,
                ReportDayRow.day >= req.start_date,
                ReportDayRow.day <= req.end_date,
            ))
            s.add_all(
                ReportDayRow(provider=self.provider, account_id=req.account_id, kind=req.kind, day=day,
                             request_id=request_id, payload=payload)
                for day, payload in rows
            )
            req.status, req.completed_at = "completed", datetime.now(UTC)
            s.commit()

    def fail(self, request_id: int, message: str) -> None:
        with self.session_factory() as s:
            s.execute(update(ReportRequestRow).where(ReportRequestRow.id == request_id)
                      .values(status="failed", completed_at=datetime.now(UTC), message=message[:1000]))
            s.commit()

    def rows(self, account_id: str, kind: str, start: date, end: date) -> list[tuple[date, dict[str, Any]]]:
        with self.session_factory() as s:
            found = s.execute(
                select(ReportDayRow.day, ReportDayRow.payload).where(
                    ReportDayRow.provider == self.provider,
                    ReportDayRow.account_id == account_id,
                    ReportDayRow.kind == kind,
                    ReportDayRow.day >= start,
                    ReportDayRow.day <= end,
                ).order_by(ReportDayRow.day, ReportDayRow.id)
            ).all()
        return [(d, p) for d, p in found]

    def fetched_at(self, account_id: str, kind: str) -> datetime | None:
        with self.session_factory() as s:
            value = s.scalar(select(func.max(ReportRequestRow.completed_at))
                             .where(*self._key(account_id, kind), ReportRequestRow.status == "completed"))
        return as_utc(value) if value else None
