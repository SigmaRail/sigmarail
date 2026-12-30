"""``sigmarailAccounts`` over HTTP: who may read the stored accounts, and what a failed read says (issue 1659).

The reader's own rules are in test_accounts.py, whose ClickHouse server and made-up tables this file uses.
"""

import pytest
from django.test import override_settings
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from apps.multitenancy.constants import TenantUserRole
from apps.sigmarail_bridge.accounts import OWNER_ONLY, READ_FAILED

from .test_accounts import MON, TUE, server, store  # noqa: F401

pytestmark = pytest.mark.django_db

QUERY = """query($tenantId: ID!) { sigmarailAccounts(tenantId: $tenantId) {
  refusal snapshotAt pricedOn
  accounts {
    accountId name institutionName paper snapshotAt cashOutsideHoldings
    sessions { date totalEquity netDeposits spyClose }
    holdings { symbol value priceSource priceDate ret1d cost boughtOn spyCloseAtBuy yearlyDividends }
  }
} }"""
REFUSED = {"refusal": OWNER_ONLY, "snapshotAt": None, "pricedOn": None, "accounts": None}


def messages(answer):
    """Each error's part and message. A refused argument has its message in ``extensions``."""
    return {
        ".".join(map(str, error.get("path", []))): (
            error["extensions"][0]["message"] if isinstance(error.get("extensions"), list) else error["message"]
        )
        for error in answer.get("errors", [])
    }


def ask(user, tenant):
    http = APIClient()
    if user is not None:
        http.force_authenticate(user=user)
    variables = {"tenantId": to_global_id("TenantType", tenant.id)}
    return http.post("/api/graphql/", {"query": QUERY, "variables": variables}, format="json").json()


@pytest.fixture
def stored(server, store, tenant):  # noqa: F811
    """One stored account, and the installation's accounts belonging to ``tenant``."""
    store.account("acct-a", "Alder Growth", institution_name="Northfield Brokerage")
    store.values("acct-a", {MON: 1000.0, TUE: 1100.0})
    store.position("acct-a", "AAA", 10.0, 51.0, paid=40.0)
    store.cash("acct-a", 450.0)
    with override_settings(
        SIGMARAIL_ACCOUNTS_TENANT_ID=str(tenant.pk),
        SIGMARAIL_CLICKHOUSE_ENABLED=True,
        SIGMARAIL_CLICKHOUSE_HOST="127.0.0.1",
        SIGMARAIL_CLICKHOUSE_HTTP_PORT=server,
        SIGMARAIL_CLICKHOUSE_USER="default",
        SIGMARAIL_CLICKHOUSE_PASSWORD="",
        SIGMARAIL_CLICKHOUSE_DATABASE="accounts",
        SIGMARAIL_CLICKHOUSE_SECURE=False,
    ):
        yield store


def test_the_owner_of_the_accounts_workspace_reads_them(stored, user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant, role=TenantUserRole.OWNER)

    answer = ask(user, tenant)

    assert "errors" not in answer
    assert answer["data"]["sigmarailAccounts"] == {
        "refusal": None,
        "snapshotAt": "2026-03-06T19:45:02Z",
        "pricedOn": "2026-03-05",
        "accounts": [
            {
                "accountId": "92dd39f4d7d21cad",
                "name": "Alder Growth",
                "institutionName": "Northfield Brokerage",
                "paper": False,
                "snapshotAt": "2026-03-06T19:45:02Z",
                "cashOutsideHoldings": 450.0,
                "sessions": [
                    {"date": "2026-03-02", "totalEquity": 1000.0, "netDeposits": 0.0, "spyClose": 100.0},
                    {"date": "2026-03-03", "totalEquity": 1100.0, "netDeposits": 0.0, "spyClose": 102.0},
                ],
                "holdings": [
                    {
                        "symbol": "AAA",
                        # No close is stored for it, so it is worth the brokerage's own price: 10 shares at 51.
                        "value": 510.0,
                        "priceSource": "brokerage",
                        "priceDate": "2026-03-06",
                        "ret1d": None,
                        "cost": 400.0,
                        "boughtOn": None,
                        "spyCloseAtBuy": None,
                        "yearlyDividends": None,
                    }
                ],
            }
        ],
    }


@pytest.mark.parametrize("role", [TenantUserRole.ADMIN, TenantUserRole.MEMBER])
def test_a_member_who_is_not_the_owner_is_refused_with_no_counts(stored, user, tenant, tenant_membership_factory, role):
    tenant_membership_factory(user=user, tenant=tenant, role=role)

    answer = ask(user, tenant)

    assert "errors" not in answer
    assert answer["data"]["sigmarailAccounts"] == REFUSED


def test_the_owner_of_another_workspace_is_refused_with_no_counts(
    stored, user, tenant_factory, tenant_membership_factory
):
    other = tenant_factory()
    tenant_membership_factory(user=user, tenant=other, role=TenantUserRole.OWNER)

    answer = ask(user, other)

    assert "errors" not in answer
    assert answer["data"]["sigmarailAccounts"] == REFUSED


def test_someone_outside_the_accounts_workspace_cannot_ask_for_it(
    stored, user, tenant, tenant_factory, tenant_membership_factory
):
    tenant_membership_factory(user=user, tenant=tenant_factory(), role=TenantUserRole.OWNER)

    answer = ask(user, tenant)

    assert answer["data"] == {"sigmarailAccounts": None}
    assert messages(answer) == {"sigmarailAccounts": "You are not a member of this tenant."}


def test_an_owner_whose_invitation_is_not_accepted_is_refused(stored, user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant, role=TenantUserRole.OWNER, is_accepted=False)

    answer = ask(user, tenant)

    assert answer["data"] == {"sigmarailAccounts": None}
    assert messages(answer) == {"sigmarailAccounts": "You are not a member of this tenant."}


def test_a_signed_out_request_is_refused(stored, tenant):
    answer = ask(None, tenant)

    assert answer["data"] == {"sigmarailAccounts": None}
    assert messages(answer) == {"sigmarailAccounts": "permission_denied"}


def test_with_no_workspace_named_for_the_accounts_the_owner_is_refused_too(
    stored, user, tenant, tenant_membership_factory
):
    tenant_membership_factory(user=user, tenant=tenant, role=TenantUserRole.OWNER)

    with override_settings(SIGMARAIL_ACCOUNTS_TENANT_ID=""):
        answer = ask(user, tenant)

    assert answer["data"]["sigmarailAccounts"] == REFUSED


def test_a_failed_read_says_so_and_is_not_an_empty_list(stored, user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant, role=TenantUserRole.OWNER)
    stored.client.command("DROP TABLE broker_positions")

    answer = ask(user, tenant)

    assert answer["data"] == {"sigmarailAccounts": None}
    assert messages(answer) == {"sigmarailAccounts": READ_FAILED}
