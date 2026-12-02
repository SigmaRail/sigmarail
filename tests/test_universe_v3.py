"""Version 3 Universe queries: service, LEAN-facing endpoint and ClickHouse execution (#33 M1)."""

from __future__ import annotations

from datetime import date, datetime

import pytest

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
