"""One-call daily report: month totals in one currency, pace, campaign verdicts against break-even, at most 7 actions.

The rules come from the advertiser's runbook: ACoS is judged against each book's break-even,
bids move in 0.05 steps, a campaign is left alone for 3 days after a change, and a book with
clicks but no sales gets its page audited, never paused on counts alone.
"""

from datetime import date
from decimal import Decimal

import pytest
from fastmcp import Client

from openads.analytics.daily_report import (
    BidInput,
    CampaignInput,
    ReportInputs,
    build_daily_report,
    parse_break_even,
    parse_rates,
)
from openads.core.models import Money
from openads.server import create_server

TODAY = date(2026, 12, 11)
D = Decimal


def usd(x) -> Money:
    return Money(amount=D(str(x)), currency="USD")


def camp(name="Tonsil-Auto-US", spend="10", sales="40", clicks=20, orders=4, country="US", currency="USD",
         bids=None, last_bid_change=None, cid=None, budget="3", impressions=1000) -> CampaignInput:
    return CampaignInput(
        account_id="amazon:" + country, campaign_id=cid or name, name=name, country=country, currency=currency,
        spend=D(spend), sales=D(sales), clicks=clicks, impressions=impressions, orders=orders, daily_budget=D(budget),
        state="enabled", last_bid_change=last_bid_change,
        bids=bids if bids is not None else [BidInput(target_id=name + "-cm", text="close-match", kind="close_match", bid=D("0.60"))])


def inputs(**kw) -> ReportInputs:
    base = dict(today=TODAY, royalties=[usd(200)], royalty_orders=50, royalty_through=date(2026, 12, 10),
                ads_through=date(2026, 12, 10), campaigns=[], goal=D("1000"), usd_inr=D("92.6"),
                fx={"USD": D("1"), "GBP": D("1.302"), "AUD": D("0.6634"), "CAD": D("0.6966")},
                break_even={"Tonsil-US": D("0.34"), "BrokenArm": D("0.36"), "BrokenArm-UK": D("0.38"),
                            "Retirement": D("0.42"), "SrCat": D("0.30")})
    base.update(kw)
    return ReportInputs(**base)


def report(**kw):
    return build_daily_report(inputs(**kw))


# Money in one currency

def test_royalties_in_every_currency_become_one_dollar_number():
    r = report(royalties=[usd(100), Money(amount=D("10"), currency="GBP"), Money(amount=D("10"), currency="AUD"),
                          Money(amount=D("10"), currency="CAD")])
    assert r.standing.royalties_usd == D("126.62")  # 100 + 13.02 + 6.634 + 6.966


def test_ad_spend_and_sales_are_converted_per_campaign_currency():
    uk = camp("BrokenArm-Auto-UK", spend="10", sales="40", country="UK", currency="GBP")
    r = report(campaigns=[camp(spend="10", sales="40"), uk])
    assert r.standing.ad_spend_usd == D("23.02")
    assert r.standing.ad_sales_usd == D("92.08")


def test_unknown_currency_is_left_out_and_reported():
    r = report(royalties=[usd(100), Money(amount=D("5"), currency="JPY")])
    assert r.standing.royalties_usd == D("100.00")
    assert any("JPY" in line for line in r.send_me)


# Pace

def test_pace_needed_and_finish():
    r = report(royalties=[usd(200)])
    s = r.standing
    assert s.pace_per_day == D("20.00")      # 200 over the 10 days KDP has covered
    assert s.needed_per_day == D("38.10")    # 800 over the 21 days left, today included
    assert s.likely_finish == D("620.00")    # 200 + 20 * 21 days after the KDP data ends
    assert s.goal == D("1000")


def test_net_after_ads_and_rupees():
    r = report(royalties=[usd(200)], campaigns=[camp(spend="50", sales="100")])
    assert r.standing.net_usd == D("150.00")
    assert r.standing.net_inr == D("13890")  # 150 * 92.6


def test_roas_and_acos():
    r = report(campaigns=[camp(spend="25", sales="100")])
    assert (r.standing.roas, r.standing.acos) == (D("4.00"), D("0.25"))


def test_no_ad_data_gives_no_ratios():
    r = report(campaigns=[])
    assert r.standing.roas is None and r.standing.acos is None


# Break-even and calls

def test_break_even_uses_market_specific_value_before_the_book_value():
    r = report(campaigns=[camp("BrokenArm-Auto-UK", country="UK", currency="GBP"), camp("BrokenArm-Auto-US")])
    by_name = {c.name: c for c in r.campaigns}
    assert by_name["BrokenArm-Auto-UK"].break_even == D("0.38")
    assert by_name["BrokenArm-Auto-US"].break_even == D("0.36")


def test_unknown_book_has_no_break_even_and_is_asked_for():
    r = report(campaigns=[camp("Cryptogram-Auto-US", spend="10", sales="30")])
    [c] = r.campaigns
    assert c.break_even is None and c.call == "Watch"
    assert any("Cryptogram" in line and "break-even" in line.lower() for line in r.send_me)
    assert r.actions == []


def test_missing_break_even_names_the_market_so_a_book_with_one_market_set_is_not_reported_whole():
    r = report(break_even={"Septic-US": D("0.293")},
               campaigns=[camp("Septic-Auto-US", country="US"), camp("Septic-Auto-UK", country="UK", currency="GBP")])
    [line] = [x for x in r.send_me if "break-even" in x.lower()]
    assert "Septic-UK" in line and "Septic-US" not in line


def test_a_campaign_with_no_country_is_named_by_book_alone():
    r = report(break_even={}, campaigns=[camp("Septic-Auto").model_copy(update={"country": None})])
    [line] = [x for x in r.send_me if "break-even" in x.lower()]
    assert "Septic;" in line or "Septic," in line


@pytest.mark.parametrize("spend,sales,clicks,orders,call", [
    ("10", "50", 20, 5, "Good"),     # ACoS 20% vs 34%
    ("17", "50", 20, 4, "Good"),     # exactly 34% counts as good
    ("20", "50", 20, 4, "Watch"),    # 40%, above break-even but under 1.5x
    ("30", "50", 20, 4, "Bad"),      # 60% is more than 1.5x break-even
    ("10", "0", 3, 0, "Watch"),      # too few clicks to judge
    ("10", "0", 16, 0, "Bad"),       # 16 clicks, no sale
])
def test_campaign_call(spend, sales, clicks, orders, call):
    r = report(campaigns=[camp("Tonsil-Auto-US", spend=spend, sales=sales, clicks=clicks, orders=orders)])
    assert r.campaigns[0].call == call


def test_a_campaign_with_no_spend_is_idle_and_stays_out_of_the_table_and_actions():
    r = report(campaigns=[camp("Tonsil-Auto-US", spend="0", sales="0", clicks=0, orders=0)])
    assert r.campaigns == [] and r.actions == []


def test_campaign_table_has_best_three_and_worst_five_without_repeats():
    good = [camp(f"Tonsil-Auto-US{i}", spend=str(5 + i), sales="100", clicks=20, orders=5, cid=f"g{i}") for i in range(4)]
    bad = [camp(f"BrokenArm-Auto-US{i}", spend=str(40 + i), sales="50", clicks=20, orders=2, cid=f"b{i}") for i in range(6)]
    r = report(campaigns=good + bad)
    names = [c.campaign_id for c in r.campaigns]
    assert len(r.campaigns) == 8 and len(set(names)) == 8
    assert names[:3] == ["g0", "g1", "g2"]            # best ACoS first
    assert {"b5", "b4", "b3", "b2", "b1"} == set(names[3:])  # the five worst


# Actions

def test_a_losing_campaign_gets_its_highest_bid_lowered_by_5_cents():
    loser = camp("BrokenArm-Auto-US", spend="30", sales="40", clicks=25, orders=3, bids=[
        BidInput(target_id="t1", text="close-match", kind="close_match", bid=D("0.55")),
        BidInput(target_id="t2", text="loose-match", kind="loose_match", bid=D("0.60"))])
    [a] = report(campaigns=[loser]).actions
    assert (a.campaign, a.target, a.field, a.old, a.new, a.currency) == (
        "BrokenArm-Auto-US", "loose-match", "bid", "0.60", "0.55", "USD")
    assert "75%" in a.reason and "36%" in a.reason  # ACoS 75% against break-even 36%


def test_a_winning_campaign_gets_its_close_match_bid_raised_by_5_cents():
    winner = camp("Tonsil-Auto-US", spend="10", sales="80", clicks=20, orders=6, bids=[
        BidInput(target_id="t1", text="close-match", kind="close_match", bid=D("0.70")),
        BidInput(target_id="t2", text="loose-match", kind="loose_match", bid=D("0.50"))])
    [a] = report(campaigns=[winner]).actions
    assert (a.target, a.old, a.new) == ("close-match", "0.70", "0.75")


def test_a_winner_close_to_break_even_is_left_alone():
    near = camp("Tonsil-Auto-US", spend="16", sales="50", clicks=20, orders=4)  # 32% against 34%
    assert report(campaigns=[near]).actions == []


def test_three_day_rule_holds_back_recently_changed_campaigns():
    changed = camp("BrokenArm-Auto-US", spend="30", sales="40", clicks=25, orders=3, last_bid_change=date(2026, 12, 9))
    quiet = camp("SrCat-Auto-US", spend="30", sales="40", clicks=25, orders=3, last_bid_change=date(2026, 12, 8))
    r = report(campaigns=[changed, quiet])
    assert [a.campaign for a in r.actions] == ["SrCat-Auto-US"]   # changed 2 days ago: held. 3 days ago: allowed
    assert r.held_back == ["BrokenArm-Auto-US"]


def test_clicks_without_sales_ask_for_a_page_audit_not_a_pause():
    [a] = report(campaigns=[camp("Tonsil-Auto-US", spend="12", sales="0", clicks=20, orders=0)]).actions
    assert a.field == "book page" and a.old is None and a.new is None
    assert "audit" in a.reason.lower() and "pause" not in a.reason.lower().replace("not pause", "")


def test_no_more_than_7_actions_most_money_first_and_the_rest_counted():
    losers = [camp(f"BrokenArm-Auto-US{i}", spend=str(20 + i * 5), sales="30", clicks=25, orders=3, cid=f"l{i}") for i in range(9)]
    r = report(campaigns=losers)
    assert len(r.actions) == 7 and r.queued == 2
    assert [a.campaign for a in r.actions][0] == "BrokenArm-Auto-US8"  # the biggest spender first
    spends = [D(a.waste) for a in r.actions]
    assert spends == sorted(spends, reverse=True)


def test_losers_come_before_audits_before_winners():
    loser = camp("BrokenArm-Auto-US", spend="30", sales="40", clicks=25, orders=3)
    audit = camp("SrCat-Auto-US", spend="12", sales="0", clicks=20, orders=0)
    winner = camp("Tonsil-Auto-US", spend="10", sales="80", clicks=20, orders=6)
    r = report(campaigns=[winner, audit, loser])
    assert [a.field for a in r.actions] == ["bid", "book page", "bid"]
    assert [a.campaign for a in r.actions] == ["BrokenArm-Auto-US", "SrCat-Auto-US", "Tonsil-Auto-US"]


def test_a_bid_never_goes_below_one_cent_when_lowered():
    low = camp("BrokenArm-Auto-US", spend="30", sales="40", clicks=25, orders=3,
               bids=[BidInput(target_id="t", text="close-match", kind="close_match", bid=D("0.04"))])
    [a] = report(campaigns=[low]).actions
    assert a.new == "0.01"


def test_book_name_ignores_spaces_around_the_dash():
    r = report(campaigns=[camp("Tonsil - Auto - US", spend="10", sales="80", clicks=20, orders=6)], 
               break_even={"Tonsil-US": D("0.34")})
    assert r.campaigns[0].break_even == D("0.34")


def test_negative_net_is_written_with_the_minus_before_the_dollar_sign():
    r = report(royalties=[usd(10)], campaigns=[camp(spend="50", sales="100")])
    assert "-$40.00" in r.verdict and "$-" not in r.verdict


# Things to send

def test_stale_kdp_data_asks_for_a_download():
    r = report(royalty_through=date(2026, 12, 7))
    assert any("KDP" in line and "Dec 7" in line for line in r.send_me)


def test_fresh_kdp_data_asks_for_nothing():
    assert report(royalty_through=date(2026, 12, 10)).send_me == []


def test_no_kdp_data_says_so_and_skips_pace():
    r = report(royalties=[], royalty_through=None)
    assert r.standing.pace_per_day is None and r.standing.likely_finish is None
    assert any("KDP" in line for line in r.send_me)


def test_send_me_is_never_longer_than_two_lines():
    r = report(royalty_through=date(2026, 12, 1), royalties=[Money(amount=D("1"), currency="JPY")],
               campaigns=[camp("Cryptogram-Auto-US"), camp("NostWS-Auto-US")], pending_accounts=["UK"])
    assert len(r.send_me) <= 2


def test_pending_accounts_are_named_in_the_verdict_and_ask_to_retry():
    r = report(campaigns=[camp()], pending_accounts=["amazon:UK"])
    assert "amazon:UK" in r.verdict and "later" in r.verdict.lower()


def test_verdict_is_one_line_and_names_the_pace_gap():
    r = report(campaigns=[camp(spend="10", sales="50")])
    assert "\n" not in r.verdict
    assert "goal" in r.verdict.lower() or "pace" in r.verdict.lower()


def test_empty_account_still_reports_without_crashing():
    r = report(campaigns=[], royalties=[], royalty_through=None, ads_through=None)
    assert r.actions == [] and r.campaigns == []


# Rates parsing

def test_parse_rates():
    assert parse_rates("GBP=1.302, aud=0.6634") == {"GBP": D("1.302"), "AUD": D("0.6634")}
    assert parse_rates("") == {}


@pytest.mark.parametrize("bad", ["GBP", "GBP=abc", "GBP=-1", "GBP=0", "USD1=1"])
def test_parse_rates_rejects_nonsense(bad):
    with pytest.raises(ValueError):
        parse_rates(bad)


# Settings

def test_default_settings_carry_the_advertisers_numbers():
    from openads.config import Settings

    s = Settings(_env_file=None)
    assert parse_rates(s.fx_to_usd)["GBP"] == D("1.302") and s.usd_inr == D("92.6") and s.royalty_goal == D("1000")
    assert parse_break_even(s.book_break_even)["Tonsil-US"] == D("0.34")


def test_settings_reject_bad_rates_and_break_even():
    from pydantic import ValidationError

    from openads.config import Settings

    with pytest.raises(ValidationError):
        Settings(_env_file=None, fx_to_usd="GBP=oops")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, book_break_even="Tonsil=34")  # a percent, not a fraction


def test_fx_without_usd_gets_usd_added():
    from openads.config import Settings

    assert parse_rates(Settings(_env_file=None, fx_to_usd="GBP=1.3").fx_to_usd) == {"USD": D("1"), "GBP": D("1.3")}


# MCP tool over the mock provider

async def test_get_daily_report_tool_returns_a_structured_report(settings):
    async with Client(create_server(settings)) as client:
        result = await client.call_tool("get_daily_report", {})
        r = result.data
        assert r.verdict and D(str(r.standing.goal)) == D("1000")
        assert len(r.actions) <= 7 and len(r.send_me) <= 2
