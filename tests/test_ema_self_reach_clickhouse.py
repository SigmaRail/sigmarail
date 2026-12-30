"""``ema_daily`` reaches back through its own stored row, not through every earlier bar (#1265).

ADR 0124 rule 3: ``xform_ema_daily`` declares ``"lookback": 60`` (its seed window) and
``"self_reach": 1``. Each piece's inputs are the source pieces within 60 sessions and the
ticker's previous stored ``ema_daily`` piece, so the lineage driver, on synthetic SEP rows from
October 2023 to December 2024 (month pieces as of 2024-12-31):

* rebuilds, after a 2:1 split restates SPL's closes before 3 June 2024, the pieces whose sources
  changed (October 2023 to September 2024: the restated months and the three after them, whose
  60-session windows reach May) and then each later piece in turn, because each rebuilt piece
  changed; the stored rows then equal a full recompute of the restated history, and AAA is not
  touched;
* rebuilds only the December pieces when 31 December is loaded;
* stops after the last rebuilt piece whose stored values did not change: a session added to
  daily_price_sequence on Saturday 9 March, with no price rows, stales the March to June pieces
  (their 60-session windows) and nothing after them is rebuilt. Under ``"lookback": "all"``
  every piece from March to December would be stale.

The SQL runs on a real ClickHouse: ``pytest --sigmarail-clickhouse`` starts the test container.
"""
from __future__ import annotations

import os
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from sigmarail import lineage
from sigmarail.refresh_scope import transform_lineage
from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import parse_transform
from tests.test_ema_state_table import reference
from tests.support.query_size import SizeGuard
from tests.support.ticker_gate import gate_statements

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "src" / "sigmarail" / "sql" / "schema"
DAILY = SCHEMA / "212-schema-ema_daily.sql"
WEEKLY = SCHEMA / "213-schema-ema_weekly.sql"
DB = "t1265_ema_self_reach"
TODAY = date(2024, 12, 31)
SESSIONS = [date(2023, 10, 2) + timedelta(days=i) for i in range(457)]
SESSIONS = [d for d in SESSIONS if d.weekday() < 5]
#: The 15 month pieces, October 2023 to December 2024.
MONTHS = [f"{2023 + (9 + i) // 12}-{(9 + i) % 12 + 1:02d}" for i in range(15)]
SPLIT = date(2024, 6, 3)
SATURDAY = date(2024, 3, 9)
OLD = "2024-12-31 18:00:00"
NEW = "2024-12-31 19:00:00"


def _close(ticker: str, k: int, restated: bool) -> float:
    """AAA climbs 0.25 a session; SPL trades near 200 until its 2:1 split, then near 100."""
    if ticker == "AAA":
        return 50 + 0.25 * k
    day = SESSIONS[k]
    price = 200 + (k % 7) - 3 if day < SPLIT else 100 + (k % 5) - 2
    return price / 2 if restated and day < SPLIT else price


# --- unit: the declarations ----------------------------------------------------------------------

def _comment(path: Path) -> dict:
    statement = next(s for s in split_sql_statements(path.read_text()) if "CREATE VIEW" in s)
    return parse_transform(statement, path=path).config


@pytest.mark.parametrize("path, days", [(DAILY, lineage.sessions_to_days(60)), (WEEKLY, 406)],
                         ids=["daily", "weekly"])
def test_the_ema_tables_declare_a_bounded_lookback_and_self_reach(path, days):
    config = _comment(path)
    declared = transform_lineage(config, config["target"])
    assert declared.self_reach == 1
    assert not declared.lookback.unbounded
    count = declared.lookback.count
    assert (count if declared.lookback.unit == "days" else lineage.sessions_to_days(count)) == days


@pytest.mark.parametrize("change, message", [
    ({"self_reach": 2}, "only be 0 or 1"),
    ({"self_reach": True}, "only be 0 or 1"),
    ({"grain": "date"}, "needs 'ticker'"),
    ({"reads": {"sep": ["close"], "tickers": ["ticker", "category", "siccode"], "sfp": ["close"],
                "daily_price_sequence": ["date"], "security_type_map": ["security_type", "admitted"],
                "actions": []}},
     "own target"),
])
def test_self_reach_needs_a_ticker_grain_and_a_read_of_the_target(change, message):
    config = {**_comment(DAILY), **change}
    with pytest.raises(ValueError, match=message):
        transform_lineage(config, "ema_daily")


# --- integration: the driver on a real ClickHouse --------------------------------------------------

def _connect(database=None):
    import clickhouse_connect

    return clickhouse_connect.get_client(
        host=os.environ.get("SIGMARAIL_TEST_CLICKHOUSE_HOST", "127.0.0.1"),
        port=int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"]),
        username="default", password="", database=database or "default",
    )


def _prices(ticker: str, upto: date, restated: bool, stamp: str, since: date = date.min) -> str:
    rows = [(d, _close(ticker, k, restated)) for k, d in enumerate(SESSIONS) if since <= d <= upto]
    return ("INSERT INTO sep (ticker,date,open,high,low,close,volume,closeadj,closeunadj,lastupdated) VALUES "
            + ",".join(f"('{ticker}','{d}',{c},{c},{c},{c},1000,{c},{c},'{stamp}')" for d, c in rows))


def _sequence(days) -> str:
    return ("INSERT INTO daily_price_sequence (date, trade_day_num) VALUES "
            + ",".join(f"('{d}',{SESSIONS.index(d) + 1 if d in SESSIONS else 0})" for d in days))


@pytest.fixture
def db(sigmarail_clickhouse_service):
    if sigmarail_clickhouse_service is None:
        pytest.skip("needs --sigmarail-clickhouse")
    admin = _connect()
    admin.command(f"DROP DATABASE IF EXISTS {DB}")
    admin.command(f"CREATE DATABASE {DB}")
    client = _connect(DB)
    data = split_sql_statements((SCHEMA / "01-schema-data-tables.sql").read_text())
    tables = [s for s in data if re.search(r"(?m)^CREATE TABLE IF NOT EXISTS (tickers|sep|sfp)\s*$", s)]
    assert len(tables) == 3
    sequence = split_sql_statements((SCHEMA / "06-schema-daily_price-sequence.sql").read_text())[0]
    state = [*split_sql_statements((SCHEMA / "000-schema-lineage_work.sql").read_text()),
             *split_sql_statements((SCHEMA / "211-schema-build_state.sql").read_text())]
    gate = [s.strip().rstrip(";") for s in gate_statements(admit_all=True)]
    for statement in [*tables, *gate, sequence, *state, *split_sql_statements(DAILY.read_text())]:
        client.command(statement)
    client.command("INSERT INTO tickers (`table`,permaticker,ticker,lastupdated) VALUES "
                   "('SEP','1','AAA',now()),('SEP','2','SPL',now())")
    upto = date(2024, 12, 30)
    client.command(_sequence([d for d in SESSIONS if d <= upto]))
    for ticker in ("AAA", "SPL"):
        client.command(_prices(ticker, upto, restated=False, stamp=OLD))
    _run(client)
    yield client
    admin.command(f"DROP DATABASE IF EXISTS {DB}")


def _populator(client):
    from sigmarail.populate import DataPopulator

    pop = DataPopulator()
    pop.client = SizeGuard(client)  # ADR 0127 rule 9: no query grows with the work
    pop._refresh_client = lambda: None
    pop._refresh_screens = lambda: None
    pop._check_ticker_gate = lambda limited_from: None  # the gate check is tested in tests/test_ticker_gate.py
    pop._lineage_today = TODAY
    # ema_daily is not in schema-manifest.json yet: schedule it, and run the view the fixture made.
    pop.allowed_transform_targets = {*pop.allowed_transform_targets, "ema_daily"}
    pop._view_bodies = lambda: {"xform_ema_daily": _daily_spec().body}
    pop._register_scheduled_views = lambda specs: None
    return pop


def _daily_spec():
    statement = next(s for s in split_sql_statements(DAILY.read_text()) if "CREATE VIEW" in s)
    return parse_transform(statement, path=DAILY)


def _run(client):
    _populator(client).populate_metrics(end_date=str(TODAY), lineage=True, metrics_to_process=["ema_daily"])


def _stale(client) -> dict:
    """{(ticker, "YYYY-MM"): cause} of the ema_daily pieces stale now."""
    pop = _populator(client)
    pop.fingerprint_sources(today=TODAY)
    specs = pop._get_transform_specs(["ema_daily"])
    driver = lineage.Driver(pop, specs, specs, TODAY, TODAY, bodies=pop._view_bodies(), log=lambda line: None)
    (node,) = driver.nodes
    rows = lineage.query_staleness(client, node, driver._inputs(node))
    return {(t, f"{s:%Y-%m}"): cause for t, s, _, cause, _ in rows}


def _stored(client, ticker: str) -> list[tuple]:
    return client.query(
        "SELECT date, close, ema21d, ema50d, build_id FROM ema_daily FINAL WHERE ticker = {t:String} ORDER BY date",
        parameters={"t": ticker},
    ).result_rows


def _assert_full_recompute(client, ticker: str, upto: date, restated: bool):
    closes = [_close(ticker, k, restated) for k, d in enumerate(SESSIONS) if d <= upto]
    rows = _stored(client, ticker)
    assert [r[0] for r in rows] == [d for d in SESSIONS if d <= upto]
    assert [r[1] for r in rows] == closes
    for column, n in ((2, 21), (3, 50)):
        want = reference(closes, n)
        for row, value in zip(rows, want):
            if value is None:
                assert row[column] is None, (ticker, row[0], column)
            else:
                assert row[column] == pytest.approx(value, rel=1e-9), (ticker, row[0], column)


def _builds_by_month(client, ticker: str) -> dict:
    return {month: build for month, build in client.query(
        "SELECT formatDateTime(date, '%Y-%m'), max(build_id) FROM ema_daily FINAL "
        "WHERE ticker = {t:String} GROUP BY 1",
        parameters={"t": ticker},
    ).result_rows}


@pytest.mark.integration
def test_a_split_rebuilds_the_changed_pieces_then_carries_forward_to_a_full_recompute(db):
    upto = date(2024, 12, 30)
    before = _builds_by_month(db, "AAA")
    db.command(_prices("SPL", SPLIT - timedelta(days=1), restated=True, stamp=NEW))

    assert _stale(db) == {("SPL", m): "input:sep" for m in MONTHS[:12]}
    _run(db)

    assert _stale(db) == {}
    _assert_full_recompute(db, "SPL", upto, restated=True)
    _assert_full_recompute(db, "AAA", upto, restated=False)
    rebuilt = _builds_by_month(db, "SPL")
    assert len(set(rebuilt.values())) == 1 and set(rebuilt.values()) != set(before.values())
    assert _builds_by_month(db, "AAA") == before


@pytest.mark.integration
def test_a_new_session_rebuilds_only_the_last_piece(db):
    before = {t: _builds_by_month(db, t) for t in ("AAA", "SPL")}
    db.command(_sequence([TODAY]))
    for ticker in ("AAA", "SPL"):
        db.command(_prices(ticker, TODAY, restated=False, stamp=NEW, since=TODAY))

    assert _stale(db) == {("AAA", "2024-12"): "input:daily_price_sequence",
                          ("SPL", "2024-12"): "input:daily_price_sequence"}
    _run(db)

    assert _stale(db) == {}
    for ticker in ("AAA", "SPL"):
        after = _builds_by_month(db, ticker)
        assert {m: b for m, b in after.items() if m != "2024-12"} == {
            m: b for m, b in before[ticker].items() if m != "2024-12"}
        assert after["2024-12"] != before[ticker]["2024-12"]
        _assert_full_recompute(db, ticker, TODAY, restated=False)


@pytest.mark.integration
def test_a_rebuilt_piece_whose_values_did_not_change_stops_the_cascade(db):
    before = {t: _builds_by_month(db, t) for t in ("AAA", "SPL")}
    db.command(_sequence([SATURDAY]))

    march_to_june = {"2024-03", "2024-04", "2024-05", "2024-06"}
    assert _stale(db) == {(t, m): "input:daily_price_sequence" for t in ("AAA", "SPL") for m in march_to_june}
    _run(db)

    assert _stale(db) == {}
    for ticker in ("AAA", "SPL"):
        after = _builds_by_month(db, ticker)
        assert {m for m in after if after[m] != before[ticker][m]} == march_to_june
        _assert_full_recompute(db, ticker, date(2024, 12, 30), restated=False)


@pytest.mark.integration
def test_recording_the_self_input_keeps_the_source_fingerprints_the_view_read(db):
    """After a chunk, only ema_daily's own input is re-recorded: a source read before the chunk stays as read.

    A sep row rewritten while the chunk ran must still leave its piece stale on the next run.
    """
    pop = _populator(db)
    pop.fingerprint_sources(today=TODAY)
    specs = pop._get_transform_specs(["ema_daily"])
    driver = lineage.Driver(pop, specs, specs, TODAY, TODAY, bodies=pop._view_bodies(), log=lambda line: None)
    (node,) = driver.nodes
    state = [list(row) for row in db.query(
        f"SELECT {', '.join(f'`{c}`' for c in lineage.STATE_COLUMNS)} FROM build_state FINAL "
        "WHERE `table` = 'ema_daily' AND ticker = 'SPL' AND formatDateTime(period_start, '%Y-%m') = '2024-06'"
    ).result_rows]
    assert len(state) == 1 and {"sep", "ema_daily"} <= set(state[0][8])
    # As step 1 read them: an older sep, and the self input from before the chunk wrote the piece before.
    state[0][8] = {**state[0][8], "sep": state[0][8]["sep"] + 1, "ema_daily": state[0][8]["ema_daily"] + 1}

    driver._record_self_inputs(node, driver._inputs(node), state, lineage.Chunk(date(2024, 6, 1), date(2024, 6, 30)))

    assert _stale(db) == {("SPL", "2024-06"): "input:sep"}
