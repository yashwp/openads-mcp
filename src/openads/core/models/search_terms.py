"""Search term domain: what shoppers actually typed, and how it performed.

The raw material for keyword harvesting and negative keyword suggestions.
"""

from datetime import date

from openads.core.models.common import Performance, Provider


class SearchTerm(Performance):
    """Performance of one shopper query over a date range.

    keyword_id is None when the query matched through automatic targeting
    rather than a keyword the advertiser chose.
    """

    provider: Provider
    account_id: str
    campaign_id: str
    ad_group_id: str
    keyword_id: str | None = None
    #: What matched the query: keyword text, or an auto group such as "close-match".
    matched_by: str | None = None
    query: str
    start_date: date
    end_date: date
