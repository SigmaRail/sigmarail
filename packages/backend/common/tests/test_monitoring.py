"""The error-reporting library starts only when SENTRY_DSN is set (#1535).

Starting it patches Django, logging and the database layer for the life of the process, so each
case loads the settings in its own interpreter and nothing is left started for other tests.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

# The suite's autouse fixtures use the database; these cases don't.
pytestmark = pytest.mark.django_db

BACKEND_DIR = Path(__file__).resolve().parents[2]

# Port 9 on this machine: a valid address with nothing behind it. No case here captures an event
# while the library is started, so nothing is sent even to it.
DSN = "http://public@127.0.0.1:9/1"

LOAD_SETTINGS = """
import json
import logging

import django
import sentry_sdk

django.setup()

from django.core.handlers.wsgi import WSGIHandler
from django.db.backends.utils import CursorWrapper


def report(**facts):
    print("REPORT " + json.dumps(facts))
"""

REPORT_STATE = """
client = sentry_sdk.get_client()
report(
    started=client.is_active(),
    hooked={
        "django": "sentry" in WSGIHandler.__call__.__code__.co_filename,
        "logging": "sentry" in logging.Logger.callHandlers.__code__.co_filename,
        "database": "sentry" in CursorWrapper.execute.__code__.co_filename,
    },
    options={
        "dsn": client.options.get("dsn"),
        "environment": client.options.get("environment"),
        "traces_sample_rate": client.options.get("traces_sample_rate"),
        "send_default_pii": client.options.get("send_default_pii"),
        "integrations": [type(i).__name__ for i in client.options.get("integrations") or []],
        "ignore_errors": [e.__name__ for e in client.options.get("ignore_errors") or []],
    },
)
"""

USE_DIRECT_CALLS = """
from graphql import GraphQLError

from common.graphql.views import DRFAuthenticatedGraphQLView
from common.middleware import SentryMiddleware

error = ValueError("boom")
try:
    SentryMiddleware().on_error(error)
except ValueError as raised:
    same_error_raised = raised is error

formatted = DRFAuthenticatedGraphQLView.format_error(GraphQLError("boom", original_error=error))

with sentry_sdk.start_transaction(op="query", name="probe"):
    transaction_body_ran = True

report(
    same_error_raised=same_error_raised,
    formatted_message=formatted["message"],
    transaction_body_ran=transaction_body_ran,
    started=sentry_sdk.get_client().is_active(),
)
"""


def run_with_dsn(dsn, script):
    env = {name: value for name, value in os.environ.items() if not name.startswith("SENTRY_")}
    env.update(DJANGO_SETTINGS_MODULE="config.settings", ENVIRONMENT_NAME="test-environment")
    if dsn is not None:
        env["SENTRY_DSN"] = dsn
    result = subprocess.run(  # noqa: S603 - fixed scripts above, no outside input
        [sys.executable, "-c", LOAD_SETTINGS + script],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    [line] = [line for line in result.stdout.splitlines() if line.startswith("REPORT ")]
    return json.loads(line.removeprefix("REPORT "))


@pytest.mark.parametrize("dsn", [None, ""], ids=["unset", "empty"])
def test_without_a_dsn_the_library_is_not_started_and_hooks_nothing(dsn):
    state = run_with_dsn(dsn, REPORT_STATE)

    assert state["started"] is False
    assert state["hooked"] == {"django": False, "logging": False, "database": False}


def test_with_a_dsn_the_library_starts_with_its_options():
    state = run_with_dsn(DSN, REPORT_STATE)

    assert state == {
        "started": True,
        "hooked": {"django": True, "logging": True, "database": True},
        "options": {
            "dsn": DSN,
            "environment": "test-environment",
            "traces_sample_rate": 0.2,
            "send_default_pii": True,
            "integrations": ["DjangoIntegration"],
            "ignore_errors": ["InvalidToken"],
        },
    }


def test_direct_calls_work_when_the_library_is_not_started():
    assert run_with_dsn(None, USE_DIRECT_CALLS) == {
        "same_error_raised": True,
        "formatted_message": "boom",
        "transaction_body_ran": True,
        "started": False,
    }
