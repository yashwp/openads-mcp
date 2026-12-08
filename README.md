# OpenAds MCP

Provider-agnostic advertising intelligence for Claude, built on the Model Context Protocol.
Amazon Ads first. Google Ads and Meta Ads next. No platform-specific logic in the core.

## Status

Milestone 6.5: live Amazon reads. Accounts in every marketplace, campaigns with delivery
status, bidding strategy and top-of-search adjustment, keywords, auto-targeting groups and
product targets with bids, and daily performance per campaign, target, search term and
placement, cached in the database. Book sales: KDP royalties, orders and Kindle Unlimited
pages imported from KDP report downloads, with profit per book (royalty minus ad spend).
Actions (Milestone 6) run on mock data; Amazon writes are not enabled yet.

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
| `get_accounts` | Every account (one per marketplace) with currency |
| `get_targets` | Auto groups (close, loose, substitutes, complements), product and category targets, with bids |
| `get_campaign_performance` | Per campaign over a range, including Kindle pages read from ads |
| `get_daily_performance` | Per campaign per day |
| `compare_days` | Each campaign on a day against the day before, biggest movement first |
| `get_targeting_performance` | Per keyword and target: bid, impressions, clicks, spend, orders, sales, ACOS |
| `get_placement_performance` | Top of search, rest of search, product pages per campaign |
| `refresh_reports` | Re-pull cached performance (sales keep arriving for 14 days) |
| `import_sales_reports` | Import every `KDP_*.xlsx` from `SALES_IMPORT_DIR`. Re-imports replace their dates |
| `get_royalty_dashboard` | Royalties per currency, orders, last day's orders, KENP pages, per book and marketplace |
| `get_book_profit` | Per book in one marketplace: KDP royalty minus ad spend, with ad sales and orders |
| `get_negative_keywords` | Terms currently blocked |
| `plan_actions` | Check changes against live state and guardrails. `review` or `dry_run` (logs as simulated) |
| `get_audit_log` | Every dry run and applied, rejected, failed or skipped change |
| `execute_plan` | Apply a plan with its one-time token. **Registered only when `EXECUTION_ENABLED=true`** |

## Quick start

Runs on your own computer. Your ad data and credentials stay on it: the server talks only to
Claude on the same machine and to the Amazon Ads API.

### 1. Install

Needs [git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/)
(uv installs the right Python by itself).

```bash
git clone https://github.com/yashwp/openads-mcp.git
cd openads-mcp
uv sync
cp .env.example .env        # Windows PowerShell: Copy-Item .env.example .env
```

Out of the box it runs on built-in sample data (`ADS_PROVIDER=mock`) with a local SQLite
file, so you can try every tool before connecting a real account.

### 2. Connect it to Claude

Use the full path of the `openads-mcp` folder you cloned. `--directory` makes the server
read `.env` and keep its database in that folder.

**Claude Code:**

```bash
claude mcp add openads -- uv --directory /full/path/to/openads-mcp run openads
```

**Claude Desktop:** Settings > Developer > Edit Config, then add to `claude_desktop_config.json`
and restart Claude Desktop:

```json
{
  "mcpServers": {
    "openads": {
      "command": "uv",
      "args": ["--directory", "/full/path/to/openads-mcp", "run", "openads"]
    }
  }
}
```

On Windows double every backslash in the JSON path: `C:\\Users\\you\\openads-mcp`. If Claude cannot find `uv`, put
its full path in `command` (`where uv` on Windows, `which uv` on macOS and Linux).

Try it: ask Claude "list my campaigns" or "find wasted spend for the last 30 days".

### 3. Connect your Amazon Ads account

Amazon gives API access per developer, so each user needs their own approval (free, takes
days to weeks):

1. Create a [Login with Amazon](https://developer.amazon.com/loginwithamazon/console/site/lwa/overview.html)
   security profile. Note its client ID and client secret.
2. Apply for Amazon Ads API access with that profile, following
   [Amazon's onboarding guide](https://advertising.amazon.com/API/docs/en-us/guides/onboarding/overview).
   Use the same Amazon account that owns your ad accounts.
3. When approved, follow [Amazon setup](#amazon-setup-once-api-access-is-approved) below.

Never paste the client secret or refresh token into a chat with Claude or anyone else.

### 4. Book sales (KDP authors, optional)

Download any report from KDP Reports into your Downloads folder, then ask Claude to
"import my KDP reports". See [Book sales](#book-sales-kdp).

### Limits today

| Area | State |
|---|---|
| Amazon reads (campaigns, keywords, targets, performance, search terms, placements) | Live |
| Amazon changes (bids, budgets, pause, negatives) | Not enabled. Plans and dry runs work; applying them works on sample data only |
| Platforms | Amazon Sponsored Products only. Google and Meta not built |
| KDP sales | Manual download, then import. KDP has no API |

### Update

```bash
git pull
uv sync
```

Database changes apply on next start.

## Actions and guardrails

```
plan_actions(review)   -> verdict per action, before/after, token if all pass. Nothing logged.
plan_actions(dry_run)  -> same, plus "simulated" rows in the audit log. Ad account untouched.
execute_plan(id, token)-> re-checks against live state, applies in order, stops at first failure.
```

| Guardrail | Default | Setting |
|---|---|---|
| Bid change per action | 30% | `MAX_BID_CHANGE=0.30` |
| Budget increase per action | 2x | `MAX_BUDGET_MULTIPLIER=2.0` |
| Applied actions per account per UTC day | 50 | `MAX_ACTIONS_PER_DAY=50` |
| Minimum bid / daily budget | 0.02 / 1.00 | `MIN_BID`, `MIN_DAILY_BUDGET` |
| Plan lifetime | 15 min | `PLAN_TTL_MINUTES=15` |
| Execute tool exists | no | `EXECUTION_ENABLED=false` |

Also refused: duplicate targets in one plan, negatives that already exist, pausing a
campaign that is not enabled. The token is single use and stored only as a SHA-256 hash.
It binds execution to the exact plan reviewed. Your approval comes from the separate
`execute_plan` call, which your MCP client asks you to allow.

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
5. Set `ADS_PROVIDER=amazon` and `DEFAULT_ACCOUNT_ID=US` (or a profile id).

Account ids are Amazon profile ids. A country code (`US`, `UK`, `CA`, `AU`) works too when the
country has one profile. One login covers every region; each account is routed to its region.

### Reports take time

Amazon builds performance reports in the background, usually 5 to 40 minutes. The first
question about new days answers "still building, ask again later" and starts the job. Every
row is stored per day, so later questions about any range inside it are instant.

Pull ahead of time, and refresh the last 14 days daily (Amazon keeps crediting sales to ads
for 14 days after a click):

```powershell
uv run openads-reports fetch --account US --days 14 --refresh
```

To run it every morning, create a Windows Task Scheduler task that runs that command with
the `openads-mcp` folder as the start folder (macOS and Linux: a cron job). Amazon keeps about 95 days of report data.

KDP royalties and organic sales are not in any Amazon API. Ads data covers sales attributed
to ads only; the next section adds the rest.

## Book sales (KDP)

KDP has no public API. Its report site's download link works only with your logged-in browser
session, and OpenAds never handles your Amazon login, so sales come in as downloads:

1. In KDP Reports, download any report (Orders, KENP or Royalties Estimator) for the days you
   want. Each download is the same workbook with every sheet, named `KDP_*.xlsx`.
2. Import from your Downloads folder (`SALES_IMPORT_DIR`):

```powershell
uv run openads-sales import
uv run openads-sales dashboard
```

Or ask Claude to "import my KDP reports". A file replaces stored sales for the dates it covers,
so downloading this month again each day keeps estimates current and never double counts. An
unchanged file is skipped. Royalties stay in each marketplace's currency.

`get_book_profit` joins KDP royalties to ad spend per ASIN for one ad account's marketplace.
Kindle Unlimited page royalties are not in KDP's export, so only pages read are shown.

Secrets are read only from the environment or `.env`, held as `SecretStr` (masked in logs and
tracebacks), and error messages name the variable, never its value. In production use a secret
manager that injects environment variables instead of a `.env` file.

## Migrations

The server applies migrations on start (`AUTO_MIGRATE=true`). Where migrations are a deploy
step, set `AUTO_MIGRATE=false` and run `uv run alembic upgrade head`. After changing a model:
`uv run alembic revision --autogenerate -m "what changed"`, review the file, commit it.
`tests/test_milestone4.py` fails if models and migrations drift apart.

## Run

For development:

```bash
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
    targets.py        Target, TargetKind, TargetingPerformance
    accounts.py       Account
    sales.py          RoyaltyLine, OrderLine, PagesReadLine, SalesImport (publisher sales)
    actions.py        Action union: UpdateBid, PauseCampaign, AddNegativeKeyword, UpdateBudget
  actions/            Phase 2: guardrails, planner (pure), executor, ActionService
  data/models/        SQLAlchemy tables (every module must be imported in __init__.py)
    base.py           Base and portability rules
    campaigns.py      CampaignSnapshot
    actions.py        ActionPlanRow, AuditLogRow (append-only)
    reports.py        ReportRequestRow, ReportDayRow (Amazon report cache)
    sales.py          SalesImportRow, RoyaltyLineRow, OrderLineRow, PagesReadRow
  data/migrations/    Alembic migrations
  data/repositories/  domain <-> row translation
    campaigns.py      CampaignSnapshotRepository
    actions.py        ActionPlanRepository, AuditLogRepository
    reports.py        ReportStore: cached days, running jobs, rows
    sales.py          SalesRepository: replace a date range, read ranges
  data/sales_import.py  find and import report files
  analytics/          pure functions, one module per analysis
    waste.py, negatives.py, harvesting.py, bids.py, budgets.py, summary.py
    service.py        fetch once from the provider, run everything
    reports.py        daily / weekly / executive, Markdown renderer
    royalties.py      royalty dashboard, profit per book
  providers/
    base.py           AdProvider interface every adapter implements
    registry.py       ADS_PROVIDER -> adapter; sales report file -> parser
    mock/             sample data, one module per domain
    amazon/           Amazon adapter. The only place Amazon code may live
      settings.py     validated credentials (SecretStr)
      auth.py         Login with Amazon: consent URL, code exchange, cached tokens
      client.py       Ads API HTTP client: profiles, paged lists, async reports
      mapping.py      Amazon JSON -> OpenAds models (pure)
      reports.py      report specs and the request, poll, cache cycle
      provider.py     AmazonProvider: region routing, reads
      cli.py          openads-amazon-auth login | check
      kdp.py          KDP Reports workbook parser
  xlsx.py             minimal .xlsx reader (standard library)
```

Adding a domain such as keywords: create `keywords.py` in each of the three
packages and export its classes from each `__init__.py`. `tests/test_structure.py`
fails if a table is not registered.

## License

MIT
