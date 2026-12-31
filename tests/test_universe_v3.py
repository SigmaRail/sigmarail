"""Version 3 Universe queries: service, LEAN-facing endpoint and ClickHouse execution (#33 M1)."""

from __future__ import annotations

from datetime import date, datetime

import pytest
from sigmarail_spec.lang.screener import use_screener_components


@pytest.fixture(autouse=True)
def _one_screener_table():
    """These tables hold the former single screener table; test_screener_components.py covers the divided ones."""
    with use_screener_components(False):
        yield

AS_OF = "2031-01-02"  # outside the synthetic baseline, so only the rows seeded here exist


def ref(field: str, ns: str = "row") -> dict:
    return {"type": "ref", "ns": ns, "field": field}


def lit(value) -> dict:
    return {"type": "lit", "value": value}


def membership_query() -> dict:
    return {
        "type": "query", "version": 3, "from": "screener",
        "fields": {"ticker": ref("ticker"), "closeunadj": ref("closeunadj"), "adv20_dollar": ref("adv20_dollar")},
        "where": {"type": "all", "items": [
            {"type": "in", "value": ref("security_type"), "items": ["common_stock", "adr"]},
            {"type": "gte", "left": ref("closeunadj"), "right": lit(10)},
            {"type": "gte", "left": ref("adv20_dollar"), "right": lit(20e6)},
        ]},
        "order_by": [{"expr": ref("adv20_dollar"), "direction": "desc"}],
    }


def spy_query() -> dict:
    """The Universe query of the SPY reference strategy (architecture section 4.7)."""
    return {
        "type": "query", "version": 3, "from": "screener",
        "fields": {"ticker": ref("ticker")},
        "where": {"type": "eq", "left": ref("ticker"), "right": lit("SPY")},
        "order_by": [{"expr": ref("ticker"), "direction": "asc"}],
        "limit": lit(1),
    }


class _Result:
    def __init__(self, names, rows):
        self.column_names = names
        self.result_rows = rows


class _FakeClient:
    def __init__(self, names, rows):
        self.result = _Result(names, rows)
        self.calls = []

    def query(self, sql, parameters):
        self.calls.append((sql, parameters))
        return self.result


# --- service ------------------------------------------------------------------------------

def test_run_universe_query_returns_declared_fields_as_json_values():
    from sigmarail.universe_v3 import execute_universe_query

    client = _FakeClient(["ticker", "closeunadj", "adv20_dollar"], [("AAA", 50.0, float("nan"))])
    out = execute_universe_query(membership_query(), AS_OF, {}, client=client)

    assert out["rows"] == [{"ticker": "AAA", "closeunadj": 50.0, "adv20_dollar": None}]
    assert out["sql_hash"].startswith("sha256:") and len(out["sql_hash"]) == 71
    sql, params = client.calls[0]
    assert "FROM screener_price_tech_daily AS s FINAL" in sql
    assert params["as_of"] == AS_OF


def test_an_empty_result_is_no_members_and_wrong_columns_still_fail():
    from sigmarail.universe_v3 import execute_universe_query

    # ClickHouse reports no column names for a result with no rows.
    assert execute_universe_query(membership_query(), AS_OF, {}, client=_FakeClient([], []))["rows"] == []
    with pytest.raises(RuntimeError, match="returned columns"):
        execute_universe_query(membership_query(), AS_OF, {}, client=_FakeClient(["ticker"], [("AAA",)]))


def test_true_false_fields_come_back_as_booleans():
    from sigmarail.universe_v3 import execute_universe_query

    q = membership_query()
    q["fields"] = {"ticker": ref("ticker"), "breakout_signal": ref("breakout_signal"),
                   "big": {"type": "gte", "left": ref("closeunadj"), "right": lit(100)}}
    # ClickHouse returns flags and comparisons as UInt8; an unknown flag stays unknown.
    client = _FakeClient(["ticker", "breakout_signal", "big"], [("AAA", 1, 0), ("BBB", 0, 1), ("CCC", None, 1)])
    rows = execute_universe_query(q, AS_OF, {}, client=client)["rows"]

    assert rows == [{"ticker": "AAA", "breakout_signal": True, "big": False},
                    {"ticker": "BBB", "breakout_signal": False, "big": True},
                    {"ticker": "CCC", "breakout_signal": None, "big": True}]


def test_dates_serialize_as_iso_text():
    from sigmarail.universe_v3 import run_universe_query

    client = _FakeClient(["ticker", "date"], [("AAA", date(2031, 1, 2))])
    rows = run_universe_query({**spy_query(), "fields": {"ticker": ref("ticker"), "date": ref("date")}},
                              datetime(2031, 1, 2, 9, 0), client=client)
    assert rows == [{"ticker": "AAA", "date": "2031-01-02"}]


@pytest.mark.parametrize(("mutate", "code"), [
    (lambda q: q["where"]["items"].append({"type": "gte", "left": ref("closeunadj"), "right": ref("close")}),
     "basis_mismatch"),
    (lambda q: q["fields"].update(x=ref("nope")), "unknown_field"),
    (lambda q: q["where"]["items"].append({"type": "eq", "left": ref("ticker"), "right": lit(3)}), "type_mismatch"),
    (lambda q: q.update(select=["ticker"]), "invalid_shape"),
])
def test_invalid_queries_never_reach_the_warehouse(mutate, code):
    from sigmarail.universe_v3 import UniverseQueryError, run_universe_query

    q = membership_query()
    mutate(q)
    client = _FakeClient([], [])
    with pytest.raises(UniverseQueryError) as info:
        run_universe_query(q, AS_OF, {}, client=client)
    assert code in {d["code"] for d in info.value.diagnostics}
    assert client.calls == []


def test_bad_as_of_is_rejected():
    from sigmarail.universe_v3 import UniverseQueryError, run_universe_query

    with pytest.raises(UniverseQueryError, match="ISO date"):
        run_universe_query(spy_query(), "yesterday", {}, client=_FakeClient([], []))


def test_request_handler_contract():
    from sigmarail.universe_v3 import universe_query_request

    ok, status = universe_query_request(
        {"query": spy_query(), "as_of": AS_OF, "params": {}}, client=_FakeClient(["ticker"], [("SPY",)]))
    assert status == 200 and ok["rows"] == [{"ticker": "SPY"}] and ok["sql_hash"].startswith("sha256:")

    bad, status = universe_query_request({"query": {**spy_query(), "where": ref("closeunadj")}, "as_of": AS_OF},
                                         client=_FakeClient([], []))
    assert status == 400 and bad["code"] == "invalid_query"
    assert bad["diagnostics"][0]["code"] == "type_mismatch"

    for body in ({"as_of": AS_OF}, {"query": spy_query()}, {"query": spy_query(), "as_of": AS_OF, "params": []},
                 {"query": spy_query(), "as_of": AS_OF, "spec": {}}, []):
        assert universe_query_request(body, client=_FakeClient([], []))[1] == 400

    class Broken:
        def query(self, sql, parameters):
            raise RuntimeError("connection refused")

    failed, status = universe_query_request({"query": spy_query(), "as_of": AS_OF}, client=Broken())
    assert status == 502 and failed["code"] == "execution_failed"


def test_lean_route_runs_v3_queries(monkeypatch):
    from django.test import Client

    from sigmarail import universe_v3

    monkeypatch.setattr(universe_v3, "execute_universe_query",
                        lambda query, as_of, params, client=None: {"rows": [{"ticker": "SPY"}], "sql_hash": "sha256:x"})
    client = Client()
    monkeypatch.setenv("SIGMARAIL_API_KEY", "test-secret")
    body = {"query": spy_query(), "as_of": AS_OF, "params": {}}
    assert client.post("/v3/universe/query", body, content_type="application/json").status_code == 401
    response = client.post("/v3/universe/query", body, content_type="application/json", HTTP_X_API_KEY="test-secret")
    assert response.status_code == 200
    assert response.json() == {"rows": [{"ticker": "SPY"}], "sql_hash": "sha256:x"}


# --- ClickHouse ---------------------------------------------------------------------------

SEED = [
    # ticker, security_type, closeunadj, close, adv20_dollar
    ("V3BIG", "common_stock", 120.0, 60.0, 900e6),
    ("V3ADR", "adr", 15.0, 15.0, 25e6),
    ("V3MID", "common_stock", 10.0, 2.5, 20e6),      # exactly at both floors
    ("V3LOWPX", "common_stock", 9.99, 40.0, 500e6),  # split-adjusted close above 10, traded below
    ("V3THIN", "common_stock", 50.0, 50.0, 19.9e6),
    ("V3ETF", "etf", 100.0, 100.0, 800e6),
    ("V3NULL", "common_stock", 30.0, 30.0, None),    # unknown liquidity never passes
    ("SPY", "etf", 590.0, 590.0, 30e9),
]


@pytest.fixture
def seeded(global_client):
    table = "screener_price_tech_daily"
    day = date.fromisoformat(AS_OF)
    global_client.command(f"ALTER TABLE {table} DELETE WHERE date = %(d)s SETTINGS mutations_sync = 2",
                          parameters={"d": AS_OF})
    global_client.insert(
        table,
        [(t, day, st, cu, c, adv, datetime(2031, 1, 2, 18, 0)) for t, st, cu, c, adv in SEED],
        column_names=["ticker", "date", "security_type", "closeunadj", "close", "adv20_dollar", "lastupdated"],
    )
    yield global_client
    global_client.command(f"ALTER TABLE {table} DELETE WHERE date = %(d)s SETTINGS mutations_sync = 2",
                          parameters={"d": AS_OF})


@pytest.mark.integration
def test_membership_floors_select_exactly_the_expected_tickers_in_order(seeded):
    from sigmarail.universe_v3 import run_universe_query

    rows = run_universe_query(membership_query(), AS_OF, {}, client=seeded)

    assert [r["ticker"] for r in rows] == ["V3BIG", "V3ADR", "V3MID"]
    assert rows[0] == {"ticker": "V3BIG", "closeunadj": 120.0, "adv20_dollar": 900e6}


@pytest.mark.integration
def test_parameters_and_limit_bind_on_clickhouse(seeded):
    from sigmarail.universe_v3 import run_universe_query

    q = membership_query()
    q["where"]["items"][1]["right"] = ref("min_price", "param")
    q["limit"] = ref("max_names", "param")
    rows = run_universe_query(q, AS_OF, {"min_price": 12, "max_names": 1}, client=seeded)

    assert [r["ticker"] for r in rows] == ["V3BIG"]


@pytest.mark.integration
def test_output_alias_does_not_shadow_the_stored_column(seeded):
    from sigmarail.universe_v3 import run_universe_query

    q = {"type": "query", "version": 3, "from": "screener",
         "fields": {"ticker": ref("ticker"), "close": ref("closeunadj")},
         "where": {"type": "all", "items": [
             {"type": "gte", "left": ref("close"), "right": lit(40)},
             {"type": "lt", "left": ref("closeunadj"), "right": lit(10)}]}}
    assert run_universe_query(q, AS_OF, {}, client=seeded) == [{"ticker": "V3LOWPX", "close": 9.99}]


@pytest.mark.integration
def test_flags_and_comparisons_are_booleans_on_clickhouse(seeded):
    from sigmarail.universe_v3 import run_universe_query

    q = membership_query()
    q["fields"] = {"ticker": ref("ticker"), "breakout_signal": ref("breakout_signal"),
                   "big": {"type": "gte", "left": ref("closeunadj"), "right": lit(100)}}
    rows = run_universe_query(q, AS_OF, {}, client=seeded)

    # The seeded rows leave the flag NULL: unknown, not false.
    assert rows[0] == {"ticker": "V3BIG", "breakout_signal": None, "big": True}
    assert [type(r["big"]) for r in rows] == [bool] * len(rows)


@pytest.mark.integration
def test_a_query_matching_nothing_returns_no_rows(seeded):
    from sigmarail.universe_v3 import run_universe_query

    q = membership_query()
    q["where"]["items"][1]["right"] = lit(1e9)
    assert run_universe_query(q, AS_OF, {}, client=seeded) == []


@pytest.mark.integration
def test_spy_reference_universe_query_returns_spy(seeded):
    from sigmarail.universe_v3 import execute_universe_query

    out = execute_universe_query(spy_query(), AS_OF, {}, client=seeded)

    assert out["rows"] == [{"ticker": "SPY"}]


@pytest.mark.integration
def test_rank_is_a_percentile_within_groups_over_rows_that_pass_where(seeded):
    """ADR 0034: average-rank percentile; unknown values rank unknown and don't count."""
    from sigmarail.universe_v3 import run_universe_query

    q = {
        "type": "query", "version": 3, "from": "screener",
        "fields": {
            "ticker": ref("ticker"),
            "adv_pct": {"type": "rank", "of": ref("adv20_dollar"), "direction": "desc", "within": ref("security_type")},
        },
        "where": {"type": "gte", "left": ref("closeunadj"), "right": lit(9)},
        "order_by": [{"expr": ref("ticker"), "direction": "asc"}],
        "limit": lit(1),
    }
    q.pop("limit")
    rows = {r["ticker"]: r["adv_pct"] for r in run_universe_query(q, AS_OF, {}, client=seeded)}

    assert rows == {
        "V3BIG": 1.0, "V3LOWPX": 0.75, "V3MID": 0.5, "V3THIN": 0.25, "V3NULL": None,
        "V3ADR": 1.0, "SPY": 1.0, "V3ETF": 0.5,
    }
    # A limit keeps the ranks it was given: they are computed before it.
    q["order_by"] = [{"expr": ref("adv20_dollar"), "direction": "desc"}]
    q["limit"] = lit(2)
    top = run_universe_query(q, AS_OF, {}, client=seeded)
    assert [(r["ticker"], r["adv_pct"]) for r in top] == [("SPY", 1.0), ("V3BIG", 1.0)]


@pytest.mark.integration
def test_held_rows_rank_against_the_population_without_changing_it(seeded):
    """ADR 0041: a held row that fails where gets the rank it would have if added alone."""
    from sigmarail.universe_v3 import run_held_rows_query, run_universe_query

    q = {
        "type": "query", "version": 3, "from": "screener",
        "fields": {
            "ticker": ref("ticker"),
            "adv_pct": {"type": "rank", "of": ref("adv20_dollar"), "direction": "desc", "within": ref("security_type")},
            "cheap_pct": {"type": "rank", "of": ref("closeunadj"), "direction": "asc"},
        },
        # Population: V3BIG, V3ADR, V3THIN, V3NULL (common stock and ADRs priced 12 and up).
        "where": {"type": "all", "items": [
            {"type": "gte", "left": ref("closeunadj"), "right": lit(12)},
            {"type": "neq", "left": ref("security_type"), "right": lit("etf")}]},
        "order_by": [{"expr": ref("adv20_dollar"), "direction": "desc"}],
        "limit": lit(1),
    }
    members = run_universe_query({**q, "limit": None}, AS_OF, {}, client=seeded)
    held = ["V3MID", "V3LOWPX", "V3ETF", "V3BIG", "V3NOPE"]
    rows = {r["ticker"]: r for r in run_held_rows_query(q, AS_OF, held, {}, client=seeded)}

    # One row per held ticker that has a screener row, by ticker; order_by and limit don't apply.
    assert [r["ticker"] for r in run_held_rows_query(q, AS_OF, held, {}, client=seeded)] == [
        "V3BIG", "V3ETF", "V3LOWPX", "V3MID"]
    # A held ticker that passes where has its ordinary rank, the same as in the members query.
    by_member = {r["ticker"]: r for r in members}
    assert rows["V3BIG"] == by_member["V3BIG"]
    # Common stock population by liquidity: V3THIN 19.9e6 < V3BIG 900e6 (V3NULL is unknown).
    # V3MID (20e6) and V3LOWPX (500e6) would each be second of three: (2 + 2) / 6.
    assert rows["V3MID"]["adv_pct"] == pytest.approx(2 / 3)
    assert rows["V3LOWPX"]["adv_pct"] == pytest.approx(2 / 3)
    # No ETF passes where: one row alone ranks 1.
    assert rows["V3ETF"]["adv_pct"] == 1.0
    # Cheapest is best. Population prices 120, 50, 30, 15; each held row is placed on its own,
    # so V3MID (10) and V3LOWPX (9.99) are both cheapest of five, and V3ETF (100) is second worst.
    assert rows["V3MID"]["cheap_pct"] == 1.0 and rows["V3LOWPX"]["cheap_pct"] == 1.0
    assert rows["V3ETF"]["cheap_pct"] == pytest.approx(4 / 10)
    # The members' ranks are untouched by the held rows.
    assert {r["ticker"]: r["cheap_pct"] for r in members} == pytest.approx(
        {"V3BIG": 0.25, "V3THIN": 0.5, "V3NULL": 0.75, "V3ADR": 1.0})


# --- history nodes (ADR 0039) ---------------------------------------------------------------

def _weekdays(end: date, count: int) -> list[date]:
    from datetime import timedelta

    out, day = [], end
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day)
        day -= timedelta(days=1)
    return out[::-1]


HISTORY_AS_OF = date(2031, 3, 14)  # a Friday, after the dates other tests seed
HISTORY_DAYS = _weekdays(HISTORY_AS_OF, 12)


def _history_rows() -> dict[str, list[dict]]:
    """Synthetic sessions per ticker, oldest first; every series ends on HISTORY_AS_OF."""
    rising = [{"close": 10.0 + i, "highadj": 11.0 + i, "breakout_signal": 1 if i in (4, 8) else 0}
              for i in range(12)]
    gap = [dict(r) for r in rising]
    gap[9]["close"] = None  # two sessions back: inside 3-session windows, outside 2-session ones
    new = [{"close": 30.0 + i, "highadj": 31.0 + i, "breakout_signal": 0} for i in range(3)]
    # A constant price that binary floating point can't hold exactly (#182, std).
    flat = [{"close": 33.3, "highadj": 34.3, "breakout_signal": 0} for _ in range(12)]
    return {"V3HRISE": rising, "V3HNEW": new, "V3HGAP": gap, "V3HFLAT": flat}


@pytest.fixture
def history_seeded(global_client):
    table = "screener_price_tech_daily"
    tickers = list(_history_rows())

    def clear():
        global_client.command(f"ALTER TABLE {table} DELETE WHERE ticker IN %(t)s SETTINGS mutations_sync = 2",
                              parameters={"t": tickers})

    clear()
    data = []
    for ticker, series in _history_rows().items():
        for day, row in zip(HISTORY_DAYS[-len(series):], series):
            # The raw close equals the split-adjusted one: these synthetic series never split.
            data.append((ticker, day, "common_stock", row["close"], row["close"], row["highadj"],
                         row["breakout_signal"], datetime(2031, 3, 14, 18, 0)))
    global_client.insert(table, data, column_names=["ticker", "date", "security_type", "close", "closeunadj",
                                                    "highadj", "breakout_signal", "lastupdated"])
    yield global_client
    clear()


def _history_query(fields: dict, where: dict | None = None) -> dict:
    q = {"type": "query", "version": 3, "from": "screener",
         "fields": {"ticker": ref("ticker"), **fields},
         "where": {"type": "in", "value": ref("ticker"), "items": list(_history_rows())}}
    if where is not None:
        q["where"] = {"type": "all", "items": [q["where"], where]}
    return q


@pytest.mark.integration
def test_history_nodes_read_each_tickers_own_sessions(history_seeded):
    """ADR 0039: the five nodes, unknown when sessions are short or an input in the window is unknown."""
    from sigmarail.universe_v3 import run_universe_query

    close, high, breakout = ref("close"), ref("highadj"), ref("breakout_signal")
    rising = {"type": "gt", "left": close, "right": {"type": "lag", "of": close, "sessions": lit(1)}}
    fields = {
        "prev": {"type": "lag", "of": close, "sessions": lit(1)},
        "first": {"type": "lag", "of": close, "sessions": lit(11)},
        "too_far": {"type": "lag", "of": close, "sessions": lit(12)},
        "hi5": {"type": "window", "fn": "max", "of": high, "sessions": lit(5)},
        "lo5": {"type": "window", "fn": "min", "of": high, "sessions": lit(5)},
        "avg3": {"type": "window", "fn": "mean", "of": close, "sessions": lit(3)},
        "sum2": {"type": "window", "fn": "sum", "of": close, "sessions": lit(2)},
        "std3": {"type": "window", "fn": "std", "of": close, "sessions": lit(3)},
        "streak": {"type": "count", "when": rising, "sessions": lit(2)},
        "since": {"type": "since", "when": breakout, "sessions": lit(5)},
        "since_none": {"type": "since", "when": breakout, "sessions": lit(3)},
        "pivot": {"type": "value_at", "when": breakout, "of": high, "sessions": lit(5)},
        "max504": {"type": "window", "fn": "max", "of": high, "sessions": lit(504)},
    }
    rows = {r["ticker"]: r for r in run_universe_query(_history_query(fields), HISTORY_AS_OF, {}, client=history_seeded)}

    assert rows["V3HRISE"] == {
        "ticker": "V3HRISE", "prev": 20.0, "first": 10.0, "too_far": None, "hi5": 22.0, "lo5": 18.0,
        "avg3": 20.0, "sum2": 41.0, "std3": pytest.approx((2 / 3) ** 0.5), "streak": 2, "since": 3,
        "since_none": None, "pivot": 19.0, "max504": None,
    }
    # Three sessions only: windows longer than that are unknown, never shorter windows.
    new = rows["V3HNEW"]
    assert (new["prev"], new["first"], new["hi5"], new["avg3"], new["streak"], new["since"]) == (
        31.0, None, None, 31.0, 2, None)
    # close is unknown two sessions back: windows that include it are unknown, and so is a
    # streak whose last lag reaches it. Other inputs are unaffected.
    gap = rows["V3HGAP"]
    assert (gap["sum2"], gap["avg3"], gap["std3"], gap["streak"], gap["hi5"], gap["pivot"]) == (
        41.0, None, None, None, 22.0, 19.0)


@pytest.mark.integration
def test_the_std_of_a_constant_window_is_zero(history_seeded):
    """#182: stddevPop's single-pass formula left tiny values or NaN for a constant series."""
    from sigmarail.universe_v3 import run_universe_query

    close = ref("close")
    fields = {f"std{n}": {"type": "window", "fn": "std", "of": close, "sessions": lit(n)} for n in (2, 3, 10, 12)}
    rows = {r["ticker"]: r for r in run_universe_query(_history_query(fields), HISTORY_AS_OF, {}, client=history_seeded)}

    assert rows["V3HFLAT"] == {"ticker": "V3HFLAT", "std2": 0.0, "std3": 0.0, "std10": 0.0, "std12": 0.0}


@pytest.mark.integration
def test_a_raw_price_level_counts_over_sessions(history_seeded):
    """ADR 0049: sessions traded at $20 or more, counted on the raw close."""
    from sigmarail.universe_v3 import run_universe_query

    fields = {"days": {"type": "count", "when": {"type": "gte", "left": ref("closeunadj"), "right": lit(20)},
                       "sessions": lit(3)}}
    rows = {r["ticker"]: r["days"] for r in run_universe_query(_history_query(fields), HISTORY_AS_OF, {},
                                                                client=history_seeded)}

    # Last three closes: 19, 20, 21; 30, 31, 32; unknown two sessions back; 33.3 throughout.
    assert rows == {"V3HRISE": 2, "V3HNEW": 3, "V3HGAP": None, "V3HFLAT": 3}


@pytest.mark.integration
def test_held_rows_compute_history_fields_for_a_held_non_member(history_seeded):
    """ADR 0041 with ADR 0039: a held ticker outside the population still gets its history fields.

    The history read is pruned to tickers that pass the history-free parts of ``where``; a
    held ticker must be read anyway.
    """
    from sigmarail.universe_v3 import run_held_rows_query, run_universe_query

    close, high = ref("close"), ref("highadj")
    fields = {
        "prev": {"type": "lag", "of": close, "sessions": lit(1)},
        "hi3": {"type": "window", "fn": "max", "of": high, "sessions": lit(3)},
        "close_pct": {"type": "rank", "of": close, "direction": "desc"},
    }
    # Population: V3HRISE and V3HGAP (close 21). V3HNEW (close 32) fails where.
    q = _history_query(fields, where={"type": "all", "items": [
        {"type": "lt", "left": close, "right": lit(25)},
        {"type": "gt", "left": {"type": "window", "fn": "max", "of": high, "sessions": lit(3)}, "right": lit(0)}]})
    members = {r["ticker"]: r for r in run_universe_query(q, HISTORY_AS_OF, {}, client=history_seeded)}
    rows = {r["ticker"]: r for r in run_held_rows_query(q, HISTORY_AS_OF, ["V3HNEW", "V3HRISE"], {},
                                                        client=history_seeded)}

    assert sorted(members) == ["V3HGAP", "V3HRISE"]
    # The held non-member's history comes from its own three sessions (highadj 31, 32, 33).
    assert (rows["V3HNEW"]["prev"], rows["V3HNEW"]["hi3"]) == (31.0, 33.0)
    # Placed alone among the population's closes (21, 21), its 32 ranks best.
    assert rows["V3HNEW"]["close_pct"] == 1.0
    # A held member keeps exactly its members-query values.
    assert rows["V3HRISE"] == members["V3HRISE"]


@pytest.mark.integration
def test_history_recipes_filter_rows_and_bind_session_parameters(history_seeded):
    """Crossover, N days in a row and setup-then-trigger (ADR 0039 §5), in where and order_by."""
    from sigmarail.universe_v3 import UniverseQueryError, run_universe_query

    close, high = ref("close"), ref("highadj")
    n = ref("n", "param")
    in_a_row = {"type": "eq", "left": {"type": "count", "when": {
        "type": "gt", "left": close, "right": {"type": "lag", "of": close, "sessions": lit(1)}}, "sessions": n},
        "right": n}
    q = _history_query({"hi": {"type": "window", "fn": "max", "of": high, "sessions": n}}, where=in_a_row)
    q["order_by"] = [{"expr": {"type": "lag", "of": close, "sessions": lit(1)}, "direction": "desc"}]

    # The gap's second lag is unknown, so it drops out; the new listing sorts first by its higher close.
    assert [r["ticker"] for r in run_universe_query(q, HISTORY_AS_OF, {"n": 2}, client=history_seeded)] == [
        "V3HNEW", "V3HRISE"]
    # Three rising sessions in a row need a fourth session for the first lag.
    assert run_universe_query(q, HISTORY_AS_OF, {"n": 3}, client=history_seeded) == [
        {"ticker": "V3HRISE", "hi": 22.0}]
    with pytest.raises(UniverseQueryError, match="whole number from 1 to 504"):
        run_universe_query(q, HISTORY_AS_OF, {"n": 505}, client=history_seeded)
    bad = _history_query({"hi": {"type": "window", "fn": "max", "of": high, "sessions": lit(505)}})
    with pytest.raises(UniverseQueryError) as info:
        run_universe_query(bad, HISTORY_AS_OF, {}, client=history_seeded)
    assert info.value.diagnostics[0]["code"] == "sessions_out_of_range"

    breakout = ref("breakout_signal")
    trigger = {"type": "all", "items": [
        {"type": "is_known", "arg": {"type": "since", "when": breakout, "sessions": lit(10)}},
        {"type": "gt", "left": high, "right": {"type": "value_at", "when": breakout, "of": high, "sessions": lit(10)}},
    ]}
    rows = run_universe_query(_history_query({}, where=trigger), HISTORY_AS_OF, {}, client=history_seeded)
    assert [r["ticker"] for r in rows] == ["V3HGAP", "V3HRISE"]


@pytest.fixture
def split_seeded(global_client):
    """V3SPLIT splits 2-for-1 at its seventh of twelve sessions (ADR 0043).

    Raw prices halve at the split; the warehouse's split-adjusted prices are already in the
    post-split share terms throughout; ``closeadj``/``highadj`` are 1% under them for a
    dividend. V3SPLITX has no traded close on the data date.
    """
    table, tickers = "screener_price_tech_daily", ["V3SPLIT", "V3SPLITX"]

    def clear():
        global_client.command(f"ALTER TABLE {table} DELETE WHERE ticker IN %(t)s SETTINGS mutations_sync = 2",
                              parameters={"t": tickers})

    clear()
    rows = []
    for ticker in tickers:
        for i, day in enumerate(HISTORY_DAYS):
            close, high = (100.0 + i) / 2, (104.0 + i) / 2
            factor = 1.0 if i >= 6 else 2.0  # traded shares before the split were twice the price
            unadj = None if ticker == "V3SPLITX" and i == 11 else close * factor
            rows.append((ticker, day, "common_stock", close, unadj, high, close * 0.99, high * 0.99,
                         1 if i == 3 else 0, datetime(2031, 3, 14, 18, 0)))
    global_client.insert(table, rows, column_names=["ticker", "date", "security_type", "close", "closeunadj", "high",
                                                    "closeadj", "highadj", "breakout_signal", "lastupdated"])
    yield global_client
    clear()


@pytest.mark.integration
def test_as_raw_states_a_pivot_from_before_a_split_in_the_data_dates_share_terms(split_seeded):
    """ADR 0043: as_raw(value_at(setup, high, 10)) after a 2-for-1 split inside the window."""
    from sigmarail.universe_v3 import run_universe_query

    breakout = ref("breakout_signal")
    q = {"type": "query", "version": 3, "from": "screener",
         "fields": {"ticker": ref("ticker"),
                    "pivot_raw": {"type": "as_raw", "of": {"type": "value_at", "when": breakout, "of": ref("high"),
                                                           "sessions": lit(10)}},
                    "pivot_tr": {"type": "as_raw", "of": {"type": "value_at", "when": breakout, "of": ref("highadj"),
                                                          "sessions": lit(10)}},
                    "close_raw": {"type": "as_raw", "of": ref("close")}},
         "where": {"type": "in", "value": ref("ticker"), "items": ["V3SPLIT", "V3SPLITX"]}}

    rows = {r["ticker"]: r for r in run_universe_query(q, HISTORY_AS_OF, {}, client=split_seeded)}

    # The breakout session traded a high of 107 on pre-split shares: 53.5 in today's terms,
    # from the split-adjusted and from the total-return series alike.
    assert rows["V3SPLIT"]["pivot_raw"] == pytest.approx(53.5)
    assert rows["V3SPLIT"]["pivot_tr"] == pytest.approx(53.5)
    assert rows["V3SPLIT"]["close_raw"] == pytest.approx(55.5)
    # No traded close on the data date: the conversion is unknown (ADR 0003).
    assert (rows["V3SPLITX"]["pivot_raw"], rows["V3SPLITX"]["close_raw"]) == (None, None)


@pytest.mark.integration
def test_a_504_session_history_is_known_over_real_session_dates(global_client):
    """#182: the synthetic baseline's sessions follow the NYSE calendar, holidays included.

    504 sessions back from its last date, a ticker's longest history is known and reads
    exactly the rows the calendar gives (``history_from`` reads far enough back).
    """
    from sigmarail.universe_v3 import run_universe_query

    as_of = date(2024, 12, 31)
    stored = global_client.query(
        "SELECT date, closeadj FROM screener_price_tech_daily FINAL WHERE ticker = 'SPY' AND date <= %(d)s "
        "ORDER BY date DESC LIMIT 504", parameters={"d": as_of}).result_rows
    assert len(stored) == 504 and stored[0][0] == as_of and all(c is not None for _, c in stored)
    close = ref("closeadj")
    q = {"type": "query", "version": 3, "from": "screener",
         "fields": {"ticker": ref("ticker"),
                    "first": {"type": "lag", "of": close, "sessions": lit(503)},
                    "hi": {"type": "window", "fn": "max", "of": close, "sessions": lit(504)},
                    "beyond": {"type": "lag", "of": close, "sessions": lit(504)}},
         "where": {"type": "eq", "left": ref("ticker"), "right": lit("SPY")}}

    rows = run_universe_query(q, as_of, {}, client=global_client)

    # A 504-session lag needs 505 sessions: the 505th lies inside the read range, so it is known.
    assert rows[0]["first"] == stored[-1][1] and rows[0]["hi"] == max(c for _, c in stored)
    assert rows[0]["beyond"] is not None


@pytest.mark.integration
def test_history_nodes_agree_with_a_python_reference(global_client):
    """Random nested history expressions over series with gaps and unknowns (ADR 0003, 0039)."""
    import math
    import random
    import statistics

    from sigmarail.universe_v3 import run_universe_query

    table, rng = "screener_price_tech_daily", random.Random(39)
    days = _weekdays(date(2031, 6, 27), 40)

    def value(unknown):
        return None if rng.random() < unknown else round(rng.uniform(10, 20), 2)

    series: dict[str, list[dict]] = {}
    for ticker, start, unknown in (("V3RA", 0, 0.0), ("V3RB", 0, 0.1), ("V3RC", 4, 0.1), ("V3RD", 30, 0.05)):
        rows = []
        for i, day in enumerate(days[start:]):
            if ticker == "V3RC" and 15 <= i < 18:
                continue  # dates this ticker has no session: its sessions skip them
            rows.append({"date": day, "closeadj": value(unknown), "highadj": value(unknown),
                         "breakout_signal": None if rng.random() < unknown / 2 else rng.randint(0, 1)})
        series[ticker] = rows
    tickers = list(series)
    global_client.command(f"ALTER TABLE {table} DELETE WHERE ticker IN %(t)s SETTINGS mutations_sync = 2",
                          parameters={"t": tickers})
    global_client.insert(table, [(t, r["date"], "common_stock", r["closeadj"], r["highadj"], r["breakout_signal"],
                                  datetime(2031, 6, 27, 18, 0)) for t, rows in series.items() for r in rows],
                         column_names=["ticker", "date", "security_type", "closeadj", "highadj", "breakout_signal",
                                       "lastupdated"])

    def number(depth):
        roll = rng.random()
        if depth == 0 or roll < 0.3:
            return ref(rng.choice(["closeadj", "highadj"]))
        n = lit(rng.randint(1, 6))
        if roll < 0.5:
            return {"type": "lag", "of": number(depth - 1), "sessions": n}
        if roll < 0.75:
            return {"type": "window", "fn": rng.choice(["mean", "max", "min", "sum", "std"]),
                    "of": number(depth - 1), "sessions": n}
        if roll < 0.85:
            return {"type": "value_at", "when": boolean(depth - 1), "of": number(depth - 1), "sessions": n}
        return {"type": rng.choice(["count", "since"]), "when": boolean(depth - 1), "sessions": n}

    def boolean(depth):
        roll = rng.random()
        if depth == 0 or roll < 0.5:
            return rng.choice([ref("breakout_signal"), {"type": "gt", "left": ref("closeadj"), "right": ref("highadj")},
                               {"type": "gt", "left": ref("closeadj"), "right": lit(15)}])
        if roll < 0.75:
            return {"type": "lag", "of": boolean(depth - 1), "sessions": lit(rng.randint(1, 4))}
        return {"type": "gt", "left": number(depth - 1), "right": number(depth - 1)}

    def reference(node, rows, i):
        kind = node["type"]
        if kind == "ref":
            value = rows[i][node["field"]]
            return bool(value) if node["field"] == "breakout_signal" and value is not None else value
        if kind == "lit":
            return node["value"]
        if kind == "gt":
            a, b = reference(node["left"], rows, i), reference(node["right"], rows, i)
            return None if a is None or b is None else a > b
        n = node["sessions"]["value"]
        if kind == "lag":
            return None if i < n else reference(node["of"], rows, i - n)
        if i + 1 < n:
            return None
        span = range(i - n + 1, i + 1)
        if kind == "window":
            values = [reference(node["of"], rows, j) for j in span]
            if None in values:
                return None
            return {"mean": statistics.fmean, "max": max, "min": min, "sum": math.fsum,
                    "std": statistics.pstdev}[node["fn"]](values)
        whens = [reference(node["when"], rows, j) for j in span]
        ofs = [reference(node["of"], rows, j) for j in span] if kind == "value_at" else []
        if None in whens or None in ofs:
            return None
        if kind == "count":
            return sum(whens)
        hits = [k for k, w in enumerate(whens) if w]
        if not hits:
            return None
        return n - 1 - hits[-1] if kind == "since" else ofs[hits[-1]]

    try:
        checked = known = 0
        for _ in range(12):
            exprs = {f"e{k}": number(2) if rng.random() < 0.7 else boolean(2) for k in range(5)}
            as_of = rng.choice(days[20:])
            q = {"type": "query", "version": 3, "from": "screener", "fields": {"ticker": ref("ticker"), **exprs},
                 "where": {"type": "in", "value": ref("ticker"), "items": tickers}}
            got = {r["ticker"]: r for r in run_universe_query(q, as_of, {}, client=global_client)}
            for ticker, rows in series.items():
                upto = [i for i, r in enumerate(rows) if r["date"] <= as_of]
                if not upto or rows[upto[-1]]["date"] != as_of:
                    assert ticker not in got
                    continue
                for name, expr in exprs.items():
                    want, have = reference(expr, rows, upto[-1]), got[ticker][name]
                    checked += 1
                    known += want is not None
                    if want is None or have is None or isinstance(want, bool):
                        assert want == have, (ticker, as_of, expr)
                    else:
                        assert have == pytest.approx(want, rel=1e-9, abs=1e-9), (ticker, as_of, expr)
        assert checked > 100 and known > 30
    finally:
        global_client.command(f"ALTER TABLE {table} DELETE WHERE ticker IN %(t)s SETTINGS mutations_sync = 2",
                              parameters={"t": tickers})
