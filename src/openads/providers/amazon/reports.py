"""Amazon async reports: what to request, and the request, poll, download and cache cycle.

Amazon builds reports in the background, from a few minutes to over half an
hour. So a read never blocks on Amazon:

    all days cached          -> answered from the database
    a job is still running   -> checked once; if done, stored and answered
    days missing             -> a job is started, ReportPendingError says to ask again later

Every report is daily, so later questions about any range inside what was
fetched need no new job. Column names were verified on a live account.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from openads.core.errors import InvalidRequestError, ProviderRequestError, ReportPendingError
from openads.data.repositories.reports import ReportStore, days
from openads.providers.amazon.client import AmazonAdsClient
from openads.providers.amazon.endpoints import Region

#: Amazon keeps about 95 days of sponsored products report data.
HISTORY_DAYS = 95
#: Longest range Amazon accepts in one daily report.
MAX_SPAN_DAYS = 31
#: A job still unfinished after this long is treated as lost and requested again.
STALE_AFTER = timedelta(hours=3)

_PERF = ["impressions", "clicks", "cost", "purchases14d", "sales14d"]


@dataclass(frozen=True)
class ReportSpec:
    label: str
    report_type: str
    group_by: list[str]
    columns: list[str]


SPECS = {
    "campaign_daily": ReportSpec(
        "campaign performance", "spCampaigns", ["campaign"],
        ["date", "campaignId", *_PERF, "kindleEditionNormalizedPagesRead14d", "kindleEditionNormalizedPagesRoyalties14d"],
    ),
    "targeting_daily": ReportSpec(
        "keyword and targeting performance", "spTargeting", ["targeting"],
        ["date", "campaignId", "adGroupId", "keywordId", "keyword", "keywordType", "matchType", "targeting",
         "keywordBid", *_PERF],
    ),
    "search_terms_daily": ReportSpec(
        "search term performance", "spSearchTerm", ["searchTerm"],
        ["date", "campaignId", "adGroupId", "keywordId", "keyword", "matchType", "targeting", "searchTerm", *_PERF],
    ),
    "placement_daily": ReportSpec(
        "placement performance", "spCampaigns", ["campaign", "campaignPlacement"],
        ["date", "campaignId", "placementClassification", *_PERF],
    ),
    "advertised_product_daily": ReportSpec(
        "advertised book performance", "spAdvertisedProduct", ["advertiser"],
        ["date", "campaignId", "adGroupId", "advertisedAsin", *_PERF],
    ),
}


def request_body(kind: str, start: date, end: date) -> dict:
    spec = SPECS[kind]
    return {
        "name": f"openads {kind} {start} {end}",
        "startDate": start.isoformat(),
        "endDate": end.isoformat(),
        "configuration": {
            "adProduct": "SPONSORED_PRODUCTS",
            "reportTypeId": spec.report_type,
            "groupBy": spec.group_by,
            "columns": spec.columns,
            "timeUnit": "DAILY",
            "format": "GZIP_JSON",
        },
    }


def chunks(missing: list[date]) -> list[tuple[date, date]]:
    """Group sorted days into contiguous runs of at most MAX_SPAN_DAYS."""
    runs: list[tuple[date, date]] = []
    for d in missing:
        if runs and d == runs[-1][1] + timedelta(days=1) and (d - runs[-1][0]).days < MAX_SPAN_DAYS:
            runs[-1] = (runs[-1][0], d)
        else:
            runs.append((d, d))
    return runs


class ReportFetcher:
    def __init__(self, client: AmazonAdsClient, store: ReportStore) -> None:
        self.client = client
        self.store = store

    def validate(self, start: date, end: date, today: date) -> None:
        if start > end:
            raise InvalidRequestError("start_date must be on or before end_date.")
        if start < today - timedelta(days=HISTORY_DAYS):
            raise InvalidRequestError(f"Amazon keeps about {HISTORY_DAYS} days of report data; start later.")

    async def poll(self, region: Region, profile_id: str, account_id: str, kind: str) -> None:
        """Check every running job for this report kind once; store finished ones."""
        now = datetime.now(UTC)
        for job in self.store.pending(account_id, kind):
            if now - job.requested_at > STALE_AFTER:
                self.store.fail(job.id, "No result after 3 hours; requested again on next read.")
                continue
            status = await self.client.get_report(region, profile_id, job.remote_id)
            state = status.get("status")
            if state == "COMPLETED":
                rows = await self.client.download_report(status["url"])
                self.store.complete(job.id, ((date.fromisoformat(r["date"]), r) for r in rows))
            elif state == "FAILURE":
                self.store.fail(job.id, str(status.get("failureReason") or "Amazon reported a failure."))

    async def request_missing(
        self, region: Region, profile_id: str, account_id: str, kind: str, wanted: list[date], force: bool = False
    ) -> list[tuple[date, date]]:
        """Start jobs for wanted days not cached and not already running. Returns the ranges requested."""
        running = {d for job in self.store.pending(account_id, kind) for d in days(job.start_date, job.end_date)}
        have = set() if force else self.store.covered_days(account_id, kind)
        missing = sorted(d for d in wanted if d not in have and d not in running)
        started = []
        for first, last in chunks(missing):
            remote_id = await self.client.create_report(region, profile_id, request_body(kind, first, last))
            self.store.add_request(account_id, kind, first, last, remote_id)
            started.append((first, last))
        return started

    async def rows(
        self, region: Region, profile_id: str, account_id: str, kind: str, start: date, end: date, today: date
    ) -> list[dict]:
        self.validate(start, end, today)
        wanted = days(start, end)
        if not set(wanted) <= self.store.covered_days(account_id, kind):
            try:
                await self.poll(region, profile_id, account_id, kind)
            except ProviderRequestError:
                pass  # a failed status check is retried on the next read
            if not set(wanted) <= self.store.covered_days(account_id, kind):
                await self.request_missing(region, profile_id, account_id, kind, wanted)
                jobs = self.store.pending(account_id, kind)
                since = min((j.requested_at for j in jobs), default=datetime.now(UTC))
                raise ReportPendingError(
                    f"Amazon is building the {SPECS[kind].label} report for {start} to {end} "
                    f"(requested {since:%Y-%m-%d %H:%M} UTC). Amazon usually takes 5 to 40 minutes. "
                    "Ask again later; everything fetched is kept, so later questions about these days are instant."
                )
        return [payload for _, payload in self.store.rows(account_id, kind, start, end)]
