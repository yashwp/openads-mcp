# OpenAds MCP

Provider-agnostic advertising intelligence for Claude, built on the Model Context Protocol.
Amazon Ads first. Google Ads and Meta Ads next. No platform-specific logic in the core.

## Status

Version 0.3. Reads from three platforms, side by side:

| Platform | What is read | Results judged by |
|---|---|---|
| Amazon Ads (Sponsored Products) | Accounts in every marketplace, campaigns, keywords, targets, daily performance per campaign, target, search term and placement | Sales and ACOS |
| Google Ads | Accounts (directly or through a manager), campaigns, keywords, negatives, search terms, daily performance | Cost per result (CPA) |
| Meta Ads (Facebook, Instagram) | Ad accounts, campaigns, daily performance | Cost per result (CPA) |

Book sales: KDP royalties, orders and Kindle Unlimited pages from KDP report downloads, with
profit per book. One call answers "what should I do today?" across every connected account.
What counts as a result (sign-ups, leads, installs) is asked once per account and kept.
Nothing changes an ad account unless you switch writes on (off by default, Amazon only). Google and Meta are read-only.

| Tool | What it does |
|---|---|
| `get_daily_brief` | **The daily answer.** Every account: its own last complete day (by its timezone) vs the day before, delivery alerts, wasted spend, negatives, keywords to add, bid and budget changes, plus KDP royalties. Returns a ready to-do list |
| `get_daily_report` | **The short daily report.** One verdict line; month-to-date royalties, ad spend and net in dollars (and rupees), pace against the goal; best 3 and worst 5 campaigns judged against each book's break-even ACoS; at most 7 actions, biggest money first. Applies the 0.05-step and 3-day rules. Suggestions only |
| `propose_changes` | Turns today's report actions into checked plans, one per account, each with a one-time token. Leaves out any change that breaks a guardrail or whose bid moved since the report. **Applies nothing** |
| `get_dashboard_numbers` | The exact rows for the Parallel Tree KDP dashboard: month row, today's month-to-date row, one row per book (adding up to the month row). Upload as they are |
| `track_changes` | Takes today's snapshot of every campaign budget, state and keyword or target bid, and records what changed since the last one. Run daily (`openads-reports snapshot --all`) |
| `get_recent_changes` | Bid, budget and enabled/paused changes found between snapshots, plus the last change day per campaign |
| `today` (prompt) | Asks for the brief in a fixed, readable shape. `/openads:today` in the plugin |
| `connect_ad_platform`, `finish_connecting` | Log in to Amazon or Google from the chat. Multi-platform mode only |
| `list_conversion_options` | What an account can count as a result (conversion actions, leads, registrations), with recent counts |
| `set_account_goal` | Save what counts as a result for an account, its name ("sign-ups") and an optional target cost per result |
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
| `execute_plan` | Apply a plan with its one-time token, then refresh the change history and return a dashboard timeline line. **Registered only when `EXECUTION_ENABLED=true`** |

## Quick start

Pick the way you will use it. All three read the same data and run the same tools.

| You want | Do this | Time |
|---|---|---|
| Try it with sample data | `git clone`, `uv sync`, then `uv run openads` in a client that speaks MCP | 2 min |
| Claude Desktop or Claude Code on one computer | [Install for daily use](#install-for-daily-use-mac-or-windows) | 10 min |
| Claude on the web and phone | The desktop install above, then the [remote connector](#claude-on-the-web-and-phone-remote-connector-one-person) | +30 min |

Needs: Python 3.12 and [uv](https://docs.astral.sh/uv/). For real Amazon data you also need Amazon Ads API
access and a Login with Amazon security profile ([Amazon API access](#amazon-api-access)).

```powershell
git clone https://github.com/yashwp/openads-mcp.git
cd openads-mcp
uv sync
Copy-Item .env.example .env       # sample data until you add platform logins
uv run pytest -q                  # optional: 300+ tests, none touches the network
```

Claude Desktop config (local, stdio):

```json
"openads": {
  "command": "uv",
  "args": ["--directory", "D:/path/to/openads-mcp", "run", "openads"]
}
```

Then ask: **"What should I do in my ads today?"** That calls `get_daily_report`.

## Daily workflow

1. **KDP (book sellers):** download the Royalties Estimator report (This month) into Downloads. KDP has no API, so this
   step stays manual. The report imports it by itself.
2. **Reports ready:** Amazon takes 5 to 40 minutes to build a report. A scheduled pre-fetch (10:30 by default,
   [Windows tasks](#keep-it-running-windows)) asks for them early, so your question finds them cached.
3. **Ask** in chat: "What should I do in my ads today?" You get a verdict, month-to-date table, the best and worst
   campaigns against break-even ACoS, and at most 7 actions, biggest money first.
4. **Apply** the actions yourself in the Amazon console, or [let the server apply them after you approve](#applying-changes-off-by-default).
5. **Dashboard (optional):** `get_dashboard_numbers` returns the exact rows for a KDP dashboard.

The report applies fixed rules: bids move 0.05 at a time, a campaign changed in the last 3 days is left alone
(see `track_changes`), clicks with no sale mean audit the book page and never pause, and GBP, AUD and CAD are
converted with the rates in `FX_TO_USD`. Break-even ACoS per book is `BOOK_BREAK_EVEN`; a book without one is
named in the report and shown as Watch, never guessed.

Ads numbers end on the earliest last full day of any account (each account's own timezone decides its day), so a US
account still on yesterday is not shown as complete. Net after ads uses KDP royalties cut at that same day.

Run `track_changes` once a day so the 3-day rule sees changes. On Windows the installer's `OpenAds-Snapshot` task does it at 10:25.

## Applying changes (off by default)

Everything the server can change on Amazon: keyword bids, target bids (auto groups and ASINs), daily budgets, pausing a
campaign, and negative keywords (campaign or ad group level). Reads never change anything. A change goes through:

```
propose_changes / plan_actions -> guardrail check, before and after, one-time token
you say yes in chat           -> execute_plan(plan_id, token)
server applies, in order      -> reads each value back from Amazon, stops at the first failure
audit log + history refresh   -> get_audit_log, get_recent_changes, dashboard timeline line
```

To turn it on, add to `.env` and restart the server:

```
EXECUTION_ENABLED=true
```

For the remote connector also set `MCP_ALLOW_REMOTE_WRITES=true`. Over the connector, approving in chat is the only gate, so
anything that tricks the chat could ask for a change. Remote changes therefore get tighter limits (see the table under
the connector). Keep the token private.

**First real change:** make it one small bid on one low-spend campaign, read the plan, say yes, then check the new bid
in the Amazon console. Amazon's write formats here were built from its documentation and a fake server, not a live
account, so confirm the first one by eye.

If Amazon applies a change but still lists the old value, the server re-reads up to four times. If it still differs
it reports a failure and tells you to check the console. It never repeats the write.

## Install for daily use (Mac or Windows)

Runs on the user's own computer. Ad data and logins stay on it, in one folder (`~/.openads`).
The server talks only to Claude on that machine and to the ad platforms' APIs. No server of
ours is involved.

### What you need first

| Need | How |
|---|---|
| uv (runs the server, installs Python by itself) | See below |
| Claude | Claude Code, or Claude Desktop |
| API access for each ad platform | [Amazon](#amazon-api-access), [Google Ads](#google-ads-access), [Meta Ads](#meta-ads-access) |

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

1. "Connect my Google ads" (or Amazon). Claude gives a link; approve it. Google comes back to
   the computer by itself; Amazon needs the address the browser ends on pasted back. The login
   is saved in `~/.openads/.env`. Meta needs no login step: its token is a plugin setting.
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
   # Google Ads: OAuth client (Desktop app) from the Google Cloud project
   GOOGLE_ADS_CLIENT_ID=xxxxxxxx.apps.googleusercontent.com
   GOOGLE_ADS_CLIENT_SECRET=
   # Only when access goes through a manager account:
   # GOOGLE_ADS_LOGIN_CUSTOMER_ID=123-456-7890
   # Meta Ads: system user token with ads_read
   META_ADS_ACCESS_TOKEN=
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
         "args": ["--from", "git+https://github.com/yashwp/openads-mcp@v0.3.2", "openads"],
         "env": { "OPENADS_HOME": "~/.openads" }
       }
     }
   }
   ```

   On Windows use the `uvx.exe` path with doubled backslashes, for example
   `C:\\Users\\NAME\\.local\\bin\\uvx.exe`.
4. Quit and reopen Claude Desktop. In a chat: "Connect my Google ads" (and/or Amazon) and approve.
5. Ask "What should I do in my ads today?". The first brief asks what counts as a result in each
   account (sign-ups, leads, installs...) and remembers the answer.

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

### Claude on the web and phone (remote connector, one person)

Claude web and mobile cannot start a program on your computer. They call a public
HTTPS address instead. The server can serve that address from your own PC, and a free
Cloudflare Tunnel makes it reachable. Your ad logins stay in your `.env` and never leave the PC.
The PC must be on and awake, and the tunnel running, whenever you use it.

Settings (`MCP_TOKEN` and `MCP_PUBLIC_HOST` can live in your `.env`; `MCP_TRANSPORT=http` is set only by
`scripts/serve-remote.ps1`, so Claude Desktop keeps using stdio from the same `.env`):

| Setting | Meaning |
|---|---|
| `MCP_TRANSPORT=http` | Serve over http instead of stdio. Set by `scripts/serve-remote.ps1`, not in `.env` |
| `MCP_TOKEN` | Secret of 32+ characters. Every request must carry it |
| `MCP_PUBLIC_HOST` | The tunnel hostname, for example `ads.example.com`. Other Host names are refused |
| `MCP_PORT` | Local port, default 8765. `MCP_HOST` stays `127.0.0.1` |
| `MCP_ALLOW_REMOTE_WRITES` | Default off. Needed, together with `EXECUTION_ENABLED=true`, to apply changes over http |

The server refuses to start in http mode with a short token, or with `EXECUTION_ENABLED=true` unless
`MCP_ALLOW_REMOTE_WRITES=true` is also set. Remote mode is read-only by default.

**Applying changes over the connector (off by default).** With both switches on, approving in chat is the
only gate: anything that tricks the chat (a poisoned web page or file) could ask for a change, and a token
holder can call the tools directly. So remote changes get tighter limits than local ones, and the usual
limits still apply on top (plan token, 15 minute expiry, audit log):

| Remote limit | Default | Setting |
|---|---|---|
| Bid change per action | 20% | `REMOTE_MAX_BID_CHANGE` |
| Budget increase per action | 1.5x | `REMOTE_MAX_BUDGET_MULTIPLIER` |
| Applied actions per account per day | 10 | `REMOTE_MAX_ACTIONS_PER_DAY` |

These are never looser than the ordinary limits. Keep the token private; if it leaks, make a new one.
The token goes in the connector's request header (`Authorization: Bearer <token>` or
`X-API-Key: <token>`). If the form has no header field, put it in the URL path:
`https://<host>/<token>/mcp`. Request lines are never logged, since the path can hold the token.

Make a token:

```powershell
uv run --no-sync python -c "import secrets; print(secrets.token_urlsafe(32))"
```

**Set up the tunnel (once).** Needs a domain on a free Cloudflare account. Pick a random-looking subdomain.

1. Put `MCP_TOKEN=<token>` in `.env`.
2. `winget install Cloudflare.cloudflared`, then `cloudflared tunnel login` and choose your domain.
3. `cloudflared tunnel create openads`, then `cloudflared tunnel route dns openads ads-k7x2q9.example.com`.
4. Start the server: `.\scripts\serve-remote.ps1 -PublicHost ads-k7x2q9.example.com`
5. Start the tunnel in a second window: `cloudflared tunnel run --url http://127.0.0.1:8765 openads`
6. In claude.ai: Settings, Connectors, Add custom connector. URL `https://ads-k7x2q9.example.com/mcp`, header
   `X-API-Key: <token>` (or `Authorization: Bearer <token>`; no header field: use `https://<host>/<token>/mcp`).
7. Ask "list my ad accounts". If accounts come back, it works.

### Keep it running (Windows)

Steps 4 and 5 need to survive a restart. This registers three hidden tasks that run as you, only while you are logged in:

```powershell
.\scripts\install-windows-tasks.ps1 -PublicHost ads-k7x2q9.example.com
```

| Task | When | What |
|---|---|---|
| `OpenAds-Server` | At logon | The http server |
| `OpenAds-Tunnel` | At logon | The Cloudflare tunnel |
| `OpenAds-Snapshot` | Daily 10:25 (`-SnapshotTime`) | Runs `track_changes`: records bids, budgets and states so changes are dated |
| `OpenAds-Prefetch` | Daily 10:30 (`-PrefetchTime`) | Asks Amazon to build today's reports |

Add `-WhatIf` to preview. Remove them with `-Remove`. Logs: `logs\openads.log` (server) and `logs\tunnel.log` (tunnel).
The computer must be on, awake and online; if it sleeps, the connector fails until it wakes.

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
| Amazon changes (keyword and target bids, budgets, pause, negatives) | Built and tested against a fake Amazon only. Off by default. The first real change must be one small bid you approve; see [Applying changes](#applying-changes-off-by-default) |
| Google Ads, Meta Ads | Live reads. No changes: those stay with whoever manages the account. Keyword and bid suggestions are Amazon and Google search only |
| Google Performance Max search terms | Not read yet (they live in a separate view) |
| KDP sales | Manual download; the brief imports it. KDP has no API |
| Claude on the web and mobile | Through the [remote connector](#claude-on-the-web-and-phone-remote-connector-one-person): your computer must be on, awake and online |
| Scheduled cloud tasks | Cannot post into a Claude Project and cannot reach your computer. Ask the Project chat instead |

### Update

Plugin: `/plugin marketplace update openads`, then update the plugin when a new version is listed.
Desktop config: change `@v0.3.2` to the new version and restart Claude Desktop.
Database changes apply on next start.

### Google Ads access

Google retired developer tokens in September 2026: access now comes from the Google Cloud
project that owns the OAuth client. Done once, by an admin of the advertiser's Google account:

1. In [Google Cloud Console](https://console.cloud.google.com/), create a project and enable the
   Google Ads API.
2. OAuth consent screen: user type **Internal** if the company uses Google Workspace (no review,
   and logins do not expire after 7 days). External apps left in "Testing" log out every 7 days.
3. Credentials > Create OAuth client > **Desktop app**. Note the client ID and secret.
4. Google Ads API page in the project > Upgrade access level > **Explorer** (self-serve, reads
   production accounts, 2,880 requests a day: plenty for a daily brief). Basic or Standard only
   for heavy use.
5. Connect from the chat with a Google login that can see the company's Google Ads accounts.
   Use a manager account ID setting only if access goes through a manager (MCC).

### Meta Ads access

Done once, by an admin of the company's Meta Business:

1. [developers.facebook.com](https://developers.facebook.com/apps): create an app of type
   Business, owned by the company's Business, and add the Marketing API.
2. Business Settings > Users > System users: add one (role Employee), then Assign assets >
   the ad account > View performance.
3. Generate new token: pick the app, tick `ads_read`. Copy it into `META_ADS_ACCESS_TOKEN`
   (plugin setting or `~/.openads/.env`). Without an expiry set, it does not expire.

The token reaches only the ad accounts assigned to that system user, which makes it the
cleanest way to keep a laptop to one company's accounts. No App Review is needed for a
business's own ad accounts.

### What counts as a result

Book authors sell books: results are orders, judged by ACOS. Most other advertisers want
sign-ups, leads or installs, judged by cost per result. On Google and Meta the first brief
lists what each account records (Google conversion actions, Meta lead forms, registrations,
custom conversions) and Claude asks which ones count. The answer, a name for it ("sign-ups")
and an optional target cost per result are kept per account (`set_account_goal`).

| Platform | Before anyone answers |
|---|---|
| Google | Counts the account's primary conversion actions |
| Meta | Counts nothing: results show 0 until the question is answered |

### Amazon API access

Amazon gives API access per developer app (free, takes days to weeks):

1. Create a [Login with Amazon](https://developer.amazon.com/loginwithamazon/console/site/lwa/overview.html)
   security profile. Note its client ID and client secret.
2. Under Allowed Return URLs add an https address, for example `https://www.amazon.com`.
3. Apply for Amazon Ads API access with that profile, following
   [Amazon's onboarding guide](https://advertising.amazon.com/API/docs/en-us/guides/onboarding/overview).

Never paste the client secret into a chat. Pasting the address after a login is fine: its
one-time code expires in 5 minutes and is useless without the secret.

## Fewer permission prompts

Every tool tells the client whether it only reads (the standard MCP `readOnlyHint`). Reads, `plan_actions` and
`propose_changes` are marked read-only. The tools that only update the local database (`track_changes`,
`refresh_reports`, `import_sales_reports`, `sync_campaigns`, `set_account_goal`) are marked as changes but not
destructive. `execute_plan` is the only tool marked destructive, because it is the only one that changes the ad account.

In Claude, open the connector's tool permissions and set the read-only group to "Always allow" once. Leave
`execute_plan` on "Needs approval": that prompt is the one gate between a mistaken or tricked chat and a real bid
change. The wording of the settings differs between Claude Desktop, claude.ai and Claude Code; they all group tools by
these hints. A client that already cached the tool list needs a restart (or a removed and re-added connector) to see them.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| "Amazon is building the report" | Normal the first time you ask for a period. Ask again in 5 to 40 minutes. The pre-fetch avoids it |
| Connector says it cannot reach the server | Computer asleep, tunnel not running, or the server stopped. Check `Get-ScheduledTask OpenAds-*`, then `logs\tunnel.log` and `logs\openads.log` |
| `uv run` or `uv sync` fails with "access denied" on `openads.exe` | A server is running and holds the file. Stop it first (`Stop-Process -Name openads`), then sync. Do not sync while it runs |
| Two PowerShell windows appear at logon | The tasks were not registered through `scripts/run-hidden.vbs`. Re-run `install-windows-tasks.ps1` |
| Royalties are old | The KDP file in Downloads is old. Download a fresh Royalties Estimator report |
| Report numbers look wrong | Check `FX_TO_USD`, `USD_INR`, `BOOK_BREAK_EVEN` in `.env`. Compare the first week against a number you trust |
| "execute_plan" is missing | Writes are off. See [Applying changes](#applying-changes-off-by-default) |
| Over http: 401 | Missing or wrong token. 421: the Host name is not `MCP_PUBLIC_HOST` |
| A change was applied but the tool reported a failure | Amazon was slow to show it. Check the console, then run `track_changes` |
| A change was rejected after planning | The bid moved between planning and approval (for example you changed it in the console). Plan again |

Server log: `logs/openads.log` (or `~/.openads/logs/`). Set `OPENADS_LOG_LEVEL=DEBUG` for more. Secrets, tokens and
confirmation tokens are never logged.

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
| Over the remote connector: bid change / budget increase / actions per day | 20% / 1.5x / 10 | `REMOTE_MAX_BID_CHANGE`, `REMOTE_MAX_BUDGET_MULTIPLIER`, `REMOTE_MAX_ACTIONS_PER_DAY` |
| Apply changes over http | no | `MCP_ALLOW_REMOTE_WRITES=false` |

Changes Amazon supports: keyword bids, target bids (auto groups and ASINs), daily budgets, pausing a
campaign, and negative keywords (campaign or ad group level). Each is read back from Amazon after the write,
and reported as failed if Amazon's value differs. `propose_changes` turns the daily report's bid actions into
plans, leaving out any that break a guardrail or whose bid moved since the report. After `execute_plan` the
change history is refreshed (so the 3-day rule counts from today) and a timeline line is returned for the dashboard.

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
| `MCP_TRANSPORT` | `stdio` | `http` serves a remote connector. See "Claude on the web and phone" |
| `MCP_TOKEN`, `MCP_PUBLIC_HOST`, `MCP_PORT` | none, none, `8765` | Remote connector secret (32+ characters), tunnel hostname, local port |
| `MCP_ALLOW_REMOTE_WRITES` | `false` | With `EXECUTION_ENABLED`, allows changes over http, under the `REMOTE_MAX_*` limits |
| `FX_TO_USD`, `USD_INR` | KDP's rates, `92.6` | Conversion to dollars and rupees in the daily report |
| `ROYALTY_GOAL` | `1000` | Monthly royalty goal the report measures pace against |
| `BOOK_BREAK_EVEN` | built-in list | Break-even ACoS per book, for example `Tonsil-US=0.34`. A book without one is shown as Watch |
| `DASHBOARD_BOOKS` | built-in list | Names for `get_dashboard_numbers` book rows |
| `OPENADS_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO` or `WARNING`. Every tool call is logged (tool, account, time, and the reason when it fails) to the terminal and `logs/openads.log` next to the database. Only ids and dates are logged, never tokens |
| `DATABASE_URL` | SQLite file | See below |
| `AUTO_MIGRATE` | `true` | Apply migrations at startup |
| `TARGET_ACOS` | `0.40` | ACOS the analytics aim for. Set near breakeven: royalty / list price |
| `REPORTS_DIR` | `reports` next to the database | Where report files go |
| `REPORT_TIMEZONE` | `Asia/Kolkata` | Timezone shown in reports |
| `AMAZON_ADS_*` | none | Amazon: client id, secret, return URL, region; refresh token from the login |
| `GOOGLE_ADS_*` | none | Google: `CLIENT_ID`, `CLIENT_SECRET`, optional `LOGIN_CUSTOMER_ID`, `API_VERSION` (default `v26`); refresh token from the login |
| `META_ADS_*` | none | Meta: `ACCESS_TOKEN` (system user), optional `APP_SECRET`, `API_VERSION` (default `v27.0`) |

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
| Cost per result (Google, Meta) | Alert when a day's cost per result rises 50% over the day before, when it is 30% over the target, or when spend brings no results. Keyword, bid and budget suggestions need revenue and are left out |
| Delivery | Alert when a campaign with 100+ impressions the day before gets none, or falls by half |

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
uv run openads-reports fetch --all --days 14 --refresh
```

`--all` covers every visible account (`ALLOWED_ACCOUNTS` applies) and asks Amazon for all their
reports at once; `--account UK` does one. Each account's range ends on its own last complete day,
decided by its timezone. The command waits until every report is built.

To run it every morning, create a Windows Task Scheduler task that runs
`uv --directory C:/path/to/openads-mcp run openads-reports fetch --all --refresh` (macOS and
Linux: a cron job with the same command). Amazon keeps about 95 days of report data.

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
    actions.py        Action union: UpdateBid, UpdateTargetBid, PauseCampaign, AddNegativeKeyword, UpdateBudget
    goals.py          AccountGoal, ConversionOption: what counts as a result
  actions/            guardrails (tighter over http), planner (pure), executor, ActionService, followup (timeline line)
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
  data/history.py     daily snapshots and the changes found between them
  analytics/          pure functions, one module per analysis
    waste.py, negatives.py, harvesting.py, bids.py, budgets.py, summary.py
    service.py        fetch once from the provider, run everything
    reports.py        daily / weekly / executive, Markdown renderer
    brief.py          daily brief across accounts: alerts, to-do list
    royalties.py      royalty dashboard, profit per book
    daily_report.py   the short daily report: verdict, standing, campaign table, actions (pure)
    proposals.py      report actions -> checked plans awaiting approval
    dashboard_numbers.py  exact month, daily and per-book dashboard rows (pure)
  providers/
    base.py           AdProvider interface every adapter implements; ProviderLogin
    registry.py       ADS_PROVIDER(S) -> adapters, in-chat logins; sales report file -> parser
    multi.py          several platforms behind one AdProvider; amazon:US ids; allowlist; goals
    mock/             sample data, one module per domain
    amazon/           Amazon adapter. The only place Amazon code may live
      settings.py     validated credentials (SecretStr)
      auth.py         Login with Amazon: consent URL, code exchange, cached tokens
      client.py       Ads API HTTP client: profiles, paged lists, async reports
      mapping.py      Amazon JSON -> OpenAds models (pure)
      reports.py      report specs and the request, poll, cache cycle
      provider.py     AmazonProvider: region routing, reads, and writes with read-back
      login.py        in-chat login (connect_ad_platform)
      cli.py          openads-amazon-auth login | check
      kdp.py          KDP Reports workbook parser
    google/           Google Ads adapter (REST, GAQL). Reads only
      settings.py     OAuth client, optional manager id, API version
      auth.py         loopback login with PKCE, cached access tokens
      client.py       GAQL search with paging, error mapping
      mapping.py      Google rows -> OpenAds models (pure)
      provider.py     GoogleProvider: accounts via managers, conversion goals
    meta/             Meta Ads adapter (Graph API). Reads only
      settings.py     system user token, optional app secret, API version
      client.py       cursor paging, appsecret_proof, error mapping
      provider.py     MetaProvider: ad accounts, campaigns, insights, action-type goals
  paths.py            OPENADS_HOME: where settings, logins and the database live
  xlsx.py             minimal .xlsx reader (standard library)
scripts/              serve-remote.ps1, run-hidden.vbs, install-windows-tasks.ps1 (remote connector on Windows)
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
