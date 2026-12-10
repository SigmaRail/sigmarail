"""ADR 0091 (open risk, recent returns, losing streak) and ADR 0092 (trims and entry sizes).

Synthetic runs: the runtime is driven with hand-built decision contexts, as LEAN would build
them, and the facts are read where rules read them, the book's namespaces.
"""

import json
from datetime import date
from pathlib import Path

import pytest

from sigmarail_lab.v3.decision import Bar, DecisionContext, Fill, Position as BrokerPosition
from sigmarail_lab.v3.runtime import Capture, StrategyRuntime
from sigmarail_lab.v3.state import Position, StateBook
from sigmarail_lab.v3.state_store import book_from_json, book_to_json

ROOT = Path(__file__).resolve().parents[1]
SPY_DOC = json.loads((ROOT / "packages/sigmarail-spec/examples/v3/spy-buy-and-hold.json").read_text())


def _quiet_doc():
    """A document whose rules never order, so only the broker's facts move the book."""
    doc = json.loads(json.dumps(SPY_DOC))
    for rule in doc["portfolio"]["rules"]:
        rule["when"] = {"type": "lit", "value": False}
    return doc


class Run:
    """Decide one session after another from what the test says the broker holds."""

    def __init__(self, days, symbols=("SPY",)):
        capture = Capture.from_json({
            "kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker"],
            "members": {d.isoformat(): [{"ticker": s} for s in symbols] for d in days},
        })
        self.rt = StrategyRuntime(_quiet_doc(), {}, capture, initial_cash=100_000.0)

    def decide(self, session, through, *, cash=100_000.0, held=None, closes=None, fills=(), splits=None):
        held = held or {}
        closes = closes or {}
        ctx = DecisionContext(
            session=session, data_through=through, strategy=SPY_DOC, params={"target": 0.95},
            cash=cash, equity=cash + sum(q * closes.get(s, a) for s, (q, a) in held.items()),
            bars={s: Bar(through, c, c, c, c, 1e6) for s, c in closes.items()},
            positions={s: BrokerPosition(s, q, a) for s, (q, a) in held.items()},
            open_orders=(), last_orders={}, splits=splits or {},
            fills=tuple(Fill(order_id=i + 1, symbol=s, quantity=q, price=p, fee=f, session=through)
                        for i, (s, q, p, f) in enumerate(fills)))
        self.rt.decide(ctx)
        return self

    def read(self, ns, field, symbol="SPY"):
        return self.rt.book.namespaces(symbol, max_positions=None)[(ns, field)]


# Weeks of December 2024: Mon 2, ..., Fri 6; Mon 9, ...
D = {n: date(2024, 12, n) for n in range(2, 32)}


# ----- ADR 0091 rule 1: open risk ------------------------------------------------------

def _book_with(positions):
    book = StateBook(cash=10_000.0)
    book.begin_session(date(2025, 1, 2))
    for symbol, (qty, price, stop) in positions.items():
        book.fill(symbol, qty, price)
        book.mark(symbol, price)
        if stop is not None:
            book.set_stop(symbol, stop)
    return book


def test_pos_open_risk_is_entry_less_stop_times_shares_over_equity():
    book = _book_with({"AAA": (100, 50.0, 45.0), "BBB": (50, 20.0, 21.0)})
    equity = book.equity()
    risk = lambda s: book.namespaces(s, max_positions=None)[("pos", "open_risk")]
    assert risk("AAA") == pytest.approx(5.0 * 100 / equity)
    assert risk("BBB") == 0.0  # a stop above the average entry frees the risk
    book.set_stop("AAA", 50.0)
    assert risk("AAA") == 0.0  # breakeven
    assert _book_with({"AAA": (100, 50.0, None)}).namespaces("AAA", max_positions=None)[("pos", "open_risk")] is None
    assert risk("CCC") is None  # no position


def test_acct_open_risk_sums_positions_and_fails_closed_on_an_unknown():
    book = _book_with({"AAA": (100, 50.0, 45.0), "BBB": (50, 20.0, 18.0)})
    equity = book.equity()
    assert book.namespaces("AAA", max_positions=None)[("acct", "open_risk")] == pytest.approx((500.0 + 100.0) / equity)
    book.fill("CCC", 10, 10.0)  # no stop: its risk is unknown, so the total is too
    assert book.namespaces("AAA", max_positions=None)[("acct", "open_risk")] is None
    assert StateBook(cash=1.0).namespaces("AAA", max_positions=None)[("acct", "open_risk")] == 0.0


# ----- ADR 0091 rule 2: the account's recent return -------------------------------------

def test_acct_last_session_return_is_against_the_previous_decision():
    run = Run([D[2], D[3], D[4]]).decide(D[3], D[2], cash=100_000.0)
    assert run.read("acct", "last_session_return") is None  # the run's first decision
    run.decide(D[4], D[3], cash=101_000.0)
    assert run.read("acct", "last_session_return") == pytest.approx(0.01)
    run.decide(D[5], D[4], cash=99_990.0)
    assert run.read("acct", "last_session_return") == pytest.approx(99_990.0 / 101_000.0 - 1)


def test_acct_week_return_restarts_each_calendar_week():
    days = [D[3], D[4], D[5], D[6], D[9], D[10], D[11]]
    run = Run(days).decide(D[4], D[3], cash=100_000.0)
    assert run.read("acct", "week_return") is None  # the run's first week
    run.decide(D[5], D[4], cash=99_000.0).decide(D[6], D[5], cash=98_000.0)
    assert run.read("acct", "week_return") is None
    run.decide(D[9], D[6], cash=97_000.0)  # Monday: the week's first decision, data Friday
    assert run.read("acct", "week_return") == 0.0
    run.decide(D[10], D[9], cash=95_060.0)
    assert run.read("acct", "week_return") == pytest.approx(95_060.0 / 97_000.0 - 1)
    run.decide(D[11], D[10], cash=98_970.0)
    assert run.read("acct", "week_return") == pytest.approx(98_970.0 / 97_000.0 - 1)


def test_acct_week_return_after_a_holiday_monday_is_zero_on_tuesday():
    # 2025-01-20 is a market holiday (Martin Luther King Jr. Day).
    thu, fri, tue, wed = date(2025, 1, 16), date(2025, 1, 17), date(2025, 1, 21), date(2025, 1, 22)
    run = Run([date(2025, 1, 15), thu, fri, tue]).decide(thu, date(2025, 1, 15), cash=100_000.0)
    run.decide(fri, thu, cash=100_500.0)
    run.decide(tue, fri, cash=102_000.0)  # data Friday: the week's first decision
    assert run.read("acct", "week_return") == 0.0
    run.decide(wed, tue, cash=100_980.0)
    assert run.read("acct", "week_return") == pytest.approx(100_980.0 / 102_000.0 - 1)


# ----- ADR 0091 rule 3: closed trades and the losing streak -----------------------------

def test_sym_last_trade_return_is_the_closed_trade_net_of_fees_over_its_buys():
    run = Run([D[2], D[3], D[4], D[5], D[6]], symbols=("SPY",))
    run.decide(D[3], D[2])
    assert run.read("sym", "last_trade_return") is None  # nothing closed yet
    run.decide(D[4], D[3], held={"SPY": (10, 100.0)}, closes={"SPY": 101.0}, fills=[("SPY", 10, 100.0, 1.0)])
    run.decide(D[5], D[4], held={"SPY": (15, 102.0)}, closes={"SPY": 104.0}, fills=[("SPY", 5, 106.0, 1.0)])
    assert run.read("sym", "last_trade_return") is None  # the trade is still open
    # A trim, then the close: the trade runs flat to flat.
    run.decide(D[6], D[5], closes={"SPY": 108.0},
               fills=[("SPY", -5, 108.0, 1.0), ("SPY", -10, 99.0, 1.0)])
    buys, sales, fees = 10 * 100.0 + 5 * 106.0, 5 * 108.0 + 10 * 99.0, 4.0
    assert run.read("sym", "last_trade_return") == pytest.approx((sales - buys - fees) / buys)
    assert run.read("acct", "loss_streak") == 1


def test_acct_loss_streak_counts_losses_in_a_row_and_a_win_resets_it():
    days = [D[n] for n in (2, 3, 4, 5, 6, 9)]
    run = Run(days, symbols=("AAA", "BBB"))
    run.decide(D[3], D[2])
    assert run.read("acct", "loss_streak") == 0
    # A trade that breaks even before fees is a loss after them.
    run.decide(D[4], D[3], fills=[("AAA", 10, 50.0, 0.5), ("AAA", -10, 50.0, 0.5)])
    assert run.read("acct", "loss_streak") == 1
    run.decide(D[5], D[4], fills=[("BBB", 10, 50.0, 0.0), ("BBB", -10, 45.0, 0.0)])
    assert run.read("acct", "loss_streak") == 2
    run.decide(D[6], D[5], fills=[("AAA", 10, 50.0, 0.0), ("AAA", -10, 55.0, 0.0)])
    assert run.read("acct", "loss_streak") == 0


def test_trades_closed_in_one_session_count_in_symbol_order():
    lost_aaa_won_bbb = [("BBB", 10, 50.0, 0.0), ("BBB", -10, 60.0, 0.0),
                        ("AAA", 10, 50.0, 0.0), ("AAA", -10, 40.0, 0.0)]
    run = Run([D[2], D[3]], symbols=("AAA", "BBB")).decide(D[3], D[2], fills=lost_aaa_won_bbb)
    assert run.read("acct", "loss_streak") == 0  # AAA's loss, then BBB's win
    won_aaa_lost_bbb = [("AAA", 10, 50.0, 0.0), ("AAA", -10, 60.0, 0.0),
                        ("BBB", 10, 50.0, 0.0), ("BBB", -10, 40.0, 0.0)]
    run = Run([D[2], D[3]], symbols=("AAA", "BBB")).decide(D[3], D[2], fills=won_aaa_lost_bbb)
    assert run.read("acct", "loss_streak") == 1


def test_a_trade_the_fills_do_not_explain_has_an_unknown_result():
    # Facts, not defaults: shares with no reported fill (a restart, or a broker that reports
    # none) get no stand-in price. The result is unknown and the record says why.
    run = Run([D[2], D[3], D[4]])
    run.decide(D[3], D[2], held={"SPY": (10, 100.0)}, closes={"SPY": 100.0})
    run.decide(D[4], D[3], closes={"SPY": 90.0})
    assert run.read("sym", "last_trade_return") is None
    assert run.read("acct", "loss_streak") is None
    assert run.rt.records[-1]["closed_trades"] == [{
        "symbol": "SPY", "session": "2024-12-03", "pnl": None, "return": None,
        "unknown": "10 shares were sold with no fill reported, so the trade's P&L is unknown"}]


def test_an_unknown_result_makes_the_streak_unknown_until_a_known_gain():
    # Fails closed: after an unknown result a count of losses could be too low, and a known
    # loss can't count from an unknown. A known trade that breaks even or gains resets it.
    days = [D[n] for n in (2, 3, 4, 5, 6, 9, 10)]
    run = Run(days, symbols=("AAA", "BBB"))
    run.decide(D[3], D[2], fills=[("AAA", 10, 50.0, 0.0), ("AAA", -10, 45.0, 0.0)])
    assert run.read("acct", "loss_streak") == 1
    assert run.rt.records[-1]["closed_trades"] == [
        {"symbol": "AAA", "session": "2024-12-02", "pnl": -50.0, "return": -0.1}]
    # BBB's buy filled with a fill reported, its sale without one: the trade's result is unknown.
    run.decide(D[4], D[3], held={"BBB": (10, 50.0)}, closes={"BBB": 50.0}, fills=[("BBB", 10, 50.0, 0.0)])
    run.decide(D[5], D[4], closes={"BBB": 60.0})
    assert run.read("acct", "loss_streak") is None
    assert run.rt.records[-1]["closed_trades"][0]["unknown"].startswith("10 shares were sold with no fill reported")
    run.decide(D[6], D[5], fills=[("AAA", 10, 50.0, 0.0), ("AAA", -10, 40.0, 0.0)])
    assert run.read("acct", "loss_streak") is None  # a known loss after an unknown
    run.decide(D[9], D[6], fills=[("AAA", 10, 50.0, 0.0), ("AAA", -10, 50.0, 0.0)])
    assert run.read("acct", "loss_streak") == 0  # broke even: known again
    run.decide(D[10], D[9], fills=[("BBB", 10, 50.0, 0.0), ("BBB", -10, 49.0, 0.0)])
    assert run.read("acct", "loss_streak") == 1


def test_a_position_restored_without_recorded_fills_closes_with_an_unknown_result():
    book = book_from_json({"cash": 0.0, "session": 3, "positions": {"SPY": {
        "quantity": 80, "entry_price": 50.0, "entry_date": "2025-01-02", "entry_session": 1,
        "last_price": 50.0, "highest_price": 50.0, "lowest_price": 50.0}}})
    book.trade_sync("SPY", 80)
    trade = book.trade_fill("SPY", -80, 55.0, 1.0, date(2025, 1, 6))
    assert (trade.pnl, trade.return_) == (None, None)
    assert trade.unknown == "the position was open before its fills were recorded, so the trade's P&L is unknown"
    book.trades_closed([trade])
    assert book.namespaces("SPY", max_positions=None)[("sym", "last_trade_return")] is None
    assert book.namespaces("SPY", max_positions=None)[("acct", "loss_streak")] is None


def test_a_sale_the_fills_do_not_explain_leaves_the_open_trade_unknown():
    # The buy was reported; part of the position went with no fill (the unexplained-sale
    # branch of the reconcile). The rest sold with fills, but the trade's result is unknown.
    run = Run([D[2], D[3], D[4], D[5]])
    run.decide(D[3], D[2], held={"SPY": (100, 50.0)}, closes={"SPY": 50.0}, fills=[("SPY", 100, 50.0, 0.0)])
    run.decide(D[4], D[3], held={"SPY": (60, 50.0)}, closes={"SPY": 52.0})
    assert "closed_trades" not in run.rt.records[-1]
    assert run.rt.book.symbols["SPY"].trade_quantity == 60
    run.decide(D[5], D[4], closes={"SPY": 55.0}, fills=[("SPY", -60, 55.0, 1.0)])
    assert run.rt.records[-1]["closed_trades"] == [{
        "symbol": "SPY", "session": "2024-12-04", "pnl": None, "return": None,
        "unknown": "40 shares were sold with no fill reported, so the trade's P&L is unknown"}]
    assert run.read("sym", "last_trade_return") is None


def test_a_sell_fill_larger_than_the_trade_makes_its_result_unknown():
    run = Run([D[2], D[3], D[4]])
    run.decide(D[3], D[2], held={"SPY": (10, 50.0)}, closes={"SPY": 50.0}, fills=[("SPY", 10, 50.0, 0.0)])
    run.decide(D[4], D[3], closes={"SPY": 51.0}, fills=[("SPY", -15, 51.0, 0.0)])  # no StateError
    assert run.rt.records[-1]["closed_trades"] == [{
        "symbol": "SPY", "session": "2024-12-03", "pnl": None, "return": None,
        "unknown": "a fill sold 15 shares, more than the 10 the trade's fills explain, so the trade's P&L is unknown"}]
    assert (run.read("sym", "last_trade_return"), run.read("acct", "loss_streak")) == (None, None)
    assert run.read("pos", "is_open") is False


def test_sym_last_trade_return_after_an_unknown_trade_is_unknown_until_a_known_one():
    run = Run([D[2], D[3], D[4], D[5], D[6]])
    run.decide(D[3], D[2], fills=[("SPY", 10, 50.0, 0.0), ("SPY", -10, 55.0, 0.0)])
    assert run.read("sym", "last_trade_return") == pytest.approx(0.1)
    run.decide(D[4], D[3], held={"SPY": (10, 50.0)}, closes={"SPY": 50.0})  # bought with no fill reported
    run.decide(D[5], D[4], closes={"SPY": 52.0}, fills=[("SPY", -10, 52.0, 0.0)])
    assert run.read("sym", "last_trade_return") is None  # not the earlier trade's 0.1
    run.decide(D[6], D[5], fills=[("SPY", 10, 50.0, 0.0), ("SPY", -10, 49.0, 0.0)])
    assert run.read("sym", "last_trade_return") == pytest.approx(-0.02)


def test_a_buy_and_sale_between_two_decisions_is_one_closed_trade():
    # Flat at both decisions: the book never holds it, the fills still make it a trade.
    run = Run([D[2], D[3], D[4]])
    run.decide(D[3], D[2])
    run.decide(D[4], D[3], closes={"SPY": 99.0}, fills=[("SPY", 20, 100.0, 1.0), ("SPY", -20, 103.0, 1.0)])
    assert run.rt.records[-1]["closed_trades"] == [
        {"symbol": "SPY", "session": "2024-12-03", "pnl": 58.0, "return": 0.029}]
    assert (run.read("pos", "is_open"), run.read("pos", "trim_count"), run.read("acct", "loss_streak")) == (
        False, None, 0)

# ----- ADR 0092: trims and the size of entries ------------------------------------------

def test_pos_trim_count_counts_decisions_whose_net_change_is_a_sale_that_leaves_shares():
    run = Run([D[n] for n in (2, 3, 4, 5, 6, 9, 10)])
    run.decide(D[3], D[2], held={"SPY": (100, 50.0)}, closes={"SPY": 50.0}, fills=[("SPY", 100, 50.0, 0.0)])
    assert run.read("pos", "trim_count") == 0
    # A sale filled in parts between two decisions is one trim.
    run.decide(D[4], D[3], held={"SPY": (70, 50.0)}, closes={"SPY": 52.0},
               fills=[("SPY", -20, 52.0, 0.0), ("SPY", -10, 52.0, 0.0)])
    assert run.read("pos", "trim_count") == 1
    # An add between two trims doesn't change the count.
    run.decide(D[5], D[4], held={"SPY": (90, 50.5)}, closes={"SPY": 53.0}, fills=[("SPY", 20, 53.0, 0.0)])
    assert run.read("pos", "trim_count") == 1
    # A partial fill of the attached stop: the book sees only the quantity change.
    run.decide(D[6], D[5], held={"SPY": (40, 50.5)}, closes={"SPY": 49.0})
    assert run.read("pos", "trim_count") == 2
    # A close is not a trim, and clears the count.
    run.decide(D[9], D[6], closes={"SPY": 48.0})
    assert run.read("pos", "trim_count") is None
    run.decide(D[10], D[9], held={"SPY": (10, 48.0)}, closes={"SPY": 48.0})
    assert run.read("pos", "trim_count") == 0


def _entries(book, symbol="SPY"):
    values = book.namespaces(symbol, max_positions=None)
    return tuple(values[("pos", f)] for f in ("first_entry_quantity", "last_entry_quantity", "peak_quantity"))


def test_pos_entry_quantities_count_each_entry_order_across_its_fills():
    book = StateBook(cash=100_000.0)
    book.begin_session(date(2025, 1, 2))
    book.order_submitted("SPY", 100)
    book.fill("SPY", 60, 50.0)
    assert _entries(book) == (60, 60, 60)
    book.fill("SPY", 40, 50.0)  # the same order's second fill: still the first entry
    assert _entries(book) == (100, 100, 100)
    book.order_submitted("SPY", 50)
    book.fill("SPY", 50, 52.0)
    assert _entries(book) == (100, 50, 150)
    book.order_submitted("SPY", -60)
    book.fill("SPY", -60, 55.0)  # a trim changes neither entry, and the peak stays
    assert _entries(book) == (100, 50, 150)
    book.order_submitted("SPY", 30)
    book.fill("SPY", 30, 54.0)
    assert _entries(book) == (100, 30, 150)


def test_pos_peak_quantity_is_the_most_shares_held_since_the_position_opened():
    book = StateBook(cash=100_000.0)
    book.begin_session(date(2025, 1, 2))
    book.order_submitted("SPY", 100)
    book.fill("SPY", 100, 50.0)
    book.order_submitted("SPY", -40)
    book.fill("SPY", -40, 50.0)
    book.order_submitted("SPY", 20)
    book.fill("SPY", 20, 50.0)
    assert _entries(book)[2] == 100
    book.order_submitted("SPY", -80)
    book.fill("SPY", -80, 50.0)
    assert _entries(book) == (None, None, None)  # a close clears all four


def test_a_split_multiplies_the_entry_and_peak_quantities():
    book = StateBook(cash=100_000.0)
    book.begin_session(date(2025, 1, 2))
    book.order_submitted("SPY", 100)
    book.fill("SPY", 100, 50.0)
    book.order_submitted("SPY", 30)
    book.fill("SPY", 30, 50.0)
    book.order_submitted("SPY", -50)
    book.fill("SPY", -50, 50.0)
    book.split("SPY", 2.0)
    assert _entries(book) == (200, 60, 260)


def test_an_adopted_position_reads_its_quantity_until_it_adds():
    # ADR 0092 rule 4: no recorded history, as 0044's entry fields read.
    book = book_from_json({"cash": 0.0, "session": 3, "positions": {"SPY": {
        "quantity": 80, "entry_price": 50.0, "entry_date": "2025-01-02", "entry_session": 1,
        "last_price": 50.0, "highest_price": 50.0, "lowest_price": 50.0}}})
    assert _entries(book) == (80, 80, 80)
    assert book.namespaces("SPY", max_positions=None)[("pos", "trim_count")] == 0
    book.begin_session(date(2025, 1, 6))
    book.order_submitted("SPY", 20)
    book.fill("SPY", 20, 51.0)
    assert _entries(book) == (80, 20, 100)


def test_the_new_facts_survive_a_restart():
    run = Run([D[n] for n in (2, 3, 4, 5, 9)])
    run.decide(D[3], D[2], held={"SPY": (100, 50.0)}, closes={"SPY": 50.0}, fills=[("SPY", 100, 50.0, 0.0)])
    run.decide(D[4], D[3], held={"SPY": (60, 50.0)}, closes={"SPY": 51.0}, fills=[("SPY", -40, 51.0, 0.0)],
               cash=102_040.0)
    run.decide(D[5], D[4], held={"SPY": (60, 50.0)}, closes={"SPY": 52.0}, cash=102_040.0)
    restored = book_from_json(json.loads(json.dumps(book_to_json(run.rt.book))))
    assert restored == run.rt.book


# ----- #896 review of baf38ad1: cash in lieu at a split -------------------------------------


@pytest.mark.parametrize("decide, close", [("at_close", 20.0), ("before_open", 10.0)])
def test_cash_in_lieu_is_paid_at_the_price_after_the_split(decide, close):
    """N1: 5 held through a 1-for-2 split pay half a share at 20. Under at_close the data date's
    close is already after the split; under before_open it is before it (ADR 0096 rule 4)."""
    run = Run([D[2], D[3], D[4]])
    run.decide(D[3], D[2], held={"SPY": (5, 10.0)}, closes={"SPY": 10.0}, fills=[("SPY", 5, 10.0, 0.0)])
    # The schedule's split rule (``_split_after_data``), whichever the example document has.
    run.rt._split_after_data = (lambda context, symbol: 1.0) if decide == "at_close" else (
        lambda context, symbol: float(context.splits.get(symbol, 1.0)))
    credits, split = [], run.rt.book.split
    run.rt.book.split = lambda *args: credits.append(split(*args))
    run.decide(D[4], D[3], held={"SPY": (2, 20.0)}, closes={"SPY": close}, splits={"SPY": 0.5})

    assert credits == [10.0]  # half a share at 20


def test_cash_in_lieu_counts_in_the_trades_sales():
    """N2 (ADR 0091 rule 3): buy 5 at 10, a 1-for-2 split pays half a share at 20 in cash,
    then 2 sell at 20. The trade broke even: no false loss."""
    book = StateBook(cash=1000.0)
    book.positions["SPY"] = Position(5, 10.0, date(2025, 6, 4), 1, 10.0, 10.0, 10.0, stop=9.0)
    book.trade_fill("SPY", 5, 10.0, 0.0, date(2025, 6, 4))
    book.last_prices["SPY"] = 10.0
    assert book.split("SPY", 0.5) == 10.0
    trade = book.trade_fill("SPY", -2, 20.0, 0.0, date(2025, 6, 6))

    assert trade.pnl == 0.0 and trade.return_ == 0.0
