"""Provider-neutral errors. Adapters translate their API errors into these.

The MCP layer turns any OpenAdsError into a clean tool error for Claude,
so no adapter stack trace or API payload ever reaches the conversation.
"""


class OpenAdsError(Exception):
    """Base class. Catch this to handle every expected failure."""


class NotFoundError(OpenAdsError):
    """Account, campaign or keyword does not exist."""


class InvalidRequestError(OpenAdsError):
    """The request is well-formed but not allowed, for example a bid in the wrong currency."""


class ProviderNotAvailableError(OpenAdsError):
    """The selected provider has no working adapter yet, or is not configured."""


class ConfigurationError(OpenAdsError):
    """A required setting is missing or malformed. Raised at startup, never mid-request.

    Messages name the setting (for example AMAZON_ADS_CLIENT_ID), never its value.
    """


class AuthenticationError(OpenAdsError):
    """The ad platform rejected our credentials, for example an expired refresh token."""


class ProviderRequestError(OpenAdsError):
    """The ad platform rejected or failed a request for a reason other than authentication."""


class ReportPendingError(OpenAdsError):
    """The platform is still building a report. The message says when it was requested; ask again later."""
