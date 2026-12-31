"""One stock's summary, filed periods and price bars for one session (ADR 0069).

Every condition that makes a value unknown is tested on synthetic rows, with a genuine zero or
valid value beside it that is still returned. The SQL runs on a real ClickHouse, in a database of
this file's own: ``pytest --sigmarail-clickhouse`` starts the test container.
"""
from __future__ import annotations

import os
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

import sigmarail
from sigmarail.config import DatabaseConfig
from sigmarail.database import get_client
from sigmarail.sql_script import split_sql_statements
from sigmarail.stock_summary import PARTS, stock_summary

SCHEMA = Path(sigmarail.__file__).parent / "sql" / "schema"
DB = "t507_stock_summary"
PRICES = "screener_price_tech_daily"
FUNDAMENTALS = "screener_fundamentals_daily"
RATINGS = "screener_ratings_daily"
OWNERSHIP = "screener_ownership_daily"
TABLES = {
    PRICES: "176-schema-screener_price_tech_daily.sql",
    FUNDAMENTALS: "177-schema-screener_fundamentals_daily.sql",
    RATINGS: "178-schema-screener_ratings_daily.sql",
    OWNERSHIP: "180-schema-screener_ownership_daily.sql",
    "daily_valuation": "008-schema-daily_valuation.sql",
    "arq": "10-schema-arq.sql",
    "ary": "11-schema-ary.sql",
    "sf1": "01-schema-data-tables.sql",
    "tickers": "01-schema-data-tables.sql",
}
#: A Friday. ``days(n)`` are the n weekdays ending on it.
FRI = date(2024, 6, 28)
THU, SAT = FRI - timedelta(days=1), FRI + timedelta(days=1)


def days(n: int, end: date = FRI) -> list[date]:
    found: list[date] = []
    while len(found) < n:
        if end.weekday() < 5:
            found.append(end)
        end -= timedelta(days=1)
    return found[::-1]


def _connect(database: str | None = None, **settings):
    import clickhouse_connect

    return clickhouse_connect.get_client(
        host=os.environ.get("SIGMARAIL_TEST_CLICKHOUSE_HOST", "127.0.0.1"),
        port=int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"]),
        username="default", password="", database=database or "default", settings=settings,
        autogenerate_session_id=False,
    )


class Store:
    """The synthetic tables, and the reader pointed at them."""

    def __init__(self, client):
        self.client = client

    def add(self, table: str, *rows: dict) -> None:
        columns = list(dict.fromkeys(name for row in rows for name in row))
        self.client.insert(table, [[row.get(name) for name in columns] for row in rows], column_names=columns)

    def prices(self, ticker: str, dates: list[date], **values) -> None:
        bar = {"open": 9.0, "high": 12.0, "low": 8.0, "close": 10.0, "volume": 1000.0}
        self.add(PRICES, *({"ticker": ticker, "date": d, **bar, **values} for d in dates))

    def filing(self, table: str, filed: date, period: date, *, sf1: dict | None = None, **values) -> None:
        """One filing in ``arq`` or ``ary``, and its ``sf1`` row unless ``sf1`` is None."""
        self.add(table, {"ticker": "AAA", "date": filed, "reportperiod": period, "calendardate": period, **values})
        if sf1 is not None:
            self.sf1(table, filed, period, **sf1)

    def sf1(self, table: str, filed: date, period: date, **values) -> None:
        self.add("sf1", {"ticker": "AAA", "dimension": table.upper(), "date": filed, "reportperiod": period,
                         "calendardate": period, "revenueusd": 1e6, "epsdil": 1.0, "fxusd": 1.0,
                         "shareswadil": 100.0, **values})

    def read(self, ticker: str = "AAA", as_of: date | None = None, **kwargs) -> dict:
        return stock_summary(ticker, as_of, client=self.client, **kwargs)

    def part(self, name: str, as_of: date | None = None, **kwargs):
        """One part, which must not have failed."""
        answer = self.read(as_of=as_of, parts=(name,), **kwargs)
        assert answer["errors"] == {}
        return answer[name]


@pytest.fixture
def store(sigmarail_clickhouse_service):
    if sigmarail_clickhouse_service is None:
        pytest.skip("needs --sigmarail-clickhouse")
    admin = _connect()
    admin.command(f"DROP DATABASE IF EXISTS {DB} SYNC")
    admin.command(f"CREATE DATABASE {DB}")
    client = _connect(DB)
    for table, file in TABLES.items():
        create, = (s for s in split_sql_statements((SCHEMA / file).read_text())
                   if f"CREATE TABLE IF NOT EXISTS {table}\n" in s)
        client.command(create)
    yield Store(client)
    client.close()
    admin.command(f"DROP DATABASE {DB} SYNC")
    admin.close()


# --- the session ------------------------------------------------------------------------------------

def dates(answer: dict) -> tuple:
    return tuple(answer[k] for k in (
        "availabilityStatus", "asOfDate", "requestedAsOfDate", "latestAvailableDate", "latestLoadedDate"))


def test_no_date_gives_the_newest_session(store):
    store.prices("AAA", [THU, FRI])
    assert dates(store.read()) == ("latest_available", FRI, None, FRI, FRI)


def test_a_date_with_prices_is_exact(store):
    store.prices("AAA", [THU, FRI])
    assert dates(store.read(as_of=THU)) == ("exact", THU, THU, FRI, FRI)


def test_a_weekend_gives_the_session_before_it(store):
    monday = date(2024, 7, 1)
    store.prices("AAA", [THU, FRI, monday])
    assert dates(store.read(as_of=SAT)) == ("prior_available", FRI, SAT, monday, monday)


def test_a_stopped_ticker_gives_its_last_session(store):
    store.prices("AAA", [date(2024, 3, 1)], close=7.0)
    store.prices("BBB", [FRI])
    answer = store.read()
    assert dates(answer) == ("latest_available", date(2024, 3, 1), None, date(2024, 3, 1), FRI)
    assert answer["price"]["close"] == 7.0
    assert dates(store.read(as_of=FRI)) == ("prior_available", date(2024, 3, 1), FRI, date(2024, 3, 1), FRI)


UNKNOWN_LISTING = {"isdelisted": None, "companysite": None, "secfilings": None}


def assert_no_session(answer: dict) -> None:
    assert answer["asOfDate"] is None and answer["hasEarlierBars"] is None
    assert {part: answer[part] for part in PARTS} == {**dict.fromkeys(PARTS), "listing": UNKNOWN_LISTING}
    assert answer["errors"] == {}


def test_a_date_before_the_first_price_has_no_session(store):
    store.prices("AAA", [THU, FRI])
    asked = date(2024, 6, 26)
    answer = store.read(as_of=asked, sessions=5)
    assert dates(answer) == ("no_data_on_or_before_as_of", None, asked, FRI, FRI)
    assert_no_session(answer)


@pytest.mark.parametrize(("as_of", "status"), [(None, "no_data"), (FRI, "no_data_on_or_before_as_of")])
def test_an_unknown_ticker_has_unknown_dates(store, as_of, status):
    store.prices("AAA", [FRI])
    answer = store.read("NOPE", as_of, sessions=5)
    assert dates(answer) == (status, None, as_of, None, FRI)
    assert_no_session(answer)


def test_an_empty_table_has_no_loaded_date(store):
    assert dates(store.read()) == ("no_data", None, None, None, None)


def test_dates_outside_the_stored_range_do_not_wrap(store):
    store.prices("AAA", [FRI])
    assert dates(store.read(as_of=date(1, 1, 1)))[:2] == ("no_data_on_or_before_as_of", None)
    assert dates(store.read(as_of=date(9999, 12, 31)))[:2] == ("prior_available", FRI)


def test_a_daily_part_never_uses_an_earlier_row(store):
    store.prices("AAA", [THU, FRI])
    store.add(RATINGS, {"ticker": "AAA", "date": THU, "technical_rating": 80.0})
    store.add("daily_valuation", {"ticker": "AAA", "date": THU, "marketcap": 5.0})
    store.add(FUNDAMENTALS, {"ticker": "AAA", "date": THU, "arq_revenue_growth_yoy": 0.5, "mrq_de": 1.0})
    store.add(OWNERSHIP, {"ticker": "AAA", "date": THU, "inst_shrholders": 9, "inst_calendardate": THU})
    answer = store.read()
    assert answer["errors"] == {}
    for part, fields in {
        "ratings": ("technical_rating", "setup_quality_rating", "growth_rating", "overall_score"),
        "valuation": ("marketcap", "pe", "ps"),
        "growth": ("arq_revenue_growth_yoy", "arq_eps_growth_yoy", "ary_revenue_yoy_growth", "ary_eps_growth_yoy"),
        "restated": ("mrt_grossmargin", "mrt_netmargin", "mrt_roe", "mrt_roic", "mrq_de"),
        "ownership": ("inst_shrholders", "inst_shrholders_qoq_pct", "inst_calendardate"),
    }.items():
        assert answer[part] == dict.fromkeys(fields), part


# --- listing ----------------------------------------------------------------------------------------

def listed(table: str, permaticker: str = "1", **values) -> dict:
    return {"table": table, "permaticker": permaticker, "ticker": "AAA", "isdelisted": "N", "companysite": "",
            "secfilings": "", **values}


def test_the_listing_is_todays_whichever_session_is_asked_for(store):
    store.prices("AAA", [THU, FRI])
    store.add("tickers", listed("stocks", isdelisted="Y", companysite="http://a.example",
                                secfilings="https://www.sec.gov/a"))
    today = {"isdelisted": True, "companysite": "http://a.example", "secfilings": "https://www.sec.gov/a"}
    assert store.part("listing") == today
    assert store.part("listing", as_of=THU) == today


@pytest.mark.parametrize(("ticker", "as_of", "status"), [
    ("AAA", date(2024, 6, 26), "no_data_on_or_before_as_of"),
    ("NEW", None, "no_data"),
])
def test_the_listing_is_returned_when_there_is_no_session(store, ticker, as_of, status):
    store.prices("AAA", [THU, FRI])
    store.add("tickers", listed("stocks", ticker=ticker, companysite="http://a.example"))
    answer = store.read(ticker, as_of)
    assert (answer["availabilityStatus"], answer["asOfDate"], answer["errors"]) == (status, None, {})
    assert {part: value for part in PARTS if (value := answer[part]) is not None} == {
        "listing": {"isdelisted": False, "companysite": "http://a.example", "secfilings": None}}


def test_a_failed_listing_is_an_error_when_there_is_no_session(store):
    store.client.command("DROP TABLE tickers")
    answer = store.read()
    assert answer["listing"] is None and set(answer["errors"]) == {"listing"}


@pytest.mark.parametrize("newer", ["1", "2"])
def test_of_two_stocks_rows_the_one_updated_last_is_used(store, newer):
    store.prices("AAA", [FRI])
    store.add("tickers", *(listed("stocks", permaticker=n, companysite=f"https://{n}.example",
                                  lastupdated=NEW if n == newer else OLD) for n in ("1", "2")),
              listed("funds", permaticker="3", companysite="https://3.example",
                     lastupdated=datetime(2099, 1, 1, tzinfo=timezone.utc)))
    assert store.part("listing")["companysite"] == f"https://{newer}.example"


@pytest.mark.parametrize(("stored", "expected"), [("Y", True), ("N", False), ("", None)])
def test_delisted_is_unknown_unless_stored_as_yes_or_no(store, stored, expected):
    store.prices("AAA", [FRI])
    store.add("tickers", listed("stocks", isdelisted=stored))
    assert store.part("listing") == {"isdelisted": expected, "companysite": None, "secfilings": None}


@pytest.mark.parametrize(("tables", "site"), [
    (("funds", "stocks"), "https://stocks.example"),
    (("fundamentals", "funds", "holdings_investor", "insiders"), "https://funds.example"),
    (("fundamentals", "holdings_investor", "insiders"), None),
])
def test_the_listing_is_the_stocks_row_or_else_the_funds(store, tables, site):
    store.prices("AAA", [FRI])
    store.add("tickers", *(listed(table, companysite=f"https://{table}.example") for table in tables))
    assert store.part("listing")["companysite"] == site


def test_a_ticker_with_no_listing_row_has_an_unknown_listing(store):
    store.prices("AAA", [FRI])
    assert store.part("listing") == {"isdelisted": None, "companysite": None, "secfilings": None}


def test_a_reloaded_listing_gives_its_newer_values(store):
    store.prices("AAA", [FRI])
    store.add("tickers", listed("stocks", isdelisted="Y", companysite="https://new.example", lastupdated=NEW))
    store.add("tickers", listed("stocks", companysite="https://old.example", lastupdated=OLD))
    assert store.part("listing") == {"isdelisted": True, "companysite": "https://new.example", "secfilings": None}


# --- names, price, strength, ratings, growth --------------------------------------------------------

def test_names_are_unknown_when_empty(store):
    store.prices("AAA", [THU], company_name="Alpha Inc", exchange="NYSE", sector="", industry="",
                 classification_pit=True)
    store.prices("AAA", [FRI], company_name="", exchange="", sector="Energy", industry="Oil",
                 classification_pit=False)
    assert store.part("names", THU) == {"company_name": "Alpha Inc", "exchange": "NYSE", "sector": None,
                                        "industry": None, "classification_pit": True}
    assert store.part("names", FRI) == {"company_name": None, "exchange": None, "sector": "Energy",
                                        "industry": "Oil", "classification_pit": False}


WINDOWS = {"sma50d": 50, "sma200d": 200, "high_52w": 252, "low_52w": 252, "avg_vol_50d": 50,
           "atr_14_pct": 15, "price_vs_52w_high": 252}


@pytest.mark.parametrize("window", [15, 50, 200, 252])
def test_a_price_figure_needs_its_whole_window(store, window):
    stored = {"sma50d": 11.0, "sma200d": 12.0, "high_52w": 13.0, "low_52w": 4.0, "avg_vol_50d": 0.0,
              "atr_14_pct": 0.0, "price_vs_52w_high": 0.0}
    dated = days(window)
    store.prices("AAA", dated, **stored)
    # BBB's sessions are its own: they add nothing to AAA's count.
    store.prices("BBB", days(300), **stored)

    def expected(sessions: int) -> dict:
        return {"close": 10.0, **{f: v if sessions >= WINDOWS[f] else None for f, v in stored.items()}}

    assert store.part("price", dated[-2]) == expected(window - 1)
    assert store.part("price", dated[-1]) == expected(window)


def test_strength_ratings_and_growth_are_returned_as_stored(store):
    strength = {"perf_5d": 0.0, "perf_1m": -0.25, "perf_3m": 0.5, "perf_6m": None, "perf_1y": None,
                "rs_rating": 0.0, "industry_group_rank": 99.0}
    ratings = {"technical_rating": 0.0, "setup_quality_rating": 62.5, "growth_rating": None, "overall_score": 100.0}
    growth = {"arq_revenue_growth_yoy": 0.0, "arq_eps_growth_yoy": -1.5, "ary_revenue_yoy_growth": 0.25,
              "ary_eps_growth_yoy": None}
    store.prices("AAA", [FRI], **strength)
    store.add(RATINGS, {"ticker": "AAA", "date": FRI, **ratings})
    store.add(FUNDAMENTALS, {"ticker": "AAA", "date": FRI, **growth})
    answer = store.read(parts=("strength", "ratings", "growth"))
    assert (answer["strength"], answer["ratings"], answer["growth"]) == (strength, ratings, growth)


OLD, NEW = datetime(2024, 6, 28, 18, tzinfo=timezone.utc), datetime(2024, 6, 28, 19, tzinfo=timezone.utc)


def test_a_reloaded_price_row_counts_once_and_its_newer_values_win(store):
    store.client.command(f"SYSTEM STOP MERGES {DB}.{PRICES}")
    dated = days(49)
    # The newer copy goes in between, so neither the first nor the last row is right by luck.
    for close, name, stamp in ((10.0, "Old", OLD), (11.0, "New", NEW), (10.0, "Old", OLD)):
        store.prices("AAA", dated, close=close, sma50d=close, company_name=name, lastupdated=stamp)
    answer = store.read(parts=("names", "price", "bars"), sessions=49)
    assert answer["names"]["company_name"] == "New"
    # 49 sessions, each stored three times, is one short of the 50-session window.
    assert (answer["price"]["close"], answer["price"]["sma50d"]) == (11.0, None)
    assert [(bar["date"], bar["close"], bar["sma50d"]) for bar in answer["bars"]] == [(d, 11.0, None) for d in dated]
    assert answer["hasEarlierBars"] is False


@pytest.mark.parametrize(("table", "part", "field"), [
    (RATINGS, "ratings", "technical_rating"), ("daily_valuation", "valuation", "pe"),
    (FUNDAMENTALS, "growth", "arq_revenue_growth_yoy"), (OWNERSHIP, "ownership", "inst_shrholders"),
])
def test_a_reloaded_daily_row_gives_its_newer_values(store, table, part, field):
    store.client.command(f"SYSTEM STOP MERGES {DB}.{table}")
    store.prices("AAA", [FRI])
    holdings = {"inst_calendardate": date(2024, 3, 31)} if table == OWNERSHIP else {}
    for value, stamp in ((1, OLD), (2, NEW), (1, OLD)):
        store.add(table, {"ticker": "AAA", "date": FRI, field: value, "lastupdated": stamp, **holdings})
    assert store.part(part)[field] == 2


# --- valuation --------------------------------------------------------------------------------------

def test_a_zero_marketcap_or_pe_is_unknown(store):
    store.prices("AAA", [THU, FRI])
    store.add("daily_valuation", {"ticker": "AAA", "date": THU, "marketcap": 0.0, "pe": 0.0, "ps": 0.2},
              {"ticker": "AAA", "date": FRI, "marketcap": 1500.5, "pe": -12.5, "ps": -0.3})
    # A stored ps that isn't 0 is kept without its check, whatever its sign.
    assert store.part("valuation", THU) == {"marketcap": None, "pe": None, "ps": 0.2}
    assert store.part("valuation", FRI) == {"marketcap": 1500.5, "pe": -12.5, "ps": -0.3}


@pytest.mark.parametrize(("marketcap", "mrt_revenue", "mrt_fxusd", "ps"), [
    pytest.param(100.0, 4e9, 1.0, 0.0, id="ratio 0.025 rounds to 0"),
    pytest.param(100.0, 3e11, 100.0, 0.0, id="ratio 0.033 once sales are in dollars"),
    pytest.param(100.0, 1.5e11, 100.0, None, id="ratio 0.067 once sales are in dollars"),
    pytest.param(100.0, 2e9, 1.0, None, id="ratio 0.05 rounds to 0.1"),
    pytest.param(100.0, 1e8, 1.0, None, id="ratio 1"),
    pytest.param(100.0, 4e9, 0.0, None, id="zero mrt_fxusd"),
    pytest.param(100.0, 4e9, None, None, id="unknown mrt_fxusd"),
    pytest.param(100.0, 0.0, 1.0, None, id="zero sales"),
    pytest.param(100.0, None, 1.0, None, id="unknown sales"),
    pytest.param(100.0, -4e9, 1.0, None, id="negative sales"),
    pytest.param(0.0, 4e9, 1.0, None, id="zero marketcap"),
    pytest.param(None, 4e9, 1.0, None, id="unknown marketcap"),
])
def test_a_zero_ps_is_kept_only_when_the_ratio_rounds_to_it(store, marketcap, mrt_revenue, mrt_fxusd, ps):
    store.prices("AAA", [FRI])
    # The ticker isn't on the newest loaded session: the check runs on every session.
    store.prices("BBB", [date(2024, 7, 1)])
    store.add("daily_valuation", {"ticker": "AAA", "date": FRI, "marketcap": marketcap, "ps": 0.0})
    store.add(FUNDAMENTALS, {"ticker": "AAA", "date": FRI, "mrt_revenue": mrt_revenue, "mrt_fxusd": mrt_fxusd})
    assert store.part("valuation")["ps"] == ps


def test_a_zero_ps_without_a_fundamentals_row_is_unknown(store):
    store.prices("AAA", [FRI])
    store.add("daily_valuation", {"ticker": "AAA", "date": FRI, "marketcap": 100.0, "ps": 0.0})
    assert store.part("valuation") == {"marketcap": 100.0, "pe": None, "ps": None}


# --- restated ---------------------------------------------------------------------------------------

RESTATED = {"mrt_grossmargin": 0.4, "mrt_netmargin": 0.0, "mrt_roe": -0.1, "mrt_roic": 0.2, "mrq_de": 0.0}
FILED = {"mrt_revenue": 400.0, "arq_revenue": 100.0, "mrt_equityavg": 50.0, "mrt_invcapavg": 60.0}


def restated(store, **changed) -> dict:
    store.prices("AAA", [FRI])
    store.add(FUNDAMENTALS, {"ticker": "AAA", "date": FRI, **RESTATED, **FILED, **changed})
    return store.part("restated")


@pytest.mark.parametrize(("changed", "unknown"), [
    pytest.param({}, (), id="all known"),
    pytest.param({"mrt_revenue": 0.0}, ("mrt_grossmargin", "mrt_netmargin", "mrt_roe", "mrt_roic"),
                 id="no trailing year keeps mrq_de"),
    pytest.param({"mrt_revenue": 0.0, "arq_revenue": 0.0}, ("mrt_grossmargin", "mrt_netmargin"),
                 id="no sales at all keeps the returns"),
    # A blank trailing row's sales read unknown, not 0 (ADR 0139 rule 4), beside a known return.
    pytest.param({"mrt_revenue": None}, ("mrt_grossmargin", "mrt_netmargin", "mrt_roe", "mrt_roic"),
                 id="unknown trailing sales beside a quarter with sales"),
    pytest.param({"mrt_revenue": None, "arq_revenue": 0.0}, (), id="unknown trailing sales, a quarter of no sales"),
    pytest.param({"mrt_revenue": None, "arq_revenue": None}, (), id="unknown trailing sales, no quarter"),
    pytest.param({"mrt_equityavg": 0.0}, ("mrt_roe",), id="zero average equity"),
    pytest.param({"mrt_invcapavg": 0.0}, ("mrt_roic",), id="zero average invested capital"),
])
def test_a_restated_ratio_needs_a_trailing_year_and_its_denominator(store, changed, unknown):
    assert restated(store, **changed) == {**RESTATED, **dict.fromkeys(unknown)}


def test_a_company_with_no_sales_keeps_a_zero_return_on_equity(store):
    assert restated(store, mrt_revenue=0.0, arq_revenue=0.0, mrt_roe=0.0)["mrt_roe"] == 0.0


def test_restated_figures_are_known_only_on_the_newest_loaded_session(store):
    store.prices("AAA", [THU, FRI])
    store.prices("OLD", [THU])
    for ticker, dated in (("AAA", (THU, FRI)), ("OLD", (THU,))):
        store.add(FUNDAMENTALS, *({"ticker": ticker, "permaticker": ticker, "date": d, **RESTATED, **FILED}
                                  for d in dated))
    unknown = dict.fromkeys(RESTATED)
    assert store.part("restated", THU) == unknown
    # Its own latest session, but not the newest loaded one.
    assert store.read("OLD", parts=("restated",))["restated"] == unknown
    assert store.part("restated", FRI) == RESTATED
    # Past the last load, the session is still the newest loaded one.
    assert store.part("restated", SAT) == RESTATED


# --- ownership --------------------------------------------------------------------------------------

Q1 = date(2024, 3, 31)


@pytest.mark.parametrize(("holders", "delta", "pct", "quarter", "expected"), [
    pytest.param(110, 10, 10.0, Q1, (110, 10.0, Q1), id="known"),
    pytest.param(100, 0, 0.0, Q1, (100, 0.0, Q1), id="no change is a real 0"),
    pytest.param(100, 100, 0.0, Q1, (100, None, Q1), id="first quarter has no prior to compare"),
    pytest.param(0, -5, -100.0, Q1, (None, None, None), id="no holders"),
    pytest.param(100, 10, 11.0, date(1970, 1, 1), (None, None, None), id="no holdings row, 1970"),
    pytest.param(100, 10, 11.0, None, (None, None, None), id="no holdings row, NULL"),
])
def test_holdings_are_unknown_without_a_holdings_quarter(store, holders, delta, pct, quarter, expected):
    store.prices("AAA", [FRI])
    store.add(OWNERSHIP, {"ticker": "AAA", "date": FRI, "inst_shrholders": holders, "inst_shrholders_qoq_delta": delta,
                          "inst_shrholders_qoq_pct": pct, "inst_calendardate": quarter})
    assert store.part("ownership") == dict(zip(
        ("inst_shrholders", "inst_shrholders_qoq_pct", "inst_calendardate"), expected))


# --- filed quarters and years -----------------------------------------------------------------------

def quarter_ends(n: int) -> list[date]:
    """The n quarter ends up to 2024-03-31, oldest first."""
    ends = [date(y, m, d) for y in range(2015, 2025) for m, d in ((3, 31), (6, 30), (9, 30), (12, 31))]
    return ends[:ends.index(Q1) + 1][-n:]


@pytest.mark.parametrize(("part", "table", "count"), [("quarters", "arq", 8), ("years", "ary", 6)])
def test_the_latest_periods_come_oldest_first(store, part, table, count):
    store.prices("AAA", [FRI])
    periods = quarter_ends(count + 1)
    for n, period in enumerate(periods):
        store.filing(table, period + timedelta(days=30), period, revenue=100.0, sf1={"revenueusd": float(n)})
    # Another ticker's and another dimension's rows are not AAA's.
    store.add("sf1", {"ticker": "BBB", "dimension": table.upper(), "date": Q1 + timedelta(days=30),
                      "reportperiod": Q1, "calendardate": Q1, "revenueusd": 77.0})
    store.sf1("mrt", Q1 + timedelta(days=30), Q1, revenueusd=88.0)
    rows = store.part(part)
    assert [(r["reportperiod"], r["datekey"], r["revenueusd"]) for r in rows] == [
        (p, p + timedelta(days=30), float(n)) for n, p in enumerate(periods)][1:]


def test_a_period_has_its_fields(store):
    store.prices("AAA", [FRI])
    filed = date(2024, 5, 1)
    figures = {"revenueusd": 2e6, "epsdil": 3.0, "fxusd": 1.5}
    store.filing("arq", filed, Q1, revenue=3e6, grossmargin=0.5, netmargin=-0.25, sf1=figures)
    store.filing("ary", filed, Q1, revenue=3e6, grossmargin=0.5, netmargin=-0.25, sf1=figures)
    year = {"reportperiod": Q1, "datekey": filed, "revenueusd": 2e6, "epsdil_usd": 2.0}
    assert store.part("years") == [year]
    assert store.part("quarters") == [{**year, "grossmargin": 0.5, "netmargin": -0.25}]


def test_a_filing_counts_from_the_session_after_its_date(store):
    store.prices("AAA", [THU, FRI])
    q4 = date(2023, 12, 31)
    store.filing("arq", date(2024, 2, 1), q4, revenue=1.0, sf1={"revenueusd": 4.0})
    store.filing("arq", THU, Q1, revenue=1.0, sf1={"revenueusd": 1.0})
    assert [r["reportperiod"] for r in store.part("quarters", THU)] == [q4]
    assert [r["reportperiod"] for r in store.part("quarters", FRI)] == [q4, Q1]


def test_a_refiled_period_uses_its_latest_filing_before_the_session(store):
    store.prices("AAA", [FRI])
    may, june = date(2024, 5, 1), date(2024, 6, 3)
    store.filing("arq", may, Q1, revenue=1.0, grossmargin=0.1, sf1={"revenueusd": 1.0})
    # Its margin is unknown; the earlier filing's must not stand in for it.
    store.filing("arq", june, Q1, revenue=1.0, grossmargin=None, sf1={"revenueusd": 2.0})
    store.filing("arq", FRI, Q1, revenue=1.0, grossmargin=0.3, sf1={"revenueusd": 3.0})
    row, = store.part("quarters")
    assert (row["datekey"], row["revenueusd"], row["grossmargin"]) == (june, 2.0, None)


def test_a_late_refiling_of_an_old_quarter_does_not_push_out_a_newer_one(store):
    store.prices("AAA", [FRI])
    periods = quarter_ends(9)
    for period in periods:
        store.filing("arq", period + timedelta(days=30), period, revenue=1.0, sf1={})
    store.filing("arq", THU, periods[0], revenue=1.0, sf1={})
    assert [r["reportperiod"] for r in store.part("quarters")] == periods[1:]


def test_a_reloaded_filing_is_returned_once(store):
    for table in ("arq", "sf1"):
        store.client.command(f"SYSTEM STOP MERGES {DB}.{table}")
    store.prices("AAA", [FRI])
    filed = date(2024, 5, 1)
    store.filing("arq", filed, Q1, revenue=1.0, grossmargin=0.1, sf1={"revenueusd": 2.0, "lastupdated": NEW})
    # arq has no version column: its last row wins.
    store.filing("arq", filed, Q1, revenue=1.0, grossmargin=0.3, sf1={"revenueusd": 1.0, "lastupdated": OLD})
    store.filing("arq", filed, Q1, revenue=1.0, grossmargin=0.2)
    assert [(r["grossmargin"], r["revenueusd"]) for r in store.part("quarters")] == [(0.2, 2.0)]


def test_an_sf1_row_moved_to_another_calendar_quarter_is_read_once(store):
    """``sf1`` is partitioned by ``calendardate``, so both copies stay stored until replaced by hand."""
    store.prices("AAA", [FRI])
    filed = date(2024, 5, 1)
    store.filing("arq", filed, Q1, revenue=1.0, sf1={"revenueusd": 2.0, "lastupdated": NEW})
    store.sf1("arq", filed, Q1, calendardate=date(2024, 6, 30), revenueusd=1.0, lastupdated=OLD)
    assert [r["revenueusd"] for r in store.part("quarters")] == [2.0]


@pytest.mark.parametrize(("sf1", "revenueusd", "epsdil_usd"), [
    pytest.param({"revenueusd": None}, None, 1.0, id="unknown sales"),
    pytest.param({"revenueusd": 0.0}, 0.0, 1.0, id="zero sales"),
    pytest.param({"fxusd": 0.0}, 1e6, None, id="no exchange rate"),
    pytest.param({"epsdil": 0.0, "shareswadil": 0.0}, 1e6, None, id="no eps and no share count"),
    pytest.param({"epsdil": 0.0}, 1e6, 0.0, id="zero eps"),
    pytest.param({"epsdil": -2.0, "shareswadil": 0.0}, 1e6, -2.0, id="eps without a share count"),
])
@pytest.mark.parametrize(("part", "table"), [("quarters", "arq"), ("years", "ary")])
def test_a_dollar_figure_is_unknown_only_by_a_second_fact(store, part, table, sf1, revenueusd, epsdil_usd):
    store.prices("AAA", [FRI])
    store.filing(table, date(2024, 5, 1), Q1, revenue=1.0, sf1=sf1)
    row, = store.part(part)
    assert (row["revenueusd"], row["epsdil_usd"]) == (revenueusd, epsdil_usd)


@pytest.mark.parametrize(("part", "table", "others"), [
    ("quarters", "arq", ("ART", "ARY", "MRQ")), ("years", "ary", ("ARQ", "ART", "MRY"))])
def test_a_period_reads_only_its_own_dimension(store, part, table, others):
    """An annual report has a quarter, a trailing year and a year, all with one date and period."""
    store.prices("AAA", [FRI])
    filed = date(2024, 5, 1)
    store.filing(table, filed, Q1, revenue=1.0, sf1={"revenueusd": 2.0, "lastupdated": OLD})
    for dimension in others:
        store.sf1(dimension, filed, Q1, revenueusd=9.0, lastupdated=NEW)
    assert [r["revenueusd"] for r in store.part(part)] == [2.0]


@pytest.mark.parametrize(("revenue", "margins"), [(0.0, (None, None)), (5.0, (0.0, 0.0))])
def test_a_margin_on_zero_sales_is_unknown(store, revenue, margins):
    store.prices("AAA", [FRI])
    store.filing("arq", date(2024, 5, 1), Q1, revenue=revenue, grossmargin=0.0, netmargin=0.0, sf1={})
    row, = store.part("quarters")
    assert (row["grossmargin"], row["netmargin"]) == margins


@pytest.mark.parametrize("other_period", [None, date(2023, 12, 31)])
def test_a_filing_with_no_sf1_row_keeps_its_period_and_margins(store, other_period):
    store.prices("AAA", [FRI])
    filed = date(2024, 5, 1)
    store.filing("arq", filed, Q1, revenue=1.0, grossmargin=0.5, netmargin=0.25)
    if other_period:
        # Filed the same day for another period; it isn't an arq filing, so it isn't returned either.
        store.sf1("arq", filed, other_period)
    assert store.part("quarters") == [{"reportperiod": Q1, "datekey": filed, "revenueusd": None,
                                       "epsdil_usd": None, "grossmargin": 0.5, "netmargin": 0.25}]


def test_no_filing_yet_is_an_empty_list(store):
    store.prices("AAA", [FRI])
    assert (store.part("quarters"), store.part("years")) == ([], [])


# --- one ticker only --------------------------------------------------------------------------------

def three_tickers(store) -> None:
    """MMM (5s) between AAA (6s) and ZZZ (7s) in every table read, each with its row on FRI.

    A daily read with no ticker filter returns AAA's row: one insert is stored in ticker order. A
    filings read returns the neighbours' too: they were loaded later and filed a period MMM hasn't."""
    prior = date(2023, 12, 31)
    tickers = [("AAA", 6, NEW, [prior, Q1]), ("MMM", 5, OLD, [Q1]), ("ZZZ", 7, NEW, [prior, Q1])]
    daily = [({"ticker": ticker, "date": FRI, "lastupdated": loaded}, n) for ticker, n, loaded, _ in tickers]
    store.add(PRICES, *({**row, "company_name": row["ticker"], "rs_rating": float(n),
                         "open": float(n), "high": float(n), "low": float(n), "close": float(n)} for row, n in daily))
    store.add(RATINGS, *({**row, "permaticker": row["ticker"], "technical_rating": float(n)} for row, n in daily))
    store.add("daily_valuation", *({**row, "marketcap": float(n)} for row, n in daily))
    store.add(FUNDAMENTALS, *({**row, "permaticker": row["ticker"], "arq_revenue_growth_yoy": float(n),
                               "mrq_de": float(n)} for row, n in daily))
    store.add(OWNERSHIP, *({**row, "permaticker": row["ticker"], "inst_shrholders": n, "inst_calendardate": Q1}
                           for row, n in daily))
    store.add("tickers", *({"table": "stocks", "permaticker": row["ticker"], "ticker": row["ticker"],
                            "companysite": f"https://{n}.example"} for row, n in daily))
    filings = [({"ticker": ticker, "date": date(2024, 5, 1), "reportperiod": period, "calendardate": period}, n, loaded)
               for ticker, n, loaded, periods in tickers for period in periods]
    for table in ("arq", "ary"):
        store.add(table, *({**row, "revenue": 1.0, "grossmargin": float(n)} for row, n, _ in filings))
        store.add("sf1", *({**row, "dimension": table.upper(), "revenueusd": float(n), "lastupdated": loaded}
                           for row, n, loaded in filings))


@pytest.mark.parametrize(("part", "expected"), [
    ("names", {"company_name": "MMM"}),
    ("listing", {"companysite": "https://5.example"}),
    ("price", {"close": 5.0}),
    ("strength", {"rs_rating": 5.0}),
    ("ratings", {"technical_rating": 5.0}),
    ("valuation", {"marketcap": 5.0}),
    ("growth", {"arq_revenue_growth_yoy": 5.0}),
    ("restated", {"mrq_de": 5.0}),
    ("ownership", {"inst_shrholders": 5}),
    ("quarters", [{"reportperiod": Q1, "grossmargin": 5.0, "revenueusd": 5.0}]),
    ("years", [{"reportperiod": Q1, "revenueusd": 5.0}]),
    ("bars", [{"date": FRI, "close": 5.0, "spy_close": 500.0}]),
])
def test_each_part_has_only_its_own_tickers_rows(store, part, expected):
    three_tickers(store)
    store.prices("SPY", [FRI], close=500.0, lastupdated=OLD)
    answer = store.read("MMM", parts=(part,))
    assert answer["errors"] == {}
    found = answer[part]
    if isinstance(expected, list):
        assert [{name: row[name] for name in expected[0]} for row in found] == expected
    else:
        assert {name: found[name] for name in expected} == expected


# --- bars -------------------------------------------------------------------------------------------

def test_a_bar_has_its_fields(store):
    store.prices("AAA", [THU], volume=0.0, ema21d=9.5)
    store.prices("AAA", [FRI], ema21d=None)
    store.prices("SPY", [THU], close=500.0)
    bar = {"open": 9.0, "high": 12.0, "low": 8.0, "close": 10.0, "sma50d": None, "sma200d": None}
    assert store.part("bars") == [
        {"date": THU, **bar, "volume": 0.0, "ema21d": 9.5, "spy_close": 500.0},
        {"date": FRI, **bar, "volume": 1000.0, "ema21d": None, "spy_close": None},
    ]


def test_a_bar_is_unknown_where_its_newest_copy_is(store):
    store.client.command(f"SYSTEM STOP MERGES {DB}.{PRICES}")
    for volume, ema21d, stamp in ((1000.0, 9.5, OLD), (None, None, NEW), (1000.0, 9.5, OLD)):
        store.prices("AAA", [FRI], volume=volume, ema21d=ema21d, lastupdated=stamp)
    assert [(bar["close"], bar["volume"], bar["ema21d"]) for bar in store.part("bars")] == [(10.0, None, None)]


def test_a_reloaded_spy_row_gives_one_bar_with_its_newer_close(store):
    store.client.command(f"SYSTEM STOP MERGES {DB}.{PRICES}")
    store.prices("AAA", [THU, FRI])
    for close, stamp in ((500.0, OLD), (501.0, NEW), (500.0, OLD)):
        store.prices("SPY", [THU, FRI], close=close, lastupdated=stamp)
    assert [(bar["date"], bar["spy_close"]) for bar in store.part("bars")] == [(THU, 501.0), (FRI, 501.0)]


def test_of_copies_loaded_in_the_same_second_the_last_inserted_wins(store):
    """As with ``FINAL``. Twelve copies, because with a few ClickHouse can return the last by luck."""
    store.client.command(f"SYSTEM STOP MERGES {DB}.{PRICES}")
    dated = days(5)
    for close in range(1, 13):
        store.prices("AAA", dated, close=float(close), lastupdated=NEW)
        store.prices("SPY", dated, close=close * 10.0, lastupdated=NEW)
    kept = store.client.query(f"SELECT DISTINCT close FROM {PRICES} FINAL WHERE ticker = 'AAA'").result_rows
    assert kept == [(12.0,)]
    assert [(bar["date"], bar["close"], bar["spy_close"]) for bar in store.part("bars")] == [
        (d, 12.0, 120.0) for d in dated]


@pytest.mark.parametrize(("sessions", "returned", "earlier"), [
    (1, 1, True), (4, 4, True), (5, 5, False), (6, 5, False), (None, 5, False)])
def test_bars_cover_the_sessions_asked_for(store, sessions, returned, earlier):
    dated = days(6)
    store.prices("AAA", dated)
    # The sixth session is after the date asked for.
    answer = store.read(as_of=dated[4], parts=("bars",), sessions=sessions)
    assert [bar["date"] for bar in answer["bars"]] == dated[:5][-returned:]
    assert answer["hasEarlierBars"] is earlier


def test_earlier_bars_are_unknown_when_bars_are_not_asked_for(store):
    store.prices("AAA", days(3))
    assert store.read(parts=("price",), sessions=1)["hasEarlierBars"] is None


@pytest.mark.parametrize("value", [0.0, None])
@pytest.mark.parametrize("field", ["open", "high", "low", "close"])
def test_a_session_without_a_whole_price_gives_no_bar_but_counts(store, field, value):
    first, second, third = days(3)
    store.prices("AAA", [first, third])
    store.prices("AAA", [second], **{field: value})
    answer = store.read(parts=("bars",), sessions=2)
    assert [bar["date"] for bar in answer["bars"]] == [third]
    assert answer["hasEarlierBars"] is True


@pytest.mark.parametrize("sessions", [3, None])
@pytest.mark.parametrize(("field", "window"), [("sma50d", 50), ("sma200d", 200)])
def test_a_bars_average_counts_the_whole_history(store, sessions, field, window):
    dated = days(window + 1)
    store.prices("AAA", dated, **{field: 7.0})
    # A session with no bar still counts.
    store.prices("AAA", [dated[0]], close=0.0, lastupdated=datetime(2099, 1, 1, tzinfo=timezone.utc))
    assert [bar[field] for bar in store.part("bars", sessions=sessions)][-3:] == [None, 7.0, 7.0]


# --- failures and requests --------------------------------------------------------------------------

@pytest.mark.parametrize(("broken", "failed"), [
    ("DROP TABLE tickers", {"listing"}),
    (f"DROP TABLE {RATINGS}", {"ratings"}),
    ("DROP TABLE daily_valuation", {"valuation"}),
    (f"DROP TABLE {FUNDAMENTALS}", {"valuation", "growth", "restated"}),
    (f"DROP TABLE {OWNERSHIP}", {"ownership"}),
    ("DROP TABLE arq", {"quarters"}),
    ("DROP TABLE ary", {"years"}),
    ("DROP TABLE sf1", {"quarters", "years"}),
    (f"ALTER TABLE {PRICES} DROP COLUMN rs_rating", {"names", "price", "strength"}),
    (f"ALTER TABLE {PRICES} DROP COLUMN ema21d", {"bars"}),
])
def test_a_failed_read_is_an_error_on_its_parts_only(store, broken, failed):
    from clickhouse_connect.driver.exceptions import DatabaseError

    store.prices("AAA", [FRI])
    store.client.command(broken)
    answer = store.read()
    assert set(answer["errors"]) == failed
    assert all(isinstance(error, DatabaseError) for error in answer["errors"].values())
    assert {part for part in PARTS if answer[part] is None} == failed
    assert answer["asOfDate"] == FRI


def test_a_failed_date_lookup_raises(store):
    from clickhouse_connect.driver.exceptions import DatabaseError

    store.client.command(f"DROP TABLE {PRICES}")
    with pytest.raises(DatabaseError):
        store.read()


def test_a_failed_newest_date_lookup_raises(store):
    """It raises even when the ticker's own reads succeed."""
    from clickhouse_connect.driver.exceptions import DatabaseError

    store.prices("AAA", [FRI])
    store.client.command(f"INSERT INTO {PRICES} (ticker, date) SELECT 'Z' || toString(number), '{FRI}' "
                         "FROM numbers(30000)")
    # Enough rows for AAA's own reads, too few for the whole table. The setting makes the newest-date
    # lookup scan the table instead of answering from stored counts and dates.
    with (closing(_connect(DB, max_rows_to_read=10_000, optimize_use_implicit_projections=0)) as client,
          pytest.raises(DatabaseError, match="max_rows_to_read|TOO_MANY_ROWS")):
        stock_summary("AAA", parts=("price",), client=client)


class Recorded:
    """A real client that notes the queries it ran, and how often it was closed."""

    def __init__(self):
        self.client, self.queries, self.closed = _connect(DB), [], 0

    def query(self, sql, **kwargs):
        self.queries.append(sql)
        return self.client.query(sql, **kwargs)

    def close(self):
        self.closed += 1
        self.client.close()


@pytest.mark.parametrize(("ticker", "parts", "tables", "reads"), [
    ("AAA", (), set(), 0),
    ("AAA", ("names", "price", "strength"), set(), 1),
    ("AAA", ("bars",), set(), 1),
    ("AAA", ("names", "listing"), {"tickers"}, 2),
    ("AAA", ("growth",), {FUNDAMENTALS}, 1),
    ("AAA", ("valuation",), {"daily_valuation", FUNDAMENTALS}, 2),
    ("AAA", ("ratings", "ownership"), {RATINGS, OWNERSHIP}, 2),
    ("AAA", ("quarters",), {"arq", "sf1"}, 1),
    ("NOPE", PARTS, {"tickers"}, 1),
])
def test_only_the_parts_asked_for_are_read(store, ticker, parts, tables, reads):
    store.prices("AAA", [FRI])
    with closing(Recorded()) as client:
        answer = stock_summary(ticker, parts=parts, client=client)
    assert {t for t in TABLES for sql in client.queries if f"FROM {t} FINAL" in sql} - {PRICES} == tables
    # Besides the two date lookups.
    assert len(client.queries) - 2 == reads
    assert {part for part in PARTS if part in answer} == set(parts)


def test_a_client_passed_in_is_left_open(store):
    store.prices("AAA", [FRI])
    with closing(Recorded()) as client:
        assert stock_summary("AAA", client=client)["asOfDate"] == FRI
        assert client.closed == 0


@pytest.fixture
def opened(monkeypatch):
    """Each client the reader opens for itself, with the options it asked for."""
    found: list[tuple[dict, Recorded]] = []

    def get_client(**options):
        found.append((options, Recorded()))
        return found[-1][1]

    monkeypatch.setattr("sigmarail.database.get_client", get_client)
    return found


def test_without_a_client_one_with_no_session_id_is_opened_and_closed(store, opened):
    store.prices("AAA", [FRI])
    answer = stock_summary("AAA")
    assert (answer["asOfDate"], answer["errors"]) == (FRI, {})
    (options, client), = opened
    assert options == {"autogenerate_session_id": False}
    # Two date lookups and nine reads.
    assert (len(client.queries), client.closed) == (11, 1)


def test_the_readers_own_client_is_closed_when_a_lookup_raises(store, opened):
    from clickhouse_connect.driver.exceptions import DatabaseError

    store.client.command(f"DROP TABLE {PRICES}")
    with pytest.raises(DatabaseError):
        stock_summary("AAA")
    (_, client), = opened
    assert client.closed == 1


@pytest.mark.parametrize(("options", "kept"), [
    ({}, True),
    ({"autogenerate_session_id": False}, False),
])
def test_get_client_opens_a_session_unless_told_not_to(store, options, kept):
    """A setting changed by one query lasts to the next only within a session."""
    config = DatabaseConfig(host=os.environ.get("SIGMARAIL_TEST_CLICKHOUSE_HOST", "127.0.0.1"),
                            http_port=int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"]), database=DB)
    default = store.client.query("SELECT getSetting('max_block_size')").result_rows[0][0]
    assert default != 1234
    with closing(get_client(config, **options)) as client:
        client.command("SET max_block_size = 1234")
        assert client.query("SELECT getSetting('max_block_size')").result_rows == [(1234 if kept else default,)]


def test_a_bad_request_is_refused_before_a_client_is_opened(opened):
    with pytest.raises(ValueError, match="unknown parts: nope"):
        stock_summary("AAA", parts=("price", "nope"))
    with pytest.raises(ValueError, match="sessions must be at least 1"):
        stock_summary("AAA", sessions=0)
    assert opened == []
