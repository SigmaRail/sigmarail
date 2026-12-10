"""A long run's session record is stored compressed, indexed by the report and read with runFacts (#187, ADR 0061)."""

from __future__ import annotations

import json
from datetime import date, timedelta

from sigmarail.artifact_codec import encode
from sigmarail.features import backtest_report
from sigmarail.features.backtest_report import get_backtest_order_events, get_backtest_report
from sigmarail.features.run_facts import get_run_facts

RUN_ID = "00000000-0000-0000-0000-000000000187"
DAYS = [(date(2025, 1, 2) + timedelta(days=i)).isoformat() for i in range(100)]
SESSIONS = {
    "kind": "sigmarail.v3.sessions", "version": 0,
    "run_spec": {"benchmark": "SPY", "cash": 100000.0, "start": DAYS[0], "end": DAYS[-1],
                 "costs": {"commission_minimum": 1.0, "commission_per_share": 0.005, "slippage_bps": 0.0}},
    "decisions": [{"session": d, "data_through": d, "skipped": False, "note": "x" * 200} for d in DAYS],
    "slot_records": [{"session": d, "universe": [{"symbol": "AAA", "rules": []}]} for d in DAYS],
    "sessions": [{"session": d, "cash": 100000.0, "equity": 100000.0, "total_fees": 0.0, "positions": {}, "orders": []}
                 for d in DAYS],
    "orders": [{"order_id": 1, "symbol": "AAA", "submitted_for": DAYS[50], "events": []}],
    "corporate_actions": [{"session": DAYS[60], "symbol": "AAA", "type": "dividend", "distribution": 0.1}],
    "benchmark": {"symbol": "SPY", "price_basis": "raw", "corporate_actions": [],
                  "closes": [{"session": d, "close": 500.0 + i} for i, d in enumerate(DAYS)]},
}
ORDER_EVENTS = [{"orderId": 1, "symbolValue": "AAA", "fillQuantity": 10, "fillPrice": 20.0, "orderFeeAmount": 1.0}]


class _Rows:
    def __init__(self, columns, rows):
        self.column_names, self.result_rows = columns, rows


class _Client:
    """One run whose v3_sessions artifact is stored compressed."""

    def __init__(self):
        self.stored = {"v3_sessions": encode(json.dumps(SESSIONS), inline_bytes=1000),
                       "order_events": json.dumps(ORDER_EVENTS)}

    def query(self, sql, parameters=None):
        artifact_type = (parameters or {}).get("artifact_type")
        if "FROM strategy_runs" in sql:
            columns = ["run_id", "period_start", "period_end", "total_return", "start_equity"]
            return _Rows(columns, [(RUN_ID, DAYS[0], DAYS[-1], 0.0, 100000.0)])
        if "length(artifact_json)" in sql:
            return _Rows(["artifact_type", "json_bytes"], [(t, len(j)) for t, j in self.stored.items()])
        if "CAST(artifact_type AS String)" in sql:
            return _Rows(["artifact_type", "artifact_json"], list(self.stored.items()))
        if "artifact_type = 'v3_sessions'" in sql:
            artifact_type = "v3_sessions"
        if "FROM daily_prices" in sql:
            return _Rows(["date", "closeadj"], [])
        payload = self.stored.get(artifact_type)
        return _Rows(["artifact_json"], [(payload,)] if payload is not None else [])


def test_a_large_session_record_reads_back_and_the_report_gives_an_index(monkeypatch):
    monkeypatch.setattr(backtest_report, "REPORT_INLINE_SESSION_BYTES", 10_000)

    report = get_backtest_report(_Client(), RUN_ID)

    index = report["v3_sessions"]
    assert index["inline"] is False
    assert (index["decision_sessions"], index["first_session"], index["last_session"]) == (100, DAYS[0], DAYS[-1])
    assert index["read_with"].startswith("GetSigmaRailRunFacts")
    # The report still uses the whole record: the stated costs come from it.
    assert report["costs"]["stated"] is True


def test_a_small_session_record_stays_inline():
    report = get_backtest_report(_Client(), RUN_ID)

    assert report["v3_sessions"]["kind"] == "sigmarail.v3.sessions"
    assert len(report["v3_sessions"]["decisions"]) == 100


def test_the_compressed_record_is_read_in_windows():
    whole = get_run_facts(_Client(), RUN_ID, "overview")

    assert (whole["sessions_total"], whole["from"], whole["to"], whole["next_cursor"]) == (100, DAYS[0], DAYS[-1], None)
    window = get_run_facts(_Client(), RUN_ID, "overview", from_session=DAYS[50], to_session=DAYS[60])
    assert (window["from"], window["to"], len(window["rows"])) == (DAYS[50], DAYS[60], 11)
    assert window["rows"][0]["counts"]["orders_submitted"] == 1
    assert [a["type"] for a in window["rows"][10]["corporate_actions"]] == ["dividend"]
    assert window["rows"][3]["benchmark"]["close"]["close"] == 553.0
    execution = get_run_facts(_Client(), RUN_ID, "execution", from_session=DAYS[50], to_session=DAYS[50])
    assert [o["order_id"] for o in execution["rows"][0]["orders"]] == [1]


def test_order_events_are_readable():
    result = get_backtest_order_events(_Client(), RUN_ID)

    assert (result["count"], result["truncated"]) == (1, False)
    assert result["order_events"][0]["fillPrice"] == 20.0


def test_a_run_without_a_session_record_is_not_found():
    client = _Client()
    client.stored.pop("v3_sessions")

    assert get_run_facts(client, RUN_ID, "overview")["code"] == "not_found"


def test_a_record_too_large_for_a_tool_result_gets_the_index_and_the_same_totals(monkeypatch):
    """#873: a short run's 1.6 MB record made the report unreadable to an MCP client. A record
    between the inline limit and 2 MB gets the index form; every other part of the report is
    what it would be with the record inline."""
    record = {**SESSIONS, "decisions": [{**d, "note": "x" * 3000} for d in SESSIONS["decisions"]]}
    size = len(json.dumps(record, separators=(",", ":")))
    assert backtest_report.REPORT_INLINE_SESSION_BYTES < size < 2_000_000
    client = _Client()
    client.stored["v3_sessions"] = json.dumps(record)

    report = get_backtest_report(client, RUN_ID)
    monkeypatch.setattr(backtest_report, "REPORT_INLINE_SESSION_BYTES", 2_000_000)
    inline = get_backtest_report(client, RUN_ID)

    index = report["v3_sessions"]
    assert (index["inline"], index["json_bytes"], index["decision_sessions"]) == (False, size, 100)
    assert index["read_with"].startswith("GetSigmaRailRunFacts")
    assert len(json.dumps(report, default=str)) < 100_000
    assert inline["v3_sessions"]["kind"] == "sigmarail.v3.sessions" and "inline" not in inline["v3_sessions"]
    assert {k: v for k, v in report.items() if k != "v3_sessions"} == {k: v for k, v in inline.items() if k != "v3_sessions"}
