"""Logging: one line per tool call with the reason for failures, and no secrets."""

import logging
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.testclient import TestClient

from openads.core.errors import ReportPendingError
from openads.data.repositories.actions import as_utc
from openads.mcp.call_log import CallLogger, describe_args
from openads.mcp.http_auth import TokenAuth
from openads.server import create_server, setup_logging


def test_only_safe_argument_values_are_described():
    text = describe_args({"account_id": "amazon:US", "days": 7, "token": "SECRET-TOKEN", "plan_id": "abc"})
    assert "account_id=amazon:US" in text and "days=7" in text
    assert "SECRET-TOKEN" not in text and "abc" not in text
    assert "token" in text and "plan_id" in text  # names only


async def test_successful_call_is_logged(settings, caplog):
    caplog.set_level(logging.INFO, logger="openads.calls")
    async with Client(create_server(settings)) as client:
        await client.call_tool("get_campaigns", {})
    assert any("tool=get_campaigns ok" in r.getMessage() for r in caplog.records)


async def test_failed_call_logs_the_reason(settings, caplog):
    caplog.set_level(logging.INFO, logger="openads.calls")
    async with Client(create_server(settings)) as client:
        with pytest.raises(ToolError):
            await client.call_tool("get_campaign", {"campaign_id": "does-not-exist"})
    failed = [r for r in caplog.records if "FAILED" in r.getMessage()]
    assert failed and "tool=get_campaign " in failed[0].getMessage()
    assert "campaign_id=does-not-exist" in failed[0].getMessage()
    assert "reason:" in failed[0].getMessage()


def test_rejected_http_request_is_logged_without_the_path(caplog):
    caplog.set_level(logging.WARNING, logger="openads.http")
    app = Starlette(middleware=[Middleware(TokenAuth, token="t" * 40)])
    assert TestClient(app).get("/mistyped-secret-in-path/mcp").status_code == 401
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "rejected a request" in text
    assert "mistyped-secret" not in text


def test_setup_logging_writes_a_file_and_a_console_handler(settings, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENADS_HOME", str(tmp_path / "home"))
    logger = logging.getLogger("openads")
    try:
        log_file = setup_logging(settings)
        assert log_file == tmp_path / "home" / "logs" / "openads.log"
        logging.getLogger("openads.test").warning("hello log")
        for handler in logger.handlers:
            handler.flush()
        assert "hello log" in log_file.read_text(encoding="utf-8")
        assert len(logger.handlers) == 2
    finally:
        for handler in list(logger.handlers):
            handler.close()
            logger.removeHandler(handler)
        logger.propagate = True
        logger.setLevel(logging.NOTSET)


async def test_pending_report_is_info_not_a_failure(caplog):
    caplog.set_level(logging.INFO, logger="openads.calls")
    context = SimpleNamespace(message=SimpleNamespace(name="get_search_terms", arguments={"account_id": "amazon:UK"}))

    async def pending(_ctx):
        try:
            raise ReportPendingError("Amazon is building the report")
        except ReportPendingError as exc:
            raise ToolError(str(exc)) from exc

    with pytest.raises(ToolError):
        await CallLogger().on_call_tool(context, pending)
    record = next(r for r in caplog.records if "PENDING" in r.getMessage())
    assert record.levelno == logging.INFO and "account_id=amazon:UK" in record.getMessage()


def test_as_utc_converts_instead_of_relabelling():
    ist = datetime(2026, 12, 19, 12, 3, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    assert as_utc(ist) == datetime(2026, 12, 19, 6, 33, tzinfo=UTC)
    assert as_utc(ist).hour == 6  # was 12 when only the label was attached
    assert as_utc(datetime(2026, 12, 19, 6, 33)).tzinfo is UTC
