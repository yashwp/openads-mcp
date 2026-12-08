# OpenAds MCP

Provider-agnostic advertising intelligence for Claude, built on the Model Context Protocol.
Amazon Ads first. Google Ads and Meta Ads next. No platform-specific logic in the core.

## Status

Version 0.2. Amazon Ads (Sponsored Products) is live for reads: accounts in every marketplace,
campaigns, keywords, targets, and daily performance per campaign, target, search term and
placement. Book sales: KDP royalties, orders and Kindle Unlimited pages from KDP report
downloads, with profit per book. One call answers "what should I do today?" across every
connected account. Several platforms can run side by side; Google Ads and Meta Ads adapters
are next. Changes to ad accounts are planned and dry-run only (Amazon writes are not enabled).

| Tool | What it does |
|---|---|
| `get_daily_brief` | **The daily answer.** Every account: yesterday vs the day before, delivery alerts, wasted spend, negatives, keywords to add, bid and budget changes, plus KDP royalties. Returns a ready to-do list |
| `today` (prompt) | Asks for the brief in a fixed, readable shape. `/openads:today` in the plugin |
| `connect_ad_platform`, `finish_connecting` | Log in to a platform from the chat. Multi-platform mode only |
| `get_accounts` | Every account (one per marketplace) with currency |
| `get_campaigns`, `get_campaign` | Campaigns for an account |
| `get_keywords` | Keywords with match type, state and bid |
| `get_targets` | Auto groups, product and category targets, with bids |
| `get_search_terms` | Shopper queries with CTR, CPC, ACOS, ROAS over a date range |
| `get_campaign_performance` | Per campaign over a range, including Kindle pages read from ads |
| `get_daily_performance` | Per campaign per day |
| `compare_days` | Each campaign on a day against the day before, biggest movement first |
| `get_targeting_performance` | Per keyword and target: bid, impressions, clicks, spend, orders, sales, ACOS |
| `get_placement_performance` | Top of search, rest of search, product pages per campaign |
| `refresh_reports` | Re-pull cached performance (sales keep arriving for 14 days) |
| `find_wasted_spend` | Search terms with enough clicks and no orders |
| `suggest_negative_keywords` | Wasted terms to block as negative exact, per campaign |
| `find_keyword_harvest` | Converting terms at or under target ACOS to add as exact keywords |
| `suggest_bid_changes` | Bids steered toward target ACOS, at most 30% per step |
| `suggest_budget_changes` | Profitable, budget-capped campaigns, at most 2x |
| `generate_report` | Daily, weekly or executive report, saved as Markdown |
| `sync_campaigns` | Snapshot today's campaigns into the database. Idempotent per UTC day |
| `import_sales_reports` | Import every `KDP_*.xlsx` from `SALES_IMPORT_DIR`. Re-imports replace their dates |
| `get_royalty_dashboard` | Royalties per currency, orders, last day's orders, KENP pages, per book and marketplace |
| `get_book_profit` | Per book in one marketplace: KDP royalty minus ad spend, with ad sales and orders |
| `get_negative_keywords` | Terms currently blocked |
| `plan_actions` | Check changes against live state and guardrails. `review` or `dry_run` (logs as simulated) |
| `get_audit_log` | Every dry run and applied, rejected, failed or skipped change |
| `execute_plan` | Apply a plan with its one-time token. **Registered only when `EXECUTION_ENABLED=true`** |

## Install for daily use (Mac or Windows)

Runs on the user's own computer. Ad data and logins stay on it, in one folder (`~/.openads`).
The server talks only to Claude on that machine and to the ad platforms' APIs. No server of
ours is involved.

### What you need first

| Need | How |
|---|---|
| uv (runs the server, installs Python by itself) | See below |
| Claude | Claude Code, or Claude Desktop |
| API access for each ad platform | Amazon: see [Amazon API access](#amazon-api-access). Google Ads and Meta Ads: planned |

Install uv on a Mac (Terminal):

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

On Windows (PowerShell):

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

On a Mac the first run may ask to install the Command Line Tools (for `git`). Accept it.

### Option 1: Claude Code plugin

In Claude Code (terminal, or the Code tab of Claude Desktop):

```
/plugin marketplace add yashwp/openads-mcp
/plugin install openads@openads
```

Claude asks for the plugin settings. Fill in only the platforms you use and leave the rest
empty. The client secret goes to the system keychain. Then, in a chat:

1. "Connect my Amazon ads." Claude gives a link. Approve, then paste back the address the
   browser ends on (a blank or error page is expected). The login is saved in `~/.openads/.env`.
2. `/openads:today`, or just ask "What should I do in my ads today?".

### Option 2: Claude Desktop chat (set up once, then no terminal)

For people who use the normal Claude Desktop chat. Someone technical does steps 1 to 4 once.

1. Install uv (above). Find `uvx`: `which uvx` on Mac (usually `/Users/NAME/.local/bin/uvx`),
   `where uvx` on Windows.
2. Create the settings file. Mac:

   ```bash
   mkdir -p ~/.openads && touch ~/.openads/.env && chmod 600 ~/.openads/.env && open -e ~/.openads/.env
   ```

   Put in it only the platforms this person uses:

   ```bash
   ADS_PROVIDERS=auto
   DEFAULT_ACCOUNT_ID=
   # Amazon Ads, from the Login with Amazon security profile
   AMAZON_ADS_CLIENT_ID=amzn1.application-oa2-client.xxxxxxxx
   AMAZON_ADS_CLIENT_SECRET=
   AMAZON_ADS_REDIRECT_URI=https://www.amazon.com
   AMAZON_ADS_REGION=na
   # Optional: show only these accounts
   # ALLOWED_ACCOUNTS=amazon:US
   # Not a book publisher? Hide the KDP tools.
   # SALES_ENABLED=false
   ```

3. Claude Desktop > Settings > Developer > Edit Config. Add this, with the full `uvx` path from step 1:

   ```json
   {
     "mcpServers": {
       "openads": {
         "command": "/Users/NAME/.local/bin/uvx",
         "args": ["--from", "git+https://github.com/yashwp/openads-mcp@v0.2.0", "openads"],
         "env": { "OPENADS_HOME": "~/.openads" }
       }
     }
   }
   ```

   On Windows use the `uvx.exe` path with doubled backslashes, for example
   `C:\\Users\\NAME\\.local\\bin\\uvx.exe`.
4. Quit and reopen Claude Desktop. In a chat: "Connect my Amazon ads", approve, paste back the address.

After that the person only asks Claude: "What should I do in my ads today?"

### Setting it up on someone else's laptop

Each computer has its own `~/.openads`. Nothing is shared between machines, so what one
person sees depends only on the logins made on their computer.

| To keep them to their own accounts | Why |
|---|---|
| Connect with **their** company's ad login, not yours | A platform login shows every account it can reach. Yours would show your other businesses too |
| Use their company's own API app (client ID and secret) where possible | Then nothing of yours is on their machine at all |
| Set `ALLOWED_ACCOUNTS` | A second lock: other accounts are hidden and answer "not found" |

Whoever uses the laptop can read `~/.openads/.env`. It is their file. Put only their
company's credentials there.

### Where things are kept

| What | Where |
|---|---|
| Settings and platform logins | `~/.openads/.env` (owner-only on Mac). The plugin keeps the client secret in the keychain instead |
| Cached reports, sales, audit log | `~/.openads/openads.db` (SQLite) |
| Saved Markdown reports | `~/.openads/reports/` |

To remove everything: uninstall the plugin (or delete the `openads` block from the Desktop
config) and delete `~/.openads`.

### Book sales (KDP authors, optional)

Download any report from KDP Reports into your Downloads folder. The daily brief imports new
downloads by itself. See [Book sales](#book-sales-kdp).

### Limits today

| Area | State |
|---|---|
| Amazon reads (campaigns, keywords, targets, performance, search terms, placements) | Live |
| Amazon changes (bids, budgets, pause, negatives) | Not enabled. Plans and dry runs work; applying them works on sample data only |
| Google Ads, Meta Ads | Planned. The server already runs several platforms side by side; each needs its adapter |
| KDP sales | Manual download; the brief imports it. KDP has no API |
| Claude on the web and mobile | Not supported: they cannot start a program on your computer |

### Update

Plugin: `/plugin marketplace update openads`, then update the plugin when a new version is listed.
Desktop config: change `@v0.2.0` to the new version and restart Claude Desktop.
Database changes apply on next start.

### Amazon API access

Amazon gives API access per developer app (free, takes days to weeks):

1. Create a [Login with Amazon](https://developer.amazon.com/loginwithamazon/console/site/lwa/overview.html)
   security profile. Note its client ID and client secret.
2. Under Allowed Return URLs add an https address, for example `https://www.amazon.com`.
3. Apply for Amazon Ads API access with that profile, following
   [Amazon's onboarding guide](https://advertising.amazon.com/API/docs/en-us/guides/onboarding/overview).

Never paste the client secret into a chat. Pasting the address after a login is fine: its
one-time code expires in 5 minutes and is useless without the secret.

## For development

```bash
git clone https://github.com/yashwp/openads-mcp.git
cd openads-mcp
uv sync
cp .env.example .env        # Windows PowerShell: Copy-Item .env.example .env
uv run pytest
```

Without `OPENADS_HOME` the server reads `./.env` and keeps its database in the current folder.
It runs on built-in sample data (`ADS_PROVIDER=mock`), so every tool works before any real
account is connected. To use a local checkout from Claude Code:

```bash
claude mcp add openads -- uv --directory /full/path/to/openads-mcp run openads
```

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

Developer mode: copy `.env.example` to `.env`. Installed mode: `~/.openads/.env`.

| Setting | Default | Meaning |
|---|---|---|
| `OPENADS_HOME` | unset | Installed mode: settings from `OPENADS_HOME/.env`, database and reports in that folder. `~` works |
| `ADS_PROVIDERS` | unset | `auto` (every platform with credentials) or a list like `amazon,mock`. Account ids become `amazon:US` |
| `ADS_PROVIDER` | `mock` | Single-platform mode, used when `ADS_PROVIDERS` is unset: `mock` or `amazon` |
| `ALLOWED_ACCOUNTS` | empty | Comma-separated ids, aliases or names. Every other account is hidden |
| `DEFAULT_ACCOUNT_ID` | `mock-us` | Used when a tool call names no account. Empty: the only account, if there is one |
| `SALES_ENABLED` | `true` | KDP tools. `false` for advertisers who are not book publishers |
| `DATABASE_URL` | SQLite file | See below |
| `AUTO_MIGRATE` | `true` | Apply migrations at startup |
| `TARGET_ACOS` | `0.40` | ACOS the analytics aim for. Set near breakeven: royalty / list price |
| `REPORTS_DIR` | `reports` next to the database | Where report files go |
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

## Amazon setup from a terminal (developer mode)

In installed mode, connect from the chat instead ("Connect my Amazon ads"). From a checkout:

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
    brief.py          daily brief across accounts: alerts, to-do list
    royalties.py      royalty dashboard, profit per book
  providers/
    base.py           AdProvider interface every adapter implements; ProviderLogin
    registry.py       ADS_PROVIDER(S) -> adapters, in-chat logins; sales report file -> parser
    multi.py          several platforms behind one AdProvider; amazon:US ids; allowlist
    mock/             sample data, one module per domain
    amazon/           Amazon adapter. The only place Amazon code may live
      settings.py     validated credentials (SecretStr)
      auth.py         Login with Amazon: consent URL, code exchange, cached tokens
      client.py       Ads API HTTP client: profiles, paged lists, async reports
      mapping.py      Amazon JSON -> OpenAds models (pure)
      reports.py      report specs and the request, poll, cache cycle
      provider.py     AmazonProvider: region routing, reads
      login.py        in-chat login (connect_ad_platform)
      cli.py          openads-amazon-auth login | check
      kdp.py          KDP Reports workbook parser
  paths.py            OPENADS_HOME: where settings, logins and the database live
  xlsx.py             minimal .xlsx reader (standard library)
plugin/               Claude Code plugin: manifest with install-time settings, /openads:today
.claude-plugin/       marketplace listing for `/plugin marketplace add yashwp/openads-mcp`
```

Adding a platform (Google, Meta): an `AdProvider` subclass in `providers/<name>/`, a factory, status
check and optional `ProviderLogin` in `registry.py`, and its settings in `plugin.json`. Tools,
analytics and the daily brief need no change.

Adding a domain such as keywords: create `keywords.py` in each of the three
packages and export its classes from each `__init__.py`. `tests/test_structure.py`
fails if a table is not registered.

## License

MIT
