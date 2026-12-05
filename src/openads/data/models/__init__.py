"""Database tables, one module per domain.

Layout:
    base.py       Base and the portability rules every table follows
    campaigns.py  CampaignSnapshot
    actions.py    ActionPlanRow, AuditLogRow (append-only)

Every table module MUST be imported here. SQLAlchemy only knows a table once
its class has been imported, so a module missing from this file is silently
skipped by create_all (and later by Alembic autogenerate).
"""

from openads.data.models.actions import ActionPlanRow, AuditLogRow
from openads.data.models.base import Base
from openads.data.models.campaigns import CampaignSnapshot

__all__ = ["ActionPlanRow", "AuditLogRow", "Base", "CampaignSnapshot"]
