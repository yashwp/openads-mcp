"""Dashboard numbers: the exact rows the "Parallel Tree" dashboard needs, so the chat only has to upload them.

Rows: one month row, one daily row, and one row per book whose sums match the month row.
"""

from datetime import date
from decimal import Decimal

import pytest
from fastmcp import Client

from openads.analytics.dashboard_numbers import (
    BookInput,
    DashboardInputs,
    build_dashboard_numbers,
    parse_book_names,
)
from openads.analytics.daily_report import CampaignInput
from openads.core.models import Money
from openads.server import create_server

TODAY = date(2026, 12, 11)
D = Decimal
FX = {"USD": D("1"), "GBP": D("1.302"), "AUD": D("0.6634"), "CAD": D("0.6966")}
NAMES = {"Tonsil": "Tonsil", "BrokenArm": "Broken Arm", "OneHandAdult": "One-Handed"}


def m(x, cur="USD") -> Money:
    return Money(amount=D(str(x)), currency=cur)


def camp(name, spend, sales, orders, country="US", currency="USD", cid=None) -> CampaignInput:
    return CampaignInput(account_id="amazon:" + country, campaign_id=cid or name, name=name, country=country,
                         currency=currency, spend=D(str(spend)), sales=D(str(sales)), clicks=10, orders=orders)


def build(**kw):
    base = dict(today=TODAY, royalties=[m(150)], orders=40, royalty_through=date(2026, 12, 10),
                ads_through=date(2026, 12, 10), kdp_books=[], campaigns=[], usd_inr=D("92.6"), fx=FX, book_names=NAMES)
    base.update(kw)
    return build_dashboard_numbers(DashboardInputs(**base))


def book(result, name):
    return next(b for b in result.books if b.book == name)


def test_month_row_totals_and_labels():
    r = build(campaigns=[camp("Tonsil-Auto-US", 30, 100, 9), camp("BrokenArm-Auto-UK", 10, 50, 4, "UK", "GBP")])
    mo = r.months
    assert mo.month == "2026-12" and mo.as_of == "2026-12-11" and mo.days_in_month == 31
    assert (mo.orders, mo.royalties) == (40, D("150.00"))
    assert mo.ad_spend == D("43.02") and mo.ad_sales == D("165.10") and mo.ad_orders == 13  # GBP 10 -> 13.02, 50 -> 65.10
    assert mo.usd_inr == D("92.6")


def test_through_label_when_kdp_and_ads_end_on_different_days():
    assert build(royalty_through=date(2026, 12, 8), ads_through=date(2026, 12, 9)).months.through == "Dec 8 (ads to Dec 9)"


def test_through_label_when_both_end_on_the_same_day():
    assert build().months.through == "Dec 10"


def test_through_label_without_kdp_data():
    assert build(royalty_through=None, royalties=[], orders=0).months.through == "ads to Dec 10"


def test_daily_row_is_the_month_to_date_at_this_update():
    r = build(campaigns=[camp("Tonsil-Auto-US", 30, 100, 9)])
    assert r.daily.model_dump() == {"date": "2026-12-11", "royalties_mtd": D("150.00"), "ad_spend_mtd": D("30.00"),
                                    "orders_mtd": 40, "ad_orders_mtd": 9}


def test_royalties_in_pounds_are_converted_with_kdp_rates():
    r = build(royalties=[m(100), m(10, "GBP")])
    assert r.months.royalties == D("113.02")


def test_ad_spend_and_ad_orders_are_summed_per_book_from_the_campaign_name():
    r = build(campaigns=[camp("Tonsil-Auto-US", 20, 80, 6, cid="a"), camp("Tonsil-KW-US", 10, 20, 2, cid="b"),
                         camp("BrokenArm-Auto-US", 5, 5, 1, cid="c")])
    t = book(r, "Tonsil")
    assert (t.ad_spend, t.ad_orders) == (D("30.00"), 8)
    assert book(r, "Broken Arm").ad_spend == D("5.00")


def test_kdp_titles_are_matched_to_books_by_name_ignoring_case_and_spaces():
    r = build(kdp_books=[BookInput(title="My Broken Arm Book for Kids", royalties=[m(40)], orders=12),
                         BookInput(title="TONSIL Surgery Story", royalties=[m(30)], orders=9)])
    assert (book(r, "Broken Arm").royalties, book(r, "Broken Arm").orders) == (D("40.00"), 12)
    assert (book(r, "Tonsil").royalties, book(r, "Tonsil").orders) == (D("30.00"), 9)


def test_two_titles_of_one_book_add_up():
    r = build(kdp_books=[BookInput(title="Tonsil Story", royalties=[m(30)], orders=9),
                         BookInput(title="Tonsil Story Paperback", royalties=[m(10, "GBP")], orders=3)])
    assert (book(r, "Tonsil").royalties, book(r, "Tonsil").orders) == (D("43.02"), 12)


def test_unmatched_royalties_go_to_all_other_books_so_the_sums_match():
    r = build(royalties=[m(150)], orders=40,
              kdp_books=[BookInput(title="Tonsil Story", royalties=[m(30)], orders=9)])
    other = book(r, "All other books")
    assert (other.orders, other.royalties) == (31, D("120.00"))
    assert r.books[-1].book == "All other books"


def test_a_campaign_book_with_no_name_in_the_table_gets_its_own_row():
    r = build(campaigns=[camp("Cryptogram-Auto-US", 5, 10, 1)])
    assert book(r, "Cryptogram").ad_spend == D("5.00")


def test_book_rows_always_add_up_to_the_month_row():
    r = build(royalties=[m("150.004"), m("10.333", "GBP")], orders=40,
              kdp_books=[BookInput(title="Tonsil Story", royalties=[m("33.337")], orders=9),
                         BookInput(title="Broken Arm Book", royalties=[m("60.111")], orders=20)],
              campaigns=[camp("Tonsil-Auto-US", "10.337", 30, 3), camp("BrokenArm-Auto-UK", "7.119", 20, 2, "UK", "GBP"),
                         camp("Cryptogram-Auto-US", "1.114", 0, 0)])
    mo = r.months
    assert sum(b.orders for b in r.books) == mo.orders
    assert sum(b.ad_orders for b in r.books) == mo.ad_orders
    assert abs(sum(b.royalties for b in r.books) - mo.royalties) < D("0.05")
    assert abs(sum(b.ad_spend for b in r.books) - mo.ad_spend) < D("0.05")
    assert r.checks_ok


def test_book_rows_carry_the_month():
    r = build(campaigns=[camp("Tonsil-Auto-US", 20, 80, 6)])
    assert {b.month for b in r.books} == {"2026-12"}


def test_a_book_with_no_orders_and_no_spend_is_left_out():
    r = build(kdp_books=[BookInput(title="Tonsil Story", royalties=[m(0)], orders=0)])
    assert [b.book for b in r.books] == ["All other books"]


def test_unknown_currency_is_noted_not_guessed():
    r = build(royalties=[m(100), m(5, "JPY")])
    assert r.months.royalties == D("100.00") and any("JPY" in n for n in r.notes)


def test_no_data_gives_zero_rows_without_crashing():
    r = build(royalties=[], orders=0, royalty_through=None, ads_through=None)
    assert (r.months.royalties, r.months.orders, r.months.ad_spend) == (D("0.00"), 0, D("0.00"))


def test_parse_book_names():
    assert parse_book_names("Tonsil=Tonsil, BrokenArm=Broken Arm") == {"Tonsil": "Tonsil", "BrokenArm": "Broken Arm"}
    assert parse_book_names("") == {}


@pytest.mark.parametrize("bad", ["Tonsil", "=Name", "Tonsil="])
def test_parse_book_names_rejects_nonsense(bad):
    with pytest.raises(ValueError):
        parse_book_names(bad)


def test_settings_validate_dashboard_books():
    from pydantic import ValidationError

    from openads.config import Settings

    assert parse_book_names(Settings(_env_file=None).dashboard_books)["BrokenArm"] == "Broken Arm"
    with pytest.raises(ValidationError):
        Settings(_env_file=None, dashboard_books="Tonsil")


async def test_get_dashboard_numbers_tool_returns_the_three_row_kinds(settings):
    async with Client(create_server(settings)) as client:
        r = (await client.call_tool("get_dashboard_numbers", {})).data
        assert r.months.month and r.daily.date and r.books[-1].book == "All other books"
