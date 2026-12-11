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


def test_gunicorn_boots_a_real_worker_with_this_config(tmp_path):
    """A hook that raises kills every worker at boot (#484, af0bd58c). Boot one uvicorn worker
    with config.gunicorn and the real ASGI app, and serve one request."""
    import os
    import socket
    import subprocess
    import sys
    import time
    import urllib.error
    import urllib.request

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {**os.environ, "PORT": str(port), "WEB_CONCURRENCY": "1"}
    log = tmp_path / "gunicorn.log"
    with log.open("w") as out:
        server = subprocess.Popen(  # noqa: S603 - a fixed command
            [sys.executable, "-m", "gunicorn", "-c", "python:config.gunicorn", "--bind", f"127.0.0.1:{port}",
             "config.asgi:application"],
            stdout=out, stderr=subprocess.STDOUT, env=env)
    try:
        status = None
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and server.poll() is None:
            # Any answer from the app means the worker booted: CI's ALLOWED_HOSTS gives 400 for
            # 127.0.0.1, and urlopen raises that as an HTTPError (an OSError), so take its code.
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/translations/locales/", timeout=5) as r:  # noqa: S310
                    status = r.status
                break
            except urllib.error.HTTPError as error:
                status = error.code
                break
            except OSError:
                time.sleep(0.5)
        text = log.read_text()
        assert "Exception in worker" not in text, text[-3000:]
        assert status is not None and status < 500, text[-3000:]
    finally:
        server.terminate()
        server.wait(timeout=30)
