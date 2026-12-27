"""runFacts' ``series`` view: a whole run's lines in one read (ADR 0147 rules 2, 4 and 7, #1554)."""

from __future__ import annotations

import copy
import json
from datetime import date, timedelta

import pytest

from sigmarail.artifact_codec import encode
from sigmarail.features.run_facts import get_paper_run_facts, get_run_facts

RUN_ID = "00000000-0000-0000-0000-000000001554"
NOT_SAVED = "The benchmark's prices weren't saved with this run, so it has no benchmark line."
NOT_USABLE = ("The benchmark prices saved with this run are incomplete or can't be used, so it has no "
              "benchmark line.")
NO_EXPOSURE = ("The share of equity invested is unknown for this session, because the run recorded no cash or "
               "no equity above $0.")
NO_ACCOUNT = "The run recorded no account value for this session."
NO_BENCHMARK_VALUE = ("The benchmark line has no value for this session, because no price was saved for it or it is "
                      "outside the period the run recorded accounts for.")
NO_ACCOUNT_VALUES = ("This run's record holds no account values, so its lines can't be drawn. Its report is still "
                     "available.")
TICKERS_REFUSED = ("Tickers can't be used with the overview or series view, because both describe the run as a whole. "
                   "Leave tickers out, or choose the universe, alpha, portfolio, risk or execution view.")
PAPER = "A paper deployment's record doesn't hold the account after each close, so it has no lines."
NO_EQUITY = {"equity": NO_ACCOUNT, "strategy_line": NO_ACCOUNT, "strategy_drawdown": NO_ACCOUNT,
             "exposure": NO_EXPOSURE}
NO_RECORD = "This run has no session record, so its lines can't be drawn. Its report is still available."


def _days(count: int) -> list[str]:
    return [(date(2024, 1, 1) + timedelta(days=i)).isoformat() for i in range(count)]


def _record(equity: list, cash: list, closes: list, actions: list | None = None) -> dict:
    days = _days(len(equity))
    return {
        "kind": "sigmarail.v3.sessions", "version": 0,
        "run_spec": {"benchmark": "SPY", "start": days[0], "end": days[-1], "cash": 1000.0},
        "decisions": [{"session": d, "data_through": d, "skipped": False} for d in days],
        "slot_records": [],
        "sessions": [{"session": d, "cash": c, "equity": e, "total_fees": 0.0, "positions": {}, "orders": []}
                     for d, e, c in zip(days, equity, cash)],
        "orders": [],
        "benchmark": {"symbol": "SPY", "price_basis": "raw", "corporate_actions": actions or [],
                      "closes": [{"session": d, "close": c} for d, c in zip(days, closes)]},
    }


# Starting equity $1,000. The benchmark closes at 400, 500, 395 and 474 and pays $5 on the third day:
# 500 / 400, (395 + 5) / 500 and 474 / 395 are +25%, -20% and +20%, a line of 100, 125, 100 and 120.
RECORD = _record([990.0, 1100.0, 880.0, 1210.0], [990.0, 550.0, 0.0, 1331.0], [400.0, 500.0, 395.0, 474.0],
                 [{"session": "2024-01-03", "symbol": "SPY", "type": "dividend", "distribution": 5.0}])


class _Rows:
    def __init__(self, rows):
        self.column_names, self.result_rows = ["artifact_json"], rows


class _Client:
    def __init__(self, record):
        self.queries = 0
        self.payload = None if record is None else encode(json.dumps(record), inline_bytes=1000)

    def query(self, sql, parameters=None):
        self.queries += 1
        assert "artifact_type = 'v3_sessions'" in sql and parameters == {"run_id": RUN_ID}
        return _Rows([(self.payload,)] if self.payload is not None else [])


def _series(record, **arguments):
    return get_run_facts(_Client(record), RUN_ID, "series", **arguments)


def _column(facts, name):
    return [row[name] for row in facts["rows"]]


def test_each_session_has_equity_both_lines_both_drawdowns_and_exposure():
    facts = _series(RECORD)

    assert set(facts["rows"][0]) == {"session", "equity", "strategy_line", "benchmark_line", "strategy_drawdown",
                                     "benchmark_drawdown", "exposure", "unknown"}
    assert _column(facts, "session") == _days(4)
    assert _column(facts, "equity") == [990.0, 1100.0, 880.0, 1210.0]
    assert _column(facts, "strategy_line") == pytest.approx([99.0, 110.0, 88.0, 121.0])
    assert _column(facts, "benchmark_line") == pytest.approx([100.0, 125.0, 100.0, 120.0])
    # From the starting equity down to the first close, then from the $1,100 high to $880.
    assert _column(facts, "strategy_drawdown") == pytest.approx([0.01, 0.0, 0.2, 0.0])
    assert _column(facts, "benchmark_drawdown") == pytest.approx([0.0, 0.0, 0.2, 0.04])
    # Not capped and not floored: the last session holds more cash than equity (a short position).
    assert _column(facts, "exposure") == pytest.approx([0.0, 0.5, 1.0, -0.1])
    assert _column(facts, "unknown") == [{}, {}, {}, {}]
    assert facts["starting_equity"] == 1000.0
    assert facts["benchmark"] == {"ticker": "SPY", "reason": None}
    assert facts["reason"] is None


@pytest.mark.parametrize("sessions", [466, 1000])
def test_a_long_run_returns_every_session_in_one_read(sessions):
    record = _record([1000.0 + i for i in range(sessions)], [0.0] * sessions, [400.0] * sessions)

    facts = _series(record)

    assert _column(facts, "session") == _days(sessions)
    assert facts["rows"][-1]["equity"] == 999.0 + sessions
    assert (facts["sessions_total"], facts["from"], facts["to"]) == (sessions, "2024-01-01", _days(sessions)[-1])
    assert (facts["next_cursor"], facts["page_limit"]) == (None, None)


def test_the_whole_run_comes_back_whatever_range_is_asked_for():
    facts = _series(RECORD, from_session="2024-01-02", to_session="2024-01-03", cursor="2024-01-03")

    assert (facts["from"], facts["to"], len(facts["rows"])) == ("2024-01-01", "2024-01-04", 4)


@pytest.mark.parametrize("view", ["overview", "series"])
def test_tickers_are_refused_by_both_views_of_the_whole_run(tmp_path, view):
    client = _Client(RECORD)
    refused = {"error": TICKERS_REFUSED, "code": "invalid_argument"}

    assert get_run_facts(client, RUN_ID, view, tickers=["AAA"]) == refused
    assert get_paper_run_facts(tmp_path, view, tickers=["AAA"]) == refused
    assert client.queries == 0


def test_an_empty_ticker_list_is_no_filter():
    assert len(_series(RECORD, tickers=[])["rows"]) == 4  # Studio sends an empty list for no filter


def test_the_record_is_read_once():
    client = _Client(RECORD)

    get_run_facts(client, RUN_ID, "series")

    assert client.queries == 1


def test_a_run_of_more_than_1000_sessions_returns_the_reason_and_no_lines():
    facts = _series(_record([1000.0] * 2769, [0.0] * 2769, [400.0] * 2769))

    assert facts["rows"] == [] and facts["sessions_total"] == 2769
    assert facts["reason"] == ("This run has 2,769 sessions. Lines for runs of more than 1,000 sessions can't be "
                               "drawn yet. Its report is still available.")


def test_a_run_without_a_session_record_says_so_and_returns_no_lines():
    facts = _series(None)

    assert facts["reason"] == NO_RECORD
    assert facts["rows"] == []
    # Unknown, not a run of no sessions.
    assert facts["sessions_total"] is None and facts["starting_equity"] is None
    assert "error" not in facts


@pytest.mark.parametrize("change, sessions", [
    ({"sessions": [], "decisions": []}, 0),
    ({"sessions": []}, 4),  # its decisions still name them
    ({"sessions": [{**session, "equity": None} for session in RECORD["sessions"]]}, 4),
])
def test_a_record_without_any_account_value_says_that_and_not_that_there_is_no_record(change, sessions):
    facts = _series({**RECORD, **change})

    assert (facts["reason"], facts["rows"], facts["sessions_total"]) == (NO_ACCOUNT_VALUES, [], sessions)


@pytest.mark.parametrize("record", [
    {**RECORD, "sessions": []},
    _record([1000.0] * 1001, [0.0] * 1001, [400.0] * 1001),
    RECORD,
])
def test_the_runs_failure_is_returned_with_or_without_lines(record):
    failure = {"session": "2024-01-04", "message": "made-up failure"}

    assert _series({**record, "failure": failure})["failure"] == failure
    assert "failure" not in _series(record)


def test_a_run_without_a_saved_benchmark_returns_the_strategys_line_and_the_reason():
    facts = _series({k: v for k, v in RECORD.items() if k != "benchmark"})

    assert facts["benchmark"]["reason"] == NOT_SAVED
    assert _column(facts, "strategy_line") == pytest.approx([99.0, 110.0, 88.0, 121.0])
    assert _column(facts, "benchmark_line") == _column(facts, "benchmark_drawdown") == [None] * 4
    assert facts["reason"] is None


@pytest.mark.parametrize("closes", [
    [{"session": d, "close": 400.0} for d in _days(4) if d != "2024-01-03"],  # a session is missing
    [{"session": d, "close": 0.0 if d == "2024-01-03" else 400.0} for d in _days(4)],  # an invalid price
])
def test_a_saved_benchmark_that_cant_be_used_says_that_and_not_that_it_wasnt_saved(closes):
    record = copy.deepcopy(RECORD)
    record["benchmark"].update(closes=closes, corporate_actions=[])

    facts = _series(record)

    assert facts["benchmark"] == {"ticker": "SPY", "reason": NOT_USABLE}
    assert _column(facts, "benchmark_line") == [None] * 4
    assert _column(facts, "strategy_line") == pytest.approx([99.0, 110.0, 88.0, 121.0])


def test_a_run_of_one_session_has_too_few_benchmark_prices_for_a_line():
    facts = _series(_record([990.0], [990.0], [400.0]))

    assert facts["benchmark"]["reason"] == NOT_USABLE
    assert _column(facts, "strategy_line") == [99.0]


@pytest.mark.parametrize("change, equity, line, unknown", [
    ({"cash": None}, 1100.0, 110.0, {"exposure": NO_EXPOSURE}),
    ({"equity": 0.0}, 0.0, 0.0, {"exposure": NO_EXPOSURE}),
    ({"equity": None}, None, None, NO_EQUITY),
    ({"cash": float("nan")}, 1100.0, 110.0, {"exposure": NO_EXPOSURE}),
    ({"equity": float("nan")}, None, None, NO_EQUITY),
])
def test_a_value_the_run_did_not_record_is_unknown_and_not_zero(change, equity, line, unknown):
    record = copy.deepcopy(RECORD)
    record["sessions"][1].update(change)

    row = _series(record)["rows"][1]

    assert row["exposure"] is None and row["unknown"] == unknown
    assert row["equity"] == equity
    assert row["strategy_line"] == (None if line is None else pytest.approx(line))
    assert row["benchmark_line"] == pytest.approx(125.0)


def test_a_session_with_no_recorded_account_keeps_its_place_and_the_drawdown_goes_on():
    record = copy.deepcopy(RECORD)
    del record["sessions"][2]  # its decision is still in the record

    facts = _series(record)

    assert _column(facts, "session") == _days(4)
    row = facts["rows"][2]
    assert (row["equity"], row["strategy_line"], row["strategy_drawdown"], row["exposure"]) == (None,) * 4
    assert row["unknown"] == NO_EQUITY
    assert facts["rows"][3]["strategy_line"] == pytest.approx(121.0)


def test_a_session_outside_the_recorded_accounts_says_why_it_has_no_benchmark_value():
    record = copy.deepcopy(RECORD)
    del record["sessions"][3]  # the last session was decided but its account never recorded

    facts = _series(record)

    assert facts["benchmark"] == {"ticker": "SPY", "reason": None}
    assert _column(facts, "benchmark_line") == [*map(pytest.approx, [100.0, 125.0, 100.0]), None]
    assert _column(facts, "benchmark_drawdown") == [*map(pytest.approx, [0.0, 0.0, 0.2]), None]
    assert _column(facts, "unknown") == [{}, {}, {}, {
        **NO_EQUITY, "benchmark_line": NO_BENCHMARK_VALUE, "benchmark_drawdown": NO_BENCHMARK_VALUE}]


def test_without_a_starting_equity_the_strategy_has_no_line_but_keeps_its_equity():
    record = copy.deepcopy(RECORD)
    del record["run_spec"]["cash"]

    facts = _series(record)

    assert facts["starting_equity"] is None
    assert _column(facts, "strategy_line") == _column(facts, "strategy_drawdown") == [None] * 4
    assert _column(facts, "equity") == [990.0, 1100.0, 880.0, 1210.0]


def test_a_paper_deployment_has_no_lines_and_says_why(tmp_path):
    facts = get_paper_run_facts(tmp_path, "series", run_id="paper:1")

    assert facts["reason"] == PAPER
    assert (facts["rows"], facts["run_id"], facts["source"]) == ([], "paper:1", "paper_sessions")
    assert "error" not in facts
