"""``sigmarailMarketRotation``: many weeks of rotation through GraphQL (ADR 0164).

How the figures are computed and read is tested in SigmaRail core (tests/test_market_figures_clickhouse.py).
Here the field runs over HTTP with the real client, on synthetic rows in a ClickHouse server this file
starts (skipped where the binary isn't installed; CI installs it).
"""

from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import clickhouse_connect
import pytest
import sigmarail
from django.test import override_settings
from graphql_relay import to_global_id
from rest_framework.test import APIClient
from sigmarail.sql_script import split_sql_statements

from apps.multitenancy.tests.factories import TenantFactory

from .test_stock_summary import messages, server  # noqa: F401 (the fixture that starts ClickHouse)

pytestmark = pytest.mark.django_db

SCHEMA = Path(sigmarail.__file__).parent / "sql" / "schema"
TABLES = {
    "market_group_daily": "218-schema-market_group_daily.sql",
    "market_stock_daily": "219-schema-market_stock_daily.sql",
    "screener_core_daily": None,
    "daily_total_return": None,
    "daily_price_sequence": "06-schema-daily_price-sequence.sql",
}
ASK = """query($tenantId: ID!, $asOfDate: String!, $level: String!, $weeks: Int) {
  sigmarailMarketRotation(tenantId: $tenantId, asOfDate: $asOfDate, level: $level, weeks: $weeks)
}"""
#: Eleven stored sessions, 3 to 13 June 2024 without a break: every fifth one back from the last is 13, 8, 3.
DAYS = [date(2024, 6, 3) + timedelta(days=n) for n in range(11)]


def create(table, file):
    """The table's own DDL; the file is looked up by its name when it isn't given."""
    path = SCHEMA / file if file else next(SCHEMA.glob(f"*-schema-{table}.sql"))
    (found,) = (s for s in split_sql_statements(path.read_text()) if f"CREATE TABLE IF NOT EXISTS {table}\n" in s)
    return found


@pytest.fixture
def add(server):  # noqa: F811
    with closing(clickhouse_connect.get_client(host="127.0.0.1", port=server, username="default")) as admin:
        admin.command("DROP DATABASE IF EXISTS rotation SYNC")
        admin.command("CREATE DATABASE rotation")
    client = clickhouse_connect.get_client(host="127.0.0.1", port=server, username="default", database="rotation")
    for table, file in TABLES.items():
        client.command(create(table, file))
    calendar = [[date(2024, 6, 13) - timedelta(days=n), 200 - n] for n in range(200)]
    client.insert("daily_price_sequence", calendar, column_names=["date", "trade_day_num"])

    def add(table, *rows):
        columns = list(dict.fromkeys(name for row in rows for name in row))
        client.insert(table, [[row.get(name) for name in columns] for row in rows], column_names=columns)

    configured = override_settings(
        SIGMARAIL_CLICKHOUSE_ENABLED=True,
        SIGMARAIL_CLICKHOUSE_HOST="127.0.0.1",
        SIGMARAIL_CLICKHOUSE_HTTP_PORT=server,
        SIGMARAIL_CLICKHOUSE_USER="default",
        SIGMARAIL_CLICKHOUSE_PASSWORD="",
        SIGMARAIL_CLICKHOUSE_DATABASE="rotation",
        SIGMARAIL_CLICKHOUSE_SECURE=False,
    )
    with configured, closing(client):
        yield add


@pytest.fixture
def ask(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    http = APIClient()
    http.force_authenticate(user=user)

    def ask(**variables):
        variables = {
            "tenantId": to_global_id("TenantType", tenant.id),
            "asOfDate": "2024-06-15",
            "level": "sector",
            **variables,
        }
        return http.post("/api/graphql/", {"query": ASK, "variables": variables}, format="json").json()

    return ask


def groups(level, name, members, figures):
    return [
        {
            "level": level,
            "group_name": name,
            "date": day,
            "member_count": members,
            "rotation_strength": strength,
            "rotation_change": change,
        }
        for day, (strength, change) in zip(DAYS, figures)
    ]


def test_sectors_have_one_figure_for_each_week_and_unknown_is_null(add, ask):
    figures = [(None, None)] * 5 + [(1.5, None)] * 5 + [(2.5, -0.5)]
    add("market_group_daily", *groups("sector", "Energy", 5, figures), *groups("sector", "Utilities", 4, figures))

    assert ask(weeks=3) == {
        "data": {
            "sigmarailMarketRotation": {
                "as_of": "2024-06-13",
                "level": "sector",
                "sessions": ["2024-06-03", "2024-06-08", "2024-06-13"],
                "rows": [
                    {
                        "id": "Energy",
                        "ticker": None,
                        "name": "Energy",
                        "sector": "Energy",
                        "industry": None,
                        "member_count": 5,
                        "strength": [None, 1.5, 2.5],
                        "change": [None, None, -0.5],
                    }
                ],
            }
        }
    }


def test_a_stock_carries_its_figures_of_the_session(add, ask):
    add(
        "market_stock_daily",
        *(
            {
                "permaticker": "101",
                "ticker": "AAA",
                "date": day,
                "sector": "Energy",
                "industry": "Widgets",
                "rotation_strength": 1.25,
                "rs_rating": 95.0,
                "adv20_dollar": 2e8,
                "ext21d_atr": 3.5,
                "above_sma50d": True,
            }
            for day in DAYS
        ),
    )
    add("daily_total_return", {"permaticker": "101", "ticker": "AAA", "date": DAYS[-1], "total_return": 0.25})
    add("screener_core_daily", {"permaticker": "101", "ticker": "AAA", "date": DAYS[-1], "company_name": "Triple A"})

    (row,) = ask(level="stock", weeks=2)["data"]["sigmarailMarketRotation"]["rows"]
    assert row == {
        "id": "101",
        "ticker": "AAA",
        "name": "Triple A",
        "sector": "Energy",
        "industry": "Widgets",
        "member_count": None,
        "strength": [1.25, 1.25],
        "change": [None, None],
        "rs_rating": 95.0,
        "adv20_dollar": 2e8,
        "ext21d_atr": 3.5,
        "above_sma50d": True,
        "total_return": 0.25,
        "leader_state": "extended",
    }


def test_weeks_is_28_when_left_out(add, ask):
    days = [date(2024, 6, 13) - timedelta(days=n) for n in range(141)]
    add(
        "market_group_daily",
        *({"level": "sector", "group_name": "Energy", "date": day, "member_count": 5} for day in days),
    )
    sessions = ask()["data"]["sigmarailMarketRotation"]["sessions"]
    assert (len(sessions), sessions[0], sessions[-1]) == (28, "2024-01-30", "2024-06-13")


def test_nothing_stored_by_that_date_is_an_empty_answer(add, ask):
    add("market_group_daily", *groups("sector", "Energy", 5, [(1.0, 1.0)]))
    assert ask(asOfDate="2024-06-02") == {
        "data": {"sigmarailMarketRotation": {"as_of": None, "level": "sector", "sessions": [], "rows": []}}
    }


@pytest.mark.parametrize(
    ("asked", "reason"),
    [
        ({"asOfDate": "13 June"}, "The rotation wasn't read: 13 June is not a date. Write asOfDate as YYYY-MM-DD."),
        ({"level": "size"}, "The rotation wasn't read: size is not a level. Use sector, industry or stock."),
        ({"weeks": 0}, "The rotation wasn't read: 0 weeks is out of range. Use 1 to 28."),
        ({"weeks": 29}, "The rotation wasn't read: 29 weeks is out of range. Use 1 to 28."),
    ],
)
def test_an_argument_out_of_range_is_refused(add, ask, asked, reason):
    answer = ask(**asked)
    assert answer["data"] == {"sigmarailMarketRotation": None}
    assert messages(answer) == {"sigmarailMarketRotation": reason}


def test_someone_outside_the_workspace_is_refused(add, ask):
    add("market_group_daily", *groups("sector", "Energy", 5, [(1.0, 1.0)] * 11))
    answer = ask(tenantId=to_global_id("TenantType", TenantFactory().id))
    assert answer["data"] == {"sigmarailMarketRotation": None}
    assert list(messages(answer)) == ["sigmarailMarketRotation"]
