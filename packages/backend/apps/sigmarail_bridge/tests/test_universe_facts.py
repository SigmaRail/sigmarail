"""SigmaRailUniverseFacts: stored screen facts for the Universe view (ADR 0051-0053, #257)."""

from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from rest_framework.exceptions import ValidationError

from apps.sigmarail_bridge.graphql import Query

from .v3_examples import example

# The backend's autouse fixtures (the free plan's price) write to the database.
pytestmark = pytest.mark.django_db

INFO = SimpleNamespace(context=SimpleNamespace(user=object()))


class _Client:
    closed = 0

    def __init__(self, rows=()):
        self.rows = list(rows)

    def query(self, sql, parameters=None, settings=None):
        assert "screen_registry" in sql
        return SimpleNamespace(result_rows=self.rows, column_names=[])

    def close(self):
        _Client.closed += 1


def _resolve(document, start="2024-01-02", end="2024-12-31", bucket=None):
    return Query.resolve_sigmarail_universe_facts(None, INFO, document, start, end, "tenant-relay-id", bucket=bucket)


def test_the_resolver_passes_the_document_window_and_bucket_and_closes_its_client():
    document = example("liquid-rs-leaders")
    seen = {}

    def facts(doc, start, end, bucket=None, client=None):
        seen.update(doc=doc, start=start, end=end, bucket=bucket, client=client)
        return {"stored": True, "bucket": "month", "points": []}

    _Client.closed = 0
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=object()), \
            patch("apps.sigmarail_bridge.graphql._clickhouse_client", _Client), \
            patch("sigmarail.screen_store.screen_facts", facts):
        result = _resolve(document, bucket="month")
    assert result == {"stored": True, "bucket": "month", "points": []}
    assert seen["doc"] == document and seen["bucket"] == "month"
    assert (seen["start"], seen["end"]) == (date(2024, 1, 2), date(2024, 12, 31))
    assert _Client.closed == 1


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"start": "2024-13-01"}, "ISO dates"),
    ({"start": "2024-12-31", "end": "2024-01-01"}, "on or before"),
    ({"bucket": "day"}, "bucket must be one of"),
])
def test_bad_windows_and_buckets_are_refused(kwargs, message):
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=object()), \
            pytest.raises(ValidationError, match=message):
        _resolve(example("liquid-rs-leaders"), **kwargs)


def test_a_query_whose_mask_is_not_registered_is_not_stored():
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=object()), \
            patch("apps.sigmarail_bridge.graphql._clickhouse_client", lambda: _Client(rows=[])):
        result = _resolve(example("liquid-rs-leaders"))
    assert result["stored"] is False and result["reason"] == "not registered"
    assert len(result["screen_hash"]) == 64
