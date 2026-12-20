"""`openads-reports`: pull performance reports into the database ahead of time.

    openads-reports fetch --all --refresh     every visible account, last 14 days, re-pulled
    openads-reports fetch --account UK        one account (id, country code or platform:id)
    openads-reports fetch --days 30
    openads-reports snapshot --all            record today's bids, budgets and states; reports what changed since last time

Each account's range ends on its own last complete day (its timezone decides), so a US
account and an Indian one are not cut at the same date.

Waits until the platform has built every report (Amazon: minutes to over half an hour),
then prints totals. Schedule `fetch --all --refresh` once a day and questions in Claude are
answered instantly from the database. Amazon keeps crediting sales to ads for 14 days after
a click, so --refresh is what keeps recent days accurate.
"""

import argparse
import asyncio
import sys
import time
from datetime import timedelta

from openads.analytics.brief import account_yesterday
from openads.config import get_settings
from openads.core.errors import OpenAdsError, ReportPendingError
from openads.core.models import Account
from openads.data.db import init_db, make_engine, make_session_factory
from openads.data.history import snapshot_account
from openads.mcp.sales_tools import _find_account
from openads.providers.registry import create_provider

POLL_SECONDS = 60
MAX_WAIT_MINUTES = 90


async def _targets(provider, settings, account: str | None, all_accounts: bool) -> list[Account]:
    """The accounts a command is about: every visible one, or the one named (default account if none)."""
    visible = await provider.get_accounts()
    if all_accounts:
        targets: list[Account] = visible
    else:
        wanted = account or settings.default_account_id
        if not wanted:
            raise OpenAdsError("Name an account with --account, or use --all.")
        targets = [_find_account(visible, wanted)]
    if not targets:
        raise OpenAdsError("No accounts are visible. Check the platform settings and ALLOWED_ACCOUNTS.")
    return targets


async def snapshot(account: str | None, all_accounts: bool = False) -> int:
    """Record today's snapshot for each account. Returns how many accounts failed."""
    settings = get_settings()
    engine = make_engine(settings.database_url)
    init_db(engine)
    session_factory = make_session_factory(engine)
    provider = create_provider(settings, session_factory)
    failed = 0
    for a in await _targets(provider, settings, account, all_accounts):
        try:
            r = await snapshot_account(session_factory, provider, a.id)
        except OpenAdsError as exc:
            failed += 1
            print(f"{a.id}: NOT recorded ({exc})")
            continue
        print(f"{a.id}: {r.campaigns} campaigns, {r.targets} targets, "
              f"{r.new_events} change{'s' if r.new_events != 1 else ''} since the last snapshot")
    return failed


async def fetch(account: str | None, days: int, refresh: bool, all_accounts: bool = False) -> int:
    """Returns how many accounts could not be fetched."""
    settings = get_settings()
    engine = make_engine(settings.database_url)
    init_db(engine)
    provider = create_provider(settings, make_session_factory(engine))
    targets = await _targets(provider, settings, account, all_accounts)

    ranges = {}
    for a in targets:
        end = account_yesterday(a)
        ranges[a.id] = (end - timedelta(days=days - 1), end)
        print(f"{a.name}: {ranges[a.id][0]} to {end}")

    failed: dict[str, str] = {}
    if refresh:  # request every account's jobs first so Amazon builds them side by side
        for a in targets:
            try:
                for job in await provider.refresh_reports(a.id, *ranges[a.id]):
                    print(f"  [{a.id}] requested {job}")
            except OpenAdsError as exc:
                failed[a.id] = str(exc)
                print(f"  [{a.id}] could not request reports: {exc}")

    def reads(a: Account):
        start, end = ranges[a.id]
        return {
            "campaigns": lambda: provider.get_daily_campaign_metrics(a.id, start, end),
            "targeting": lambda: provider.get_targeting_performance(a.id, start, end),
            "search terms": lambda: provider.get_search_terms(a.id, start, end),
            "placements": lambda: provider.get_placement_performance(a.id, start, end),
            "books": lambda: provider.get_advertised_product_performance(a.id, start, end),
        }

    work = {a.id: reads(a) for a in targets if a.id not in failed}
    done: dict[str, dict[str, list]] = {a.id: {} for a in targets}
    names = {a.id: a.name for a in targets}
    began = time.monotonic()
    while any(len(done[i]) < len(r) for i, r in work.items() if i not in failed):
        for acct_id, read_map in work.items():
            if acct_id in failed:
                continue
            for name, read in read_map.items():
                if name in done[acct_id]:
                    continue
                try:
                    done[acct_id][name] = await read()
                    print(f"  [{acct_id}] {name}: ready")
                except ReportPendingError:
                    pass
                except OpenAdsError as exc:
                    failed[acct_id] = str(exc)
                    print(f"  [{acct_id}] {name}: {exc}")
                    break
        waiting = [f"{names[i]}: {', '.join(n for n in r if n not in done[i])}"
                   for i, r in work.items() if i not in failed and len(done[i]) < len(r)]
        if waiting:
            waited = int((time.monotonic() - began) / 60)
            if waited >= MAX_WAIT_MINUTES:
                for i, r in work.items():
                    if i not in failed and len(done[i]) < len(r):
                        failed[i] = f"still waiting after {MAX_WAIT_MINUTES} minutes; run again later, nothing is lost"
                break
            print(f"  waiting ({waited} min so far): " + "; ".join(waiting))
            await asyncio.sleep(POLL_SECONDS)

    print()
    for a in targets:
        if a.id in failed:
            print(f"{a.name}: NOT fetched ({failed[a.id]})")
            continue
        daily = done[a.id]["campaigns"]
        spend = sum(r.spend.amount for r in daily)
        sales = sum(r.sales.amount for r in daily)
        print(f"{a.name}: impressions {sum(r.impressions for r in daily):,}  clicks {sum(r.clicks for r in daily):,}  "
              f"spend {spend:.2f}  orders {sum(r.orders for r in daily)}  sales {sales:.2f}  "
              f"ROAS {(sales / spend if spend else 0):.2f}  ({len(daily)} campaign-days)")
    return len(failed)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="openads-reports", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("fetch", help="pull reports into the database and wait until ready")
    f.add_argument("--account", help="account id, country code or platform:id; default DEFAULT_ACCOUNT_ID")
    f.add_argument("--all", action="store_true", help="every visible account (respects ALLOWED_ACCOUNTS)")
    f.add_argument("--days", type=int, default=14, help="days ending on each account's last complete day (default 14, max 95)")
    f.add_argument("--refresh", action="store_true", help="re-pull days already cached")
    sn = sub.add_parser("snapshot", help="record today's bids, budgets and states, and what changed since last time")
    sn.add_argument("--account", help="account id, country code or platform:id; default DEFAULT_ACCOUNT_ID")
    sn.add_argument("--all", action="store_true", help="every visible account (respects ALLOWED_ACCOUNTS)")
    args = parser.parse_args(argv)
    try:
        if args.command == "snapshot":
            failed = asyncio.run(snapshot(args.account, args.all))
        else:
            failed = asyncio.run(fetch(args.account, args.days, args.refresh, args.all))
    except OpenAdsError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    if failed:
        sys.exit(1)
