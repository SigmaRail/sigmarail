"""GetSigmaRailQueryConditionCounts: condition counts on every session of a range (ADR 0114 rules 2 and 4).

The counting SQL is tested against ClickHouse in SigmaRail core (tests/test_condition_counts.py).
Here: the MCP operation runs through the backend's GraphQL on synthetic rows in ``clickhouse local``
(skipped where the binary isn't installed), the memory cap goes with every statement, and the time
and memory limits come back as codes with nothing partial.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from clickhouse_connect.driver.exceptions import DatabaseError
from django.test import override_settings

from apps.sigmarail_bridge.condition_counts import query_condition_counts
from apps.sigmarail_bridge.core_data import (
    QueryTimeLimitExceeded,
    is_query_memory_limit_error,
)

pytestmark = pytest.mark.django_db

OPERATION = Path(__file__).resolve().parents[4] / "mcp-server" / "operations" / "get-sigmarail-query-condition-counts.graphql"

FIXTURE = """
CREATE TABLE screener_price_tech_daily (ticker String, date Date, close Nullable(Float64), sector Nullable(String),
  security_type String, lastupdated DateTime) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
CREATE TABLE daily_price_sequence (date Date, trade_day_num UInt32, build_id UInt64 DEFAULT 0)
  ENGINE = ReplacingMergeTree ORDER BY date;
INSERT INTO daily_price_sequence (date, trade_day_num) VALUES ('2031-01-06', 1), ('2031-01-07', 2), ('2031-01-08', 3);
CREATE TABLE screener_core_daily (permaticker String, ticker String, date Date, sector Nullable(String),
  security_type String, lastupdated DateTime, is_deleted UInt8)
  ENGINE = ReplacingMergeTree(lastupdated, is_deleted) ORDER BY (permaticker, date);
CREATE TABLE screener_split_prices_daily (permaticker String, ticker String, date Date, close Nullable(Float64),
  lastupdated DateTime, is_deleted UInt8)
  ENGINE = ReplacingMergeTree(lastupdated, is_deleted) ORDER BY (permaticker, date);
INSERT INTO screener_price_tech_daily VALUES
  ('X', '2031-01-06', 5, 'Tech', 'common_stock', now()), ('Y', '2031-01-06', 20, 'Tech', 'common_stock', now()),
  ('Z', '2031-01-06', NULL, 'Energy', 'common_stock', now()),
  ('X', '2031-01-07', 15, 'Tech', 'common_stock', now()), ('Y', '2031-01-07', 25, 'Tech', 'common_stock', now()),
  ('Z', '2031-01-07', 40, 'Energy', 'common_stock', now());
INSERT INTO screener_core_daily SELECT concat('ID-', ticker), ticker, date, sector, security_type, lastupdated, 0
  FROM screener_price_tech_daily;
INSERT INTO screener_split_prices_daily SELECT concat('ID-', ticker), ticker, date, close, lastupdated, 0
  FROM screener_price_tech_daily;
"""


def _ref(field):
    return {"type": "ref", "ns": "row", "field": field}


def _lit(value):
    return {"type": "lit", "value": value}


QUERY = {
    "type": "query", "version": 3, "from": "screener", "fields": {"ticker": _ref("ticker")},
    "where": {"type": "all", "items": [
        {"type": "gt", "left": _ref("close"), "right": {"type": "ref", "ns": "param", "field": "floor"}},
        {"type": "lt", "left": _ref("close"), "right": _lit(30)},
    ]},
    "order_by": [{"expr": _ref("close"), "direction": "desc"}],
    "limit": _lit(1),
}


class _Result:
    def __init__(self, data):
        self.column_names = [c["name"] for c in data["meta"]]
        self.result_rows = [tuple(r) for r in data["data"]]


def _set(values):
    out = []
    for name, value in values.items():
        if isinstance(value, list):
            value = "[" + ",".join("'" + str(v) + "'" for v in value) + "]"
        out.append("SET param_{} = '{}';".format(name, str(value).replace("'", "\\'")))
    return " ".join(out)


class _Local:
    """Each statement runs in ``clickhouse local`` on the fixture: real ClickHouse, no server."""

    def __init__(self):
        self.settings, self.closed = [], False

    def query(self, sql, parameters=None, settings=None):
        self.settings.append(dict(settings or {}))
        out = subprocess.run(
            # On stdin: Linux caps one command-line argument at 128 KiB.
            ["clickhouse", "local", "--multiquery"], input=FIXTURE + f"{_set(parameters or {})} {sql} "
            "FORMAT JSONCompact SETTINGS output_format_json_quote_64bit_integers = 0;",
            capture_output=True, text=True, timeout=120, check=True).stdout
        return _Result(json.loads(out))

    def close(self):
        self.closed = True


class _Failing(_Local):
    def __init__(self, exc):
        super().__init__()
        self.exc = exc

    def query(self, sql, parameters=None, settings=None):
        if "daily_price_sequence" in sql:
            return _Result({"meta": [{"name": "date"}], "data": [["2020-01-02"], ["2026-12-10"]]})
        raise self.exc


def _call(user, tenant, variables, client):
    from graphql_relay import to_global_id
    from rest_framework.test import APIClient

    api = APIClient()
    api.force_authenticate(user=user)
    source = "\n".join(line for line in OPERATION.read_text().splitlines() if not line.startswith("#"))
    variables = {"tenantId": to_global_id("TenantType", tenant.id), **variables}
    with patch("apps.sigmarail_bridge.condition_counts._screen_query_client", return_value=client):
        body = api.post("/api/graphql/", {"query": source, "variables": variables}, format="json").json()
    assert "errors" not in body, body
    return body["data"]["sigmarailQueryConditionCounts"]


# CI installs the binary (ci.yml, backend job); there a missing binary fails the test instead of skipping it.
@pytest.mark.skipif(shutil.which("clickhouse") is None and not os.environ.get("GITHUB_ACTIONS"),
                    reason="clickhouse binary not installed")
@override_settings(SIGMARAIL_SCREEN_QUERY_MAX_MEMORY_BYTES=3_000_000_000)
def test_the_tool_counts_every_session_by_sector_under_the_memory_cap(user, tenant, tenant_membership_factory):
    """Hand-worked, floor 10: 6 Jan X 5 (f, t), Y 20 (t, t), Z unknown; 7 Jan X 15 (t, t), Y 25 (t, t),
    Z 40 (t, f); 8 Jan has no rows."""
    tenant_membership_factory(user=user, tenant=tenant)
    client = _Local()
    out = _call(user, tenant, {"query": QUERY, "start": "2031-01-06", "end": "2031-01-08", "params": {"floor": 10},
                               "bucket": "session", "groupBy": "sector"}, client)
    s = out["series"]
    assert s["start"] == ["2031-01-06", "2031-01-07", "2031-01-08"] and s["counted"] == [1, 1, 0]
    above, below = s["lines"]
    assert above["path"] == "where.items[0]"
    assert above["left"]["most"] == [1, 3, None] and below["left"]["most"] == [1, 2, None]
    assert above["alone"]["most"] == [1, 0, None] and below["alone"]["most"] == [0, 1, None]
    assert above["unknown"]["most"] == [1, 0, None]
    assert s["query"]["members"]["most"] == [1, 1, None] and s["query"]["cut"]["most"] == [0, 1, None]
    sectors = {x["sector"]: x for x in s["sectors"]}
    assert sectors["Tech"]["matched"]["most"] == [1, 2, None] and sectors["Tech"]["members"]["most"] == [1, 1, None]
    assert sectors["Energy"]["matched"]["most"] == [0, 0, None] and sectors["Energy"]["members"]["most"] == [0, 0, None]
    assert out["summary"]["not_counted_sessions"] == ["2031-01-08"] and out["summary"]["cut_sessions"] == 1
    assert client.settings and all(x == {"max_memory_usage": 3_000_000_000} for x in client.settings)
    assert client.closed


def test_an_invalid_query_comes_back_as_diagnostics_without_reading(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    broken = {**QUERY, "where": {"type": "gt", "left": _ref("no_such_field"), "right": _lit(1)}}
    client = _Failing(AssertionError("nothing is read"))
    out = _call(user, tenant, {"query": broken, "start": "2031-01-06", "end": "2031-01-08", "params": {"floor": 10}},
                client)
    assert out["code"] == "invalid_universe_query" and out["diagnostics"][0]["code"] == "unknown_field"
    assert client.settings == []


@override_settings(SIGMARAIL_SCREEN_QUERY_TIME_LIMIT_SECONDS=25)
def test_a_range_past_the_time_limit_is_refused_with_its_period_and_nothing_partial():
    out = query_condition_counts(QUERY, _d("2020-01-02"), _d("2026-12-10"), params={"floor": 10},
                                 client=_Failing(QueryTimeLimitExceeded("ran out")))
    assert out == {
        "error": "These counts couldn't be finished within the 25-second time limit for 2 Jan 2020 – 10 Dec 2026. "
                 "Choose a shorter range.",
        "code": "query_time_limit", "time_limit_seconds": 25,
    }


@override_settings(SIGMARAIL_SCREEN_QUERY_MAX_MEMORY_BYTES=3_000_000_000)
def test_a_chunk_past_the_memory_cap_is_refused_with_nothing_partial():
    exc = DatabaseError("Code: 241. DB::Exception: Memory limit (for query) exceeded: would use 3.10 GiB "
                        "(MEMORY_LIMIT_EXCEEDED)")
    out = query_condition_counts(QUERY, _d("2020-01-02"), _d("2026-12-10"), params={"floor": 10}, client=_Failing(exc))
    assert out == {
        "error": "These conditions need more memory than one count may use. Try a period of under a year, or fewer "
                 "conditions that look back over past sessions.",
        "code": "query_memory_limit", "memory_limit_bytes": 3_000_000_000,
    }


@pytest.mark.parametrize(("exc", "expected"), [
    (DatabaseError("Code: 241. DB::Exception: Memory limit (total) exceeded"), True),
    (DatabaseError("DB::Exception: ... (MEMORY_LIMIT_EXCEEDED)"), True),
    (DatabaseError("Code: 2410. DB::Exception: something else"), False),
    (DatabaseError("Code: 159. DB::Exception: Timeout exceeded (TIMEOUT_EXCEEDED)"), False),
    (RuntimeError("Code: 241"), False),
])
def test_memory_limit_errors_are_recognised(exc, expected):
    assert is_query_memory_limit_error(exc) is expected


def test_any_other_failure_is_an_error_not_a_code():
    with pytest.raises(DatabaseError):
        query_condition_counts(QUERY, _d("2031-01-06"), _d("2031-01-08"), params={"floor": 10},
                               client=_Failing(DatabaseError("Code: 60. DB::Exception: Unknown table")))


def test_the_operation_is_described_with_the_agreed_words():
    text = " ".join(line.lstrip("#").strip() for line in OPERATION.read_text().splitlines() if line.startswith("#"))
    assert text.startswith("Count a version 3 query's conditions on every session from start to end.")
    assert "With groupBy sector, matched and members are also counted per sector on each session." in text
    assert text.endswith("is refused, and nothing partial is returned: choose a shorter range.")
    assert "coarser bucket" not in text and re.search(r"\$groupBy: String", OPERATION.read_text())


def _d(text):
    from datetime import date

    return date.fromisoformat(text)


@pytest.mark.skipif(shutil.which("clickhouse") is None and not os.environ.get("GITHUB_ACTIONS"),
                    reason="clickhouse binary not installed")
def test_a_reader_that_may_not_change_settings_counts_without_the_memory_cap():
    """A read-only reader (readonly=1) refuses any setting, so it is served without the cap, as without
    the time limit (core_data._clickhouse_client), instead of failing every count."""
    client = _Local()
    client.sigmarail_settings_refused = True
    out = query_condition_counts(QUERY, _d("2031-01-06"), _d("2031-01-08"), params={"floor": 10}, client=client)
    assert out["summary"]["query"]["members"] == {"mean": 1.0, "least": 1, "most": 1}
    assert client.settings and all(x == {} for x in client.settings)


@pytest.mark.skipif(shutil.which("clickhouse") is None and not os.environ.get("GITHUB_ACTIONS"),
                    reason="clickhouse binary not installed")
def test_the_tool_counts_a_universe_query_that_reads_the_strategys_params_and_defs(
        user, tenant, tenant_membership_factory):
    """The same counts as the first test, with the floor condition a def that reads param floor."""
    tenant_membership_factory(user=user, tenant=tenant)
    floor = QUERY["where"]["items"][0]
    query = {**QUERY, "where": {"type": "all", "items": [{"type": "ref", "ns": "def", "field": "above_floor"},
                                                         QUERY["where"]["items"][1]]}}
    out = _call(user, tenant, {"query": query, "defs": {"above_floor": floor}, "params": {"floor": 10},
                               "start": "2031-01-06", "end": "2031-01-08", "bucket": "session"}, _Local())
    above, below = out["series"]["lines"]
    assert above["left"]["most"] == [1, 3, None] and below["alone"]["most"] == [0, 1, None]
