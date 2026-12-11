"""A slow request is logged with its path and GraphQL operation (#882)."""

import json
import logging

import pytest
from django.http import HttpResponse
from django.test import RequestFactory

from common.middleware import SlowRequestLogMiddleware

# The suite's autouse fixtures (free_plan_price) need the database.
pytestmark = pytest.mark.django_db


def test_a_request_over_the_threshold_is_logged_with_its_operation(monkeypatch, caplog):
    monkeypatch.setenv("SLOW_REQUEST_SECONDS", "0")
    middleware = SlowRequestLogMiddleware(lambda request: HttpResponse(status=200))
    request = RequestFactory().post(
        "/api/graphql/", data=json.dumps({"operationName": "runsList", "query": "{ x }"}),
        content_type="application/json",
    )
    with caplog.at_level(logging.WARNING, logger="slow_requests"):
        middleware(request)
    assert "POST /api/graphql/ op=runsList status=200" in caplog.text


def test_a_fast_request_is_not_logged(monkeypatch, caplog):
    monkeypatch.setenv("SLOW_REQUEST_SECONDS", "60")
    middleware = SlowRequestLogMiddleware(lambda request: HttpResponse(status=200))
    with caplog.at_level(logging.WARNING, logger="slow_requests"):
        middleware(RequestFactory().get("/api/backtests/runs"))
    assert caplog.text == ""


def test_the_time_a_request_queued_counts_and_is_logged(monkeypatch, caplog):
    """#484: the wait for the worker's sync thread, from the arrival config.asgi stamps."""
    import time

    monkeypatch.setenv("SLOW_REQUEST_SECONDS", "5")
    middleware = SlowRequestLogMiddleware(lambda request: HttpResponse(status=200))
    request = RequestFactory().get("/api/backtests/runs/r1/day-snapshots")
    request.scope = {"sigmarail.received": time.monotonic() - 30}
    with caplog.at_level(logging.WARNING, logger="slow_requests"):
        middleware(request)
    assert "queued=30.0s GET /api/backtests/runs/r1/day-snapshots" in caplog.text


@pytest.mark.parametrize(("query", "name"), [
    ("query RunsList { a }", "RunsList"),
    ("{ me { id } }", "me"),
    ("query ($id: ID!) { sigmarailRunFacts(runId: $id) { x } }", "sigmarailRunFacts"),
])
def test_a_request_without_an_operation_name_is_named_from_its_query(monkeypatch, caplog, query, name):
    monkeypatch.setenv("SLOW_REQUEST_SECONDS", "0")
    middleware = SlowRequestLogMiddleware(lambda request: HttpResponse(status=200))
    request = RequestFactory().post("/api/graphql/", data=json.dumps({"query": query}),
                                    content_type="application/json")
    with caplog.at_level(logging.WARNING, logger="slow_requests"):
        middleware(request)
    assert f"op={name} status=200" in caplog.text


def test_an_aborted_uvicorn_worker_dumps_its_stacks():
    """#484: uvicorn resets SIGABRT, so gunicorn's worker_abort never ran; faulthandler does.
    Called for real: a hook that raises kills every worker at boot."""
    import faulthandler

    from config import gunicorn

    was_enabled = faulthandler.is_enabled()
    try:
        gunicorn.post_worker_init(object())
        assert faulthandler.is_enabled()
    finally:
        if not was_enabled:
            faulthandler.disable()


def test_an_aborted_worker_writes_its_stacks_and_dies(tmp_path):
    """The hook in a real child process: SIGABRT writes every thread's stack, then ends it."""
    import signal
    import subprocess
    import sys

    script = ("import os, signal, sys; sys.path.insert(0, os.getcwd()); "
              "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings'); "
              "from config.gunicorn import post_worker_init; post_worker_init(None); "
              "os.kill(os.getpid(), signal.SIGABRT)")
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)  # noqa: S603 - a fixed script
    assert done.returncode == -signal.SIGABRT
    assert "Fatal Python error: Aborted" in done.stderr and "most recent call first" in done.stderr


def test_the_asgi_app_stamps_each_http_request_on_arrival():
    import asyncio

    from config.asgi import _stamp_arrival

    seen = {}

    async def app(scope, receive, send):
        seen.update(scope)

    asyncio.run(_stamp_arrival(app)({"type": "http"}, None, None))
    assert isinstance(seen["sigmarail.received"], float)
