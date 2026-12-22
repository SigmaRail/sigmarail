"""The stock snapshot refuses a ticker or date it can't read, before it opens a client."""

from unittest.mock import patch

import pytest
from graphql_relay import to_global_id
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db

SNAPSHOT = """query($tenant: ID!, $ticker: String!, $asOf: String) {
  sigmarailStockSnapshot(tenantId: $tenant, ticker: $ticker, asOfDate: $asOf) {
    ticker asOfDate requestedAsOfDate availabilityStatus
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
