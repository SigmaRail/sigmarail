"""``sigmarailStockSummary``: one stock's facts, filed periods and bars through GraphQL (ADR 0069).

The reader's own rules are tested in SigmaRail core (tests/test_stock_summary.py). Here the field and
the MCP operation run over HTTP, with the real client, on synthetic tables in a ClickHouse server
this file starts (skipped where the binary isn't installed; CI installs it).
"""

import json
import logging
import os
import shutil
import socket
import subprocess
import time
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import clickhouse_connect
import pytest
import sigmarail
from django.test import override_settings
from graphql_relay import to_global_id
from rest_framework.test import APIClient
from sigmarail.sql_script import split_sql_statements

from apps.multitenancy.tests.factories import TenantFactory

pytestmark = pytest.mark.django_db

OPERATION = Path(__file__).resolve().parents[4] / "mcp-server" / "operations" / "get-sigmarail-stock-summary.graphql"
#: Every text agreed on the issue, keyed as it is served. Change one there first, then here.
AGREED = json.loads(Path(__file__).with_name("stock_summary_texts.json").read_text())
SCHEMA = Path(sigmarail.__file__).parent / "sql" / "schema"
PRICES = "screener_price_tech_daily"
TABLES = {
    PRICES: "176-schema-screener_price_tech_daily.sql",
    "screener_fundamentals_daily": "177-schema-screener_fundamentals_daily.sql",
    "screener_ratings_daily": "178-schema-screener_ratings_daily.sql",
    "screener_ownership_daily": "180-schema-screener_ownership_daily.sql",
    "daily_valuation": "008-schema-daily_valuation.sql",
    "arq": "10-schema-arq.sql",
    "ary": "11-schema-ary.sql",
    "sf1": "01-schema-data-tables.sql",
    "tickers": "01-schema-data-tables.sql",
}
SERVER_CONFIG = """<clickhouse>
  <logger><level>warning</level><console>1</console></logger>
  <listen_host>127.0.0.1</listen_host><http_port>{port}</http_port>
  <path>{folder}/data/</path><tmp_path>{folder}/tmp/</tmp_path>
  <mark_cache_size>5368709120</mark_cache_size>
  <query_log><database>system</database><table>query_log</table></query_log>
  <user_directories><users_xml><path>{folder}/users.xml</path></users_xml></user_directories>
</clickhouse>"""
#: ``fixed`` is a strictly read-only account, which may not set a limit.
SERVER_USERS = """<clickhouse>
  <profiles><default/><fixed><readonly>1</readonly></fixed></profiles>
  <quotas><default/></quotas>
  <users>
    <default><password/><networks><ip>127.0.0.1</ip></networks><profile>default</profile><quota>default</quota></default>
    <fixed><password/><networks><ip>127.0.0.1</ip></networks><profile>fixed</profile><quota>default</quota></fixed>
  </users>
</clickhouse>"""

FRI = date(2024, 6, 28)
THU = FRI - timedelta(days=1)

LOOKUP_FAILED = (
    "Couldn't look up the sessions for this stock, so nothing was loaded. "
    "This doesn't mean the stock has no data. Try again."
)
NOT_SET_UP = (
    "Stock data can't be read because this server isn't set up for it. This doesn't mean the stock has no data. "
    "Trying again won't help: tell the person who runs the server."
)
TWO_LENGTHS = (
    "This request asks for bars twice with different numbers of sessions. "
    "Ask for bars once, for the longer history, or send two requests."
)
PART_FAILED = {
    "names": "Couldn't load the company's name and industry. They aren't unknown: the read failed. Try again.",
    "listing": (
        "Couldn't load whether the stock is delisted, or its website and SEC filings addresses. They aren't "
        "unknown: the read failed. Try again."
    ),
    "price": "Couldn't load the price facts. They aren't unknown: the read failed. Try again.",
    "strength": "Couldn't load the returns and strength ranks. They aren't unknown: the read failed. Try again.",
    "ratings": "Couldn't load the ratings. They aren't unknown: the read failed. Try again.",
    "valuation": "Couldn't load the valuation. It isn't unknown: the read failed. Try again.",
    "growth": "Couldn't load the growth figures. They aren't unknown: the read failed. Try again.",
    "restated": (
        "Couldn't load the profitability and liabilities figures. They aren't unknown: the read failed. Try again."
    ),
    "ownership": "Couldn't load the institutional holders. They aren't unknown: the read failed. Try again.",
    "quarters": "Couldn't load the filed quarters. This doesn't mean none were filed: the read failed. Try again.",
    "years": "Couldn't load the filed years. This doesn't mean none were filed: the read failed. Try again.",
    "bars": (
        "Couldn't load the price bars. This doesn't mean there are none: the read failed. "
        "Try again, or ask for fewer sessions."
    ),
}
PARTS = list(PART_FAILED)


def days(count: int) -> list[date]:
    """The ``count`` weekdays ending on FRI."""
    found, day = [], FRI
    while len(found) < count:
        if day.weekday() < 5:
            found.append(day)
        day -= timedelta(days=1)
    return found[::-1]


# --- a ClickHouse server, the synthetic tables and the request ------------------------------------------


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    if shutil.which("clickhouse") is None:
        if os.environ.get("GITHUB_ACTIONS"):
            pytest.fail("CI must have the clickhouse binary")
        pytest.skip("needs the clickhouse binary")
    folder = tmp_path_factory.mktemp("clickhouse")
    with closing(socket.socket()) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    (folder / "config.xml").write_text(SERVER_CONFIG.format(port=port, folder=folder))
    (folder / "users.xml").write_text(SERVER_USERS)
    with (folder / "server.log").open("w") as log:
        process = subprocess.Popen(  # noqa: S603
            [shutil.which("clickhouse"), "server", f"--config-file={folder}/config.xml"],
            cwd=folder,
            stdout=log,
            stderr=log,
        )
        try:
            deadline = time.monotonic() + 60
            while True:
                try:
                    clickhouse_connect.get_client(host="127.0.0.1", port=port, username="default").close()
                    break
                except Exception:
                    if process.poll() is not None or time.monotonic() > deadline:
                        pytest.fail("ClickHouse didn't start: " + (folder / "server.log").read_text()[-2000:])
                    time.sleep(0.2)
            yield port
        finally:
            process.terminate()
            process.wait(timeout=30)


class Store:
    def __init__(self, client):
        self.client = client

    def add(self, table, *rows):
        columns = list(dict.fromkeys(name for row in rows for name in row))
        self.client.insert(table, [[row.get(name) for name in columns] for row in rows], column_names=columns)

    def prices(self, ticker, dates, **values):
        bar = {"open": 9.0, "high": 12.0, "low": 8.0, "close": 10.0, "volume": 1000.0}
        self.add(PRICES, *({"ticker": ticker, "date": d, **bar, **values} for d in dates))


@pytest.fixture
def store(server):
    with closing(clickhouse_connect.get_client(host="127.0.0.1", port=server, username="default")) as admin:
        admin.command("DROP DATABASE IF EXISTS stocks SYNC")
        admin.command("CREATE DATABASE stocks")
    client = clickhouse_connect.get_client(host="127.0.0.1", port=server, username="default", database="stocks")
    for table, file in TABLES.items():
        (create,) = (
            s for s in split_sql_statements((SCHEMA / file).read_text()) if f"CREATE TABLE IF NOT EXISTS {table}\n" in s
        )
        client.command(create)
    configured = override_settings(
        SIGMARAIL_CLICKHOUSE_ENABLED=True,
        SIGMARAIL_CLICKHOUSE_HOST="127.0.0.1",
        SIGMARAIL_CLICKHOUSE_HTTP_PORT=server,
        SIGMARAIL_CLICKHOUSE_USER="default",
        SIGMARAIL_CLICKHOUSE_PASSWORD="",
        SIGMARAIL_CLICKHOUSE_DATABASE="stocks",
        SIGMARAIL_CLICKHOUSE_SECURE=False,
    )
    with configured, closing(client):
        yield Store(client)


@pytest.fixture
def post(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    http = APIClient()
    http.force_authenticate(user=user)

    def post(query, **variables):
        variables = {"tenantId": to_global_id("TenantType", tenant.id), "ticker": "AAPL", **variables}
        response = http.post("/api/graphql/", {"query": query, "variables": variables}, format="json")
        return response.json()

    return post


def asking(selection, fragments="", variables=""):
    return (
        f"query($tenantId: ID!, $ticker: String!, $asOfDate: String{variables}) {{ sigmarailStockSummary"
        f"(tenantId: $tenantId, ticker: $ticker, asOfDate: $asOfDate) {{ {selection} }} }} {fragments}"
    )


def messages(answer):
    """Each error's part and message. A refused argument has its message in ``extensions``."""
    return {
        ".".join(map(str, error.get("path", []))): (
            error["extensions"][0]["message"] if isinstance(error.get("extensions"), list) else error["message"]
        )
        for error in answer.get("errors", [])
    }


@pytest.fixture
def opened():
    """How each ClickHouse client was opened, and whether it was closed."""
    clients = []
    real = clickhouse_connect.get_client

    def open_client(**kwargs):
        client = real(**kwargs)
        clients.append(patch.object(client, "close", wraps=client.close).start())
        return client

    with patch("apps.sigmarail_bridge.core_data.clickhouse_connect.get_client", side_effect=open_client):
        yield clients
    patch.stopall()


# --- every part --------------------------------------------------------------------------------------------


def filled(store):
    """AAPL with 260 sessions ending FRI, a filed quarter and year, and a fact in every column."""
    *earlier, last = days(260)
    store.prices("AAPL", earlier)
    store.prices("SPY", [last], close=500.0)
    store.add(
        PRICES,
        {
            "ticker": "AAPL",
            "date": last,
            "open": 101.0,
            "high": 104.0,
            "low": 100.0,
            "close": 103.0,
            "volume": 5000.0,
            "company_name": "Apple Inc",
            "exchange": "NASDAQ",
            "sector": "Technology",
            "industry": "Consumer Electronics",
            "classification_pit": False,
            "sma50d": 95.5,
            "sma200d": 90.25,
            "ema21d": 99.5,
            "high_52w": 110.0,
            "low_52w": 70.0,
            "avg_vol_50d": 1500.0,
            "atr_14_pct": 2.5,
            "price_vs_52w_high": 93.75,
            "perf_5d": 0.0,
            "perf_1m": 0.0625,
            "perf_3m": -0.125,
            "perf_6m": 0.25,
            "perf_1y": 0.5,
            "rs_rating": 88.0,
            "industry_group_rank": 75.0,
        },
    )
    store.add(
        "tickers",
        {
            "table": "stocks",
            "permaticker": "199059",
            "ticker": "AAPL",
            "isdelisted": "N",
            "companysite": "http://www.apple.com",
            "secfilings": "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0000320193",
        },
    )
    store.add(
        "screener_ratings_daily",
        {
            "ticker": "AAPL",
            "date": last,
            "technical_rating": 81.0,
            "setup_quality_rating": 42.0,
            "growth_rating": 0.0,
            "overall_score": 55.5,
        },
    )
    store.add("daily_valuation", {"ticker": "AAPL", "date": last, "marketcap": 2500.0, "pe": 30.5, "ps": 7.5})
    store.add(
        "screener_fundamentals_daily",
        {
            "ticker": "AAPL",
            "date": last,
            "arq_revenue_growth_yoy": 0.05,
            "arq_eps_growth_yoy": -0.25,
            "ary_revenue_yoy_growth": 0.125,
            "ary_eps_growth_yoy": 0.0,
            "mrt_grossmargin": 0.4375,
            "mrt_netmargin": 0.25,
            "mrt_roe": 1.5,
            "mrt_roic": 0.375,
            "mrq_de": 4.5,
            "mrt_revenue": 3.0e8,
            "mrt_equityavg": 1.0e8,
            "mrt_invcapavg": 2.0e8,
            "mrt_fxusd": 1.0,
            "arq_revenue": 9.0e7,
        },
    )
    store.add(
        "screener_ownership_daily",
        {
            "ticker": "AAPL",
            "date": last,
            "inst_shrholders": 5000,
            "inst_shrholders_qoq_delta": 100,
            "inst_shrholders_qoq_pct": 2.5,
            "inst_calendardate": date(2024, 3, 31),
        },
    )
    for table, filed, period, revenue, eps in (
        ("arq", date(2024, 5, 3), date(2024, 3, 31), 9.0e7, 1.5),
        ("ary", date(2023, 11, 3), date(2023, 9, 30), 3.8e8, 6.25),
    ):
        filing = {"ticker": "AAPL", "date": filed, "reportperiod": period, "calendardate": period}
        store.add(table, {**filing, "revenue": revenue, "grossmargin": 0.46875, "netmargin": 0.21875})
        store.add(
            "sf1",
            {
                **filing,
                "dimension": table.upper(),
                "revenueusd": revenue,
                "epsdil": eps,
                "fxusd": 1.0,
                "shareswadil": 1.5e7,
            },
        )


YEAR = {"reportperiod": "2023-09-30", "datekey": "2023-11-03", "revenueusd": 3.8e8, "epsdilUsd": 6.25}
EVERYTHING = {
    "ticker": "AAPL",
    "asOfDate": "2024-06-28",
    "requestedAsOfDate": None,
    "latestAvailableDate": "2024-06-28",
    "latestLoadedDate": "2024-06-28",
    "availabilityStatus": "latest_available",
    "hasEarlierBars": True,
    "names": {
        "companyName": "Apple Inc",
        "exchange": "NASDAQ",
        "sector": "Technology",
        "industry": "Consumer Electronics",
        "classificationPit": False,
    },
    "listing": {
        "isdelisted": False,
        "companysite": "http://www.apple.com",
        "secfilings": "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0000320193",
    },
    "price": {
        "close": 103.0,
        "sma50d": 95.5,
        "sma200d": 90.25,
        "high52w": 110.0,
        "low52w": 70.0,
        "avgVol50d": 1500.0,
        "atr14Pct": 2.5,
        "priceVs52wHigh": 93.75,
    },
    "strength": {
        "perf5d": 0.0,
        "perf1m": 0.0625,
        "perf3m": -0.125,
        "perf6m": 0.25,
        "perf1y": 0.5,
        "rsRating": 88.0,
        "industryGroupRank": 75.0,
    },
    "ratings": {"technicalRating": 81.0, "setupQualityRating": 42.0, "growthRating": 0.0, "overallScore": 55.5},
    "valuation": {"marketcap": 2500.0, "pe": 30.5, "ps": 7.5},
    "growth": {
        "arqRevenueGrowthYoy": 0.05,
        "arqEpsGrowthYoy": -0.25,
        "aryRevenueYoyGrowth": 0.125,
        "aryEpsGrowthYoy": 0.0,
    },
    "restated": {"mrtGrossmargin": 0.4375, "mrtNetmargin": 0.25, "mrtRoe": 1.5, "mrtRoic": 0.375, "mrqDe": 4.5},
    "ownership": {"instShrholders": 5000.0, "instShrholdersQoqPct": 2.5, "instCalendardate": "2024-03-31"},
    "quarters": [
        {
            "reportperiod": "2024-03-31",
            "datekey": "2024-05-03",
            "revenueusd": 9.0e7,
            "epsdilUsd": 1.5,
            "grossmargin": 0.46875,
            "netmargin": 0.21875,
        }
    ],
    "years": [YEAR],
    "bars": [
        {
            "date": "2024-06-27",
            "open": 9.0,
            "high": 12.0,
            "low": 8.0,
            "close": 10.0,
            "volume": 1000.0,
            "sma50d": None,
            "sma200d": None,
            "ema21d": None,
            "spyClose": None,
        },
        {
            "date": "2024-06-28",
            "open": 101.0,
            "high": 104.0,
            "low": 100.0,
            "close": 103.0,
            "volume": 5000.0,
            "sma50d": 95.5,
            "sma200d": 90.25,
            "ema21d": 99.5,
            "spyClose": 500.0,
        },
    ],
}


def test_the_mcp_operation_returns_every_part_with_exact_values(store, post):
    filled(store)
    assert post(OPERATION.read_text(), sessions=2) == {"data": {"sigmarailStockSummary": EVERYTHING}}


@pytest.mark.parametrize("sessions", [{}, {"sessions": None}])
def test_the_mcp_operation_needs_a_number_of_bars(post, sessions):
    with patch("apps.sigmarail_bridge.stock_summary._clickhouse_client") as client:
        answer = post(OPERATION.read_text(), **sessions)
    assert "$sessions" in answer["errors"][0]["message"]
    assert not answer.get("data")
    client.assert_not_called()


def test_no_session_gives_null_parts_but_the_listing_and_no_error(store, post):
    store.prices("AAPL", [FRI])
    store.prices("SPY", [THU])
    answer = post(OPERATION.read_text(), sessions=5, asOfDate="2024-06-27")
    assert answer == {
        "data": {
            "sigmarailStockSummary": {
                "ticker": "AAPL",
                "asOfDate": None,
                "requestedAsOfDate": "2024-06-27",
                "latestAvailableDate": "2024-06-28",
                "latestLoadedDate": "2024-06-28",
                "availabilityStatus": "no_data_on_or_before_as_of",
                "hasEarlierBars": None,
                **dict.fromkeys(PARTS),
                "listing": {"isdelisted": None, "companysite": None, "secfilings": None},
            }
        }
    }


def test_a_stock_with_no_filings_has_empty_lists(store, post):
    store.prices("AAPL", [FRI])
    answer = post(asking("quarters { datekey } years { datekey }"))
    assert answer == {"data": {"sigmarailStockSummary": {"quarters": [], "years": []}}}


# --- only what is asked for ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "variables", "read"),
    [
        (asking("ticker asOfDate"), {}, ([], None)),
        (asking("bars(sessions: 5) { close } names { sector }"), {}, (["names", "bars"], 5)),
        (asking("bars { close }"), {}, (["bars"], None)),
        (asking("price { close } years @skip(if: true) { datekey }"), {}, (["price"], None)),
        (
            asking(
                "...F bars(sessions: $n) { close }",
                "fragment F on SigmaRailStockSummary { ratings { overallScore } }",
                ", $n: Int",
            ),
            {"n": 7},
            (["ratings", "bars"], 7),
        ),
        (
            asking("a: bars(sessions: 5) { close } b: bars(sessions: $n) { high }", variables=", $n: Int"),
            {"n": 5},
            (["bars"], 5),
        ),
        (
            asking("a: bars { close } b: bars(sessions: $n) { high }", variables=", $n: Int"),
            {"n": None},
            (["bars"], None),
        ),
    ],
)
def test_the_reader_is_called_once_for_the_parts_asked_for(store, post, query, variables, read):
    from sigmarail.stock_summary import stock_summary

    store.prices("AAPL", [FRI])
    with patch("sigmarail.stock_summary.stock_summary", wraps=stock_summary) as reader:
        answer = post(query, ticker=" aapl ", asOfDate="2024-06-28", **variables)
    assert "errors" not in answer
    ((args, kwargs),) = reader.call_args_list
    assert args == ("AAPL", FRI)
    assert (kwargs["parts"], kwargs["sessions"]) == read


def test_bars_without_a_number_are_the_whole_history(store, post):
    store.prices("AAPL", days(3))
    answer = post(asking("hasEarlierBars bars { date }"))
    assert answer == {
        "data": {
            "sigmarailStockSummary": {
                "hasEarlierBars": False,
                "bars": [{"date": "2024-06-26"}, {"date": "2024-06-27"}, {"date": "2024-06-28"}],
            }
        }
    }


# --- refused before a client opens ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "variables", "message"),
    [
        (asking("asOfDate"), {"ticker": " "}, "ticker must contain 1 to 24 characters."),
        (asking("asOfDate"), {"ticker": "A" * 25}, "ticker must contain 1 to 24 characters."),
        (asking("asOfDate"), {"ticker": "AA PL"}, "ticker contains unsupported characters."),
        (asking("asOfDate"), {"asOfDate": "28/06/2024"}, "asOfDate must be an ISO date (YYYY-MM-DD)."),
        (asking("bars(sessions: 0) { close }"), {}, "sessions must be 1 or more."),
        (asking("bars(sessions: -1) { close }"), {}, "sessions must be 1 or more."),
        (asking("a: bars(sessions: 5) { close } b: bars(sessions: 6) { close }"), {}, TWO_LENGTHS),
        (asking("a: bars(sessions: 5) { close } b: bars { close }"), {}, TWO_LENGTHS),
        (
            asking(
                "bars(sessions: 5) { close } ...F",
                "fragment F on SigmaRailStockSummary " "{ long: bars(sessions: $n) { close } }",
                ", $n: Int",
            ),
            {"n": 6},
            TWO_LENGTHS,
        ),
    ],
)
def test_a_request_it_cannot_answer_is_refused(post, query, variables, message):
    with patch("apps.sigmarail_bridge.stock_summary._clickhouse_client") as client:
        answer = post(query, **variables)
    assert messages(answer) == {"sigmarailStockSummary": message}
    assert answer["data"] == {"sigmarailStockSummary": None}
    client.assert_not_called()


def test_one_name_for_bars_of_two_lengths_is_refused(post):
    with patch("apps.sigmarail_bridge.stock_summary._clickhouse_client") as client:
        answer = post(asking("bars(sessions: 5) { close } bars(sessions: 6) { close }"))
    assert len(answer["errors"]) == 1
    assert not answer.get("data")
    client.assert_not_called()


def test_a_tenant_the_user_is_not_in_is_refused(post):
    other = TenantFactory()
    with patch("apps.sigmarail_bridge.stock_summary._clickhouse_client") as client:
        answer = post(asking("asOfDate"), tenantId=to_global_id("TenantType", other.id))
    assert messages(answer) == {"sigmarailStockSummary": "You are not a member of this tenant."}
    assert answer["data"] == {"sigmarailStockSummary": None}
    client.assert_not_called()


def test_a_request_that_is_not_signed_in_is_refused(tenant):
    variables = {"tenantId": to_global_id("TenantType", tenant.id), "ticker": "AAPL"}
    with patch("apps.sigmarail_bridge.stock_summary._clickhouse_client") as client:
        response = APIClient().post(
            "/api/graphql/", {"query": asking("asOfDate"), "variables": variables}, format="json"
        )
    answer = response.json()
    assert messages(answer) == {"sigmarailStockSummary": "permission_denied"}
    assert answer["data"] == {"sigmarailStockSummary": None}
    client.assert_not_called()


# --- a read that fails --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("table", "failed"),
    [
        ("tickers", ["listing"]),
        ("screener_ratings_daily", ["ratings"]),
        ("daily_valuation", ["valuation"]),
        ("screener_fundamentals_daily", ["valuation", "growth", "restated"]),
        ("screener_ownership_daily", ["ownership"]),
        ("arq", ["quarters"]),
        ("ary", ["years"]),
        ("sf1", ["quarters", "years"]),
    ],
)
def test_a_part_whose_read_fails_is_null_with_its_own_error(store, post, caplog, table, failed):
    filled(store)
    store.client.command(f"DROP TABLE {table} SYNC")
    with caplog.at_level(logging.ERROR, logger="apps.sigmarail_bridge.stock_summary"):
        answer = post(OPERATION.read_text(), sessions=2)
    assert answer["data"] == {"sigmarailStockSummary": {**EVERYTHING, **dict.fromkeys(failed)}}
    assert messages(answer) == {f"sigmarailStockSummary.{part}": PART_FAILED[part] for part in failed}
    logged = [r for r in caplog.records if r.name == "apps.sigmarail_bridge.stock_summary"]
    assert [r.getMessage() for r in logged] == [f"Stock summary read failed for AAPL: {part}" for part in failed]
    assert all("UNKNOWN_TABLE" in str(r.exc_info[1]) for r in logged)


@pytest.mark.parametrize(
    ("column", "failed"),
    [("ema21d", ["bars"]), ("perf_5d", ["names", "price", "strength"])],
)
def test_a_price_read_that_fails_leaves_the_other_parts(store, post, column, failed):
    filled(store)
    store.client.command(f"ALTER TABLE {PRICES} DROP COLUMN {column}")
    answer = post(OPERATION.read_text(), sessions=2)
    assert answer["data"] == {"sigmarailStockSummary": {**EVERYTHING, **dict.fromkeys(failed)}}
    assert messages(answer) == {f"sigmarailStockSummary.{part}": PART_FAILED[part] for part in failed}


@pytest.mark.parametrize("lookup", ["max(date)) FROM", "groupArrayIf"])
def test_a_date_lookup_that_fails_fails_the_request(store, post, opened, caplog, lookup):
    from clickhouse_connect.driver.httpclient import HttpClient

    filled(store)
    real = HttpClient.query

    def query(self, sql, *args, **kwargs):
        return real(self, "SELECT * FROM no_such_table" if lookup in sql else sql, *args, **kwargs)

    with patch.object(HttpClient, "query", query), caplog.at_level(logging.ERROR):
        answer = post(OPERATION.read_text(), sessions=2)
    assert answer["data"] == {"sigmarailStockSummary": None}
    assert messages(answer) == {"sigmarailStockSummary": LOOKUP_FAILED}
    (logged,) = (r for r in caplog.records if r.name == "apps.sigmarail_bridge.stock_summary")
    assert logged.getMessage() == "Stock summary date lookup failed for AAPL"
    assert "no_such_table" in str(logged.exc_info[1])
    ((close),) = opened
    close.assert_called_once_with()


# --- the client -----------------------------------------------------------------------------------------------------


def test_every_query_carries_the_limits_and_the_client_is_closed(store, post, opened):
    filled(store)
    store.client.command("SYSTEM FLUSH LOGS")
    store.client.command("TRUNCATE TABLE IF EXISTS system.query_log")
    assert "errors" not in post(OPERATION.read_text(), sessions=2)
    store.client.command("SYSTEM FLUSH LOGS")
    limits = store.client.query(
        "SELECT Settings['max_memory_usage'], Settings['max_threads'], Settings['max_execution_time'], count() "
        "FROM system.query_log WHERE type = 'QueryFinish' AND current_database = 'stocks' AND query LIKE '%FROM %' "
        "AND query NOT LIKE '%system.%' GROUP BY ALL"
    ).result_rows
    # Two date lookups, six one-row reads, two filed periods and the bars.
    assert limits == [("500000000", "2", "10", 11)]
    ((close),) = opened
    close.assert_called_once_with()


def test_an_unreachable_database_is_a_failed_lookup(store, post, caplog):
    with closing(socket.socket()) as unused:
        unused.bind(("127.0.0.1", 0))
        with override_settings(SIGMARAIL_CLICKHOUSE_HTTP_PORT=unused.getsockname()[1]), caplog.at_level(logging.ERROR):
            answer = post(OPERATION.read_text(), sessions=2)
    assert answer["data"] == {"sigmarailStockSummary": None}
    assert messages(answer) == {"sigmarailStockSummary": LOOKUP_FAILED}
    logged = [r.getMessage() for r in caplog.records if r.name == "apps.sigmarail_bridge.stock_summary"]
    assert logged == ["Stock summary couldn't connect to ClickHouse"]


@pytest.mark.parametrize(
    ("setting", "cause"),
    [
        (
            {"SIGMARAIL_CLICKHOUSE_ENABLED": False},
            "ClickHouse isn't configured: The direct SigmaRail ClickHouse query path is disabled.",
        ),
        (
            {"SIGMARAIL_CLICKHOUSE_HOST": ""},
            "ClickHouse isn't configured: SigmaRail ClickHouse host and read-only user must be configured.",
        ),
        (
            {"SIGMARAIL_CLICKHOUSE_USER": "fixed"},
            "the ClickHouse account may not set a query limit: Setting max_execution_time is readonly",
        ),
    ],
)
def test_a_server_that_is_not_set_up_says_so_and_reads_nothing(store, post, caplog, setting, cause):
    filled(store)
    with (
        override_settings(**setting),
        patch("sigmarail.stock_summary.stock_summary") as reader,
        caplog.at_level(logging.WARNING, logger="apps.sigmarail_bridge"),
    ):
        answer = post(OPERATION.read_text(), sessions=2)
    assert answer["data"] == {"sigmarailStockSummary": None}
    assert messages(answer) == {"sigmarailStockSummary": NOT_SET_UP}
    reader.assert_not_called()
    logged = [(r.levelname, r.getMessage()) for r in caplog.records if r.name.startswith("apps.sigmarail_bridge")]
    assert logged == [("ERROR", f"Stock summary refused: {cause}")]


# --- the contract -----------------------------------------------------------------------------------------------------


def test_the_schema_serves_each_part_by_its_source_names():
    from config.schema import schema

    types = schema.graphql_schema.type_map
    served = {
        name.removeprefix("SigmaRailStockSummary"): {field: str(f.type) for field, f in kind.fields.items()}
        for name, kind in types.items()
        if name.startswith("SigmaRailStockSummary")
    }
    period = {"reportperiod": "String", "datekey": "String", "revenueusd": "Float", "epsdilUsd": "Float"}
    text = {"companyName", "exchange", "sector", "industry", "companysite", "secfilings", "instCalendardate"}
    flags = {"classificationPit", "isdelisted"}
    facts = {
        part.capitalize(): {
            field: "Boolean" if field in flags else "String" if field in text else "Float"
            for field in EVERYTHING[part]
        }
        for part in PARTS
        if isinstance(EVERYTHING[part], dict)
    }
    lists = {"quarters": "Quarter", "years": "Year", "bars": "Bar"}
    assert served == {
        "": {
            "ticker": "String!",
            "asOfDate": "String",
            "requestedAsOfDate": "String",
            "latestAvailableDate": "String",
            "latestLoadedDate": "String",
            "availabilityStatus": "String!",
            "hasEarlierBars": "Boolean",
            **{
                part: f"[SigmaRailStockSummary{lists[part]}!]"
                if part in lists
                else f"SigmaRailStockSummary{part.capitalize()}"
                for part in PARTS
            },
        },
        **facts,
        "Year": period,
        "Quarter": {**period, "grossmargin": "Float", "netmargin": "Float"},
        "Bar": {
            "date": "String",
            **dict.fromkeys(
                ("open", "high", "low", "close", "volume", "sma50d", "sma200d", "ema21d", "spyClose"), "Float"
            ),
        },
    }
    field = types["Query"].fields["sigmarailStockSummary"]
    assert {name: str(arg.type) for name, arg in field.args.items()} == {
        "tenantId": "ID!",
        "ticker": "String!",
        "asOfDate": "String",
    }
    assert {name: str(arg.type) for name, arg in types["SigmaRailStockSummary"].fields["bars"].args.items()} == {
        "sessions": "Int"
    }


def test_every_field_and_argument_serves_the_agreed_text():
    from config.schema import schema

    types = schema.graphql_schema.type_map
    query = types["Query"].fields["sigmarailStockSummary"]
    bars = types["SigmaRailStockSummary"].fields["bars"]
    assert query.description == AGREED["answer"]
    assert {name: arg.description for name, arg in {**query.args, **bars.args}.items()} == AGREED["arguments"]
    assert {
        name: {field: f.description for field, f in kind.fields.items()}
        for name, kind in types.items()
        if name.startswith("SigmaRailStockSummary")
    } == AGREED["fields"]


def test_the_mcp_tool_has_the_agreed_description():
    comment = [line for line in OPERATION.read_text().splitlines() if line.startswith("#")]
    assert comment == [f"# {AGREED['tool']}"]
