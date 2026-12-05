"""Database tables, one module per domain.

Layout:
    base.py       Base and the portability rules every table follows
    campaigns.py  CampaignSnapshot
    (later)       keywords.py, search_terms.py, audit.py

Every table module MUST be imported here. SQLAlchemy only knows a table once
its class has been imported, so a module missing from this file is silently
skipped by create_all (and later by Alembic autogenerate).
"""

from openads.data.models.base import Base
from openads.data.models.campaigns import CampaignSnapshot

__all__ = ["Base", "CampaignSnapshot"]
