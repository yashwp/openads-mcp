"""Book sales tools: import publisher reports, the royalty dashboard, and profit per book.

Publishers like KDP have no API, so sales arrive as report downloads. The
import tool reads only from the configured SALES_IMPORT_DIR folder, never a
path passed in a tool call.
"""

import asyncio
from datetime import date, timedelta

from fastmcp import FastMCP

from openads.analytics.royalties import BookProfitReport, RoyaltyDashboard, build_book_profit, build_royalty_dashboard
from openads.core.errors import InvalidRequestError, NotFoundError, OpenAdsError
from openads.core.models import Account, SalesImportResult
from openads.data.repositories.sales import SalesRepository
from openads.data.sales_import import find_sales_files, import_sales_files


def register_sales_tools(mcp: FastMCP, deps) -> None:
    from openads.mcp.tools import _call

    async def run[T](fn, *args) -> T:
        # Database and file work is blocking; keep it off the event loop.
        return await asyncio.to_thread(fn, *args)

    def dashboard(start: date | None, end: date | None) -> RoyaltyDashboard:
        return royalty_dashboard(deps.session_factory, start, end, deps.today())

    @mcp.tool
    async def import_sales_reports(reimport: bool = False) -> list[SalesImportResult]:
        """Import every KDP report download (KDP_*.xlsx) from the sales import folder. Each file
        replaces stored sales for the dates it covers; files already imported are skipped.
        Any KDP Reports download works (Orders, KENP or Royalties Estimator): each holds all sheets.

        Args:
            reimport: Import files again even if unchanged.
        """
        folder = deps.settings.sales_import_dir

        def work() -> list[SalesImportResult]:
            files = find_sales_files(folder)
            if not files:
                raise NotFoundError(f"No KDP_*.xlsx files in '{folder}'. Download a report from KDP Reports first.")
            return import_sales_files(deps.session_factory, files, force=reimport)

        return await _call(run(work))

    @mcp.tool
    async def get_royalty_dashboard(start_date: date | None = None, end_date: date | None = None) -> RoyaltyDashboard:
        """Book sales from imported KDP reports: estimated royalties per currency, orders, units,
        Kindle Unlimited pages read, the last day's orders, and splits per book and per marketplace.
        Includes organic sales, not only ad sales. data_through shows how fresh the import is.

        Args:
            start_date: First day (YYYY-MM-DD). Omit for the 1st of the month of end_date.
            end_date: Last day. Omit for the latest day with imported data.
        """
        return await _call(run(dashboard, start_date, end_date))

    @mcp.tool
    async def get_book_profit(
        start_date: date | None = None, end_date: date | None = None, account_id: str | None = None
    ) -> BookProfitReport:
        """Per book in one ad account's marketplace: KDP royalty minus ad spend, with ad sales and
        orders. Shows which books' ads pay for themselves. Needs imported KDP reports for the range.

        Args:
            start_date: First day (YYYY-MM-DD). Omit for 7 days ending yesterday.
            end_date: Last day. Omit for yesterday.
            account_id: Account id or country code. Omit for the configured default.
        """
        acct_id = account_id or deps.settings.default_account_id
        last = end_date or deps.today() - timedelta(days=1)
        first = start_date or last - timedelta(days=6)

        async def work() -> BookProfitReport:
            account = _find_account(await deps.provider.get_accounts(), acct_id)
            ads = await deps.provider.get_advertised_product_performance(account.id, first, last)

            def royalties():
                with deps.session_factory() as session:
                    return SalesRepository(session).royalties(first, last)

            return build_book_profit(account, first, last, await run(royalties), ads)

        return await _call(work())


def royalty_dashboard(session_factory, start: date | None, end: date | None, today: date) -> RoyaltyDashboard:
    """Dashboard for [start, end]. Defaults: end = latest imported day, start = the 1st of its month."""
    with session_factory() as session:
        repo = SalesRepository(session)
        through = repo.latest_day()
        last = end or through or today
        first = start or last.replace(day=1)
        if first > last:
            raise InvalidRequestError("start_date must be on or before end_date.")
        return build_royalty_dashboard(first, last, repo.royalties(first, last), repo.orders(first, last),
                                       repo.pages_read(first, last), through, repo.last_import())


def latest_sales_day(session_factory) -> date | None:
    with session_factory() as session:
        return SalesRepository(session).latest_day()


def import_new_sales_files(session_factory, folder) -> list[SalesImportResult]:
    """Import new KDP downloads from the folder. A missing folder or no files is not an error here."""
    try:
        files = find_sales_files(folder)
    except InvalidRequestError:
        return []
    if not files:
        return []
    try:
        return [r for r in import_sales_files(session_factory, files) if not r.skipped]
    except OpenAdsError:
        return []  # a damaged download must not break the brief; import_sales_reports shows the error


def _find_account(accounts: list[Account], wanted: str) -> Account:
    key = wanted.upper()
    for a in accounts:
        if a.id == wanted or key in (alias.upper() for alias in a.aliases) or (a.country_code or "").upper() == key:
            return a
    raise NotFoundError(f"Unknown account '{wanted}'. Use get_accounts to list them.")
