"""The router (MultiProvider) must pass every write on to the right platform.

Found live: target bids failed with "mock cannot change target bids" because the router did not forward
update_target_bid, so the base-class default ran instead of the Amazon adapter.
"""

from decimal import Decimal

import pytest

from openads.core.errors import ProviderNotAvailableError
from openads.core.models import Money, Provider
from openads.providers.base import AdProvider
from openads.providers.mock import MockProvider
from openads.providers.multi import MultiProvider


def write_methods() -> list[str]:
    """Every method the base class exposes for changing an account (names that start with update/pause/add)."""
    return sorted(n for n in dir(AdProvider)
                  if n.startswith(("update_", "pause_", "add_", "resume_", "remove_", "delete_", "set_bid"))
                  and callable(getattr(AdProvider, n)) and n not in {"add"})


def test_router_overrides_every_write_the_base_class_has():
    missing = [n for n in write_methods() if n not in MultiProvider.__dict__]
    assert missing == [], f"MultiProvider falls back to the base default for: {missing}"


@pytest.mark.asyncio
async def test_target_bid_reaches_the_platform_and_comes_back_with_the_public_id(session_factory):
    multi = MultiProvider({Provider.MOCK: MockProvider()})
    account = (await multi.get_accounts())[0]
    targets = await multi.get_targets(account.id)
    target = next(t for t in targets if t.bid is not None)
    new = Money(amount=Decimal("0.33"), currency=target.bid.currency)

    changed = await multi.update_target_bid(account.id, target.id, new)

    assert changed.id == target.id and changed.bid.amount == Decimal("0.33")
    assert changed.account_id == account.id
    again = {t.id: t for t in await multi.get_targets(account.id)}
    assert again[target.id].bid.amount == Decimal("0.33")


@pytest.mark.asyncio
async def test_platform_that_cannot_change_target_bids_still_says_so(session_factory):
    class NoTargets(MockProvider):
        update_target_bid = AdProvider.update_target_bid

    multi = MultiProvider({Provider.MOCK: NoTargets()})
    account = (await multi.get_accounts())[0]
    with pytest.raises(ProviderNotAvailableError):
        await multi.update_target_bid(account.id, "x", Money(amount=Decimal("0.3"), currency="USD"))
