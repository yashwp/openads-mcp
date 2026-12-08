"""Repositories, one module per domain. Import from the package."""

from openads.data.repositories.actions import ActionPlanRepository, AuditLogRepository
from openads.data.repositories.campaigns import CampaignSnapshotRepository
from openads.data.repositories.goals import GoalStore
from openads.data.repositories.reports import ReportStore
from openads.data.repositories.sales import SalesRepository

__all__ = ["ActionPlanRepository", "AuditLogRepository", "CampaignSnapshotRepository", "GoalStore", "ReportStore", "SalesRepository"]
