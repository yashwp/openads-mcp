---
description: Today's ads brief. What changed yesterday, what to fix, and book sales.
---

Give me my ads brief for today.

1. Call the `get_daily_brief` tool from the openads server.
2. Start with the to-do list: what needs doing today, most important first, one line each. If nothing needs doing, say so plainly.
3. Then a short table per account: yesterday's spend, sales, orders and ACOS against the day before.
4. If book sales are included: royalties and orders for the period, and the last day's orders.
5. Say how fresh the data is. If an account's report is still building, say when to ask again.
6. If a platform is not connected, offer to connect it with `connect_ad_platform`.
7. If an account needs a goal, ask me what counts as a result there (show the options it lists), then save my answer with `set_account_goal`. Ask once; never guess.
8. Offer to prepare the suggested changes with `plan_actions`. Never call `execute_plan` unless I approve the exact plan in this conversation.

$ARGUMENTS
