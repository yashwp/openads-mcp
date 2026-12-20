"""Which accounts a tool call is about: the one named, the configured default, or every visible account."""

from openads.core.models import Account
from openads.mcp.sales_tools import _find_account


async def resolve_accounts(deps, account_id: str | None) -> list[Account]:
    accounts = await deps.provider.get_accounts()
    if account_id:
        return [_find_account(accounts, account_id)]
    if deps.settings.multi_provider or not deps.settings.default_account_id:
        return accounts
    # Single-platform mode: the configured default account, as every other tool uses.
    return [_find_account(accounts, deps.settings.default_account_id)]
