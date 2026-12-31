"""runFacts: one reader of a version 3 run's session record (ADR 0061 rule 4, ADR 0064)."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from sigmarail.artifact_codec import encode
from sigmarail.features.run_facts import get_run_facts
from sigmarail_lab.v3.limits import RUN_FACTS_PAGE

RUN_ID = "00000000-0000-0000-0000-000000000329"
DAYS = [(date(2024, 1, 1) + timedelta(days=i)).isoformat() for i in range(300)]
SYMBOLS = ("AAA", "BBB", "CCC")


def _rule(rule_id, status, effects=(), read=None):
    rule = {"id": rule_id, "status": status, "unknown": [], "skipped": None, "effects": list(effects)}
    if read is not None:
        rule["read"] = read
    return rule


def _record(i: int, day: str) -> dict:
    if i == 2:
        return {"session": day, "data_through": DAYS[i - 1], "skipped": f"no captured universe for {DAYS[i - 1]}"}
    return {
        "session": day,
        "data_through": DAYS[i - 1] if i else "2023-12-29",
        "regime": {"score": 3, "on": True, "market_row": True},
        "universe": [{"symbol": s, "rules": [_rule("u1", "matched" if s != "CCC" else "false")],
                      "stopped_by": None, "included": s != "CCC"} for s in SYMBOLS],
        "alpha": [{"symbol": s, "rules": [_rule("a1", "matched" if s == "AAA" else "false",
                                                read={"pos.held": s == "AAA"})], "stopped_by": None}
                  for s in ("AAA", "BBB")],
        "portfolio": [{"symbol": "AAA", "rules": [_rule("p1", "matched")], "stopped_by": None}],
        "allocation": {"limits": {"max_positions": 5},
                       "decisions": [{"symbol": "AAA", "status": "kept", "weight": 0.5, "reason": "held"},
                                     {"symbol": "BBB", "status": "skipped", "weight": 0.0, "reason": "room"}],
                       "targets": {"AAA": 0.5, "BBB": 0.0}},
        "risk": [{"symbol": "AAA", "rules": [_rule("r1", "matched", read={"pos.gain_pct": 0.1}) | {"pass": 1}],
                  "stopped_by": None}],
        "execution": [{"symbol": "AAA", "rules": [_rule("x1", "matched")], "stopped_by": "x1", "quantity": 10}],
        "orders": [{"symbol": "AAA", "quantity": 10, "order_type": "moo"}],
        "stops": [{"symbol": "AAA", "stop": 9.5, "rule": "r1"}, {"symbol": "BBB", "stop": None, "rule": None}],
        "state": {"cash": 50.0, "equity": 100.0, "peak_equity": 110.0, "drawdown": 0.0909, "paused_until": None,
                  "positions": {"AAA": 5}, "entry_setups": {"AAA": "a1"}},
    }


RECORD = {
    "kind": "sigmarail.v3.sessions", "version": 0,
    "run_package": {"package": "sha256:p"},
    "run_spec": {"benchmark": "SPY", "start": DAYS[0], "end": DAYS[-1]},
    "decisions": [{"session": d, "data_through": DAYS[i - 1] if i else "2023-12-29", "skipped": False}
                  for i, d in enumerate(DAYS)],
    "slot_records": [_record(i, d) for i, d in enumerate(DAYS)],
    "sessions": [{"session": d, "cash": 40.0, "equity": 100.0, "total_fees": 1.0,
                  "positions": {"AAA": {"quantity": 5, "close": 12.0}, "BBB": {"quantity": 1, "close": 3.0}},
                  "orders": []} for d in DAYS],
    "orders": [{"order_id": i + 1, "symbol": "AAA", "submitted_for": d, "status": "filled", "fill_price": 10.0,
                "events": []} for i, d in enumerate(DAYS)],
    "corporate_actions": [{"session": DAYS[5], "symbol": "AAA", "type": "dividend"}],
    "benchmark": {"symbol": "SPY", "price_basis": "raw", "corporate_actions": [],
                  "closes": [{"session": d, "close": 400.0} for d in DAYS]},
}


class _Rows:
    def __init__(self, rows):
        self.column_names, self.result_rows = ["artifact_json"], rows


class _Client:
    def __init__(self, record=RECORD):
        self.payload = None if record is None else encode(json.dumps(record), inline_bytes=1000)
        self.queries = 0

    def query(self, sql, parameters=None):
        self.queries += 1
        assert "artifact_type = 'v3_sessions'" in sql and parameters == {"run_id": RUN_ID}
        return _Rows([(self.payload,)] if self.payload is not None else [])


def test_a_ten_session_alpha_slice_returns_only_those_sessions():
    facts = get_run_facts(_Client(), RUN_ID, "alpha", from_session=DAYS[10], to_session=DAYS[19])

    assert [r["session"] for r in facts["rows"]] == DAYS[10:20]
    assert (facts["from"], facts["to"], facts["next_cursor"]) == (DAYS[10], DAYS[19], None)
    assert set(facts["rows"][0]) == {"session", "data_through", "skipped", "traces"}
    assert facts["rows"][0]["traces"][0]["rules"][0]["read"] == {"pos.held": True}
    assert facts["sessions_total"] == 300 and facts["source"] == "v3_sessions"


def test_a_long_range_pages_at_260_sessions_with_a_cursor():
    first = get_run_facts(_Client(), RUN_ID, "overview")

    assert RUN_FACTS_PAGE == 260 and len(first["rows"]) == 260
    assert first["next_cursor"] == DAYS[260]
    rest = get_run_facts(_Client(), RUN_ID, "overview", cursor=first["next_cursor"])
    assert [r["session"] for r in rest["rows"]] == DAYS[260:]
    assert rest["next_cursor"] is None


def test_the_overview_counts_each_slot_and_states_evidence():
    evidence = {"status": "exploratory", "sign_off_id": None}
    facts = get_run_facts(_Client(), RUN_ID, "overview", from_session=DAYS[1], to_session=DAYS[5], evidence=evidence)

    row = facts["rows"][0]
    assert row["counts"] == {"universe_rows": 3, "universe_members": 2, "alpha_traced": 2, "alpha_matched": 1,
                             "portfolio_traced": 1, "allocation_decisions": 2, "risk_traced": 1, "risk_matched": 1,
                             "execution_traced": 1, "orders_submitted": 1, "unsized": 0, "side_changed": 0,
                             "stops": 1}
    assert row["account"] == {"cash": 40.0, "equity": 100.0, "exposure": pytest.approx(0.6), "total_fees": 1.0,
                              "positions": 2}
    assert row["decision"]["drawdown"] == 0.0909 and row["allocation_limits"] == {"max_positions": 5}
    assert row["benchmark"]["close"]["close"] == 400.0
    assert facts["rows"][1]["skipped"] == f"no captured universe for {DAYS[1]}"
    assert [a["type"] for a in facts["rows"][4]["corporate_actions"]] == ["dividend"]
    assert facts["evidence"] == evidence
    assert facts["run_package"] == {"package": "sha256:p"} and facts["orders_total"] == 300


def test_slot_views_keep_only_the_requested_tickers():
    portfolio = get_run_facts(_Client(), RUN_ID, "portfolio", from_session=DAYS[3], to_session=DAYS[3],
                              tickers=["bbb"])
    row = portfolio["rows"][0]
    assert portfolio["tickers"] == ["BBB"]
    assert row["traces"] == []
    assert row["allocation"]["decisions"] == [{"symbol": "BBB", "status": "skipped", "weight": 0.0, "reason": "room"}]
    assert row["allocation"]["targets"] == {"BBB": 0.0}

    risk = get_run_facts(_Client(), RUN_ID, "risk", from_session=DAYS[3], to_session=DAYS[3], tickers=["AAA"])
    row = risk["rows"][0]
    assert row["stops"] == [{"symbol": "AAA", "stop": 9.5, "rule": "r1"}]
    assert row["traces"][0]["rules"][0]["pass"] == 1
    assert list(row["positions"]) == ["AAA"]

    execution = get_run_facts(_Client(), RUN_ID, "execution", from_session=DAYS[3], to_session=DAYS[3])
    row = execution["rows"][0]
    assert row["intents"] == [{"symbol": "AAA", "quantity": 10, "order_type": "moo"}]
    assert [o["order_id"] for o in row["orders"]] == [4]

    universe = get_run_facts(_Client(), RUN_ID, "universe", from_session=DAYS[3], to_session=DAYS[3])
    assert [(t["symbol"], t["included"]) for t in universe["rows"][0]["traces"]] == [
        ("AAA", True), ("BBB", True), ("CCC", False)]


@pytest.mark.parametrize("kwargs, message", [
    ({"view": "trades"}, "view must be one of"),
    ({"view": "alpha", "from_session": "2024/01/01"}, "from must be a session date"),
    ({"view": "alpha", "to_session": "2024-13-45"}, "to must be a session date"),
    ({"view": "alpha", "from_session": DAYS[5], "to_session": DAYS[1]}, "from is after to"),
    ({"view": "overview", "tickers": ["AAA"]}, "Tickers can't be used with the overview or series view"),
    ({"view": "alpha", "tickers": ["not a ticker"]}, "tickers must be"),
    ({"view": "alpha", "tickers": [f"T{i}" for i in range(201)]}, "tickers must be"),
])
def test_bad_arguments_are_refused_before_reading(kwargs, message):
    client = _Client()
    facts = get_run_facts(client, RUN_ID, **kwargs)

    assert facts["code"] == "invalid_argument" and facts["error"].startswith(message)
    assert client.queries == 0


def test_an_empty_ticker_list_is_no_filter():
    every = get_run_facts(_Client(), RUN_ID, "alpha", from_session=DAYS[3], to_session=DAYS[3])
    empty = get_run_facts(_Client(), RUN_ID, "alpha", from_session=DAYS[3], to_session=DAYS[3], tickers=[])

    assert empty == every and empty["tickers"] is None


def test_refused_and_unpriced_rows_follow_the_ticker_filter():
    record = json.loads(json.dumps(RECORD))
    day = record["slot_records"][3]
    day["no_price"] = {"holdings": ["AAA", "BBB"], "candidates": ["CCC"]}
    day["unsized"] = [{"symbol": "AAA", "reason": "no price"}, {"symbol": "BBB", "reason": "no price"}]
    day["side_changed"] = [{"symbol": "BBB", "rule": "x1"}]
    client = _Client(record)

    portfolio = get_run_facts(client, RUN_ID, "portfolio", from_session=DAYS[3], to_session=DAYS[3], tickers=["BBB"])
    assert portfolio["rows"][0]["no_price"] == {"holdings": ["BBB"], "candidates": []}
    execution = get_run_facts(client, RUN_ID, "execution", from_session=DAYS[3], to_session=DAYS[3], tickers=["AAA"])
    row = execution["rows"][0]
    assert row["unsized"] == [{"symbol": "AAA", "reason": "no price"}] and row["side_changed"] == []
    overview = get_run_facts(client, RUN_ID, "overview", from_session=DAYS[3], to_session=DAYS[3])
    assert (overview["rows"][0]["counts"]["unsized"], overview["rows"][0]["counts"]["side_changed"]) == (2, 1)
    assert get_run_facts(client, RUN_ID, "portfolio", from_session=DAYS[4], to_session=DAYS[4])["rows"][0]["no_price"] is None


def test_a_run_without_a_session_record_is_not_found():
    assert get_run_facts(_Client(None), RUN_ID, "overview")["code"] == "not_found"


def test_a_skip_without_a_recorded_reason_is_served_as_an_empty_reason():
    """#574: ``skipped`` keeps its shape (a string = skipped, None = not skipped). A skip with no
    recorded reason is ``""``, not the made-up reason "skipped"."""
    from sigmarail.features.run_facts import _skipped

    assert _skipped({"skipped": "no captured universe"}, None) == "no captured universe"
    assert _skipped(None, {"skipped": True, "reason": "no data for the session"}) == "no data for the session"
    assert _skipped(None, {"skipped": True}) == ""
    assert _skipped(None, {"skipped": True, "reason": None}) == ""
    assert _skipped({"skipped": ""}, None) == ""
    assert _skipped({"skipped": None}, {"skipped": False}) is None
    assert _skipped(None, None) is None


def test_the_overview_has_the_hash_of_the_files_a_finished_run_read_and_nothing_for_another_run():
    """ADR 0159: a run that failed, or ran before the hash was recorded, has no such key."""
    finished = get_run_facts(_Client({**RECORD, "capture_index_sha256": "sha256:i"}), RUN_ID, "overview")
    assert finished["capture_index_sha256"] == "sha256:i"
    assert finished["run_package"] == {"package": "sha256:p"}
    assert "capture_index_sha256" not in get_run_facts(_Client(), RUN_ID, "overview")
