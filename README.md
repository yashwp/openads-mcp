# OpenAds MCP

Provider-agnostic advertising intelligence for Claude, built on the Model Context Protocol.
Amazon Ads first. Google Ads and Meta Ads next. No platform-specific logic in the core.

## Status

Milestone 5: analytics and reports. Wasted spend, negative keywords, keyword harvesting,
bid optimisation and budget scaling, plus daily, weekly and executive reports written to
`./reports`. Everything is a recommendation; nothing changes the ad account yet.

| Tool | What it does |
|---|---|
| `get_campaigns` | List campaigns for an account |
| `get_campaign` | One campaign by id |
| `get_keywords` | Keywords with match type, state and bid |
| `get_search_terms` | Shopper queries with CTR, CPC, ACOS, ROAS over a date range |
| `sync_campaigns` | Snapshot today's campaigns into the database. Idempotent per UTC day |
| `find_wasted_spend` | Search terms with enough clicks and no orders |
| `suggest_negative_keywords` | Wasted terms to block as negative exact, per campaign |
| `find_keyword_harvest` | Converting terms at or under target ACOS to add as exact keywords |
| `suggest_bid_changes` | Bids steered toward target ACOS, at most 30% per step |
| `suggest_budget_changes` | Profitable, budget-capped campaigns, at most 2x |
| `generate_report` | Daily, weekly or executive report, saved as Markdown |

Write operations (bid changes, pausing) exist on the provider interface but are
not exposed as tools until Phase 2 adds review, dry run and guardrails.

## Configure

Copy `.env.example` to `.env`.

| Setting | Default | Meaning |
|---|---|---|
| `ADS_PROVIDER` | `mock` | `mock` or `amazon` |
| `DEFAULT_ACCOUNT_ID` | `mock-us` | Used when a tool call names no account |
| `DATABASE_URL` | SQLite file | See below |
| `AUTO_MIGRATE` | `true` | Apply migrations at startup |
| `TARGET_ACOS` | `0.40` | ACOS the analytics aim for. Set near breakeven: royalty / list price |
| `REPORTS_DIR` | `reports` | Where report files go |
| `REPORT_TIMEZONE` | `Asia/Kolkata` | Timezone shown in reports |
| `AMAZON_ADS_*` | none | Required only for `ADS_PROVIDER=amazon` |

`DATABASE_URL` examples:

| Database | URL |
|---|---|
| SQLite (default) | `sqlite:///./openads.db` |
| Local Postgres | `postgresql+psycopg://openads:PASSWORD@localhost:5432/openads` |
| Neon / Supabase | `postgresql+psycopg://user:pass@host/db?sslmode=require` |

Tables are created on first start.

## How recommendations are decided

| Analysis | Rule |
|---|---|
| Wasted spend | Search term with at least 8 clicks, some spend, no orders |
| Negative keyword | A wasted term, unless it is an exact keyword's own text (that is a bid problem) |
| Harvest | At least 2 orders, ACOS at or under target, no exact keyword yet. Start bid = actual CPC |
| Bid change | `bid x target / ACOS` (or -30% with no orders), at least 10 clicks, clamped to +/-30%, rounded toward the smaller change, changes under 5% skipped |
| Budget | Enabled, at least 2 orders, ACOS at or under target, spends at least 80% of budget. Raise by `target / ACOS`, capped at 2x |

All thresholds live in `src/openads/analytics/thresholds.py`.

## Amazon setup (once API access is approved)

1. In the Login with Amazon security profile, add an Allowed Return URL, for example `https://www.amazon.com`.
2. Put `AMAZON_ADS_CLIENT_ID`, `AMAZON_ADS_CLIENT_SECRET`, `AMAZON_ADS_REDIRECT_URI` and `AMAZON_ADS_REGION` in `.env`.
3. `uv run openads-amazon-auth login`: approve in the browser, paste the redirected URL back.
   The refresh token goes straight into `.env` and is only shown masked.
4. `uv run openads-amazon-auth check`: refreshes an access token and lists your profiles in every region.
5. Set `ADS_PROVIDER=amazon`.

Secrets are read only from the environment or `.env`, held as `SecretStr` (masked in logs and
tracebacks), and error messages name the variable, never its value. In production use a secret
manager that injects environment variables instead of a `.env` file.

## Migrations

The server applies migrations on start (`AUTO_MIGRATE=true`). Where migrations are a deploy
step, set `AUTO_MIGRATE=false` and run `uv run alembic upgrade head`. After changing a model:
`uv run alembic revision --autogenerate -m "what changed"`, review the file, commit it.
`tests/test_milestone4.py` fails if models and migrations drift apart.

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
  data/migrations/    Alembic migrations
  data/repositories/  domain <-> row translation
    campaigns.py      CampaignSnapshotRepository
  analytics/          pure functions, one module per analysis
    waste.py, negatives.py, harvesting.py, bids.py, budgets.py, summary.py
    service.py        fetch once from the provider, run everything
    reports.py        daily / weekly / executive, Markdown renderer
  providers/
    base.py           AdProvider interface every adapter implements
    registry.py       ADS_PROVIDER -> adapter
    mock/             sample data, one module per domain
    amazon/           Amazon adapter. The only place Amazon code may live
      settings.py     validated credentials (SecretStr)
      auth.py         Login with Amazon: consent URL, code exchange, cached tokens
      client.py       Ads API HTTP client, profiles
      cli.py          openads-amazon-auth login | check
```

Adding a domain such as keywords: create `keywords.py` in each of the three
packages and export its classes from each `__init__.py`. `tests/test_structure.py`
fails if a table is not registered.

## License

MIT
