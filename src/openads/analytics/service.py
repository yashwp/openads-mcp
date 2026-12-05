"""Fetch from the provider once, run every analysis. The only async code in analytics."""

import asyncio
from datetime import date

from openads.analytics.bids import suggest_bid_changes
from openads.analytics.budgets import suggest_budget_changes
from openads.analytics.harvesting import find_harvest_candidates
from openads.analytics.models import AnalysisResult
from openads.analytics.negatives import suggest_negatives
from openads.analytics.summary import summarize
from openads.analytics.thresholds import Thresholds
from openads.analytics.waste import find_wasted_spend
from openads.core.errors import InvalidRequestError
from openads.providers.base import AdProvider


async def analyze(
    provider: AdProvider, account_id: str, start_date: date, end_date: date, thresholds: Thresholds
) -> AnalysisResult:
    if start_date > end_date:
        raise InvalidRequestError("start_date must be on or before end_date.")

    # Four independent reads, fetched concurrently.
    campaigns, keywords, terms, metrics = await asyncio.gather(
        provider.get_campaigns(account_id),
        provider.get_keywords(account_id),
        provider.get_search_terms(account_id, start_date, end_date),
        provider.get_campaign_metrics(account_id, start_date, end_date),
    )
    currency = campaigns[0].daily_budget.currency if campaigns else "USD"
    days = (end_date - start_date).days + 1

    return AnalysisResult(
        account_id=account_id,
        currency=currency,
        start_date=start_date,
        end_date=end_date,
        target_acos=thresholds.target_acos,
        summary=summarize(metrics, start_date, end_date, currency),
        wasted_spend=find_wasted_spend(terms, thresholds, currency),
        bid_changes=suggest_bid_changes(terms, keywords, thresholds),
        harvest=find_harvest_candidates(terms, keywords, thresholds),
        negatives=suggest_negatives(terms, keywords, thresholds),
        budget_changes=suggest_budget_changes(campaigns, metrics, thresholds, days),
    )
