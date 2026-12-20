"""The one interface every ad platform adapter implements.

Everything above this line (MCP tools, analytics, sync) talks only to
AdProvider and the models in openads.core. Adding Google or Meta means a new
subclass plus one registry entry, nothing else.

Methods are async because real adapters make HTTP calls; a slow API must
not block the server.
"""

from abc import ABC, abstractmethod
from datetime import date

from openads.core.errors import InvalidRequestError, ProviderNotAvailableError

from openads.core.models import (
    AccountGoal,
    AdvertisedProductPerformance,
    Account,
    ConversionOption,
    Measure,
    Campaign,
    CampaignMetrics,
    DailyCampaignMetrics,
    Keyword,
    Money,
    NegativeKeyword,
    NegativeMatchType,
    PlacementPerformance,
    Provider,
    SearchTerm,
    Target,
    TargetingPerformance,
)


class AdProvider(ABC):
    """Adapter contract. A subclass missing any method cannot be instantiated."""

    #: Which platform this adapter serves. Set by each subclass.
    name: Provider

    #: What a result is on this platform when the user has not said: "sales" or "conversions".
    default_measure: Measure = "sales"
    #: True when results mean nothing until the user picks which conversions count (Meta).
    goal_required: bool = False
    #: Where per-account goals are kept. Set by the registry for platforms that use goals.
    goals = None  # GoalStore | None; untyped here to keep the data layer out of the interface

    async def provider_name(self, account_id: str) -> Provider:
        """Platform that owns an account. One-platform adapters always answer `name`."""
        return self.name

    # Goals: what counts as a result ---------------------------------------------

    async def goal_defaults(self, account_id: str) -> tuple[Measure, bool]:
        """(default measure, whether the user must choose conversions first) for an account."""
        return self.default_measure, self.goal_required

    async def get_conversion_options(self, account_id: str) -> list[ConversionOption]:
        """Things this platform can count as a result for the account. Empty: nothing to choose."""
        return []

    async def get_goal(self, account_id: str) -> AccountGoal | None:
        return self.goals.get(account_id) if self.goals is not None else None

    async def set_goal(self, goal: AccountGoal) -> AccountGoal:
        """Store what counts as a result. The adapter counts those from then on."""
        if self.goals is None:
            raise ProviderNotAvailableError(f"{self.name.value} has no choice of results; it always counts sales.")
        options = {o.id for o in await self.get_conversion_options(goal.account_id)}
        if unknown := [r for r in goal.results if r not in options]:
            raise InvalidRequestError(f"Unknown result types {unknown}. Use list_conversion_options.")
        return self.goals.set(goal)

    # Read ----------------------------------------------------------------

    @abstractmethod
    async def get_campaigns(self, account_id: str) -> list[Campaign]:
        """All campaigns in an account. Raises NotFoundError for an unknown account."""

    @abstractmethod
    async def get_campaign(self, account_id: str, campaign_id: str) -> Campaign:
        """One campaign. Raises NotFoundError if it does not exist."""

    @abstractmethod
    async def get_keywords(self, account_id: str, campaign_id: str | None = None) -> list[Keyword]:
        """Keywords in an account, optionally limited to one campaign."""

    @abstractmethod
    async def get_search_terms(
        self,
        account_id: str,
        start_date: date,
        end_date: date,
        campaign_id: str | None = None,
    ) -> list[SearchTerm]:
        """Shopper queries with performance summed over [start_date, end_date], inclusive."""

    @abstractmethod
    async def get_campaign_metrics(
        self, account_id: str, start_date: date, end_date: date
    ) -> list[CampaignMetrics]:
        """Performance per campaign summed over [start_date, end_date], inclusive.

        One entry per campaign, including campaigns with no traffic (all zeros).
        """

    @abstractmethod
    async def get_negative_keywords(self, account_id: str, campaign_id: str | None = None) -> list[NegativeKeyword]:
        """Negative keywords in an account, optionally limited to one campaign."""

    @abstractmethod
    async def get_accounts(self) -> list[Account]:
        """Every account the credentials can see. An account is one advertiser in one marketplace."""

    @abstractmethod
    async def get_targets(self, account_id: str, campaign_id: str | None = None) -> list[Target]:
        """Non-keyword targets (auto groups, products, categories), optionally limited to one campaign."""

    @abstractmethod
    async def get_daily_campaign_metrics(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[DailyCampaignMetrics]:
        """One row per campaign per day with traffic in [start_date, end_date], inclusive."""

    @abstractmethod
    async def get_targeting_performance(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[TargetingPerformance]:
        """Performance per keyword and per target summed over the range, with current bids."""

    @abstractmethod
    async def get_placement_performance(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[PlacementPerformance]:
        """Performance per campaign per placement summed over the range."""

    @abstractmethod
    async def get_advertised_product_performance(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[AdvertisedProductPerformance]:
        """Performance per advertised product (book) per campaign summed over the range."""

    async def refresh_reports(self, account_id: str, start_date: date, end_date: date) -> list[str]:
        """Re-fetch cached performance for a range. Providers without a report cache have nothing to do."""
        return []

    # Write ---------------------------------------------------------------
    # Raw writes only. Review, dry run, guardrails and audit logging belong
    # to the Phase 2 action layer that calls these, never to the adapter.

    @abstractmethod
    async def update_bid(self, account_id: str, keyword_id: str, bid: Money) -> Keyword:
        """Set a keyword's bid. Returns the updated keyword."""

    async def update_target_bid(self, account_id: str, target_id: str, bid: Money) -> Target:
        """Set the bid of an auto or product target. Returns the updated target.

        Not abstract: a platform without targets (or without writes yet) keeps working and says so.
        """
        raise ProviderNotAvailableError(f"{self.name.value} cannot change target bids in this version.")

    @abstractmethod
    async def pause_campaign(self, account_id: str, campaign_id: str) -> Campaign:
        """Pause a campaign. Returns the updated campaign."""

    @abstractmethod
    async def add_negative_keyword(
        self,
        account_id: str,
        campaign_id: str,
        text: str,
        match_type: NegativeMatchType,
        ad_group_id: str | None = None,
    ) -> NegativeKeyword:
        """Block a query in a campaign (or one ad group). Returns the created negative keyword."""

    @abstractmethod
    async def update_campaign_budget(self, account_id: str, campaign_id: str, daily_budget: Money) -> Campaign:
        """Set a campaign's daily budget. Returns the updated campaign."""


class ProviderLogin(ABC):
    """In-chat login for one platform: open a consent page, paste back where it landed.

    The adapter's app credentials (client id and secret) come from settings. The
    login produces the per-user token, which the caller saves to OPENADS_HOME/.env.
    """

    provider: Provider
    #: What the user does after approving, shown with the consent link.
    after_approval: str = "Then call finish_connecting with the full address the browser ends on."

    @abstractmethod
    async def start(self) -> str:
        """Begin a login. Returns the consent page URL for the user to open."""

    @abstractmethod
    async def finish(self, redirected_url: str) -> dict[str, str]:
        """Complete the login from the URL the browser landed on.

        Returns settings to save, such as {"AMAZON_ADS_REFRESH_TOKEN": "..."}.
        Raises OpenAdsError when the URL is not from the login just started.
        """
