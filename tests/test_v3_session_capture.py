"""A paper deployment's per-session capture files (ADR 0099 rules 1-3, as amended; issue #883).

Synthetic data only: the in-memory screener of ``test_v3_capture`` plus an in-memory
``build_state`` for the daily-load marker.
"""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import date

import pytest

from tests.test_v3_capture import (
    FAKE_MARKET,
    FAKE_ROWS,
    _FakeScreener,
    _Result,
    liquidity_document,
)

SCREENER = "screener_price_tech_daily"
MARKET = "regime_signals_canonical"
COSTS = ["adv20_dollar", "closeunadj"]
DATES = ["2032-03-01", "2032-03-02", "2032-03-03"]
#: The session after each data date: a backtest ending there has decision dates through it.
NEXT = {"2032-03-01": "2032-03-02", "2032-03-02": "2032-03-03", "2032-03-03": "2032-03-04"}


class _Warehouse(_FakeScreener):
    """The fake screener, with cost rows, a ``build_state`` of date pieces and a market row for
    every date marked loaded."""

    def __init__(self, rows, pieces=None):
        super().__init__(rows)
        #: SPY's market rows: the fake screener's, and 03-02's, which a loaded date has.
        self.market = {**FAKE_MARKET, "2032-03-02": {"s_ma200_macro": 0.5, "s_breadth200": 0.5,
                                                     "s_breadth50": 0.5}}
        self.pieces = dict(pieces if pieces is not None else
                           {(t, d): 1000 + i for i, d in enumerate(sorted(rows)) for t in (SCREENER, MARKET)})
        #: Called after the first marker read: a load during the capture.
        self.after_marker = None

    def query(self, sql, parameters=None):
        if "build_state" in sql:
            self.calls.append((sql, dict(parameters or {})))
            day = parameters["day"].isoformat()
            out = [(t, str(self.pieces[(t, day)])) for t in parameters["tables"] if (t, day) in self.pieces]
            if self.after_marker is not None:
                hook, self.after_marker = self.after_marker, None
                hook(self)
            return _Result(["table", "fp"], out)
        if MARKET in sql:
            from sigmarail_spec.document import MARKET_FIELDS

            self.calls.append((sql, dict(parameters or {})))
            names = [f.name for f in MARKET_FIELDS]
            wanted = {d.isoformat() for d in parameters["dates"]}
            rows = [(d, *[self.market[d].get(n) for n in names]) for d in sorted(self.market) if d in wanted]
            return _Result(["d", *names], rows)
        if "ORDER BY date, ticker" in sql:  # cost rows (ADR 0046)
            self.calls.append((sql, dict(parameters or {})))
            fields = [f for f in COSTS if f"`{f}`" in sql]
            wanted = set(parameters["tickers"])
            rows = [(d.isoformat(), t, *[self.rows[d.isoformat()][t][f] for f in fields])
                    for d in sorted(parameters["dates"]) for t in sorted(self.rows.get(d.isoformat(), {}))
                    if t in wanted]
            return _Result(["d", "ticker", *fields], rows)
        return super().query(sql, parameters)


def market_document() -> dict:
    doc = liquidity_document()
    doc["regime"] = {"weights": {"s_ma200_macro": 1.0}, "threshold": 0.5, "confirm_on": 1,
                     "confirm_off": 1, "missing": "block"}
    return doc


def produce(tmp_path, client, day, *, document=None, held=(), costs=COSTS):
    from sigmarail.v3_session_capture import produce_session_capture

    return produce_session_capture(tmp_path, document or market_document(), {}, data_date=day, held=held,
                                   client=client, cost_fields=costs)


def index_lines(tmp_path) -> list[str]:
    return (tmp_path / "capture" / "index.jsonl").read_text(encoding="utf-8").splitlines()


# --- the producer's content -------------------------------------------------------------------

def test_each_date_equals_the_backtest_capture_of_a_run_through_it(tmp_path):
    """Members, others, market row, classification and cost rows equal a backtest's entry for the
    date, when the backtest's run starts with the deployment and its last data date is that date."""
    from sigmarail.v3_capture import build_capture

    client = _Warehouse(FAKE_ROWS)
    for day in DATES:
        result = produce(tmp_path, client, day)
        assert result.status == "written"
        written = json.loads(result.path.read_bytes())
        backtest = build_capture(market_document(), {}, start="2032-03-02", end=NEXT[day],
                                 client=_Warehouse(FAKE_ROWS), cost_fields=COSTS)
        assert list(backtest["members"])[-1] == day
        assert written["members"] == {day: backtest["members"][day]}
        assert written["others"] == ({day: backtest["others"][day]} if day in backtest["others"] else {})
        assert written["market"] == ({day: backtest["market"][day]} if day in backtest["market"] else {})
        assert written["classification"] == {day: backtest["classification"][day]}
        assert written["cost_fields"] == COSTS
        assert written["cost_rows"] == {day: backtest["cost_rows"][day]}
        for key in ("kind", "version", "fields", "query_sql_hash"):
            assert written[key] == backtest[key]
    # 03-02's others: B, a member on 03-01 that the 03-02 query drops.
    assert json.loads((tmp_path / "capture" / "2032-03-02.json").read_bytes())["others"] == {
        "2032-03-02": {"B": {"ticker": "B", "closeunadj": 21.0, "adv20_dollar": 10e6}}}


def test_others_add_held_tickers_and_never_future_members(tmp_path):
    client = _Warehouse(FAKE_ROWS)
    # C is held on 03-01 without being a member; D, a member only from 03-03, isn't an other yet.
    first = json.loads(produce(tmp_path, client, "2032-03-01", held=["C", "D"]).path.read_bytes())
    assert first["others"] == {"2032-03-01": {"C": {"ticker": "C", "closeunadj": 30.0, "adv20_dollar": 30e6}}}
    # A held ticker's cost row is captured, as an other's is.
    assert set(first["cost_rows"]["2032-03-01"]) == {"A", "B", "C"}
    # The held-rows query asked only for C and D (A and B are members).
    held_calls = [p for sql, p in client.calls if "has(" in sql and "classification_pit" not in sql
                  and "build_state" not in sql]
    assert [next(v for v in p.values() if isinstance(v, list)) for p in held_calls] == [["C", "D"]]


def test_a_strategy_without_the_market_reads_only_the_screener_marker(tmp_path):
    from sigmarail.v3_session_capture import marker_tables

    client = _Warehouse(FAKE_ROWS, pieces={(SCREENER, "2032-03-01"): 7})
    result = produce(tmp_path, client, "2032-03-01", document=liquidity_document(), costs=())
    written = json.loads(result.path.read_bytes())
    assert "market" not in written and "cost_rows" not in written
    assert written["loaded"] == {SCREENER: "7"}
    assert marker_tables(liquidity_document()) == [SCREENER]
    assert marker_tables(market_document()) == [MARKET, SCREENER]


# --- the file and its index line ---------------------------------------------------------------

def test_the_file_is_canonical_json_and_its_line_holds_its_hash(tmp_path):
    from sigmarail_lab.v3.run_package import canonical_json, content_hash
    from sigmarail_lab.v3.runtime import Capture

    client = _Warehouse(FAKE_ROWS)
    result = produce(tmp_path, client, "2032-03-01")
    data = result.path.read_bytes()
    payload = json.loads(data)
    assert result.path == tmp_path / "capture" / "2032-03-01.json"
    assert data == canonical_json(payload).encode("utf-8")
    assert result.sha256 == "sha256:" + hashlib.sha256(data).hexdigest() == content_hash(payload)
    assert index_lines(tmp_path) == [json.dumps({"date": "2032-03-01", "sha256": result.sha256},
                                                separators=(",", ":"))]
    # The marker's fingerprint of each table the date read.
    assert payload["loaded"] == {MARKET: "1000", SCREENER: "1000"}
    # One date of the version 2 format: the runtime reads it.
    parsed = Capture.from_json(payload)
    assert [r["ticker"] for r in parsed.rows(date(2032, 3, 1))] == ["A", "B"]
    assert parsed.market_row(date(2032, 3, 1))["s_ma200_macro"] == 0.75
    assert not list((tmp_path / "capture").glob(".*.tmp"))


def test_a_written_date_is_never_rewritten(tmp_path):
    client = _Warehouse(FAKE_ROWS)
    first = produce(tmp_path, client, "2032-03-01")
    before = first.path.read_bytes()
    # Different screener rows now, same marker: the file is not touched and no line is added.
    changed = copy.deepcopy(FAKE_ROWS)
    changed["2032-03-01"]["A"]["closeunadj"] = 99.0
    client.rows = changed
    again = produce(tmp_path, client, "2032-03-01")
    assert again.status == "exists" and again.sha256 == first.sha256 and not again.corrections
    assert first.path.read_bytes() == before
    assert len(index_lines(tmp_path)) == 1


def test_a_reload_after_the_file_was_written_is_a_correction_and_the_file_stays(tmp_path):
    from sigmarail.v3_session_capture import find_corrections

    client = _Warehouse(FAKE_ROWS)
    for day in DATES[:2]:
        produce(tmp_path, client, day)
    before = (tmp_path / "capture" / "2032-03-01.json").read_bytes()
    assert find_corrections(tmp_path, client) == []

    client.pieces[(SCREENER, "2032-03-01")] = 5555  # 03-01 loaded again, with other rows
    again = produce(tmp_path, client, "2032-03-01")
    assert again.status == "corrected"
    assert [(c.data_date, c.table, c.recorded, c.current) for c in again.corrections] == [
        ("2032-03-01", SCREENER, "1000", "5555")]
    assert "loaded again" in again.corrections[0].message()
    assert (tmp_path / "capture" / "2032-03-01.json").read_bytes() == before
    assert len(index_lines(tmp_path)) == 2

    del client.pieces[(MARKET, "2032-03-02")]  # 03-02's market date piece is being rebuilt
    found = find_corrections(tmp_path, client)
    assert [(c.data_date, c.table, c.current) for c in found] == [
        ("2032-03-01", SCREENER, "5555"), ("2032-03-02", MARKET, None)]


def test_a_stop_between_the_file_and_its_line_is_finished_by_the_next_run(tmp_path):
    client = _Warehouse(FAKE_ROWS)
    first = produce(tmp_path, client, "2032-03-01")
    (tmp_path / "capture" / "index.jsonl").unlink()
    again = produce(tmp_path, client, "2032-03-01")
    assert again.status == "indexed" and again.sha256 == first.sha256
    assert index_lines(tmp_path) == [json.dumps({"date": "2032-03-01", "sha256": first.sha256},
                                                separators=(",", ":"))]


@pytest.mark.parametrize("cut", [1, 20, "all_but_newline"])
def test_a_crash_mid_append_leaves_the_next_pass_working(tmp_path, caplog, cut):
    """A crash while the index line is appended leaves the date's file and a torn last line
    (#932). The torn line was never a record: reading skips it with a warning, the next run
    cuts it and appends the date's line, and every complete line is kept."""
    from sigmarail.v3_session_capture import read_index

    client = _Warehouse(FAKE_ROWS)
    first = produce(tmp_path, client, DATES[0])
    second = produce(tmp_path, client, DATES[1])
    index = tmp_path / "capture" / "index.jsonl"
    whole = index.read_bytes()
    keep = len(whole) - (1 if cut == "all_but_newline" else len(whole.splitlines()[-1]) + 1 - cut)
    index.write_bytes(whole[:keep])  # the crash: 03-02's file is written, its line is torn
    assert not index.read_bytes().endswith(b"\n")

    with caplog.at_level("WARNING", logger="sigmarail.v3_session_capture"):
        assert read_index(tmp_path) == [{"date": DATES[0], "sha256": first.sha256}]
    assert "torn" in caplog.text

    again = produce(tmp_path, client, DATES[1])
    assert again.status == "indexed" and again.sha256 == second.sha256
    third = produce(tmp_path, client, DATES[2])
    assert third.status == "written"
    assert read_index(tmp_path) == [{"date": d, "sha256": r.sha256}
                                    for d, r in zip(DATES, (first, second, third))]
    assert index.read_bytes().startswith(whole)  # the cut line came back whole, as it was
    assert index.read_bytes().endswith(b"\n") and len(index_lines(tmp_path)) == 3


def test_a_torn_line_before_the_last_is_corruption_and_fails_loudly(tmp_path):
    """A torn line with complete lines after it is not a crash the producer can repair (#932):
    reading refuses the index, and nothing is appended."""
    from sigmarail.v3_session_capture import CaptureIndexError, read_index

    client = _Warehouse(FAKE_ROWS)
    produce(tmp_path, client, DATES[0])
    index = tmp_path / "capture" / "index.jsonl"
    torn = index.read_bytes()[:20]
    produce(tmp_path, client, DATES[1])
    index.write_bytes(torn + index.read_bytes())  # a torn line, then two complete ones
    before = index.read_bytes()
    with pytest.raises(CaptureIndexError, match="line 1"):
        read_index(tmp_path)
    with pytest.raises(CaptureIndexError, match="line 1"):
        produce(tmp_path, client, DATES[2])
    assert index.read_bytes() == before
    assert not (tmp_path / "capture" / f"{DATES[2]}.json").exists()


# --- the daily-load marker ---------------------------------------------------------------------

def test_no_marker_for_every_table_read_writes_nothing(tmp_path):
    from sigmarail.v3_session_capture import NotLoaded

    client = _Warehouse(FAKE_ROWS)
    del client.pieces[(MARKET, "2032-03-01")]
    with pytest.raises(NotLoaded) as caught:
        produce(tmp_path, client, "2032-03-01")
    assert caught.value.missing == [MARKET]
    # The producer did not start: only the marker was read.
    assert all("build_state" in sql for sql, _ in client.calls)
    assert not (tmp_path / "capture" / "2032-03-01.json").exists()
    assert not (tmp_path / "capture" / "index.jsonl").exists()


def test_a_load_while_the_capture_runs_writes_nothing(tmp_path):
    from sigmarail.v3_session_capture import NotLoaded

    client = _Warehouse(FAKE_ROWS)
    client.after_marker = lambda c: c.pieces.__setitem__((SCREENER, "2032-03-01"), 4242)
    with pytest.raises(NotLoaded, match="loaded again while the capture ran"):
        produce(tmp_path, client, "2032-03-01")
    assert not (tmp_path / "capture" / "2032-03-01.json").exists()
    # The next run, on a settled marker, writes the date with the new fingerprint.
    assert json.loads(produce(tmp_path, client, "2032-03-01").path.read_bytes())["loaded"][SCREENER] == "4242"


def test_a_missing_market_row_while_marked_loaded_writes_nothing(tmp_path):
    """A rebuild keeps D's market piece while it rewrites D's row: between its delete and its
    insert, the row is gone. An empty market would be read as the regime's ``missing`` setting."""
    from sigmarail.v3_session_capture import NotLoaded

    client = _Warehouse(FAKE_ROWS)
    produce(tmp_path, client, "2032-03-01")
    before = index_lines(tmp_path)
    del client.market["2032-03-02"]
    assert (MARKET, "2032-03-02") in client.pieces
    with pytest.raises(NotLoaded, match="market row missing while marked loaded") as caught:
        produce(tmp_path, client, "2032-03-02")
    assert caught.value.missing == [MARKET]
    assert any(MARKET in sql and "build_state" not in sql for sql, _ in client.calls)
    assert not (tmp_path / "capture" / "2032-03-02.json").exists()
    assert not list((tmp_path / "capture").glob(".*.tmp"))
    assert index_lines(tmp_path) == before
    # The next run, after the row is inserted again, writes the date.
    client.market["2032-03-02"] = {"s_ma200_macro": 0.5}
    assert produce(tmp_path, client, "2032-03-02").status == "written"
    assert len(index_lines(tmp_path)) == 2


def stage_document() -> dict:
    """The liquidity strategy with a sibling field (weekly stage) as its last sort key."""
    doc = liquidity_document()
    doc["universe"]["query"].setdefault("order_by", []).append(
        {"expr": {"type": "ref", "ns": "row", "field": "price_vs_sma30w"}, "direction": "desc"})
    return doc


STAGE = "screener_stage_weekly_daily"


def test_a_capture_waits_for_every_sibling_table_its_query_reads(tmp_path):
    """#987: the siblings populate after the spine; a capture in between would read them as unknown."""
    from sigmarail.v3_session_capture import NotLoaded, marker_tables

    assert marker_tables(stage_document()) == [SCREENER, STAGE]
    assert marker_tables(liquidity_document(), ["inst_shrholders"]) == ["screener_ownership_daily", SCREENER]
    client = _Warehouse(FAKE_ROWS, pieces={(SCREENER, "2032-03-01"): 7})
    with pytest.raises(NotLoaded) as wait:
        produce(tmp_path, client, "2032-03-01", document=stage_document(), costs=())
    assert STAGE in str(wait.value)
    assert not (tmp_path / "capture" / "2032-03-01.json").exists(), "nothing is written before the sibling loads"

    client.pieces[(STAGE, "2032-03-01")] = 8
    result = produce(tmp_path, client, "2032-03-01", document=stage_document(), costs=())
    assert result.status == "written"
    assert json.loads(result.path.read_bytes())["loaded"] == {SCREENER: "7", STAGE: "8"}


def test_a_sibling_table_loaded_again_is_reported_as_a_correction(tmp_path):
    from sigmarail.v3_session_capture import find_corrections

    client = _Warehouse(FAKE_ROWS, pieces={(SCREENER, "2032-03-01"): 7, (STAGE, "2032-03-01"): 8})
    produce(tmp_path, client, "2032-03-01", document=stage_document(), costs=())
    assert find_corrections(tmp_path, client) == []
    client.pieces[(STAGE, "2032-03-01")] = 9
    again = produce(tmp_path, client, "2032-03-01", document=stage_document(), costs=())
    assert again.status == "corrected"
    assert [(c.table, c.recorded, c.current) for c in again.corrections] == [(STAGE, "8", "9")]
    assert [c.table for c in find_corrections(tmp_path, client)] == [STAGE]


def test_the_marker_reads_date_pieces_of_build_state():
    from sigmarail.v3_session_capture import loaded_marker

    client = _Warehouse(FAKE_ROWS)
    assert loaded_marker(client, [SCREENER, MARKET], "2032-03-02") == {SCREENER: "1001", MARKET: "1001"}
    sql, params = client.calls[-1]
    assert "build_state FINAL" in sql and "kind = 'date'" in sql
    assert params == {"tables": [MARKET, SCREENER], "day": date(2032, 3, 2)}


# --- refusals ----------------------------------------------------------------------------------

def test_dates_are_written_in_order_and_earlier_files_must_match_the_index(tmp_path):
    from sigmarail.v3_session_capture import CaptureIndexError

    client = _Warehouse(FAKE_ROWS)
    produce(tmp_path, client, "2032-03-02")
    with pytest.raises(CaptureIndexError, match="date order"):
        produce(tmp_path, client, "2032-03-01")

    other = tmp_path / "tampered"
    produce(other, client, "2032-03-01")
    path = other / "capture" / "2032-03-01.json"
    path.write_bytes(path.read_bytes().replace(b'"A"', b'"Z"'))
    with pytest.raises(CaptureIndexError, match="does not match its index line"):
        produce(other, client, "2032-03-02")

    doubled = tmp_path / "doubled"
    produce(doubled, client, "2032-03-01")
    index = doubled / "capture" / "index.jsonl"
    index.write_text(index.read_text() * 2)
    with pytest.raises(CaptureIndexError, match="more than one line"):
        produce(doubled, client, "2032-03-02")


def test_a_query_that_compiles_to_another_statement_is_refused(tmp_path):
    from sigmarail.v3_session_capture import CaptureIndexError

    client = _Warehouse(FAKE_ROWS)
    produce(tmp_path, client, "2032-03-01")
    changed = market_document()
    changed["universe"]["query"]["where"]["type"] = "gt"  # another statement, the same rows here
    with pytest.raises(CaptureIndexError, match="captured under"):
        produce(tmp_path, client, "2032-03-02", document=changed)
    assert len(index_lines(tmp_path)) == 1


# --- the initial capture -----------------------------------------------------------------------

def test_the_initial_capture_has_the_fields_and_no_dates_under_the_query_hash():
    from sigmarail.v3_capture import build_capture, initial_capture
    from sigmarail_lab.v3.runtime import Capture

    first = initial_capture(market_document(), {}, cost_fields=COSTS)
    assert first == {
        "kind": "sigmarail.universe_capture", "version": 2, "fields": ["ticker", "closeunadj", "adv20_dollar"],
        "members": {}, "others": {}, "market": {}, "cost_fields": COSTS, "cost_rows": {}, "classification": {},
        "query_sql_hash": first["query_sql_hash"]}
    backtest = build_capture(market_document(), {}, start="2032-03-02", end="2032-03-04",
                             client=_Warehouse(FAKE_ROWS), cost_fields=COSTS)
    assert first["query_sql_hash"] == backtest["query_sql_hash"]
    assert Capture.from_json(first).market == {}
    plain = initial_capture(liquidity_document(), {})
    assert "market" not in plain and "cost_rows" not in plain
