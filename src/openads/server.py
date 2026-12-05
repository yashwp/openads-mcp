"""Entry point. Builds the MCP server and runs it over stdio for Claude."""

from fastmcp import FastMCP

from openads.config import Settings, get_settings
from openads.data.db import init_db, make_engine, make_session_factory
from openads.mcp.tools import register_tools


def create_server(settings: Settings | None = None) -> FastMCP:
    """Build a fully wired server. Tests pass their own Settings (for example a temp SQLite file)."""
    settings = settings or get_settings()
    engine = make_engine(settings.database_url)
    init_db(engine)

    mcp = FastMCP(
        name="OpenAds MCP",
        instructions=(
            "Advertising intelligence across ad platforms. "
            "Tools are provider-agnostic: ask for campaigns, metrics and "
            "recommendations without naming Amazon, Google or Meta."
        ),
    )
    register_tools(mcp, make_session_factory(engine))
    return mcp


def main() -> None:
    """Called by the `openads` command. stdio is how Claude Desktop and Claude Code talk to local servers."""
    create_server().run(transport="stdio")


if __name__ == "__main__":
    main()
