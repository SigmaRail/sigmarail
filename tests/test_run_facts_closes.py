"""runFacts' ``series`` and ``trade`` views of a paper deployment, from its record of closes (ADR 0161, #1654)."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from sigmarail.artifact_codec import encode
from sigmarail.features.run_facts import get_paper_run_facts, get_run_facts

RUN = "paper:dep-1"
NO_LINES = "A paper deployment's record doesn't hold the account after each close, so it has no lines."
NO_TRADES = ("A paper deployment's record doesn't hold fills or how a position closed, so its trades can't be "
             "explained. Read the deployment's sessions to see what each one decided.")
NO_AMOUNT = "The return is unknown from the first session whose cash added or taken out isn't recorded."
NO_STARTING_CASH = "The return is unknown, because the deployment's starting cash isn't recorded."
NO_PRICE = "The benchmark line is unknown from the first session whose benchmark price or dividend isn't recorded."
NO_SWITCH = ("The record of a paper deployment's closes doesn't hold the risk switch. Read the deployment's sessions "
             "to see whether it was on.")
NO_ACCOUNT = "The run recorded no account value for this session."


def _days(count):
    return [(date(2027, 1, 11) + timedelta(days=i)).isoformat() for i in range(count)]


def _close(session, equity, *, cash=0.0, price=400.0, dividend=0.0, added=0.0, positions=None, fills=()):
    return {"session": session, "cash": cash, "equity": equity, "total_fees": 0.0, "positions": positions or {},
            "fills": list(fills), "benchmark": {"closeunadj": price, "dividend": dividend}, "net_cash_added": added}


# Starting cash $1,000. The benchmark pays $5 on the third day: 500 / 400, (395 + 5) / 500 and
# 474 / 395 are +25%, -20% and +20%, a line of 100, 125, 100 and 120.
EQUITY, CASH = [990.0, 1100.0, 880.0, 1210.0], [990.0, 550.0, 0.0, 1331.0]
PRICES, DIVIDENDS = [400.0, 500.0, 395.0, 474.0], [0.0, 0.0, 5.0, 0.0]


def _closes():
    return [_close(d, e, cash=c, price=p, dividend=v)
            for d, e, c, p, v in zip(_days(4), EQUITY, CASH, PRICES, DIVIDENDS)]


def _series(closes, starting_cash=1000.0):
    return get_paper_run_facts(None, "series", run_id=RUN, closes=closes, starting_cash=starting_cash,
                               benchmark="SPY")


def _column(facts, name):
    return [row[name] for row in facts["rows"]]


class _Backtest:
    """The warehouse, holding one backtest's session record with the same numbers as ``_closes``."""

    column_names = ["artifact_json"]

    def query(self, sql, parameters=None):
        days = _days(4)
        self.result_rows = [(encode(json.dumps({
            "kind": "sigmarail.v3.sessions", "version": 0, "run_spec": {"benchmark": "SPY", "cash": 1000.0},
            "decisions": [], "slot_records": [], "orders": [],
            "sessions": [{"session": d, "cash": c, "equity": e, "positions": {}, "orders": []}
                         for d, e, c in zip(days, EQUITY, CASH)],
            "benchmark": {"symbol": "SPY", "price_basis": "raw",
                          "closes": [{"session": d, "close": p} for d, p in zip(days, PRICES)],
                          "corporate_actions": [{"session": days[2], "symbol": "SPY", "type": "dividend",
                                                 "distribution": 5.0}]},
        }), inline_bytes=1000),)]
        return self


def test_paper_closes_give_the_rows_a_backtest_gives_for_the_same_numbers():
    paper = _series(_closes())
    backtest = get_run_facts(_Backtest(), "00000000-0000-0000-0000-000000001654", "series")

    assert paper["rows"] == backtest["rows"]
    assert _column(paper, "strategy_line") == pytest.approx([99.0, 110.0, 88.0, 121.0])
    assert _column(paper, "benchmark_line") == pytest.approx([100.0, 125.0, 100.0, 120.0])
    assert _column(paper, "strategy_drawdown") == pytest.approx([0.01, 0.0, 0.2, 0.0])
    assert _column(paper, "exposure") == pytest.approx([0.0, 0.5, 1.0, -0.1])
    assert {k: v for k, v in paper.items() if k not in ("run_id", "source", "rows", "regime")} == {
        k: v for k, v in backtest.items() if k not in ("run_id", "source", "rows", "regime")}
    assert (paper["run_id"], paper["source"]) == (RUN, "paper_sessions")
    assert paper["regime"] == {"reason": NO_SWITCH}


def test_a_session_with_no_close_has_no_row_and_the_next_chains_across_it():
    closes = _closes()
    del closes[1]

    facts = _series(closes)

    assert _column(facts, "session") == ["2027-01-11", "2027-01-13", "2027-01-14"]
    assert _column(facts, "strategy_line") == pytest.approx([99.0, 88.0, 121.0])
    assert _column(facts, "benchmark_line") == pytest.approx([100.0, 100.0, 120.0])  # (395 + 5) / 400, 474 / 395
    assert facts["sessions_total"] == 3


def test_cash_added_is_not_a_gain():
    days = _days(4)
    # +10%, then $500 added and nothing earned, then $160 on $1,600, then $660 taken out and $110 lost on $1,760.
    facts = _series([_close(days[0], 1100.0), _close(days[1], 1600.0, added=500.0), _close(days[2], 1760.0),
                     _close(days[3], 990.0, added=-660.0)])

    # 1.1 x 1 x 1.1, then (990 + 660) / 1760 = 0.9375.
    assert _column(facts, "strategy_line") == pytest.approx([110.0, 110.0, 121.0, 113.4375])
    assert _column(facts, "equity") == [1100.0, 1600.0, 1760.0, 990.0]


def test_cash_added_in_a_session_with_no_account_value_counts_in_the_next():
    days = _days(3)
    facts = _series([_close(days[0], 1000.0), _close(days[1], None, added=500.0), _close(days[2], 1600.0)])

    assert _column(facts, "strategy_line") == pytest.approx([100.0, None, 110.0])  # (1600 - 500) / 1000
    assert facts["rows"][1]["unknown"]["strategy_line"] == NO_ACCOUNT


def test_an_unknown_amount_of_cash_added_makes_the_return_unknown_from_that_session_on():
    closes = _closes()
    closes[2]["net_cash_added"] = None

    facts = _series(closes)

    assert _column(facts, "strategy_line") == pytest.approx([99.0, 110.0, None, None])
    assert _column(facts, "strategy_drawdown") == pytest.approx([0.01, 0.0, None, None])
    assert _column(facts, "equity") == EQUITY
    said = {"strategy_line": NO_AMOUNT, "strategy_drawdown": NO_AMOUNT}
    assert _column(facts, "unknown") == [{}, {}, said, said]


def test_an_unknown_starting_cash_makes_every_return_unknown_and_says_so():
    facts = _series(_closes()[:1], starting_cash=None)

    assert (facts["starting_equity"], _column(facts, "strategy_line")) == (None, [None])
    assert facts["rows"][0]["unknown"]["strategy_line"] == NO_STARTING_CASH


@pytest.mark.parametrize("missing", ["closeunadj", "dividend"])
def test_an_unrecorded_benchmark_price_or_dividend_makes_its_line_unknown_from_there_on(missing):
    closes = _closes()
    closes[2]["benchmark"][missing] = None

    facts = _series(closes)

    assert _column(facts, "benchmark_line") == pytest.approx([100.0, 125.0, None, None])
    said = {"benchmark_line": NO_PRICE, "benchmark_drawdown": NO_PRICE}
    assert _column(facts, "unknown") == [{}, {}, said, said]
    assert facts["benchmark"] == {"ticker": "SPY", "reason": None}


def test_the_first_close_already_has_both_lines():
    facts = _series(_closes()[:1])

    assert (_column(facts, "strategy_line"), _column(facts, "benchmark_line")) == ([99.0], [100.0])


def test_a_deployment_with_no_close_yet_says_it_has_no_lines_and_no_trades():
    series = _series([])
    trade = _trade([], "2027-01-11")

    assert (series["rows"], series["sessions_total"], series["reason"]) == ([], None, NO_LINES)
    assert (trade["rows"], trade["trade"], trade["reason"]) == ([], None, NO_TRADES)


def _trade(closes, entry_session, ticker="AAA"):
    return get_paper_run_facts(None, "trade", tickers=[ticker], run_id=RUN, entry_session=entry_session, closes=closes)


def _fill(quantity, price, ticker="AAA", fee=1.0):
    return {"ticker": ticker, "quantity": quantity, "price": price, "fee": fee}


def _held(quantity):
    return {"AAA": {"quantity": quantity, "average_price": 20.0, "close": 20.0, "value": quantity * 20.0}}


# Ten shares bought, a two-for-one split, half of the twenty sold, then the rest; then a new trade.
TRADED = [
    _close("2027-01-11", 1000.0, positions=_held(10), fills=[_fill(10, 20.0), _fill(3, 50.0, "BBB")]),
    _close("2027-01-12", 1000.0, positions=_held(20)),
    _close("2027-01-13", 1000.0, positions=_held(10), fills=[_fill(-10, 11.0)]),
    _close("2027-01-14", 1000.0, fills=[_fill(-10, 12.0)]),
    _close("2027-01-15", 1000.0, positions=_held(5), fills=[_fill(5, 13.0)]),
]


def test_a_paper_trade_is_explained_from_its_recorded_fills():
    facts = _trade(TRADED, "2027-01-11")

    trade = facts["trade"]
    assert (trade["ticker"], trade["entry_session"], trade["exit_session"], trade["open"]) == (
        "AAA", "2027-01-11", "2027-01-14", False)
    assert (facts["from"], facts["to"], facts["sessions_total"]) == ("2027-01-11", "2027-01-14", 5)
    steps = {row["step"]: row for row in facts["rows"]}
    fills = [fill for order in steps["orders"]["orders"] for fill in order["fills"]]
    assert [(f["time"], f["quantity"], f["price"], f["fee"], f["slippage"], f["slippage_gap"]) for f in fills] == [
        ("2027-01-11", 10, 20.0, 1.0, None, "Not recorded"), ("2027-01-13", -10, 11.0, 1.0, None, "Not recorded"),
        ("2027-01-14", -10, 12.0, 1.0, None, "Not recorded")]
    # The closes hold no decisions, so no step claims that there was no stop or no rule.
    assert (steps["stops"]["changes"], steps["stops"]["gap"], steps["stops"]["text"]) == ([], "Not recorded", None)
    assert (steps["close"]["how"], steps["close"]["gap"]) == (None, "Not recorded")


def test_an_open_paper_trade_says_it_is_still_open():
    facts = _trade(TRADED, "2027-01-15")

    assert (facts["trade"]["open"], facts["rows"][-1]["how"], facts["rows"][-1]["text"]) == (
        True, "open", "The trade is still open.")


def test_a_session_that_opened_no_paper_trade_is_refused():
    assert _trade(TRADED, "2027-01-13") == {
        "error": "This paper deployment opened no trade in AAA on 13 January 2027. Pass the session of the trade's "
                 "first fill as the entry session.", "code": "not_found"}
