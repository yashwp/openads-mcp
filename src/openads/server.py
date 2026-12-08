"""Entry point. Builds the MCP server and runs it over stdio for Claude."""

import sys

from fastmcp import FastMCP

from openads import paths
from openads.config import Settings, get_settings
from openads.core.errors import OpenAdsError
from openads.data.db import init_db, make_engine, make_session_factory
from openads.mcp.tools import ToolDeps, register_tools
from openads.providers.base import AdProvider
from openads.providers.registry import create_provider


def create_server(settings: Settings | None = None, provider: AdProvider | None = None) -> FastMCP:
    """Build a fully wired server.

    Tests pass their own Settings (for example a temp SQLite file) and may
    inject a provider directly. Normal startup picks it from ADS_PROVIDER.
    """
    settings = settings or get_settings()
    engine = make_engine(settings.database_url)
    session_factory = make_session_factory(engine)
    provider = provider or create_provider(settings, session_factory)
    if settings.auto_migrate:
        init_db(engine)

    mcp = FastMCP(
        name="OpenAds MCP",
        instructions=(
            "Advertising intelligence across ad platforms. "
            "Tools are provider-agnostic: ask for campaigns, keywords, search terms "
            "and metrics without naming Amazon, Google or Meta. "
            + (
                "Several ad platforms may be connected; account ids look like 'amazon:US'. "
                "Use get_accounts to list them. "
                if settings.multi_provider
                else f"The default account is '{settings.default_account_id}'. "
            )
            + "For 'what should I do today?' call get_daily_brief. "
            "Changes go through plan_actions first. Never call execute_plan without the "
            "user's explicit approval of the exact plan in this conversation."
        ),
    )
    register_tools(mcp, ToolDeps(settings=settings, session_factory=session_factory, provider=provider))
    return mcp


def main() -> None:
    """Called by the `openads` command. stdio is how Claude Desktop and Claude Code talk to local servers.

    Configuration problems stop the process before it serves anything, with a
    readable message on stderr (stdout belongs to the MCP protocol) and exit code 1.
    """
    # Blank optional plugin settings arrive as "" or "${user_config.x}": treat them as unset.
    paths.drop_blank_settings(set(Settings.model_fields))
    try:
        paths.ensure_home()
        server = create_server()
    except OpenAdsError as exc:
        print("OpenAds MCP failed to start.", exc, sep="\n", file=sys.stderr)
        sys.exit(1)
    server.run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    main()
