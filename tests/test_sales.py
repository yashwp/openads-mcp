"""Book sales: KDP report import, royalty dashboard, profit per book.

Workbooks are built here with the sheet and column layout of real KDP
Reports downloads. Every title, ASIN and amount is invented.
"""

import zipfile
from datetime import date
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape

import pytest
from fastmcp import Client

from openads.analytics.royalties import build_book_profit, build_royalty_dashboard
from openads.config import Settings, get_settings
from openads.core.errors import InvalidRequestError, NotFoundError
from openads.core.models import BookFormat
from openads.data.db import init_db, make_engine, make_session_factory
from openads.data.repositories.sales import SalesRepository
from openads.data.sales_import import find_sales_files, import_sales_files
from openads.providers.amazon import mapping
from openads.providers.amazon.reports import SPECS
from openads.providers.mock import MockProvider
from openads.providers.registry import parse_sales_file
from openads.server import create_server
from openads.xlsx import read_workbook

ROYALTY_HEAD = ["Royalty Date", "Order Date", "Title", "Author Name", "ASIN", "ISBN", "Marketplace", "Royalty Type",
                "Transaction Type", "Units Sold", "Units Refunded", "Net Units Sold", "Avg. List Price without tax",
                "Avg. Offer Price without tax", "Avg. Manufacturing Cost", "Royalty", "Currency"]
EBOOK_HEAD = ["Royalty Date", "Title", "Author Name", "ASIN", "Marketplace", "Royalty Type", "Transaction Type",
              "Units Sold", "Units Refunded", "Net Units Sold", "Avg. List Price without tax",
              "Avg. Offer Price without tax", "Avg. Delivery Cost", "Royalty", "Currency"]
ORDERS_HEAD = ["Date", "Title", "Author Name", "ASIN", "Marketplace", "Paid Units", "Free Units"]
KENP_HEAD = ["Date", "Title", "Author Name", "eBook ASIN", "Marketplace", "Kindle+ Pages Read",
             "Kindle+ Pages Listened"]

A, B = "B0TESTBK01", "B0TESTBK02"
TITLE_A, TITLE_B = "The Invented Owl", "Imaginary Trains"


def paperback(day: str, asin: str, title: str, market: str, units: int, royalty: str, currency: str) -> list:
    return [day, day, title, "Test Author", asin, "9780000000000", market, "60%", "Standard", units, 0, units,
            "9.99", "9.99", "3.10", royalty, currency]


def ebook(day: str, title: str, market: str, units: int, royalty: str, currency: str) -> list:
    # eBook royalty rows carry the eBook ASIN; this one is left N/A to test the title fallback.
    return [day, title, "Test Author", "N/A", market, "70%", "Standard", units, 0, units, "4.99", "4.99", "0.05",
            royalty, currency]


def order(day: str, asin: str, title: str, market: str, paid: int, free: int = 0) -> list:
    return [day, title, "Test Author", asin, market, paid, free]


def write_xlsx(path: Path, sheets: dict[str, list[list]]) -> Path:
    """A minimal workbook: strings inline except in the first sheet, which uses the shared string table."""
    shared: list[str] = []

    def cell(ref: str, value, use_shared: bool) -> str:
        if isinstance(value, (int, float)):
            return f'<c r="{ref}"><v>{float(value)}</v></c>'
        if use_shared:
            shared.append(str(value))
            return f'<c r="{ref}" t="s"><v>{len(shared) - 1}</v></c>'
        return f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(value))}</t></is></c>'

    def col(i: int) -> str:
        return chr(65 + i) if i < 26 else chr(64 + i // 26) + chr(65 + i % 26)

    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rns = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    with zipfile.ZipFile(path, "w") as z:
        entries, rels = [], []
        for n, (name, rows) in enumerate(sheets.items(), start=1):
            body = "".join(
                f'<row r="{r + 1}">' + "".join(cell(f"{col(c)}{r + 1}", v, n == 1) for c, v in enumerate(row)) + "</row>"
                for r, row in enumerate(rows)
            )
            z.writestr(f"xl/worksheets/sheet{n}.xml", f"<worksheet {ns}><sheetData>{body}</sheetData></worksheet>")
            entries.append(f'<sheet name="{escape(name)}" sheetId="{n}" r:id="rId{n}"/>')
            rels.append(f'<Relationship Id="rId{n}" Target="worksheets/sheet{n}.xml" Type="worksheet"/>')
        z.writestr("xl/workbook.xml", f"<workbook {ns} {rns}><sheets>{''.join(entries)}</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels",
                   f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   f'{"".join(rels)}</Relationships>')
        sst = "".join(f"<si><t>{escape(s)}</t></si>" for s in shared)
        z.writestr("xl/sharedStrings.xml", f"<sst {ns}>{sst}</sst>")
    return path


def kdp_file(path: Path, paperbacks=(), ebooks=(), orders=(), kenp=(), summary_month="December 2026") -> Path:
    return write_xlsx(path, {
        "Report Definitions": [["Term", "Definition"], ["Royalty", "Estimated"]],
        "Summary": [["Date", "Marketplace", "Royalty"], [summary_month, "Amazon.com", 0]],
        "Combined Sales": [["Title"]],
        "eBook Royalty": [EBOOK_HEAD, *ebooks],
        "Paperback Royalty": [ROYALTY_HEAD, *paperbacks],
        "Hardcover Royalty": [ROYALTY_HEAD],
        "Orders Processed": [ORDERS_HEAD, *orders],
        "eBook Orders Placed": [ORDERS_HEAD],
        "KENP": [KENP_HEAD, *kenp],
    })


def week_file(path: Path) -> Path:
    """1 to 7 Dec: two books, US and UK, an eBook line without ASIN, KENP pages."""
    return kdp_file(
        path,
        paperbacks=[
            paperback("2026-12-01", A, TITLE_A, "Amazon.com", 2, "5.40", "USD"),
            paperback("2026-12-03", B, TITLE_B, "Amazon.com", 1, "2.70", "USD"),
            paperback("2026-12-07", A, TITLE_A, "Amazon.com", 1, "2.70", "USD"),
            paperback("2026-12-07", A, TITLE_A, "Amazon.com", 1, "2.70", "USD"),  # identical row = second sale
            paperback("2026-12-05", A, TITLE_A, "Amazon.co.uk", 1, "2.10", "GBP"),
        ],
        ebooks=[ebook("2026-12-04", TITLE_B, "Amazon.com", 1, "3.46", "USD")],
        orders=[
            order("2026-12-01", A, TITLE_A, "Amazon.com", 2),
            order("2026-12-03", B, TITLE_B, "Amazon.com", 1),
            order("2026-12-05", A, TITLE_A, "Amazon.co.uk", 1),
            order("2026-12-07", A, TITLE_A, "Amazon.com", 3, free=1),
        ],
        kenp=[[ "2026-12-02", TITLE_B, "Test Author", B, "Amazon.com", 120, 0]],
    )


@pytest.fixture
def db(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'sales.db'}")
    init_db(engine)
    yield make_session_factory(engine)
    engine.dispose()


# Reader and parser -----------------------------------------------------------


def test_xlsx_reader_handles_shared_inline_and_numeric_cells(tmp_path):
    path = write_xlsx(tmp_path / "x.xlsx", {"One": [["a", 1]], "Two": [["b", 2.5, "", "d"]]})
    assert read_workbook(path) == {"One": [["a", "1.0"]], "Two": [["b", "2.5", "", "d"]]}


def test_parse_kdp_workbook(tmp_path):
    data = parse_sales_file(week_file(tmp_path / "KDP_Orders-1.xlsx"))
    assert (data.source, data.start_date, data.end_date) == ("kdp", date(2026, 12, 1), date(2026, 12, 7))
    assert len(data.royalties) == 6 and len(data.orders) == 4 and len(data.pages_read) == 1
    usd = sum(r.royalty.amount for r in data.royalties if r.royalty.currency == "USD")
    assert usd == Decimal("16.96")
    uk = next(r for r in data.royalties if r.marketplace == "Amazon.co.uk")
    assert (uk.country_code, uk.format, uk.asin, uk.unit_cost.amount) == ("UK", BookFormat.PAPERBACK, A, Decimal("3.10"))
    eb = next(r for r in data.royalties if r.format == BookFormat.EBOOK)
    assert eb.asin is None and eb.unit_cost.amount == Decimal("0.05")
    assert len(data.file_sha256) == 64


def test_empty_workbook_uses_summary_month(tmp_path):
    data = parse_sales_file(kdp_file(tmp_path / "KDP_empty.xlsx", summary_month="November 2026"))
    assert (data.start_date, data.end_date) == (date(2026, 11, 1), date(2026, 11, 30))


def test_rejects_files_that_are_not_kdp_reports(tmp_path):
    with pytest.raises(InvalidRequestError, match="not a KDP"):
        parse_sales_file(write_xlsx(tmp_path / "other.xlsx", {"Sheet1": [["a"]]}))
    (tmp_path / "fake.xlsx").write_text("not a zip")
    with pytest.raises(InvalidRequestError, match="not a readable"):
        parse_sales_file(tmp_path / "fake.xlsx")
    with pytest.raises(InvalidRequestError, match="not a supported"):
        parse_sales_file(tmp_path / "notes.csv")


# Import ------------------------------------------------------------------------


def test_import_replaces_its_date_range_and_skips_identical_files(tmp_path, db):
    week = week_file(tmp_path / "KDP_week.xlsx")
    first = import_sales_files(db, [week])
    assert first[0].royalty_lines == 6 and not first[0].skipped
    assert import_sales_files(db, [week])[0].skipped

    # A later download of 7 Dec only: firmer numbers for that day replace it, other days stay.
    day = kdp_file(tmp_path / "KDP_day.xlsx",
                   paperbacks=[paperback("2026-12-07", A, TITLE_A, "Amazon.com", 4, "10.80", "USD")],
                   orders=[order("2026-12-07", A, TITLE_A, "Amazon.com", 4)])
    import_sales_files(db, [day])
    with db() as s:
        repo = SalesRepository(s)
        dec7 = repo.royalties(date(2026, 12, 7), date(2026, 12, 7))
        assert [(r.net_units, r.royalty.amount) for r in dec7] == [(4, Decimal("10.80"))]
        assert len(repo.royalties(date(2026, 12, 1), date(2026, 12, 6))) == 4
        assert sum(o.paid_units for o in repo.orders(date(2026, 12, 7), date(2026, 12, 7))) == 4
        assert len(repo.pages_read(date(2026, 12, 1), date(2026, 12, 7))) == 1
        assert repo.latest_day() == date(2026, 12, 7)

    # Forcing the week file again restores its view of 7 Dec without duplicating anything.
    import_sales_files(db, [week], force=True)
    with db() as s:
        assert len(SalesRepository(s).royalties(date(2026, 12, 1), date(2026, 12, 7))) == 6


def test_find_sales_files(tmp_path):
    week_file(tmp_path / "KDP_a.xlsx")
    (tmp_path / "other.xlsx").write_bytes(b"")
    assert [p.name for p in find_sales_files(tmp_path)] == ["KDP_a.xlsx"]
    with pytest.raises(InvalidRequestError, match="SALES_IMPORT_DIR"):
        find_sales_files(tmp_path / "missing")


# Analytics -----------------------------------------------------------------------


def _week_data(tmp_path):
    return parse_sales_file(week_file(tmp_path / "KDP_w.xlsx"))


def test_royalty_dashboard(tmp_path):
    d = _week_data(tmp_path)
    dash = build_royalty_dashboard(date(2026, 12, 1), date(2026, 12, 7), d.royalties, d.orders, d.pages_read,
                                   date(2026, 12, 7), None)
    assert [(m.currency, m.amount) for m in dash.royalties] == [("USD", Decimal("16.96")), ("GBP", Decimal("2.10"))]
    assert (dash.orders, dash.free_orders, dash.net_units, dash.pages_read) == (7, 1, 7, 120)
    assert (dash.last_day, dash.last_day_orders) == (date(2026, 12, 7), 3)
    assert [(m.amount) for m in dash.last_day_royalties] == [Decimal("5.40")]
    books = {b.asin: b for b in dash.books}
    assert set(books) == {A, B}  # the eBook line without ASIN joined its book by title
    assert (books[A].orders, books[A].net_units) == (6, 5)
    assert (books[B].net_units, books[B].pages_read) == (2, 120)
    assert [c.amount for c in books[B].royalties] == [Decimal("6.16")]
    markets = {m.marketplace: m for m in dash.marketplaces}
    assert (markets["Amazon.co.uk"].country_code, markets["Amazon.co.uk"].orders) == ("UK", 1)
    assert dash.marketplaces[0].marketplace == "Amazon.com"


async def test_book_profit_matches_royalty_to_ad_spend_per_book(tmp_path):
    provider = MockProvider()
    account = next(a for a in await provider.get_accounts() if a.id == "mock-us")
    start, end = date(2026, 12, 1), date(2026, 12, 7)
    ads = await provider.get_advertised_product_performance("mock-us", start, end)
    d = parse_sales_file(kdp_file(
        tmp_path / "KDP_p.xlsx",
        paperbacks=[paperback("2026-12-02", "B0MOCK0001", "Mock Book One", "Amazon.com", 10, "27.00", "USD"),
                    paperback("2026-12-02", "B0MOCK0001", "Mock Book One", "Amazon.co.uk", 3, "6.30", "GBP")],
    ))
    report = build_book_profit(account, start, end, d.royalties, ads)
    one = next(b for b in report.books if b.asin == "B0MOCK0001")
    spend = sum((a.spend.amount for a in ads if a.asin == "B0MOCK0001"), Decimal(0))
    assert spend > 0
    assert (one.royalty.amount, one.net_units, one.title) == (Decimal("27.00"), 10, "Mock Book One")  # UK excluded
    assert one.ad_spend.amount == spend and one.profit.amount == Decimal("27.00") - spend
    assert one.ad_cost_share == spend / Decimal("27.00")
    two = next(b for b in report.books if b.asin == "B0MOCK0002")
    assert two.royalty.amount == 0 and two.ad_cost_share is None and two.profit.amount < 0
    assert report.profit.amount == report.royalty.amount - report.ad_spend.amount
    assert report.books[0].profit.amount <= report.books[-1].profit.amount  # worst first


def test_amazon_advertised_product_report():
    assert SPECS["advertised_product_daily"].report_type == "spAdvertisedProduct"
    rows = [
        {"date": "2026-12-06", "campaignId": 1, "adGroupId": 2, "advertisedAsin": A, "impressions": 100, "clicks": 3,
         "cost": 1.2, "purchases14d": 1, "sales14d": 9.99},
        {"date": "2026-12-07", "campaignId": 1, "adGroupId": 2, "advertisedAsin": A, "impressions": 50, "clicks": 1,
         "cost": 0.4, "purchases14d": 0, "sales14d": 0},
        {"date": "2026-12-07", "campaignId": 1, "adGroupId": 2, "advertisedAsin": B, "impressions": 10, "clicks": 0,
         "cost": 0, "purchases14d": 0, "sales14d": 0},
    ]
    found = {p.asin: p for p in mapping.advertised_products(rows, "USD", date(2026, 12, 6), date(2026, 12, 7))}
    assert (found[A].impressions, found[A].spend.amount, found[A].orders) == (150, Decimal("1.6"), 1)
    assert (found[A].campaign_id, found[A].ad_group_id) == ("1", "2")
    assert found[B].impressions == 10


# Tools and CLI ---------------------------------------------------------------------


def _settings(tmp_path, folder: Path) -> Settings:
    return Settings(_env_file=None, database_url=f"sqlite:///{tmp_path / 'tools.db'}", sales_import_dir=folder)


async def test_sales_tools_end_to_end(tmp_path):
    folder = tmp_path / "downloads"
    folder.mkdir()
    async with Client(create_server(_settings(tmp_path, folder))) as client:
        with pytest.raises(Exception, match="No KDP"):
            await client.call_tool("import_sales_reports", {})
        week_file(folder / "KDP_Orders-1.xlsx")
        imported = (await client.call_tool("import_sales_reports", {})).structured_content["result"]
        assert imported[0]["royalty_lines"] == 6 and not imported[0]["skipped"]
        again = (await client.call_tool("import_sales_reports", {})).structured_content["result"]
        assert again[0]["skipped"]

        dash = (await client.call_tool("get_royalty_dashboard", {})).structured_content
        assert (dash["start_date"], dash["end_date"], dash["data_through"]) == ("2026-12-01", "2026-12-07", "2026-12-07")
        assert dash["orders"] == 7 and dash["royalties"][0]["currency"] == "USD"

        profit = (await client.call_tool("get_book_profit", {"start_date": "2026-12-01", "end_date": "2026-12-07",
                                                              "account_id": "US"})).structured_content
        assert profit["account_id"] == "mock-us" and profit["currency"] == "USD"
        with pytest.raises(Exception, match="Unknown account"):
            await client.call_tool("get_book_profit", {"account_id": "ZZ"})


async def test_import_tool_takes_no_path(tmp_path):
    async with Client(create_server(_settings(tmp_path, tmp_path))) as client:
        tool = next(t for t in await client.list_tools() if t.name == "import_sales_reports")
        assert set(tool.input_schema["properties"]) == {"reimport"}


def test_cli_import_and_dashboard(tmp_path, monkeypatch, capsys):
    from openads.sales_cli import main

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'cli.db'}")
    monkeypatch.setenv("SALES_IMPORT_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        week_file(tmp_path / "KDP_cli.xlsx")
        main(["import"])
        assert "KDP_cli.xlsx: 2026-12-01 to 2026-12-07, 6 royalty lines" in capsys.readouterr().out
        main(["dashboard"])
        out = capsys.readouterr().out
        assert "USD 16.96, GBP 2.10" in out and "orders 7" in out and TITLE_A in out
    finally:
        get_settings.cache_clear()


def test_unknown_account_in_book_profit_lookup():
    from openads.mcp.sales_tools import _find_account

    with pytest.raises(NotFoundError):
        _find_account([], "US")
