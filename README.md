# OpenAds MCP

Provider-agnostic advertising intelligence for Claude, built on the Model Context Protocol.
Amazon Ads first. Google Ads and Meta Ads next. No platform-specific logic in the core.

## Status

Milestone 3: provider interface. Tools talk to one `AdProvider` interface; the
adapter is picked by `ADS_PROVIDER`. Mock data ships with realistic search terms,
including wasted spend and negative keyword candidates. The Amazon adapter is a
stub until API access is approved.

| Tool | What it does |
|---|---|
| `get_campaigns` | List campaigns for an account |
| `get_campaign` | One campaign by id |
| `get_keywords` | Keywords with match type, state and bid |
| `get_search_terms` | Shopper queries with CTR, CPC, ACOS, ROAS over a date range |
| `sync_campaigns` | Snapshot today's campaigns into the database. Idempotent per UTC day |

Write operations (bid changes, pausing) exist on the provider interface but are
not exposed as tools until Phase 2 adds review, dry run and guardrails.

## Configure

Copy `.env.example` to `.env`.

| Setting | Default | Meaning |
|---|---|---|
| `ADS_PROVIDER` | `mock` | `mock` or `amazon` |
| `DEFAULT_ACCOUNT_ID` | `mock-us` | Used when a tool call names no account |
| `DATABASE_URL` | SQLite file | See below |

`DATABASE_URL` examples:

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

## Layout

One module per domain in every layer. Import from the package, never the module.

```
src/openads/
  core/models/        Pydantic domain models
    common.py         Provider, Money, Performance (CTR, CPC, ACOS, ROAS)
    campaigns.py      Campaign, CampaignMetrics
    keywords.py       Keyword, MatchType
    search_terms.py   SearchTerm
  data/models/        SQLAlchemy tables (every module must be imported in __init__.py)
    base.py           Base and portability rules
    campaigns.py      CampaignSnapshot
  data/repositories/  domain <-> row translation
    campaigns.py      CampaignSnapshotRepository
  providers/
    base.py           AdProvider interface every adapter implements
    registry.py       ADS_PROVIDER -> adapter
    mock/             sample data, one module per domain
    amazon/           Amazon adapter (stub). The only place Amazon code may live
```

Adding a domain such as keywords: create `keywords.py` in each of the three
packages and export its classes from each `__init__.py`. `tests/test_structure.py`
fails if a table is not registered.

## License

MIT
