"""Entry point. Builds the MCP server and runs it over stdio (default) or http (remote connector)."""

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fastmcp import FastMCP
from starlette.middleware import Middleware

from openads import paths
from openads.config import Settings, get_settings
from openads.core.errors import ConfigurationError, OpenAdsError
from openads.data.db import init_db, make_engine, make_session_factory
from openads.mcp.annotations import ToolHints
from openads.mcp.call_log import CallLogger
from openads.mcp.http_auth import MIN_TOKEN_LENGTH, TokenAuth
from openads.mcp.tools import ToolDeps, register_tools
from openads.providers.base import AdProvider
from openads.providers.registry import create_provider


def setup_logging(settings: Settings) -> Path | None:
    """Log to stderr (stdout belongs to the MCP protocol) and to logs/openads.log, 1 MB x 4 files.

    Returns the log file, or None when the folder is not writable (stderr still works).
    """
    logger = logging.getLogger("openads")
    logger.setLevel(settings.openads_log_level)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(fmt)
    logger.addHandler(console)
    try:
        log_dir = paths.base_dir() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(log_dir / "openads.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    except OSError:
        return None
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)
    return log_dir / "openads.log"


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
    mcp.add_middleware(CallLogger())
    mcp.add_middleware(ToolHints())
    register_tools(mcp, ToolDeps(settings=settings, session_factory=session_factory, provider=provider))
    return mcp


def http_run_options(settings: Settings) -> dict:
    """Arguments for serving over http, or ConfigurationError when the setup is unsafe.

    http means a network port, so three things are required: a long secret, writes off unless
    MCP_ALLOW_REMOTE_WRITES is also on, and a Host allow-list that includes the public name.
    """
    token = settings.mcp_token.get_secret_value().strip() if settings.mcp_token else ""
    if len(token) < MIN_TOKEN_LENGTH:
        raise ConfigurationError(
            f"MCP_TOKEN must be set to a secret of at least {MIN_TOKEN_LENGTH} characters when MCP_TRANSPORT=http."
        )
    if settings.execution_enabled and not settings.mcp_allow_remote_writes:
        raise ConfigurationError(
            "EXECUTION_ENABLED=true needs MCP_ALLOW_REMOTE_WRITES=true as well when MCP_TRANSPORT=http. "
            "Remote access is read-only unless you switch both on; changes then use the tighter remote limits."
        )
    hosts = ["127.0.0.1", "localhost", f"127.0.0.1:{settings.mcp_port}", f"localhost:{settings.mcp_port}"]
    if settings.mcp_public_host:
        hosts.append(settings.mcp_public_host)
    return {
        "transport": "http",
        "host": settings.mcp_host,
        "port": settings.mcp_port,
        "path": "/mcp",
        "show_banner": False,
        "log_level": "warning",
        "host_origin_protection": True,
        "allowed_hosts": hosts,
        # The path can carry the token, so never write request lines to a log.
        "uvicorn_config": {"access_log": False},
        "middleware": [Middleware(TokenAuth, token=token)],
    }


def main() -> None:
    """Called by the `openads` command.

    Default is stdio, how Claude Desktop and Claude Code talk to local servers.
    MCP_TRANSPORT=http serves a Claude custom connector instead (see the README).

    Configuration problems stop the process before it serves anything, with a
    readable message on stderr (stdout belongs to the MCP protocol) and exit code 1.
    """
    # Blank optional plugin settings arrive as "" or "${user_config.x}": treat them as unset.
    paths.drop_blank_settings(set(Settings.model_fields))
    try:
        paths.ensure_home()
        settings = get_settings()
        log_file = setup_logging(settings)
        options = http_run_options(settings) if settings.mcp_transport == "http" else None
        server = create_server(settings)
    except OpenAdsError as exc:
        print("OpenAds MCP failed to start.", exc, sep="\n", file=sys.stderr)
        sys.exit(1)
    startup = logging.getLogger("openads.server")
    startup.info("OpenAds MCP %s, log file: %s", "http on %s:%s" % (settings.mcp_host, settings.mcp_port) if options else "stdio", log_file or "none")
    if options:
        startup.info("public host: %s, writes: %s", settings.mcp_public_host or "(none set)",
                     "ON with remote limits" if settings.execution_enabled else "off")
        server.run(**options)
    else:
        server.run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    main()
