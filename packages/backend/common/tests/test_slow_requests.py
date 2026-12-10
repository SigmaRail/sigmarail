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
