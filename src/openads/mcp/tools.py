"""MCP tools exposed to Claude.

Rule for this layer: a tool only validates input, calls the analytics or
provider layer, and returns domain models. No business logic lives here.
"""

from fastmcp import FastMCP
from sqlalchemy.orm import Session, sessionmaker

from openads.core.models import Campaign
from openads.data.sync import SyncResult, sync_campaigns as run_sync
from openads.providers.mock_data import mock_campaigns


def register_tools(mcp: FastMCP, session_factory: sessionmaker[Session]) -> None:
    """Attach every tool to the server instance.

    Kept as a function (not module-level decorators) so tests can build a
    fresh server and so later milestones can register tools conditionally,
    for example hiding write tools unless execution mode is enabled.
    """

    @mcp.tool
    def get_campaigns(account_id: str = "mock-us") -> list[Campaign]:
        """List all advertising campaigns for an account.

        Args:
            account_id: Account identifier. Use "mock-us" or "mock-uk" until a real provider is configured.
        """
        return mock_campaigns(account_id)

    @mcp.tool
    def sync_campaigns(account_id: str = "mock-us") -> SyncResult:
        """Fetch campaigns for an account and store today's snapshot in the database.

        Running it twice on the same UTC day updates rows instead of duplicating them.

        Args:
            account_id: Account identifier. Use "mock-us" or "mock-uk" until a real provider is configured.
        """
        return run_sync(session_factory, account_id)
