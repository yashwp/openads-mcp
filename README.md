# OpenAds MCP

Provider-agnostic advertising intelligence for Claude, built on the Model Context Protocol.
Amazon Ads first. Google Ads and Meta Ads next. No platform-specific logic in the core.

## Status

Milestone 2: data layer. `sync_campaigns` stores a daily snapshot of campaigns in any
SQLAlchemy database. `get_campaigns` still reads mock data.

| Tool | What it does |
|---|---|
| `get_campaigns` | List campaigns for an account (mock data) |
| `sync_campaigns` | Snapshot today's campaigns into the database. Idempotent per UTC day |

## Configure

Copy `.env.example` to `.env`. The only setting today is `DATABASE_URL`:

| Database | URL |
|---|---|
| SQLite (default) | `sqlite:///./openads.db` |
| Local Postgres | `postgresql+psycopg://openads:PASSWORD@localhost:5432/openads` |
| Neon / Supabase | `postgresql+psycopg://user:pass@host/db?sslmode=require` |

Tables are created on first start.

## Run

```bash
pip install uv
uv sync
uv run pytest
OPENADS_TEST_POSTGRES_URL=postgresql+psycopg://... uv run pytest   # also runs the Postgres test
uv run openads        # starts the MCP server over stdio
```

## Architecture

```
Claude -> MCP tools (src/openads/mcp) -> analytics (src/openads/analytics)
       -> provider adapters (src/openads/providers) -> Amazon / Google / Meta APIs
                                   data layer (src/openads/data) persists snapshots
```

## License

MIT
