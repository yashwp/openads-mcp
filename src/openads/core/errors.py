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
