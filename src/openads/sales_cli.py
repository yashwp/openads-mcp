"""`openads-sales`: import KDP report downloads and print the royalty dashboard.

    openads-sales import                     every KDP_*.xlsx in SALES_IMPORT_DIR (default ~/Downloads)
    openads-sales import FILE [FILE ...]     specific files
    openads-sales import --reimport          import unchanged files again
    openads-sales dashboard                  month to date, from the imported data

KDP has no API: download any report from KDP Reports (each holds every sheet),
then import. A file replaces stored sales for the dates it covers.
"""

import argparse
import sys
from datetime import date
from pathlib import Path

from openads.analytics.royalties import build_royalty_dashboard
from openads.config import get_settings
from openads.core.errors import OpenAdsError
from openads.data.db import init_db, make_engine, make_session_factory
from openads.data.repositories.sales import SalesRepository
from openads.data.sales_import import find_sales_files, import_sales_files


def _money(items) -> str:
    return ", ".join(f"{m.currency} {m.amount:,.2f}" for m in items) or "0"


def run_import(session_factory, files: list[Path], reimport: bool) -> None:
    if not files:
        folder = get_settings().sales_import_dir
        files = find_sales_files(folder)
        if not files:
            raise OpenAdsError(f"No KDP_*.xlsx files in {folder}.")
    for r in import_sales_files(session_factory, files, force=reimport):
        state = "skipped, already imported" if r.skipped else "imported"
        print(f"{r.file_name}: {r.start_date} to {r.end_date}, {r.royalty_lines} royalty lines, "
              f"{r.order_lines} order lines, {r.pages_read_lines} KENP lines ({state})")


def show_dashboard(session_factory, start: date | None, end: date | None) -> None:
    with session_factory() as session:
        repo = SalesRepository(session)
        through = repo.latest_day()
        if through is None:
            raise OpenAdsError("No sales imported yet. Run: openads-sales import")
        last = end or through
        first = start or last.replace(day=1)
        d = build_royalty_dashboard(first, last, repo.royalties(first, last), repo.orders(first, last),
                                    repo.pages_read(first, last), through, repo.last_import())
    print(f"{d.start_date} to {d.end_date} (data through {d.data_through})")
    print(f"Royalties {_money(d.royalties)} | orders {d.orders} | net units {d.net_units} | KENP {d.pages_read}")
    print(f"Last day {d.last_day}: {d.last_day_orders} orders, royalties {_money(d.last_day_royalties)}")
    print("\nBy book:")
    for b in d.books:
        print(f"  {b.asin or '-':<12} {b.title[:50]:<50} orders {b.orders:>4}  units {b.net_units:>4}  {_money(b.royalties)}")
    print("\nBy marketplace:")
    for m in d.marketplaces:
        print(f"  {m.marketplace:<16} {m.country_code or '-':<3} orders {m.orders:>4}  units {m.net_units:>4}  {_money(m.royalties)}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="openads-sales", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    i = sub.add_parser("import", help="import KDP report downloads")
    i.add_argument("files", nargs="*", type=Path, help="files to import; default every KDP_*.xlsx in SALES_IMPORT_DIR")
    i.add_argument("--reimport", action="store_true", help="import files again even if unchanged")
    d = sub.add_parser("dashboard", help="print royalties, orders and splits")
    d.add_argument("--start", type=date.fromisoformat, help="first day, YYYY-MM-DD; default 1st of the month")
    d.add_argument("--end", type=date.fromisoformat, help="last day; default latest imported day")
    args = parser.parse_args(argv)

    settings = get_settings()
    engine = make_engine(settings.database_url)
    if settings.auto_migrate:
        init_db(engine)
    session_factory = make_session_factory(engine)
    try:
        if args.command == "import":
            run_import(session_factory, args.files, args.reimport)
        else:
            show_dashboard(session_factory, args.start, args.end)
    except OpenAdsError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
