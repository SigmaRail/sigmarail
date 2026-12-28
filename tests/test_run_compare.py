"""Two runs compared over the sessions they share (ADR 0147 rules 1 and 9, #1557)."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from sigmarail.artifact_codec import encode
from sigmarail.features.artifact_redaction import SAFE_ERROR
from sigmarail.features.run_compare import compare_runs, unfinished
from sigmarail.features.run_facts import get_run_facts

RUN_A, RUN_B = "00000000-0000-0000-0000-00000000155a", "00000000-0000-0000-0000-00000000155b"
COSTS = {"commission_per_share": 0.005, "commission_minimum": 1.0, "slippage_bps": 5}

SAME_VERSION = "Both runs used the same version of the same strategy."
NOTHING_DIFFERS = ("The runs have the same sessions, costs, benchmark and starting cash. This doesn't check whether "
                   "they read the same market data or ran on the same version of SigmaRail.")
NOT_THE_STRATEGY = "Both runs used one version, so a gap between them doesn't come from a change to the strategy."
MAY_NOT_BE_STRATEGY = ("These differences can change results too, so a gap between the runs may not come from the "
                       "strategy alone.")
SAME_FOUR = "Both runs cover the same 4 sessions, from 2024-01-01 to 2024-01-04."
DRAWDOWN_BASIS = ("Max drawdown here is measured from each session's close, so it can differ slightly from the one in "
                  "a run's report.")
SHARPE = (
    "Each run's Sharpe covers its whole run, including any sessions the other run doesn't have. These runs cover "
    "different sessions, so the difference between their Sharpe ratios isn't like for like.")
LINES_FROM_EQUITY = "Both lines start at 100, from each run's equity just before the first shared session."
LINES_FROM_CASH = "Both lines start at 100, from each run's starting cash."


def _day(number: int) -> str:
    return (date(2024, 1, 1) + timedelta(days=number - 1)).isoformat()


def _record(equity: list, first: int = 1, **spec) -> dict:
    """A record naming one session for each equity, from day ``first``; None names it with no value."""
    days = [_day(first + i) for i in range(len(equity))]
    return {
        "kind": "sigmarail.v3.sessions", "version": 0,
        "run_spec": {"benchmark": "SPY", "cash": 1000.0, "costs": COSTS} | spec,
        "decisions": [{"session": day, "data_through": day, "skipped": False} for day in days],
        "sessions": [{"session": day, "cash": 0.0, "equity": value, "total_fees": 0.0, "positions": {}, "orders": []}
                     for day, value in zip(days, equity) if value is not None],
        "slot_records": [], "orders": [],
    }


FOUR = [990.0, 1100.0, 880.0, 1210.0]


class _Rows:
    def __init__(self, rows):
        self.column_names, self.result_rows = ["artifact_json"], rows


class _Client:
    def __init__(self, records):
        self.payloads = {run: encode(json.dumps(record), inline_bytes=1000)
                         for run, record in records.items() if record is not None}

    def query(self, sql, parameters=None):
        assert "artifact_type = 'v3_sessions'" in sql
        payload = self.payloads.get(parameters["run_id"])
        return _Rows([] if payload is None else [(payload,)])


def _strategy(name):
    return {"kind": "sigmarail.strategy", "version": 3, "name": name}


def _run(run_id, strategy_id="alpha-one", strategy_hash="aa", name="Alpha One", configuration=None):
    return {"run_id": run_id, "strategy_id": strategy_id, "strategy_hash": strategy_hash, "strategy": _strategy(name),
            "configuration": configuration or {}}


def _compare(a, b, run_a=None, run_b=None):
    return compare_runs(_Client({RUN_A: a, RUN_B: b}), [_run(RUN_A, **run_a or {}), _run(RUN_B, **run_b or {})])


def _settings(a, b):
    """The settings sentences of two runs over the same sessions."""
    return _compare(_record(FOUR, **a), _record(FOUR, **b))["differences"][2:]


def _line(result, run):
    return [point["value"] for point in result["shared_sessions"][run]["line"]]


# -- the figures -------------------------------------------------------------------------------


def test_a_run_that_began_earlier_starts_from_its_equity_the_session_before():
    result = _compare(_record(FOUR), _record([1000.0, 950.0, 1045.0], first=2))

    assert result["differences"] == [
        SAME_VERSION,
        "These runs share 3 sessions, from 2024-01-02 to 2024-01-04. The comparison covers only those. "
        "Run A has 4 sessions, from 2024-01-01 to 2024-01-04; run B has 3, from 2024-01-02 to 2024-01-04. "
        "Run A started earlier, so it could already hold positions when the shared sessions began. "
        "Run B started in cash.",
        NOT_THE_STRATEGY,
    ]
    shared = result["shared_sessions"]
    assert (shared["sessions"], shared["from"], shared["to"]) == (3, "2024-01-02", "2024-01-04")
    # Run A from $990: 1,100, 880 and 1,210, so its first point holds the first shared session's gain.
    assert shared["run_a"] == {
        "total_return": 0.222222, "max_drawdown": 0.2, "reason": None,
        "line": [{"session": "2024-01-02", "value": 111.111111}, {"session": "2024-01-03", "value": 88.888889},
                 {"session": "2024-01-04", "value": 122.222222}]}
    # Run B from its $1,000 of cash: 1,000, 950 and 1,045.
    assert (shared["run_b"]["total_return"], shared["run_b"]["max_drawdown"]) == (0.045, 0.05)
    assert _line(result, "run_b") == [100.0, 95.0, 104.5]
    assert shared["delta"] == {"total_return": -0.177222, "max_drawdown": -0.15}
    assert shared["notes"] == {"lines": LINES_FROM_EQUITY, "max_drawdown": DRAWDOWN_BASIS, "sharpe_ratio": SHARPE}
    assert result["reason"] is None


def test_the_run_that_began_earlier_can_be_run_b():
    sessions = _compare(_record([1000.0, 950.0, 1045.0], first=2), _record(FOUR))["differences"][1]

    assert sessions.endswith("Run B started earlier, so it could already hold positions when the shared sessions "
                             "began. Run A started in cash.")


def test_a_fall_before_the_shared_sessions_does_not_count():
    # Run A halves on its first session, then gains 10% twice.
    shared = _compare(_record([500.0, 550.0, 605.0]), _record([1000.0, 1000.0], first=2))["shared_sessions"]

    assert (shared["run_a"]["total_return"], shared["run_a"]["max_drawdown"]) == (0.21, 0.0)


def test_runs_over_the_same_sessions_match_their_own_series_views():
    other = [1010.0, 909.0, 1000.0, 1030.0]
    records = {RUN_A: _record(FOUR), RUN_B: _record(other)}
    result = _compare(records[RUN_A], records[RUN_B])
    shared = result["shared_sessions"]

    assert result["differences"] == [SAME_VERSION, SAME_FOUR, NOTHING_DIFFERS]
    # The reports' own returns: 1,210 and 1,030 from $1,000.
    assert [shared[run]["total_return"] for run in ("run_a", "run_b")] == [0.21, 0.03]
    assert [shared[run]["max_drawdown"] for run in ("run_a", "run_b")] == [0.2, 0.1]
    for run_id, run in ((RUN_A, "run_a"), (RUN_B, "run_b")):
        rows = get_run_facts(_Client(records), run_id, "series")["rows"]
        assert shared[run]["max_drawdown"] == pytest.approx(max(row["strategy_drawdown"] for row in rows), abs=1e-6)
        assert _line(result, run) == pytest.approx([row["strategy_line"] for row in rows], abs=1e-6)
    assert shared["notes"] == {"lines": LINES_FROM_CASH, "max_drawdown": DRAWDOWN_BASIS, "sharpe_ratio": None}


def test_an_unknown_base_leaves_that_run_and_the_differences_unknown():
    # Run A names the session before the shared ones, with no account value. Its $990 before that isn't used.
    result = _compare(_record([990.0, None, 880.0, 1210.0]), _record([950.0, 1045.0], first=3))
    shared = result["shared_sessions"]

    assert shared["run_a"] == {
        "total_return": None, "max_drawdown": None, "line": None,
        "reason": "Run A's equity just before the shared sessions is unknown, so its return, max drawdown and line "
                  "can't be worked out."}
    assert (shared["run_b"]["total_return"], shared["run_b"]["max_drawdown"]) == (0.045, 0.05)
    assert _line(result, "run_b") == [95.0, 104.5]
    assert shared["delta"] == {"total_return": None, "max_drawdown": None}
    assert shared["notes"]["lines"] is None


@pytest.mark.parametrize("cash", [None, 0.0])
def test_starting_cash_that_is_missing_or_zero_is_no_base(cash):
    shared = _compare(_record(FOUR), _record(FOUR, cash=cash))["shared_sessions"]

    assert shared["run_a"]["total_return"] == 0.21
    assert shared["run_b"]["total_return"] is None
    assert shared["run_b"]["reason"].startswith("Run B's equity just before the shared sessions is unknown")


@pytest.mark.parametrize("sessions", [1000, 1001])
def test_over_the_limit_the_figures_stay_and_the_lines_say_why_not(sessions):
    # Up to $1,250, then down to $1,000 on the last session.
    record = _record([1250.0] * (sessions - 1) + [1000.0])
    shared = _compare(record, record)["shared_sessions"]

    assert shared["sessions"] == sessions
    assert (shared["run_a"]["total_return"], shared["run_a"]["max_drawdown"]) == (0.0, 0.2)
    if sessions == 1000:
        assert len(shared["run_a"]["line"]) == len(shared["run_b"]["line"]) == 1000
        assert shared["notes"]["lines"] == LINES_FROM_CASH
    else:
        assert shared["run_a"]["line"] is None and shared["run_b"]["line"] is None
        assert shared["notes"]["lines"] == (
            "These runs share 1,001 sessions. Lines over more than 1,000 sessions can't be drawn yet. "
            "The returns and max drawdowns cover all of them.")


# -- the sessions sentence ---------------------------------------------------------------------


def test_one_shared_session_is_singular():
    result = _compare(_record([1000.0, 1100.0]), _record([1050.0, 1000.0], first=2))

    assert result["differences"][1] == (
        "These runs share 1 session, 2024-01-02. The comparison covers only that one. "
        "Run A has 2 sessions, from 2024-01-01 to 2024-01-02; run B has 2, from 2024-01-02 to 2024-01-03. "
        "Run A started earlier, so it could already hold positions when the shared sessions began. "
        "Run B started in cash.")
    assert result["shared_sessions"]["sessions"] == 1


def test_two_runs_of_the_same_single_session():
    result = _compare(_record([1100.0]), _record([950.0]))
    shared = result["shared_sessions"]

    assert result["differences"] == [
        SAME_VERSION,
        "These runs share 1 session, 2024-01-01. The comparison covers only that one. "
        "Run A has 1 session, 2024-01-01; run B has 1, 2024-01-01.",
        NOTHING_DIFFERS]
    assert (shared["sessions"], shared["from"], shared["to"]) == (1, "2024-01-01", "2024-01-01")
    assert [(shared[run]["total_return"], shared[run]["max_drawdown"]) for run in ("run_a", "run_b")] == [
        (0.1, 0.0), (-0.05, 0.05)]
    assert (_line(result, "run_a"), _line(result, "run_b")) == ([110.0], [95.0])
    assert shared["notes"] == {"lines": LINES_FROM_CASH, "max_drawdown": DRAWDOWN_BASIS, "sharpe_ratio": None}


def test_a_session_both_name_with_a_value_in_only_one_is_left_out_and_counted():
    result = _compare(_record(FOUR), _record([1000.0, None, 950.0, 1045.0]))

    assert result["differences"] == [
        SAME_VERSION,
        SAME_FOUR + " 1 session between those dates doesn't have an account value in both runs, so it is left out of "
                    "the lines and max drawdowns.",
        NOTHING_DIFFERS]
    assert [p["session"] for p in result["shared_sessions"]["run_a"]["line"]] == [_day(1), _day(3), _day(4)]


def test_sessions_only_one_run_names_are_counted_between_the_shared_dates_only():
    a = _record([1000.0] * 6)
    b = _record([1000.0] * 5)
    for name in ("decisions", "sessions"):  # Run B doesn't name the third and fourth sessions.
        b[name] = [item for item in b[name] if item["session"] not in (_day(3), _day(4))]
    result = _compare(a, b)

    assert result["differences"][1] == (
        "These runs share 3 sessions, from 2024-01-01 to 2024-01-05. The comparison covers only those. "
        "Run A has 6 sessions, from 2024-01-01 to 2024-01-06; run B has 3, from 2024-01-01 to 2024-01-05. "
        "2 sessions between those dates don't have an account value in both runs, so they are left out of the lines "
        "and max drawdowns.")
    assert result["shared_sessions"]["notes"]["lines"] == LINES_FROM_EQUITY


# -- the strategy sentence ---------------------------------------------------------------------


@pytest.mark.parametrize("run_a, run_b, sentence", [
    ({}, {"strategy_id": "alpha-two", "name": "Alpha Two"},
     "These runs are of different strategies: Alpha One in run A, Alpha Two in run B."),
    ({}, {"strategy_id": "alpha-two", "name": "Alpha One"}, "These runs are of different strategies."),
    ({}, {"strategy_id": "alpha-two", "name": ""}, "These runs are of different strategies."),
    ({}, {"strategy_hash": "bb"}, "Both runs are of the same strategy, in different versions."),
    ({}, {"strategy_hash": ""}, "Both runs are of the same strategy, but the version wasn't recorded for run B, so "
                                "the versions can't be compared."),
    ({"strategy_hash": ""}, {"strategy_hash": ""},
     "Both runs are of the same strategy, but the version wasn't recorded for either run, so the versions can't be "
     "compared."),
])
def test_each_strategy_sentence_and_what_a_cost_difference_then_means(run_a, run_b, sentence):
    same = _compare(_record(FOUR), _record(FOUR), run_a, run_b)
    differs = _compare(_record(FOUR), _record(FOUR, costs=COSTS | {"slippage_bps": 10}), run_a, run_b)

    assert same["differences"] == [sentence, SAME_FOUR, NOTHING_DIFFERS]
    assert differs["differences"] == [
        sentence, SAME_FOUR, "Slippage differs: 5 bps in run A, 10 bps in run B.", MAY_NOT_BE_STRATEGY]


# -- the settings sentences --------------------------------------------------------------------


def test_several_settings_are_named_in_order():
    a = {"cash": 1000000, "costs": COSTS}
    b = {"cash": 100000.0, "benchmark": "QQQ",
         "costs": {"commission_per_share": 0, "commission_minimum": 0, "slippage_bps": 7.5}}

    assert _settings(a, b) == [
        "Slippage differs: 5 bps in run A, 7.5 bps in run B.",
        "Commission differs: $0.005 a share with a $1.00 minimum per order in run A, $0 in run B.",
        "The benchmark differs: SPY in run A, QQQ in run B.",
        "Starting cash differs: $1,000,000 in run A, $100,000 in run B.",
        NOT_THE_STRATEGY]


def test_a_benchmark_alone_is_named_and_never_offered_as_a_reason():
    assert _settings({}, {"benchmark": "QQQ"}) == ["The benchmark differs: SPY in run A, QQQ in run B."]
    assert _settings({}, {"benchmark": None}) == [
        "Run B didn't record its benchmark, so whether they differ is unknown."]


@pytest.mark.parametrize("a, b, sentence", [
    ({}, {"costs": None}, "Run B didn't record its costs, so whether they differ is unknown."),
    ({"costs": None}, {"costs": None}, "Neither run recorded its costs, so whether they differ is unknown."),
    ({"cash": None}, {}, "Run A didn't record its starting cash, so whether they differ is unknown."),
])
def test_a_setting_not_recorded_is_unknown(a, b, sentence):
    assert _settings(a, b) == [sentence, NOT_THE_STRATEGY]


def _lit(value):
    return {"type": "lit", "value": value}


def _expressions(**terms):
    return {"schema_version": 2, "max_fill_quantity": {"type": "ref", "ns": "fill", "field": "ordered_quantity"},
            "slippage_bps": _lit(5), "commission": _lit(1), "fees": _lit(0)} | terms


def _ref(ns, field):
    return {"type": "ref", "ns": ns, "field": field}


def test_expression_costs_use_their_own_descriptions():
    b = _expressions(slippage_bps=_lit(8), commission=_lit(1.5), fees=_lit(2), max_fill_quantity=_lit(500))

    assert _settings({"costs": _expressions()}, {"costs": _expressions()}) == [NOTHING_DIFFERS]
    assert _settings({"costs": _expressions()}, {"costs": b}) == [
        "Slippage in bps differs. Run A: 5. Run B: 8.",
        "Commission in dollars per order differs. Run A: 1. Run B: 1.5.",
        "Fees in dollars per fill differ. Run A: 0. Run B: 2.",
        "The most shares one fill can take differs. Run A: Shares to fill. Run B: 500.",
        NOT_THE_STRATEGY]


def test_a_cost_formula_names_its_fields_by_title():
    share = {"type": "div", "left": {"type": "mul", "left": _lit(0.01), "right": _ref("row", "adv20_dollar")},
             "right": _ref("fill", "price")}
    b = _expressions(max_fill_quantity={"type": "min", "args": [_ref("fill", "ordered_quantity"), share]})

    assert _settings({"costs": _expressions()}, {"costs": b}) == [
        "The most shares one fill can take differs. Run A: Shares to fill. Run B: the smaller of Shares to fill, "
        "((0.01 × Average daily dollar volume, 20 sessions (USD)) / Price before slippage).",
        NOT_THE_STRATEGY]


@pytest.mark.parametrize("a, b", [
    (_lit(5), {"type": "abs", "arg": _ref("row", "a_field_since_removed")}),
    (_ref("row", "a_field_since_removed"), _lit(5)),
    (_ref("row", "sma50d_trend"), _ref("row", "price_vs_sma50d")),  # two fields with one title
])
def test_formulas_the_words_cannot_tell_apart_point_to_the_reports(a, b):
    assert _settings({"costs": _expressions(slippage_bps=a)}, {"costs": _expressions(slippage_bps=b)}) == [
        "Slippage in bps differs. Read each run's report for its costs.", NOT_THE_STRATEGY]


def test_costs_in_two_forms_are_not_compared():
    assert _settings({}, {"costs": _expressions()}) == [
        "The costs are written in different forms, so whether they are the same is unknown. Read each run's report "
        "for its costs.", NOT_THE_STRATEGY]


# -- when the runs can't be compared -----------------------------------------------------------


def test_no_session_in_common():
    assert _compare(_record([1000.0]), _record([1000.0], first=2, cash=500.0)) == {
        "differences": [SAME_VERSION, "Starting cash differs: $1,000 in run A, $500 in run B."],
        "shared_sessions": None,
        "reason": "These runs have no session in common, so they can't be compared. Pick two runs whose periods "
                  "overlap."}


@pytest.mark.parametrize("a, b, reason", [
    (_record(FOUR), _record([None, None]), "Run B's record holds no account values, so the runs can't be compared "
                                           "session by session. Its report is still available."),
    (_record([None]), _record([None]), "Neither run's record holds account values, so they can't be compared session "
                                       "by session. Their reports are still available."),
])
def test_missing_account_values_are_the_reason(a, b, reason):
    assert _compare(a, b) == {"differences": [SAME_VERSION], "shared_sessions": None, "reason": reason}


NO_RECORD_IN_B = ("Run B has no session record, so the runs can't be compared session by session. Its report is still "
                  "available.")


def test_settings_kept_nowhere_are_unknown_not_the_same():
    # Run A's record states 5 bps; run B has no record and kept no settings.
    assert _compare(_record(FOUR), None) == {
        "differences": [
            SAME_VERSION,
            "Run B didn't record its costs, so whether they differ is unknown.",
            "Run B didn't record its benchmark, so whether they differ is unknown.",
            "Run B didn't record its starting cash, so whether they differ is unknown."],
        "shared_sessions": None, "reason": NO_RECORD_IN_B}
    assert _compare(None, None) == {
        "differences": [
            SAME_VERSION,
            "Neither run recorded its costs, so whether they differ is unknown.",
            "Neither run recorded its benchmark, so whether they differ is unknown.",
            "Neither run recorded its starting cash, so whether they differ is unknown."],
        "shared_sessions": None,
        "reason": "Neither run has a session record, so they can't be compared session by session. Their reports are "
                  "still available."}


@pytest.mark.parametrize("configuration", [
    {"v3_run_spec": {"cash": 500.0, "benchmark": "SPY", "costs": COSTS | {"slippage_bps": 10}}},
    {"evaluation": {"initial-cash": "500", "benchmark": "SPY",
                    "run-costs": json.dumps(COSTS | {"slippage_bps": 10})}},
])
def test_without_a_record_the_settings_the_run_was_submitted_with_are_compared(configuration):
    assert _compare(_record(FOUR), None, run_b={"configuration": configuration}) == {
        "differences": [SAME_VERSION, "Slippage differs: 5 bps in run A, 10 bps in run B.",
                        "Starting cash differs: $1,000 in run A, $500 in run B."],
        "shared_sessions": None, "reason": NO_RECORD_IN_B}


def test_a_comparison_that_cannot_be_read_says_so():
    class Broken:
        def query(self, sql, parameters=None):
            raise RuntimeError("connection refused at 10.0.0.1")

    assert compare_runs(Broken(), [_run(RUN_A), _run(RUN_B)]) == {
        "differences": [], "shared_sessions": None, "reason": f"{SAFE_ERROR}."}


REPORT, NOT_FOUND = {"status": "completed"}, {"error": "run not found: x", "code": "not_found"}


@pytest.mark.parametrize("status, sentence", [
    ("pending", "Run B is waiting to start, so there is nothing to compare yet. Compare the runs again when it has "
                "finished."),
    ("running", "Run B is still running, so there is nothing to compare yet. Compare the runs again when it has "
                "finished."),
    ("done", "Run B has finished, but its results aren't ready yet. Try again in a minute."),
    ("completed", "Run B has finished, but its results aren't ready yet. Try again in a minute."),
    ("cancelled", "Run B was cancelled, so it has no results to compare. Pick a finished run."),
    ("failed", "Run B failed, so it has no results to compare. Pick a finished run. The run stopped with an error, "
               "and no error message was recorded."),
])
def test_each_unfinished_state_has_its_own_sentence(status, sentence):
    states = [{"status": "done", "error_message": ""}, {"status": status, "error_message": ""}]

    assert unfinished(states, [REPORT, NOT_FOUND]) == {
        "differences": [], "shared_sessions": None, "reason": sentence}


def test_two_unfinished_runs_give_run_a_then_run_b_and_a_failed_report_wins_over_the_stored_state():
    states = [{"status": "running", "error_message": ""}, {"status": "done", "error_message": ""}]

    assert unfinished(states, [NOT_FOUND, {"status": "failed"}])["reason"] == (
        "Run A is still running, so there is nothing to compare yet. Compare the runs again when it has finished. "
        "Run B failed, so it has no results to compare. Pick a finished run. The run stopped with an error, and no "
        "error message was recorded.")


def test_a_report_that_cannot_be_read_is_not_called_unfinished():
    states = [{"status": "done", "error_message": ""}] * 2

    assert unfinished(states, [{"error": SAFE_ERROR, "code": "query_failed"}, REPORT])["reason"] == f"{SAFE_ERROR}."
