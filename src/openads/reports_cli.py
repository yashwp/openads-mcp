"""`openads-reports`: pull performance reports into the database ahead of time.

    openads-reports fetch                    last 14 days, default account, cached days kept
    openads-reports fetch --refresh          re-pull them (sales keep arriving for 14 days)
    openads-reports fetch --account UK --days 30

Waits until the platform has built every report (Amazon: minutes to over half
an hour), then prints totals. Schedule `fetch --refresh` once a day and
questions in Claude are answered instantly from the database.
"""

import argparse
import asyncio
import sys
import time
from datetime import UTC, datetime, timedelta

from openads.config import get_settings
from openads.core.errors import OpenAdsError, ReportPendingError
from openads.data.db import init_db, make_engine, make_session_factory
from openads.providers.registry import create_provider

POLL_SECONDS = 60
MAX_WAIT_MINUTES = 90


async def fetch(account: str | None, days: int, refresh: bool) -> None:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    init_db(engine)
    provider = create_provider(settings, make_session_factory(engine))
    acct = account or settings.default_account_id
    end = datetime.now(UTC).date() - timedelta(days=1)
    start = end - timedelta(days=days - 1)
    print(f"Account {acct}, {start} to {end}")

    if refresh:
        for job in await provider.refresh_reports(acct, start, end):
            print(f"  requested {job}")

    reads = {
        "campaigns": lambda: provider.get_daily_campaign_metrics(acct, start, end),
        "targeting": lambda: provider.get_targeting_performance(acct, start, end),
        "search terms": lambda: provider.get_search_terms(acct, start, end),
        "placements": lambda: provider.get_placement_performance(acct, start, end),
        "books": lambda: provider.get_advertised_product_performance(acct, start, end),
    }
    done: dict[str, list] = {}
    began = time.monotonic()
    while len(done) < len(reads):
        for name, read in reads.items():
            if name in done:
                continue
            try:
                done[name] = await read()
                print(f"  {name}: ready")
            except ReportPendingError:
                pass
        if len(done) < len(reads):
            waited = int((time.monotonic() - began) / 60)
            if waited >= MAX_WAIT_MINUTES:
                raise OpenAdsError(f"Still waiting after {MAX_WAIT_MINUTES} minutes; run again later, nothing is lost.")
            print(f"  waiting for {', '.join(n for n in reads if n not in done)} ({waited} min so far)")
            await asyncio.sleep(POLL_SECONDS)

    daily = done["campaigns"]
    spend = sum(r.spend.amount for r in daily)
    sales = sum(r.sales.amount for r in daily)
    print(f"\nImpressions {sum(r.impressions for r in daily):,}  clicks {sum(r.clicks for r in daily):,}  "
          f"spend {spend:.2f}  orders {sum(r.orders for r in daily)}  sales {sales:.2f}  "
          f"ROAS {(sales / spend if spend else 0):.2f}")
    print(f"Rows: {len(daily)} campaign-days, {len(done['targeting'])} targets, "
          f"{len(done['search terms'])} search terms, {len(done['placements'])} placement rows, "
          f"{len(done['books'])} book rows")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="openads-reports", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("fetch", help="pull reports into the database and wait until ready")
    f.add_argument("--account", help="account id or country code; default DEFAULT_ACCOUNT_ID")
    f.add_argument("--days", type=int, default=14, help="days ending yesterday (default 14, max 95)")
    f.add_argument("--refresh", action="store_true", help="re-pull days already cached")
    args = parser.parse_args(argv)
    try:
        asyncio.run(fetch(args.account, args.days, args.refresh))
    except OpenAdsError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
