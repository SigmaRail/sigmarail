"""A 2-year run holding about 100 symbols a day stores its session record and full report (#206).

Baseline (run 27ef9ae9, top 101 by RS every day, 2025-01-02 to 2026-11-10) wrote a 43.5 MB
session record. Its recorder still applied the 15 MB cap that #187 removed, so the run lost
its report. This test builds a record of that shape and size, synthetic, holding 100
positions every session. The record passes through the recorder's encoding and the stored
form comes back through the report, and a report's memory per record byte is measured (#208).
"""

from __future__ import annotations

import json
import tracemalloc
from datetime import date, timedelta

import pytest

from sigmarail.artifact_codec import MAX_JSON_BYTES, encode, is_compressed
from sigmarail.features.backtest_report import get_backtest_report
from sigmarail.features.run_facts import get_run_facts
from sigmarail_lab.v3.limits import (
    REPORT_MEMORY_BUDGET_BYTES,
    REPORT_MEMORY_PER_RECORD_BYTE,
    SESSION_RECORD_MAX_JSON_BYTES,
)

RUN_ID = "00000000-0000-0000-0000-000000000206"
SYMBOLS = [f"S{i:03d}" for i in range(101)]
HELD = SYMBOLS[:100]


def _weekdays(start: date, count: int) -> list[str]:
    days, day = [], start
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day.isoformat())
        day += timedelta(days=1)
    return days


DAYS = _weekdays(date(2025, 1, 2), 466)  # two years of sessions, as in Baseline


def _rule(rule_id, status, effects=()):
    return {"effects": list(effects), "id": rule_id, "skipped": None, "status": status, "unknown": []}


def _slot_record(i: int, days: list[str]) -> dict:
    """One decision's slot record, shaped like Baseline's (about 100 KB)."""
    universe = [{"included": True, "rules": [_rule("u1", "matched", [{"kind": "include", "symbol": s}])],
                 "stopped_by": None, "symbol": s} for s in SYMBOLS]
    alpha = [{"rules": [_rule("a1", "matched", [{"confidence": 0.6037593984962406, "direction": "up",
                                                 "kind": "insight", "period_days": 5.0, "setup": "a1",
                                                 "symbol": s, "weight": None}])],
              "stopped_by": "a1", "symbol": s} for s in SYMBOLS]
    portfolio = [{"rules": [_rule("p1", "false"),
                            _rule("p2", "matched", [{"kind": "target_weight", "symbol": s, "weight": 0.0095}])],
                  "stopped_by": None, "symbol": s} for s in SYMBOLS]
    day = days[i]
    risk = [{"rules": [_rule("r0", "false"), _rule("r1", "false"), _rule("r2", "false")],
             "stopped_by": None, "symbol": s} for s in HELD]
    return {
        "session": day, "data_through": days[i - 1] if i else day,
        "universe": universe, "alpha": alpha, "portfolio": portfolio, "risk": risk,
        "allocation": {"limits": {"max_positions": 100, "max_weight": 0.0095},
                       "decisions": [{"symbol": s, "status": "kept", "weight": 0.0095,
                                      "reason": "held; no rule changed it"} for s in HELD],
                       "targets": {s: 0.0095 for s in HELD}},
        "execution": [], "orders": [],
        "state": {"cash": 5000.0, "equity": 100000.0, "positions": {s: 10 for s in HELD}},
    }


def _record(days: list[str] = DAYS) -> dict:
    orders = [{"order_id": n + 1, "symbol": s, "quantity": 10, "order_type": "moo", "tag": "v3:p2",
               "setup": "a1", "submitted_for": days[0], "status": "filled", "fill_price": 95.0,
               "fill_quantity": 10, "fees": 1.0,
               "events": [{"time": f"{days[1]}T09:30:00", "processed_at": f"{days[1]}T16:00:00",
                           "status": "filled", "fill_price": 95.0, "fill_quantity": 10, "fee": 1.0,
                           "message": ""}]}
              for n, s in enumerate(HELD)]
    sessions = [{"session": d, "cash": 5000.0, "equity": 100000.0 + i, "total_fees": 100.0,
                 "positions": {s: {"quantity": 10, "average_price": 95.0, "close": 95.0 + i * 0.01,
                                   "volume": 1e6, "close_session": d, "value": 950.0 + i * 0.1} for s in HELD},
                 "orders": []}
                for i, d in enumerate(days)]
    return {
        "kind": "sigmarail.v3.sessions", "version": 0, "run_package": {"package": "sha256:synthetic"},
        "run_spec": {"benchmark": "SPY", "cash": 100000.0, "start": days[0], "end": days[-1],
                     "costs": {"commission_minimum": 1.0, "commission_per_share": 0.005, "slippage_bps": 10.0}},
        "decision_minutes_before_open": 30,
        "decisions": [{"session": d, "data_through": days[i - 1] if i else d, "skipped": False,
                       "cash": 5000.0, "equity": 100000.0, "positions": {s: 10 for s in HELD},
                       "open_orders": [], "intents": [], "order_ids": []} for i, d in enumerate(days)],
        "slot_records": [_slot_record(i, days) for i in range(len(days))],
        "sessions": sessions,
        "orders": orders,
        "corporate_actions": [],
        "benchmark": {"symbol": "SPY", "price_basis": "raw", "corporate_actions": [],
                      "closes": [{"session": d, "close": 590.0 + i * 0.2} for i, d in enumerate(days)]},
    }


class _Rows:
    def __init__(self, columns, rows):
        self.column_names, self.result_rows = columns, rows


class _Client:
    """One run whose v3_sessions artifact is stored as the recorder stores it."""

    def __init__(self, stored: str, days: list[str] = DAYS):
        self.stored = {"v3_sessions": stored, "order_events": "[]"}
        self.days = days

    def query(self, sql, parameters=None):
        artifact_type = (parameters or {}).get("artifact_type")
        if "FROM strategy_runs" in sql:
            columns = ["run_id", "period_start", "period_end", "total_return", "start_equity"]
            return _Rows(columns, [(RUN_ID, self.days[0], self.days[-1], 0.0, 100000.0)])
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


@pytest.fixture(scope="module")
def stored():
    text = json.dumps(_record(), separators=(",", ":"))
    return text, encode(text)  # what insert_strategy_run.py stores


def test_a_baseline_sized_record_is_stored_compressed(stored):
    text, encoded = stored

    assert len(text) > 45_000_000  # larger than Baseline's 43.5 MB
    assert is_compressed(encoded)
    assert len(encoded) < 15_000_000  # even the old cap would have held it
    assert MAX_JSON_BYTES == SESSION_RECORD_MAX_JSON_BYTES > 3 * len(text)  # room to grow


def test_its_report_is_complete_and_states_the_largest_supported_record(stored):
    report = get_backtest_report(_Client(stored[1]), RUN_ID)

    index = report["v3_sessions"]
    assert index["inline"] is False
    assert index["json_bytes"] > 45_000_000
    assert index["limit_json_bytes"] == SESSION_RECORD_MAX_JSON_BYTES == 200_000_000
    assert index["limit_stored_bytes"] == 200_000_000
    assert (index["decision_sessions"], index["first_session"], index["last_session"]) == (466, DAYS[0], DAYS[-1])
    assert report["costs"]["stated"] is True
    assert report["metric_metadata"]["benchmark"]["status"] == "available"  # captured with the run
    assert report["data_quality"]["price_gaps"]["unsized_orders"] == 0
    assert report["trades_by_setup"] is not None
    assert len(json.dumps(report, default=str)) < 2_000_000


def test_its_session_record_reads_in_pages(stored):
    page = get_run_facts(_Client(stored[1]), RUN_ID, "risk", from_session=DAYS[100])

    assert (page["from"], page["to"], page["next_cursor"]) == (DAYS[100], DAYS[359], DAYS[360])
    assert len(page["rows"]) == 260
    assert len(page["rows"][0]["positions"]) == 100
    rest = get_run_facts(_Client(stored[1]), RUN_ID, "risk", from_session=DAYS[100], cursor=page["next_cursor"])
    assert (rest["from"], rest["to"], rest["next_cursor"]) == (DAYS[360], DAYS[-1], None)


def test_a_report_takes_at_most_the_stated_memory_per_record_byte():
    """The supported record size rests on this bound (``sigmarail_lab.v3.limits``, #208).

    A report decodes the whole record; its peak memory grows linearly with the record (about
    9.5 bytes per byte from 6 to 23 MB). A 30-session record keeps the measurement quick.
    """
    days = DAYS[:30]
    text = json.dumps(_record(days), separators=(",", ":"))
    client = _Client(encode(text), days)
    already_tracing = tracemalloc.is_tracing()
    if already_tracing:
        tracemalloc.reset_peak()
    else:
        tracemalloc.start()
    try:
        baseline, _ = tracemalloc.get_traced_memory()
        report = get_backtest_report(client, RUN_ID)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        if not already_tracing:
            tracemalloc.stop()

    assert report["v3_sessions"]["decision_sessions"] == 30
    assert (peak - baseline) / len(text) <= REPORT_MEMORY_PER_RECORD_BYTE
    assert SESSION_RECORD_MAX_JSON_BYTES * REPORT_MEMORY_PER_RECORD_BYTE <= REPORT_MEMORY_BUDGET_BYTES
