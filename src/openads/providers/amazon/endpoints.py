"""Every Amazon URL and constant in one place.

Token endpoints and the 1-hour access-token lifetime are confirmed from the
Login with Amazon docs. The Ads API hosts, consent URLs and profile path are
the long-standing published values; `openads-amazon-auth check` exercises
all of them on the day API access is approved.
"""

from enum import StrEnum


class Region(StrEnum):
    """Amazon Ads regions. US is NA; UK is EU."""

    NA = "na"
    EU = "eu"
    FE = "fe"


#: Permission the user grants this app on the consent screen.
SCOPE = "advertising::campaign_management"

#: Consent screen the user visits once to authorise the app.
AUTH_URLS = {
    Region.NA: "https://www.amazon.com/ap/oa",
    Region.EU: "https://eu.account.amazon.com/ap/oa",
    Region.FE: "https://apac.account.amazon.com/ap/oa",
}

#: Login with Amazon token endpoints. LWA docs: tokens can be refreshed at any of them.
TOKEN_URLS = {
    Region.NA: "https://api.amazon.com/auth/o2/token",
    Region.EU: "https://api.amazon.co.uk/auth/o2/token",
    Region.FE: "https://api.amazon.co.jp/auth/o2/token",
}

#: Amazon Ads API hosts.
API_URLS = {
    Region.NA: "https://advertising-api.amazon.com",
    Region.EU: "https://advertising-api-eu.amazon.com",
    Region.FE: "https://advertising-api-fe.amazon.com",
}

PROFILES_PATH = "/v2/profiles"

#: Request headers the Ads API expects.
HEADER_CLIENT_ID = "Amazon-Advertising-API-ClientId"
HEADER_SCOPE = "Amazon-Advertising-API-Scope"
