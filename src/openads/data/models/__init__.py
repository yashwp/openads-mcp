"""Database tables, one module per domain.

Layout:
    base.py       Base and the portability rules every table follows
    campaigns.py  CampaignSnapshot
    actions.py    ActionPlanRow, AuditLogRow (append-only)
    reports.py    ReportRequestRow, ReportDayRow (cached platform reports)
    goals.py      AccountGoalRow (what counts as a result, per account)
    history.py    TargetSnapshot, ChangeEventRow (bid history and the changes found between snapshots)
    sales.py      SalesImportRow, RoyaltyLineRow, OrderLineRow, PagesReadRow (publisher sales)

Every table module MUST be imported here. SQLAlchemy only knows a table once
its class has been imported, so a module missing from this file is silently
skipped by create_all (and later by Alembic autogenerate).
"""

from openads.data.models.actions import ActionPlanRow, AuditLogRow
from openads.data.models.base import Base
from openads.data.models.campaigns import CampaignSnapshot
from openads.data.models.goals import AccountGoalRow
from openads.data.models.history import ChangeEventRow, TargetSnapshot
from openads.data.models.reports import ReportDayRow, ReportRequestRow
from openads.data.models.sales import OrderLineRow, PagesReadRow, RoyaltyLineRow, SalesImportRow

__all__ = ["AccountGoalRow", "ActionPlanRow", "AuditLogRow", "Base", "CampaignSnapshot", "ChangeEventRow", "OrderLineRow", "PagesReadRow", "ReportDayRow", "ReportRequestRow",
           "RoyaltyLineRow", "SalesImportRow", "TargetSnapshot"]
