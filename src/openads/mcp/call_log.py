"""One log line per tool call: which tool, which account, how long, and why it failed.

FastMCP itself logs only "Error calling tool 'x'" with no reason. This adds the
reason (the message Claude sees) and a line for every success, so a terminal or
the log file shows what the server is doing.

Secrets: only a short allow-list of argument values is written (ids, dates,
counts). Everything else, such as an execute_plan token, is written by name only.
"""

import logging
import time
from typing import Any

from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import Middleware, MiddlewareContext

from openads.core.errors import ReportPendingError

log = logging.getLogger("openads.calls")

#: Argument names whose values are safe and useful to log.
SAFE_ARGS = frozenset(
    {"account_id", "campaign_id", "start_date", "end_date", "days", "limit", "since", "until", "kind", "state"}
)
_MAX_REASON = 300


def describe_args(arguments: dict[str, Any] | None) -> str:
    """'account_id=amazon:US days=7 other_arg' : allow-listed values, other names only."""
    parts = []
    for key, value in (arguments or {}).items():
        parts.append(f"{key}={value}" if key in SAFE_ARGS else key)
    return " ".join(parts)


class CallLogger(Middleware):
    async def on_call_tool(self, context: MiddlewareContext, call_next):
        name = context.message.name
        args = describe_args(context.message.arguments)
        started = time.perf_counter()
        try:
            result = await call_next(context)
        except ToolError as exc:
            reason = " ".join(str(exc).split())[:_MAX_REASON]
            if isinstance(exc.__cause__, ReportPendingError):
                # Normal on the first ask for a period: Amazon is still building the report.
                log.info("tool=%s PENDING in %.1fs [%s] %s", name, time.perf_counter() - started, args, reason)
                raise
            log.warning("tool=%s FAILED in %.1fs [%s] reason: %s", name, time.perf_counter() - started, args, reason)
            raise
        except Exception:
            log.exception("tool=%s CRASHED in %.1fs [%s]", name, time.perf_counter() - started, args)
            raise
        log.info("tool=%s ok in %.1fs [%s]", name, time.perf_counter() - started, args)
        return result
