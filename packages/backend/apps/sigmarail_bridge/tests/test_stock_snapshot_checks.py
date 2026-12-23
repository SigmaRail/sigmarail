"""The stock snapshot refuses a ticker or date it can't read, before it opens a client, and reads
the session it was asked for: its own SQL, on synthetic rows in ``clickhouse local``."""

import json
import os
import shutil
import subprocess
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest
import sigmarail
from graphql_relay import to_global_id
from rest_framework.test import APIClient
from sigmarail.sql_script import split_sql_statements

pytestmark = pytest.mark.django_db

SNAPSHOT = """query($tenant: ID!, $ticker: String!, $asOf: String) {
  sigmarailStockSnapshot(tenantId: $tenant, ticker: $ticker, asOfDate: $asOf) {
    ticker asOfDate requestedAsOfDate availabilityStatus latestAvailableDate close
  }
}"""


@pytest.fixture
def snapshot(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    http = APIClient()
    http.force_authenticate(user=user)

    def post(**variables):
        variables["tenant"] = to_global_id("TenantType", tenant.id)
        return http.post("/api/graphql/", {"query": SNAPSHOT, "variables": variables}, format="json").json()

    return post


@pytest.mark.parametrize(
    ("variables", "message"),
    [
        ({"ticker": "  "}, "ticker must contain 1 to 24 characters."),
        ({"ticker": "A" * 25}, "ticker must contain 1 to 24 characters."),
        ({"ticker": "AA PL"}, "ticker contains unsupported characters."),
        ({"ticker": "AAPL", "asOf": "28/06/2024"}, "asOfDate must be an ISO date (YYYY-MM-DD)."),
    ],
)
def test_a_ticker_or_date_it_cannot_read_is_refused(snapshot, variables, message):
    with patch("apps.sigmarail_bridge.graphql._clickhouse_client") as opened:
        answer = snapshot(**variables)
    assert [error["extensions"] for error in answer["errors"]] == [[{"message": message, "code": "invalid"}]]
    assert answer["data"] == {"sigmarailStockSnapshot": None}
    opened.assert_not_called()


@pytest.mark.parametrize(
    ("as_of", "parameters", "requested"),
    [
        (None, {"ticker": "BRK.B"}, None),
        ("", {"ticker": "BRK.B"}, None),
        ("2024-06-28", {"ticker": "BRK.B", "as_of": "2024-06-28"}, "2024-06-28"),
    ],
)
def test_the_ticker_is_trimmed_and_uppercased_and_an_empty_date_is_no_date(snapshot, as_of, parameters, requested):
    with patch("apps.sigmarail_bridge.graphql._clickhouse_client") as opened:
        opened.return_value.query.return_value.result_rows = []
        answer = snapshot(ticker=" brk.b ", asOf=as_of)
    assert opened.return_value.query.call_args.kwargs == {"parameters": parameters}
    served = answer["data"]["sigmarailStockSnapshot"]
    assert (served["ticker"], served["requestedAsOfDate"]) == ("BRK.B", requested)


PRICES_SCHEMA = Path(sigmarail.__file__).parent / "sql" / "schema" / "176-schema-screener_price_tech_daily.sql"
# Friday 28 June 2024, the sessions on each side of it, and another stock's later session.
ROWS = """INSERT INTO screener_price_tech_daily (ticker, date, close) VALUES
  ('AAA', '2024-06-27', 10), ('AAA', '2024-06-28', 11), ('AAA', '2024-07-01', 12), ('ZZZ', '2024-07-02', 99);"""


class _Result:
    def __init__(self, data):
        self.column_names = [column["name"] for column in data["meta"]]
        is_date = ["Date" in column["type"] for column in data["meta"]]
        self.result_rows = [
            tuple(
                date.fromisoformat(value) if dated and value else value
                for value, dated in zip(row, is_date, strict=True)
            )
            for row in data["data"]
        ]


class _Local:
    """Runs the query in ``clickhouse local`` on the real table's schema: real ClickHouse, no server."""

    def query(self, sql, parameters):
        (create,) = (
            statement
            for statement in split_sql_statements(PRICES_SCHEMA.read_text())
            if "CREATE TABLE IF NOT EXISTS screener_price_tech_daily\n" in statement
        )
        out = subprocess.run(  # noqa: S603 - the test's own fixed arguments
            ["clickhouse", "local", "--multiquery", "--output-format", "JSONCompact"]
            + [f"--param_{name}={value}" for name, value in parameters.items()],
            input=f"{create};\n{ROWS}\n{sql};",
            capture_output=True,
            text=True,
            timeout=120,
            check=True,
        )
        return _Result(json.loads(out.stdout))

    def close(self):
        pass


# CI installs the binary (ci.yml, backend job); there a missing binary fails the test instead of skipping it.
@pytest.mark.skipif(
    shutil.which("clickhouse") is None and not os.environ.get("GITHUB_ACTIONS"),
    reason="clickhouse binary not installed",
)
@pytest.mark.parametrize(
    ("as_of", "session", "close", "status"),
    [
        (None, "2024-07-01", 12.0, "latest_available"),
        ("2024-06-28", "2024-06-28", 11.0, "exact"),
        ("2024-06-29", "2024-06-28", 11.0, "prior_available"),
    ],
)
def test_a_date_reads_the_last_session_on_or_before_it_and_no_date_the_newest(snapshot, as_of, session, close, status):
    with patch("apps.sigmarail_bridge.graphql._clickhouse_client", return_value=_Local()):
        answer = snapshot(ticker="AAA", asOf=as_of)
    assert answer == {
        "data": {
            "sigmarailStockSnapshot": {
                "ticker": "AAA",
                "asOfDate": session,
                "requestedAsOfDate": as_of,
                "availabilityStatus": status,
                "latestAvailableDate": "2024-07-01",
                "close": close,
            }
        }
    }
