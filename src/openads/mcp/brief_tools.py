"""The daily brief, its prompt, and in-chat logins for ad platforms.

get_daily_brief is the one call behind "What should I do today?". The login tools
exist only in multi-platform mode (ADS_PROVIDERS set), where platforms can be
connected after install without a terminal.
"""

import asyncio
import os
from datetime import date, timedelta
from decimal import Decimal

from fastmcp import FastMCP

from openads import paths
from openads.analytics.brief import DailyBrief, build_daily_brief
from openads.analytics.thresholds import Thresholds
from openads.core.errors import ProviderNotAvailableError
from openads.core.models import Account, AccountGoal, ConversionOption, Measure, Provider
from openads.envfile import set_env_value
from openads.mcp.sales_tools import _find_account, import_new_sales_files, latest_sales_day, royalty_dashboard
from openads.providers.base import ProviderLogin
from openads.providers.multi import MultiProvider

TODAY_PROMPT = """Give me my ads brief for today.

1. Call get_daily_brief.
2. Start with the to-do list: what needs doing today, most important first, one line each.
   If nothing needs doing, say so plainly.
3. Then a short table per account: yesterday's spend, sales, orders and ACOS against the day before.
4. If book sales are included: royalties and orders for the period, and the last day's orders.
5. Say how fresh the data is. If an account's report is still building, say when to ask again.
6. If a platform is not connected, say how to connect it.
7. If an account needs a goal, ask me what counts as a result there (show the options it lists),
   then save my answer with set_account_goal. Ask once; never guess.
8. Offer to prepare the suggested changes with plan_actions. Never call execute_plan unless I
   approve the exact plan in this conversation.
"""


def register_brief_tools(mcp: FastMCP, deps) -> None:
    from openads.mcp.tools import _call

    settings = deps.settings

    @mcp.prompt(name="today", description="Today's ads brief: what changed, what to fix, book sales.")
    def today_prompt() -> str:
        return TODAY_PROMPT

    async def accounts_for(account_id: str | None) -> list[Account]:
        accounts = await deps.provider.get_accounts()
        if account_id:
            return [_find_account(accounts, account_id)]
        if settings.multi_provider or not settings.default_account_id:
            return accounts
        # Single-platform mode: the configured default account, as every other tool uses.
        return [_find_account(accounts, settings.default_account_id)]

    @mcp.tool
    async def get_daily_brief(account_id: str | None = None, day: date | None = None) -> DailyBrief:
        """Everything for "what should I do today?" in one call, for every connected ad account:
        yesterday against the day before per campaign, delivery alerts, wasted spend, negative
        keywords, keywords to add, bid and budget changes, plus book royalties and orders from
        KDP reports (new downloads in the sales folder are imported first).

        todo is the ready-made action list, most important first. An account whose platform is
        still building a report has status "pending": ask again in about 20 minutes.

        Args:
            account_id: Limit to one account. Omit for every account.
            day: Day to report on (YYYY-MM-DD). Omit for each account's own last complete day
                (its timezone decides: for a US account that is a different date than for an Indian one).
        """
        thresholds = Thresholds(
            target_acos=settings.target_acos,
            max_bid_change=settings.max_bid_change,
            max_budget_multiplier=settings.max_budget_multiplier,
            min_bid=settings.min_bid,
        )
        async def work() -> DailyBrief:
            accounts = await accounts_for(account_id)
            pending = deps.provider.problems() if isinstance(deps.provider, MultiProvider) else []
            brief = await build_daily_brief(deps.provider, accounts, day, thresholds,
                                            settings.report_timezone, pending)
            if not settings.sales_enabled:
                return brief
            imported = await asyncio.to_thread(import_new_sales_files, deps.session_factory,
                                               settings.sales_import_dir)
            through = await asyncio.to_thread(latest_sales_day, deps.session_factory)
            if through is None:
                return brief.model_copy(update={"sales_imported": imported})
            dash = await asyncio.to_thread(royalty_dashboard, deps.session_factory,
                                           through - timedelta(days=6), through, deps.today())
            return brief.model_copy(update={"sales_imported": imported, "royalties": dash})

        return await _call(work())

    @mcp.tool
    async def list_conversion_options(account_id: str | None = None) -> list[ConversionOption]:
        """What this account's platform can count as a result (conversion actions, lead forms,
        registrations, installs...), with how many were recorded in the last 30 days. Use it to
        ask the user which ones matter, then call set_account_goal.

        Args:
            account_id: Account id. Omit for the default account.
        """
        acct = account_id or settings.default_account_id
        return await _call(deps.provider.get_conversion_options(acct))

    @mcp.tool
    async def set_account_goal(
        label: str,
        account_id: str | None = None,
        results: list[str] | None = None,
        target_cpa: Decimal | None = None,
        measure: Measure = "conversions",
    ) -> AccountGoal:
        """Save what counts as a result for an account, in the user's words. Ask the user; never guess.
        From then on results, cost per result and the daily brief use it.

        Args:
            label: What the user calls a result, plural: "sign-ups", "leads", "app installs".
            account_id: Account id. Omit for the default account.
            results: Ids from list_conversion_options that count. Omit for the platform's defaults
                (on Google: the account's primary conversion actions).
            target_cpa: Cost per result the user aims for, in account currency. Optional.
            measure: "conversions" (judge by cost per result) or "sales" (judge by ACOS).
        """
        acct = account_id or settings.default_account_id

        async def work() -> AccountGoal:
            platform = await deps.provider.provider_name(acct)
            goal = AccountGoal(account_id=acct, provider=platform, measure=measure, results=results or [],
                               label=label.strip() or "results", target_cpa=target_cpa)
            return await deps.provider.set_goal(goal)

        return await _call(work())

    if not isinstance(deps.provider, MultiProvider):
        return
    provider: MultiProvider = deps.provider
    logins: dict[Provider, ProviderLogin] = {}

    def platform_of(name: str) -> Provider:
        try:
            return Provider(name.strip().lower())
        except ValueError:
            raise ProviderNotAvailableError(f"Unknown platform '{name}'. Use amazon, google or meta.") from None

    @mcp.tool
    async def connect_ad_platform(platform: str) -> str:
        """Start logging in to an ad platform. Returns a link for the user to open, and what to
        do after approving (follow it exactly). Then call finish_connecting.

        Args:
            platform: amazon or google. Meta needs no login here: its token goes in the settings.
        """
        from openads.providers.registry import login_for

        async def work() -> str:
            p = platform_of(platform)
            login = login_for(p)
            url = await login.start()
            logins[p] = login
            return f"Open this link and approve access:\n{url}\n\n{login.after_approval}"

        return await _call(work())

    @mcp.tool
    async def finish_connecting(platform: str, redirected_url: str = "") -> list[Account]:
        """Finish a login started with connect_ad_platform. Saves the login on this computer
        (OPENADS_HOME/.env, owner-only) and returns the accounts now visible.

        Args:
            platform: The platform passed to connect_ad_platform.
            redirected_url: The full address the browser ended on after approving. Leave empty for
                Google: the browser comes back to this computer by itself and the call waits for it.
        """
        from openads.providers.registry import build_adapter

        async def work() -> list[Account]:
            p = platform_of(platform)
            login = logins.get(p)
            if login is None:
                raise ProviderNotAvailableError(f"No {p.value} login in progress. Call connect_ad_platform first.")
            values = await login.finish(redirected_url)
            logins.pop(p, None)
            target = paths.env_file()
            paths.ensure_home()
            for key, value in values.items():
                set_env_value(target, key, value)
                os.environ[key] = value  # so the adapter built next sees it without a restart
            paths.restrict(target)
            provider.add(build_adapter(p, settings, deps.session_factory))
            return [a for a in await provider.get_accounts() if a.provider == p]

        return await _call(work())
