"""Phase 2 tools: plan changes, read the audit log, and (only in execution mode) apply a plan.

execute_plan is not registered at all unless EXECUTION_ENABLED=true, so a
server in its default state has no tool that can change an ad account.
"""

import logging

from fastmcp import FastMCP

from openads.actions import ActionService, AuditEntry, ExecutionResult, Guardrails, Plan
from openads.actions.followup import timeline_note
from openads.actions.models import ActionStatus
from openads.data.history import snapshot_account
from openads.core.models import Action, ActionMode, NegativeKeyword


def register_action_tools(mcp: FastMCP, deps) -> None:
    from openads.mcp.tools import _call

    s = deps.settings
    service = ActionService(deps.provider, deps.session_factory, Guardrails.from_settings(s), s.execution_enabled)

    def account(account_id: str | None) -> str:
        return account_id or s.default_account_id

    @mcp.tool
    async def get_negative_keywords(account_id: str | None = None, campaign_id: str | None = None) -> list[NegativeKeyword]:
        """List negative keywords: terms ads are blocked from showing on.

        Args:
            account_id: Account identifier. Omit to use the configured default account.
            campaign_id: Limit to one campaign. Omit for all campaigns.
        """
        return await _call(deps.provider.get_negative_keywords(account(account_id), campaign_id))

    @mcp.tool
    async def plan_actions(
        actions: list[Action],
        mode: ActionMode = ActionMode.REVIEW,
        account_id: str | None = None,
    ) -> Plan:
        """Check proposed changes against the live account and the guardrails. Changes nothing.

        Guardrails: bid change at most 30% per action, budget at most 2x, minimum bid and
        budget, no duplicates, a daily cap on applied actions. Each action comes back with
        before, after and any violations. If all pass, the plan carries a one-time
        confirmation_token that expires in minutes.

        Args:
            actions: Changes to check. Each has a type: update_bid (keyword_id, new_bid),
                pause_campaign (campaign_id), add_negative_keyword (campaign_id, text,
                match_type negative_exact or negative_phrase, optional ad_group_id),
                update_budget (campaign_id, new_daily_budget). Each takes an optional reason.
            mode: review (default) only checks. dry_run also writes each action to the
                audit log as simulated, so there is a record of what would have happened.
            account_id: Account identifier. Omit to use the configured default account.
        """
        return await _call(service.plan(actions, account(account_id), mode))

    @mcp.tool
    async def get_audit_log(account_id: str | None = None, plan_id: str | None = None, limit: int = 50) -> list[AuditEntry]:
        """Recorded dry runs and applied, rejected, failed or skipped changes, newest first.

        Args:
            account_id: Account identifier. Omit to use the configured default account.
            plan_id: Only entries for one plan.
            limit: Most entries to return, 1 to 500.
        """
        return service.audit(account(account_id), max(1, min(limit, 500)), plan_id)

    if not s.execution_enabled:
        return

    @mcp.tool
    async def execute_plan(plan_id: str, confirmation_token: str) -> ExecutionResult:
        """Apply a reviewed plan to the live ad account. Spends real money.

        Only call this after showing the user every action in the plan and getting their
        explicit approval in this conversation. The token works once and expires.
        Every action is re-checked against the guardrails first; if any fails, nothing
        is applied. Actions run in order and stop at the first failure. Each one is
        written to the audit log.

        Args:
            plan_id: From plan_actions.
            confirmation_token: From the same plan_actions result.
        """
        result = await _call(service.execute(plan_id, confirmation_token))
        if not any(o.status == ActionStatus.APPLIED for o in result.outcomes):
            return result
        # Record the new values now, so "days since the last change" counts from today. Never fails the execution.
        refreshed = False
        try:
            await snapshot_account(deps.session_factory, deps.provider, result.account_id)
            refreshed = True
        except Exception:  # noqa: BLE001 - the changes are already applied and audited
            logging.getLogger("openads.calls").warning("history refresh after execute_plan failed", exc_info=True)
        return result.model_copy(update={"history_refreshed": refreshed,
                                         "timeline_note": timeline_note(result, deps.today())})
