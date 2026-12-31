"""Tell MCP clients which tools only read, so they can allow all reads once and ask only for changes.

A client cannot tell get_campaigns from execute_plan unless the server says so. These are the standard
MCP hints: readOnlyHint (changes nothing), destructiveHint (changes the outside world, here the ad account).

How each tool is classified:
  reads            get_*, find_*, suggest_*, list_*, compare_*, plus generate_report. Some (get_daily_report and
                   friends) also import new KDP downloads into the local database as a side effect; that is a
                   cache, never the ad account, so they stay reads.
  plan_actions,    store a pending plan in the local database and apply nothing. Applying needs execute_plan.
  propose_changes
  local writes     record snapshots, reports, imports or a goal in the local database. Not read-only, not destructive.
  execute_plan     the only tool that changes the ad account. Destructive, and the one a client should keep asking about.
  anything else    a change by default: a new tool must be classified on purpose to count as a read.
"""

from fastmcp.server.middleware import Middleware, MiddlewareContext
from mcp.types import ToolAnnotations

READ_PREFIXES = ("get_", "find_", "suggest_", "list_", "compare_")
READ_NAMES = frozenset({"generate_report", "plan_actions", "propose_changes"})
LOCAL_WRITES = frozenset({"import_sales_reports", "refresh_reports", "set_account_goal", "sync_campaigns",
                          "track_changes"})
APPLY = "execute_plan"

_READ = ToolAnnotations(readOnlyHint=True)
_LOCAL = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True)
_APPLY = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=True)
_CHANGE = ToolAnnotations(readOnlyHint=False, destructiveHint=False)


def annotations_for(name: str) -> ToolAnnotations:
    if name == APPLY:
        return _APPLY
    if name in READ_NAMES or name.startswith(READ_PREFIXES):
        return _READ
    if name in LOCAL_WRITES:
        return _LOCAL
    return _CHANGE


class ToolHints(Middleware):
    """Adds the hints to every tool in tools/list, so no tool can be left without them."""

    async def on_list_tools(self, context: MiddlewareContext, call_next):
        return [t.model_copy(update={"annotations": annotations_for(t.name)}) for t in await call_next(context)]
