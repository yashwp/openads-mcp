"""Repositories, one module per domain. Import from the package."""

from openads.data.repositories.actions import ActionPlanRepository, AuditLogRepository
from openads.data.repositories.campaigns import CampaignSnapshotRepository

__all__ = ["ActionPlanRepository", "AuditLogRepository", "CampaignSnapshotRepository"]
