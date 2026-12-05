"""Entry point. Builds the MCP server and runs it over stdio for Claude."""

from fastmcp import FastMCP

from openads.mcp.tools import register_tools


def create_server() -> FastMCP:
    """Build a fully wired server. Tests call this too."""
    mcp = FastMCP(
        name="OpenAds MCP",
        instructions=(
            "Advertising intelligence across ad platforms. "
            "Tools are provider-agnostic: ask for campaigns, metrics and "
            "recommendations without naming Amazon, Google or Meta."
        ),
    )
    register_tools(mcp)
    return mcp


def main() -> None:
    """Called by the `openads` command. stdio is how Claude Desktop and Claude Code talk to local servers."""
    create_server().run(transport="stdio")


if __name__ == "__main__":
    main()
