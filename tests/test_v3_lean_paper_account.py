"""A paper deployment stopped and started again continues from its saved account (ADR 0150 rule 4, #1580).

The world is the paper clock's (``tests.test_v3_lean_paper_clock``), with an account that moves as
LEAN's does: a buy takes settled cash, and a cash account's sale is unsettled. A restart is a new
algorithm and a new, empty broker that gets only what the runner gives LEAN: the saved file's cash
and holdings. Wednesday is 2025-06-04.
"""

from __future__ import annotations

import json
import types
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from sigmarail_lab.v3 import account_file, durable_files, morning_splits, paper_account, paper_clock
from sigmarail_lab.v3.decision import OrderIntent
from tests.test_v3_lean_harness_unpriced import harness  # noqa: F401
from tests.test_v3_lean_minute_fills import _stubs
from tests.test_v3_lean_paper_clock import WED, World, _expired, _limit_of_4, _lines

THU, FRI, SAT, MON = (WED + timedelta(days=n) for n in (1, 2, 3, 5))
PACKAGE = "sha256:package"
AMOUNTS = ("cash", "unsettled", "holdings")


class _Cash:
    def __init__(self, amount=0.0):
        self.Amount = amount

    def AddAmount(self, amount):
        self.Amount += amount


class _Runtime:
    """The strategy's state: its stop prices, the once rules that fired, its pending orders and the
    data dates it has counted."""

    def __init__(self, stops):
        self.records = []
        self.capture = types.SimpleNamespace(cost_row=lambda day, ticker: {"avg_vol_20d": 400.0},
                                             classification={})
        self.restore({"stops": stops})

    def snapshot(self, fills=(), splits=None):
        return {"stops": {t: p.stop for t, p in self.book.positions.items()}, "fired": list(self.fired),
                "pending": list(self.pending), "dates": list(self.dates), "splits": splits or {}}

    def restore(self, state):
        self.fired, self.pending, self.dates = (list(state.get(k, ())) for k in ("fired", "pending", "dates"))
        self._held_splits = state.get("splits") or {}
        self.book = types.SimpleNamespace(orders={}, last_prices={}, positions={
            t: types.SimpleNamespace(stop=stop, stop_attached=True) for t, stop in state["stops"].items()})

    def note_skipped_data_date(self, day):
        if day.isoformat() not in self.dates:
            self.dates.append(day.isoformat())


class Paper(World):
    def __init__(self, harness, results, at, *, cash=0.0, stops=None, **held):  # noqa: F811
        saved = account_file.read_account(results, deployment="d1", run_package=PACKAGE)
        if saved is not None:
            held = {h["symbol"]["value"]: h["q"] for h in account_file.lean_holdings(saved)}
            cash = account_file.lean_cash(saved)[0]["Amount"]
        super().__init__(harness, held)
        algorithm = self.algorithm
        algorithm.Portfolio.CashBook = {"USD": _Cash(cash)}
        algorithm.Portfolio.UnsettledCashBook = {"USD": _Cash()}
        algorithm._symbols = dict(self.broker.symbols)
        for symbol in algorithm._symbols.values():
            symbol.ID = f"{symbol.Value} R735QTJ8XC9X"
        for security in algorithm.Securities.values():
            hours = security.Exchange.Hours
            hours.GetPreviousTradingDay = lambda t: self._session(t, -1)
            hours.GetNextTradingDay = lambda t: self._session(t, 1)
        for holding in account_file.lean_holdings(saved) if saved is not None else ():
            algorithm.Securities[self.broker.symbols[holding["symbol"]["value"]]].Price = holding["p"]
        self.at(*at)
        algorithm._package.package_hash = PACKAGE
        algorithm._package.hashes = {"package": PACKAGE}
        algorithm._runtime = _Runtime(dict(stops or {}))
        algorithm._state_key = "sigmarail/v3-state/d1.json"
        algorithm.Log, algorithm._corporate_actions = lambda message: None, []
        algorithm._open_account("d1")
        algorithm._restore_splits()
        algorithm.Portfolio.ApplySplit = self._apply_split
        filled = self.broker.fill
        self.broker.fill = lambda *fill: self._pay(filled, *fill)

    @staticmethod
    def _session(at, step):
        day = at + timedelta(days=step)
        while day.weekday() > 4:
            day += timedelta(days=step)
        return day

    def _pay(self, fill, order_id, quantity, price):
        """LEAN moves the cash before the algorithm hears of the fill."""
        order = self.broker.orders[order_id]
        book = self.algorithm.Portfolio.CashBook if order.quantity > 0 else self.algorithm.Portfolio.UnsettledCashBook
        book["USD"].AddAmount(-quantity * price if order.quantity > 0 else quantity * price)
        fill(order_id, quantity, price)

    def _apply_split(self, split, security, live, mode):
        """LEAN's ``SecurityPortfolioManager.ApplySplit`` (fork b1fb2e251): the shares rounded down, the
        price times the factor, and cash at the new price for the part of a share left over."""
        assert live and mode == "raw" and security is self.algorithm.Securities[split.Symbol]
        ticker = split.Symbol.Value
        whole = self.broker.positions[ticker] / split.SplitFactor
        self.broker.positions[ticker] = int(whole + 1e-9)
        security.Price *= split.SplitFactor
        left = whole - self.broker.positions[ticker]
        self.algorithm.Portfolio.CashBook["USD"].AddAmount(left * security.Price if left > 1e-6 else 0.0)

    def _set_price(self, name, bar):
        self.lean_price[name] = bar
        price = getattr(bar, "Close", None)
        self.algorithm.Securities[name].Price = bar.Value if price is None else price

    def second(self):
        if self.algorithm.Time.second == 0:
            self.algorithm._protection_pass()
        for priced in self.lean_price.values():
            priced.EndTime = getattr(priced, "EndTime", None) or self._on(WED, "00:00")
        super().second()

    def amounts(self):
        books = self.algorithm.Portfolio
        return (books.CashBook["USD"].Amount, books.UnsettledCashBook["USD"].Amount,
                {t: q for t, q in self.broker.positions.items() if q})

    def waiting(self):
        """What works at the broker: (kind, ticker, shares, the order's session)."""
        return sorted((o.kind, o.ticker, o.quantity, self.algorithm._orders[i]["submitted_for"])
                      for i, o in self.broker.orders.items())

    def saved(self):
        return json.loads((self.results / account_file.ACCOUNT_FILE).read_text())


@pytest.fixture
def paper(harness, tmp_path, monkeypatch):  # noqa: F811
    _stubs(harness)
    harness.TradeBar = lambda start, symbol, o, h, low, c, volume, period: types.SimpleNamespace(
        Time=start, EndTime=start + period, Symbol=symbol, Open=o, High=h, Low=low, Close=c, Volume=volume)
    harness.Tick = types.SimpleNamespace
    harness.Split = lambda symbol, day, price, factor, kind: types.SimpleNamespace(
        Symbol=symbol, Time=day, ReferencePrice=price, SplitFactor=factor, Type=kind)
    harness.DataNormalizationMode = types.SimpleNamespace(Raw="raw")
    monkeypatch.setattr(harness, "_PROJECT_ROOT", tmp_path / "PROJECT")
    for days in range(14):  # each morning's list has no split, unless a test writes another
        day = WED + timedelta(days=days)
        morning_splits.write_list(tmp_path / "PROJECT", day, WED - timedelta(days=30), morning_splits.MorningList())
    for name in ("RESULTS_DIR", "MONITOR_DIR"):
        monkeypatch.setattr(harness, name, tmp_path / name)
        (tmp_path / name).mkdir()

    def start(day, clock, trades=None, **account):
        made = Paper(harness, tmp_path / "RESULTS_DIR", (day, clock), **account)
        made.results, made.monitor = tmp_path / "RESULTS_DIR", tmp_path / "MONITOR_DIR"
        made.project = tmp_path / "PROJECT"
        made.trades.update(trades or {})
        return made
    return start


def _alerts(paper):
    """The alerts, without the line each fill gets."""
    return [(line["kind"], line.get("ticker"), line.get("session"))
            for line in _lines(paper.monitor / "alerts.jsonl") if line["kind"] != "order"]


def _decided(paper, **account):
    """A deployment that ran before Wednesday's decision and recorded it; the clock at 09:01."""
    first = paper(WED, "08:59", **account)
    first.algorithm._protection_pass()
    first.algorithm._session_recorded("2025-06-04")
    first.at(WED, "09:01")
    return first


def _first_day(paper):
    """Wednesday: 10 AAA with a stop at 45 and 1,000 of cash. 5 BBB are bought at the open at 20 and
    4 SATS sold at 25; an order for the day still waits."""
    first = _decided(paper, cash=1000.0, stops={"AAA": 45.0}, AAA=10, SATS=4)
    first.place("moo", 5, "BBB")
    first.place("moo", -4, "SATS")
    order = OrderIntent("BBB", 3, "limit_day", "v3:order", limit=19.0)
    order_id = first.algorithm._place(first.broker.symbols["BBB"], order).OrderId
    first.algorithm._orders[order_id] = first.algorithm._new_order_record(order_id, order, WED)
    first.algorithm._save_state()
    first.trade("AAA", "09:30", 50.0, 50.5, 49.5, 50.0)
    first.trade("BBB", "09:30", 20.0, 20.5, 19.5, 20.0)
    first.trade("SATS", "09:30", 25.0, 25.5, 24.5, 25.0)
    return first


# ----- the same account ------------------------------------------------------------------------------


def test_a_restart_before_the_open_has_the_same_account_and_places_each_order_again_once(paper):
    first = _first_day(paper)
    placed = {r["order_type"] + r["symbol"]: r["placed_at"] for r in first.algorithm._orders.values()}
    waiting = [("limit_day", "BBB", 3, "2025-06-04"), ("moo", "BBB", 5, "2025-06-04"),
               ("moo", "SATS", -4, "2025-06-04"), ("stop", "AAA", -10, "2025-06-04")]
    assert first.waiting() == waiting

    for clock in ("09:05", "09:10"):  # two restarts in a row
        again = paper(WED, clock, first.trades)
        again.algorithm._protection_pass()
        assert again.amounts() == (1000.0, 0.0, {"AAA": 10, "SATS": 4})
        assert again.waiting() == waiting and again.stops() == [(10, 45.0)]
        assert {r["order_type"] + r["symbol"]: r["placed_at"] for r in again.algorithm._orders.values()} == placed

    again.run(WED, "09:29", "09:32")
    assert sorted(again.fills) == [("Wed 09:31", "moo", -4, 25.0), ("Wed 09:31", "moo", 5, 20.0)]
    assert again.amounts() == (900.0, 100.0, {"AAA": 10, "BBB": 5})
    assert _alerts(again) == []


@pytest.mark.parametrize("day, clock, orders, settled", [
    (WED, "11:00", [("limit_day", "BBB", 3, "2025-06-04")], False),
    (WED, "16:30", [], False),
    (THU, "05:00", [], False),
    (THU, "07:00", [], True),  # a sale settles at 06:00 on the next trading day
    (SAT, "12:00", [], True),
], ids=["during the session", "after the close", "overnight", "settled while down", "over the weekend"])
def test_a_restart_later_has_the_same_cash_holdings_and_stops(paper, day, clock, orders, settled):
    first = _first_day(paper)
    first.run(WED, "09:29", "09:33")
    assert first.amounts() == (900.0, 100.0, {"AAA": 10, "BBB": 5})

    again = paper(day, clock, first.trades)
    again.algorithm._protection_pass()

    assert again.amounts() == ((1000.0, 0.0) if settled else (900.0, 100.0)) + ({"AAA": 10, "BBB": 5},)
    assert again.stops() == [(10, 45.0)]
    assert [w for w in again.waiting() if w[0] != "stop"] == orders


def test_the_restored_proceeds_settle_once_at_their_own_time(paper):
    first = _first_day(paper)
    first.run(WED, "09:29", "09:33")
    again = paper(THU, "05:58")
    again.algorithm._protection_pass()
    assert again.saved()["unsettled"] == [{"amount": 100.0, "settles_at": "2025-06-05T06:00:00"}]
    for clock, amounts in (("05:59", (900.0, 100.0)), ("06:00", (1000.0, 0.0)), ("06:01", (1000.0, 0.0))):
        again.at(THU, clock)
        again.algorithm._protection_pass()
        assert again.amounts()[:2] == amounts
    assert again.saved()["cash"] == 1000.0 and again.saved()["unsettled"] == []


def test_the_next_session_file_has_every_ticker_held_or_with_an_order_that_can_fill(paper, harness):  # noqa: F811
    first = _first_day(paper)
    saved = account_file.read_account(first.results, deployment="d1", run_package=PACKAGE)
    assert account_file.held_tickers(saved) == {"AAA", "BBB", "SATS"}
    first.run(WED, "09:29", "09:33")
    first.run(WED, "15:59", "16:03")
    saved = account_file.read_account(first.results, deployment="d1", run_package=PACKAGE)
    assert account_file.held_tickers(saved) == {"AAA", "BBB"}


# ----- orders whose time passed ----------------------------------------------------------------------


@pytest.mark.parametrize("day, clock, end", [(WED, "09:40", "10:00"), (WED, "16:30", "16:40"), (THU, "08:00", "10:00")])
def test_an_order_whose_time_passed_while_down_expires_with_one_alert_and_never_fills(paper, day, clock, end):
    first = _decided(paper)
    first.place("moo", 5, "BBB")
    first.algorithm._save_state()

    again = paper(day, clock)
    again.trade("BBB", "09:30", 20.0, 20.5, 19.5, 20.0, day=WED)
    again.trade("BBB", "09:41", 21.0, 21.5, 20.5, 21.0, day=day)
    again.run(day, clock, end)

    assert again.fills == [] and again.waiting() == [] and again.amounts()[2] == {}
    assert [a for a in _alerts(again) if a[0] == "expired_while_down"] == [("expired_while_down", "BBB", "2025-06-04")]
    assert [line[1:] for line in _expired(again)] == [("2025-06-04", "BBB", 5, "canceled", "moo")]
    third = paper(day, end)
    third.algorithm._protection_pass()
    assert third.waiting() == [] and len(_expired(third)) == 1


def test_no_fill_is_made_from_a_minute_before_the_restart(paper):
    first = _decided(paper)
    order = OrderIntent("BBB", 3, "limit_day", "v3:order", limit=19.0)
    order_id = first.algorithm._place(first.broker.symbols["BBB"], order).OrderId
    first.algorithm._orders[order_id] = first.algorithm._new_order_record(order_id, order, WED)
    first.algorithm._save_state()

    again = paper(WED, "11:00", cash=0.0)
    again.trade("BBB", "10:59", 18.0, 18.5, 17.5, 18.0)  # through the limit, before the restart
    again.trade("BBB", "11:02", 20.0, 20.5, 19.5, 20.0)
    again.trade("BBB", "11:05", 19.5, 19.5, 18.5, 18.8)
    again.run(WED, "11:00", "11:08")
    assert again.fills == [("Wed 11:06", "limit_day", 3, 19.0)]


# ----- stops -----------------------------------------------------------------------------------------


def test_a_stop_crossed_while_down_sells_once_at_the_current_price_marked_late(paper):
    first = _decided(paper, stops={"AAA": 45.0}, AAA=10)
    first.run(WED, "09:29", "09:33")

    again = paper(WED, "11:00")
    again.trade("AAA", "10:30", 44.0, 44.5, 43.5, 44.0)  # crossed while down: no fill is made up
    again.trade("AAA", "11:01", 41.0, 41.5, 40.5, 41.2)
    again.trade("AAA", "11:02", 40.0, 40.5, 39.5, 40.0)
    again.run(WED, "11:00", "11:05")

    assert again.fills == [("Wed 11:02", "protective_stop", -10, 41.0)]
    (record,) = [r for r in again.algorithm._orders.values() if r["fill_quantity"]]
    assert record["late"] is True and record["events"][-1]["late"] is True
    assert _alerts(again) == [("late_stop", "AAA", "2025-06-04")]
    third = paper(WED, "11:10", again.trades)
    third.run(WED, "11:10", "11:13")
    assert third.fills == [] and third.stops() == [] and third.amounts() == (0.0, 410.0, {})
    assert len(_alerts(third)) == 1


@pytest.mark.parametrize("stopped, day, clock, prices", [
    ("09:33", WED, "11:00", [("11:01", 46.0, 46.5, 45.5, 46.0), ("11:02", 45.5, 45.5, 44.0, 44.5)]),
    ("16:03", THU, "08:00", [("09:30", 41.0, 41.5, 40.5, 41.0)]),
], ids=["above the stop at the restart", "nothing ran overnight only"])
def test_a_stop_crossed_after_the_restart_is_not_late(paper, stopped, day, clock, prices):
    first = _decided(paper, stops={"AAA": 45.0}, AAA=10)
    first.run(WED, "09:29", stopped)
    again = paper(day, clock)
    for minute, *bar in prices:
        again.trade("AAA", minute, *bar, day=day)
    again.run(day, clock if day == WED else "09:29", "11:05" if day == WED else "09:35")
    assert [(kind, quantity) for _, kind, quantity, _ in again.fills] == [("protective_stop", -10)]
    assert "late_stop" not in [a[0] for a in _alerts(again)]


def test_a_stop_that_sold_in_part_today_does_not_sell_again_after_a_restart(paper):
    first = _decided(paper, stops={"AAA": 45.0}, AAA=10)
    _limit_of_4(first)
    first.trade("AAA", "09:30", 44.0, 44.5, 43.5, 44.0)
    first.run(WED, "09:29", "09:33")
    assert first.fills == [("Wed 09:31", "protective_stop", -4, 44.0)]

    again = paper(WED, "11:00")
    _limit_of_4(again)
    again.trade("AAA", "11:01", 43.0, 43.5, 42.5, 43.0)
    again.run(WED, "11:00", "11:05")
    assert again.fills == [] and again.amounts() == (0.0, 176.0, {"AAA": 6})
    third = paper(THU, "08:59")  # the next session's stop guards what is left
    third.algorithm._protection_pass()
    assert third.stops() == [(6, 45.0)]


def test_a_stop_that_sold_in_part_and_is_refused_after_a_restart_is_replaced_and_sells(paper, monkeypatch):
    first = _decided(paper, stops={"AAA": 45.0}, AAA=10)
    _limit_of_4(first)
    first.trade("AAA", "09:30", 44.0, 44.5, 43.5, 44.0)
    first.run(WED, "09:29", "09:33")
    assert first.fills == [("Wed 09:31", "protective_stop", -4, 44.0)]

    refused = types.SimpleNamespace(OrderId=-1, SubmitRequest=types.SimpleNamespace(
        Response=types.SimpleNamespace(ErrorMessage="no")))
    monkeypatch.setattr(paper_account.PaperAccount, "_send", lambda self, record, quantity: refused)
    again = paper(WED, "11:00")
    again.trade("AAA", "11:01", 43.0, 43.5, 42.5, 43.0)
    again.run(WED, "11:00", "11:05")

    alerts = [line for line in _lines(again.monitor / "alerts.jsonl") if line["kind"] != "order"]
    assert [line["kind"] for line in alerts] == ["not_placed_again", "late_stop"]
    assert alerts[0]["message"] == paper_clock.stop_not_placed_again_words("AAA", 4, 6)
    assert again.fills == [("Wed 11:02", "protective_stop", -6, 43.0)]
    assert again.amounts() == (0.0, 434.0, {})  # 4 at 44 and 6 at 43


def test_a_buy_that_filled_in_part_keeps_its_fill_and_never_fills_again(paper):
    first = _decided(paper, cash=1000.0)
    _limit_of_4(first)
    first.place("moo", 10, "BBB")
    first.trade("BBB", "09:30", 20.0, 20.5, 19.5, 20.0)
    first.run(WED, "09:29", "09:33")
    assert first.amounts() == (920.0, 0.0, {"BBB": 4})

    again = paper(WED, "11:00")
    _limit_of_4(again)
    again.trade("BBB", "11:01", 21.0, 21.5, 20.5, 21.0)
    again.run(WED, "11:00", "11:05")
    assert again.fills == [] and again.amounts() == (920.0, 0.0, {"BBB": 4})
    again.run(WED, "15:59", "16:03")
    assert [(line[2], line[3], line[4]) for line in _expired(again)] == [("BBB", 10, "canceled")]


def test_a_stop_sold_in_part_before_a_reverse_split_is_replaced_and_never_sells_again(paper):
    first = _decided(paper, stops={"AAA": 45.0}, AAA=30)
    _limit_of_4(first)
    first.trade("AAA", "09:30", 44.0, 44.5, 43.5, 44.0)
    first.run(WED, "09:29", "09:33")
    assert first.amounts() == (0.0, 176.0, {"AAA": 26})

    listed = morning_splits.MorningList((morning_splits.ListedSplit(THU, "AAA", 1.0, 10.0),))
    morning_splits.write_list(first.project, THU, WED - timedelta(days=30), listed)
    first.at(THU, "09:01")
    for _ in range(3):
        first.algorithm._protection_pass()
        for order_id in sorted(first.broker.pending_cancel):
            first.broker.confirm_cancel(order_id)
    # 26 shares become 2, and 0.6 of one at 440 is cash. The 4 sold settle later.
    assert first.amounts() == (pytest.approx(264.0), 176.0, {"AAA": 2}) and first.stops() == [(2, 450.0)]

    again = paper(THU, "09:35")
    again.trade("AAA", "09:36", 460.0, 465.0, 455.0, 460.0, day=THU)
    again.run(THU, "09:35", "09:38")
    assert again.fills == [] and again.amounts() == (pytest.approx(440.0), 0.0, {"AAA": 2}) and again.stops() == [(2, 450.0)]


# ----- crashes ---------------------------------------------------------------------------------------


def test_a_crash_between_a_fill_and_its_save_leaves_the_order_waiting(paper, monkeypatch):
    first = _decided(paper, cash=100.0)
    first.place("moo", 5, "BBB")
    first.algorithm._save_state()
    monkeypatch.setattr(first.algorithm, "OnOrderEvent", lambda event: None)  # the crash: nobody hears of the fill
    first.trade("BBB", "09:30", 20.0, 20.5, 19.5, 20.0)
    first.run(WED, "09:29", "09:32")
    assert first.amounts() == (0.0, 0.0, {"BBB": 5})

    first.algorithm._save_state()  # anything else that saves in between
    saved = first.saved()

    assert (saved["cash"], saved["holdings"]) == (100.0, [])  # never the shares without the strategy's fill
    assert [(o["symbol"], o["quantity"], o["status"]) for o in saved["orders"]] == [("BBB", 5, "pending")]


def test_a_crash_while_the_file_is_written_leaves_the_last_complete_one(paper, monkeypatch):
    first = _first_day(paper)
    before = first.saved()

    def crash(handle):
        raise OSError("the power went out")
    monkeypatch.setattr(durable_files.os, "fsync", crash)
    first.at(WED, "09:07")
    with pytest.raises(OSError, match="the power went out"):
        first.algorithm._save_state()
    monkeypatch.undo()

    assert account_file.read_account(first.results, deployment="d1", run_package=PACKAGE) == {
        k: v for k, v in before.items() if k != "checksum"}


def test_a_start_that_fails_halfway_stops_with_an_alert_and_keeps_the_file(paper, monkeypatch):
    first = _first_day(paper)
    before = first.saved()
    again = paper(WED, "09:05")
    monkeypatch.setattr(again.algorithm, "_place", lambda *args: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        again.algorithm._protection_pass()
    assert len(again.broker.halts) == 1 and "ZeroDivisionError" in again.broker.halts[0]
    again.algorithm._save_state()  # whatever still runs before LEAN has quit
    assert again.saved() == before


# ----- the file --------------------------------------------------------------------------------------


def _torn(path):
    path.write_bytes(path.read_bytes()[:-40])


def _changed(**fields):
    def change(path):
        document = json.loads(path.read_text())
        document.update(fields)
        path.write_text(json.dumps(document))
    return change


@pytest.mark.parametrize("damage, why", [
    (_torn, "the file is incomplete or damaged"),
    (lambda path: path.write_bytes(b""), "the file is incomplete or damaged"),
    (_changed(cash=9999.0), "the file is incomplete or damaged"),
    (_changed(version=1), "the file was saved by another version of SigmaRail"),
    (_changed(kind="other"), "the file isn't a saved account"),
], ids=["torn", "empty", "edited", "version", "kind"])
def test_a_file_that_cannot_be_used_is_never_an_empty_account(paper, damage, why):
    first = _first_day(paper)
    damage(first.results / account_file.ACCOUNT_FILE)
    with pytest.raises(account_file.AccountFileError) as refused:
        paper(WED, "09:05")
    assert str(refused.value) == why


@pytest.mark.parametrize("deployment, run_package, why", [
    ("d2", PACKAGE, "the file belongs to another deployment"),
    ("d1", "sha256:other", "the file was saved for a different version of the strategy"),
])
def test_another_deployments_or_strategys_account_is_refused(paper, deployment, run_package, why):
    first = _first_day(paper)
    with pytest.raises(account_file.AccountFileError) as refused:
        account_file.read_account(first.results, deployment=deployment, run_package=run_package)
    assert str(refused.value) == why


def test_a_missing_file_is_a_new_account_only_when_no_session_is_on_record(tmp_path):
    ask = {"deployment": "d1", "run_package": PACKAGE}
    assert account_file.read_account(tmp_path, **ask) is None
    (tmp_path / "sessions").mkdir()
    (tmp_path / "sessions" / "2025-06-04.json").write_text("{}")
    with pytest.raises(account_file.AccountFileError, match="^the file is missing, although the deployment has run before$"):
        account_file.read_account(tmp_path, **ask)


# ----- sessions no decision ran for ------------------------------------------------------------------


def _sessions(paper):
    return [(r["session"], r["reason"]) for path in sorted((paper.results / "sessions").glob("20*.json"))
            if (r := json.loads(path.read_text())["decision"])["skipped"]]


@pytest.mark.parametrize("day, clock, missed", [
    (WED, "09:05", []),  # decided at 09:00, before the crash
    (THU, "08:59", []),
    (THU, "09:01", ["2025-06-05"]),
    (SAT, "12:00", ["2025-06-05", "2025-06-06"]),
    (MON, "08:00", ["2025-06-05", "2025-06-06"]),
])
def test_each_session_that_passed_with_no_decision_is_recorded_once_with_an_alert(paper, day, clock, missed):
    first = _decided(paper)

    for _ in range(2):
        again = paper(day, clock)
        again.algorithm._protection_pass()

    assert _sessions(again) == [(session, paper_clock.MISSED_DECISION_REASON) for session in missed]
    assert _alerts(again) == [("session_skipped", None, session) for session in missed]


# ----- a decision the engine didn't finish -------------------------------------------------------------


class _Stopped(BaseException):
    """The process is gone: nothing after this line runs."""


def _decides(paper, day=WED):
    """A strategy that buys 5 BBB once, at 09:00 on ``day`` with the data it needs. It uses up its
    once rule and notes the order as pending while it decides, as the runtime does."""
    algorithm, runtime = paper.algorithm, paper.algorithm._runtime
    previous = paper._session(datetime(day.year, day.month, day.day), -1).date()

    def decide(context):
        runtime.note_skipped_data_date(context.data_through)
        if "buy_once" in runtime.fired:
            return []
        runtime.fired.append("buy_once")
        runtime.pending.append("BBB")
        return [OrderIntent("BBB", 5, "moo", "v3:buy_once")]
    algorithm._decide = decide
    algorithm._package.strategy, algorithm._package.params = {}, {}
    algorithm._read_capture_file = lambda previous: ("sha256:capture", None)
    algorithm._subscribe_new_tickers = lambda previous: []
    algorithm._benchmark = {"closes": [{"session": previous.isoformat()}]}
    paper.at(day, "09:00")
    return paper


def _stopped_while_deciding(paper):
    first = paper(WED, "08:59", cash=1000.0, stops={"AAA": 45.0}, AAA=10)
    first.algorithm._protection_pass()
    decide = _decides(first).algorithm._decide

    def stops(context):
        decide(context)
        raise _Stopped
    first.algorithm._decide = stops
    with pytest.raises(_Stopped):
        first.algorithm._decide_session()
    return first


def _session_files(paper):
    return sorted(path.name for path in (paper.results / "sessions").glob("20*"))


@pytest.mark.parametrize("day, clock, missed", [
    (WED, "09:05", []), (WED, "16:30", []), (FRI, "08:00", ["2025-06-05"]),
], ids=["the same morning", "later that day", "a later day"])
def test_a_decision_the_engine_stopped_in_is_skipped_for_that_reason_and_never_made_again(paper, day, clock, missed):
    _stopped_while_deciding(paper)

    for _ in range(2):
        again = paper(day, clock)
        again.algorithm._protection_pass()

    unfinished = "the engine stopped while the strategy was deciding, and an unfinished decision isn't made again"
    assert _sessions(again) == [("2025-06-04", unfinished)] + [(s, paper_clock.MISSED_DECISION_REASON) for s in missed]
    assert [line["message"] for line in _lines(again.monitor / "alerts.jsonl")] == [
        paper_clock.unfinished_decision_words(WED)] + [
        paper_clock.missed_decision_words(date.fromisoformat(s), first_start=False) for s in missed]
    assert again.amounts() == (1000.0, 0.0, {"AAA": 10})
    assert again.waiting() == [("stop", "AAA", -10, "2025-06-04")]
    assert again.saved()["state"]["fired"] == [] and again.saved()["state"]["dates"][0] == "2025-06-03"
    assert _session_files(again) == [f"{s}.json" for s in ["2025-06-04", *missed]]  # the note is gone


def test_a_decision_whose_note_couldnt_be_written_is_recorded_with_a_reason_true_of_it(paper, harness, monkeypatch):  # noqa: F811
    # A full disk: the note that says the decision begins can't be written, so nothing is decided
    # or sent. A restart finds no note, as if the engine hadn't been running at 09:00.
    first = _decides(paper(WED, "08:59", cash=1000.0, stops={"AAA": 45.0}, AAA=10))
    first.algorithm._protection_pass()
    write = harness.replace_file

    def full_disk(path, data):
        if path.name.endswith(".deciding"):
            raise OSError(28, "No space left on device")
        write(path, data)
    monkeypatch.setattr(harness, "replace_file", full_disk)
    with pytest.raises(OSError):
        first.algorithm._decide_session()
    assert first.algorithm._runtime.fired == [] and _session_files(first) == []
    monkeypatch.setattr(harness, "replace_file", write)

    for _ in range(2):
        again = paper(WED, "09:05")
        again.algorithm._protection_pass()

    assert _sessions(again) == [("2025-06-04", (
        "the engine wasn't running at 09:00 ET, when the decision is made, or couldn't begin the decision, and a "
        "missed decision isn't made later"))]
    assert [line["message"] for line in _lines(again.monitor / "alerts.jsonl")] == [
        "The strategy made no decision for 2025-06-04. SigmaRail's engine wasn't running at 09:00 ET, when the "
        "decision is made, or couldn't begin the decision, and a decision missed then isn't made later. No new orders "
        "were placed for that session. The cash and positions are kept. Protective stops work again now, but none "
        "could sell while the engine wasn't running. The strategy decides again before the next session. If you "
        "didn't stop it, check whether the server was off, asleep or paused that morning, or its disk was full. If "
        "you don't run the server, tell whoever does."]
    assert again.amounts() == (1000.0, 0.0, {"AAA": 10})
    assert again.waiting() == [("stop", "AAA", -10, "2025-06-04")]
    assert again.saved()["state"]["fired"] == [] and _session_files(again) == ["2025-06-04.json"]


def test_the_note_that_a_decision_began_is_on_disk_also_while_the_account_cannot_be_saved(paper):
    first = paper(WED, "08:59", cash=1000.0)
    first.algorithm._protection_pass()
    first.algorithm._account._fill_on_its_way = lambda: True
    seen = []
    _decides(first).algorithm._decide = lambda context: seen.append(_session_files(first)) or []
    first.algorithm._decide_session()
    assert seen == [["2025-06-04.deciding"]]
    assert _session_files(first) == ["2025-06-04.decided", "2025-06-04.json"]


def test_a_decision_whose_note_cannot_be_written_does_not_begin(paper, monkeypatch, harness):  # noqa: F811
    first = paper(WED, "08:59", cash=1000.0)
    first.algorithm._protection_pass()
    _decides(first)
    write = harness.replace_file

    def full(path, data):
        if path.suffix == ".deciding":
            raise OSError("no space left")
        write(path, data)
    monkeypatch.setattr(harness, "replace_file", full)
    with pytest.raises(OSError, match="no space left"):
        first.algorithm._decide_session()
    assert first.algorithm._runtime.fired == [] and first.waiting() == [] and _session_files(first) == []


def _stopped_between_the_mark_and_the_state(paper):
    first = paper(WED, "08:59", cash=1000.0)
    first.algorithm._protection_pass()
    algorithm, written = _decides(first).algorithm, []

    def one_of_two(name):
        write = getattr(algorithm, name)

        def step(*args):
            if written:
                raise _Stopped
            write(*args)
            written.append(name)
        return step
    for name in ("_write_decided_marker", "_save_state"):
        setattr(algorithm, name, one_of_two(name))
    with pytest.raises(_Stopped):
        algorithm._decide_session()


def test_a_stop_between_the_mark_and_the_state_keeps_the_account_from_before_the_decision(paper):
    _stopped_between_the_mark_and_the_state(paper)
    again = paper(WED, "09:05")
    again.algorithm._protection_pass()

    state = again.saved()["state"]
    assert (state["fired"], state["pending"], state["dates"]) == ([], [], ["2025-06-03"])
    assert again.waiting() == [] and again.amounts() == (1000.0, 0.0, {})
    record = json.loads((again.results / "sessions" / "2025-06-04.json").read_text())["decision"]
    assert (record["skipped"], record["interrupted"], record["order_ids"]) == (False, True, [])
    (alert,) = _lines(again.monitor / "alerts.jsonl")
    assert (alert["kind"], alert["message"]) == ("session_record", paper_clock.interrupted_decision_words(WED))


@pytest.mark.parametrize("stopped, kind", [
    (_stopped_while_deciding, "session_skipped"), (_stopped_between_the_mark_and_the_state, "session_record")],
    ids=["before the mark", "after the mark"])
def test_the_session_after_an_unfinished_one_decides_as_usual(paper, stopped, kind):
    stopped(paper)
    again = paper(WED, "09:05")
    again.algorithm._protection_pass()

    _decides(again, THU).algorithm._decide_session()
    third = paper(THU, "09:05")
    third.algorithm._protection_pass()

    record = json.loads((third.results / "sessions" / "2025-06-05.json").read_text())["decision"]
    assert record["skipped"] is False and "interrupted" not in record and len(record["order_ids"]) == 1
    assert ("moo", "BBB", 5, "2025-06-05") in third.waiting()  # the once rule was still there to fire
    state = third.saved()["state"]
    assert (state["fired"], state["pending"], state["dates"]) == (["buy_once"], ["BBB"], ["2025-06-03", "2025-06-04"])
    assert _alerts(third) == [(kind, None, "2025-06-04")]
    assert [n for n in _session_files(third) if n.endswith(".deciding")] == []


def test_a_first_start_after_nine_says_the_first_decision_is_the_next_session(paper):
    first = paper(WED, "11:00")
    first.algorithm._protection_pass()
    assert _sessions(first) == [("2025-06-04", paper_clock.MISSED_DECISION_REASON)]
    (alert,) = _lines(first.monitor / "alerts.jsonl")
    assert alert["message"] == paper_clock.missed_decision_words(date(2025, 6, 4), first_start=True)


def test_a_first_start_after_the_close_begins_with_the_next_session(paper):
    first = paper(WED, "16:30")
    first.algorithm._protection_pass()
    assert _sessions(first) == [] and _alerts(first) == []
    assert first.saved()["last_session"] == "2025-06-04"


def test_an_engine_paused_over_whole_sessions_records_each(paper):
    first = _decided(paper)
    first.at(MON, "08:30")  # the same process, woken
    first.algorithm._protection_pass()
    assert [session for session, _ in _sessions(first)] == ["2025-06-05", "2025-06-06"]


def test_a_start_that_crosses_nine_leaves_the_decision_to_leans_own_event(paper):
    """LEAN skips the events from before the time it set as ``Initialize`` began, not before now:
    the 09:00 event of a start that takes from 08:59 to 09:00 still runs."""
    first = paper(WED, "08:59")
    clock = first.algorithm._wall_clock
    first.algorithm._wall_clock = lambda: datetime(2025, 6, 4, 13, 0, 30, tzinfo=timezone.utc)
    first.algorithm._open_account("d1")
    first.algorithm._wall_clock = clock
    first.at(WED, "09:01")
    first.algorithm._protection_pass()
    assert _sessions(first) == [] and _alerts(first) == []


def test_the_alerts_words_are_the_agreed_ones():
    # Studio reads side, shares and prices from these sentences, so its tests read the same file.
    fixture = json.loads((Path(__file__).resolve().parents[1] /
                          "packages/webapp/src/sigmaRail/api/runnerAlerts.fixture.json").read_text(encoding="utf-8"))
    assert paper_clock.missed_decision_words(WED) == fixture["missed"]
    assert paper_clock.missed_decision_words(WED, first_start=True) == fixture["missed_first_start"]
    assert paper_clock.sale_waiting_words(WED) == fixture["sale_waiting_session"]
    # Studio knows the reason and the alert by these words.
    assert "a stop and sell was waiting" in paper_clock.SALE_WAITING_REASON
    assert "a stop and sell was waiting" in fixture["sale_waiting_session"]
    assert paper_clock.expired_while_down_words("BBB", -5, -2, "2025-06-04") == fixture["expired_while_down"]
    assert paper_clock.not_placed_again_words("AAA", -5, "2025-06-04") == fixture["not_placed_again"]
    assert paper_clock.late_stop_words("AAA", -10, 45.0, 41.0) == fixture["late_stop"]
    assert paper_clock.unfinished_decision_words(WED) == fixture["unfinished_decision"]
    assert paper_clock.stop_not_placed_again_words("AAA", -4, 6) == fixture["stop_not_placed_again"]
    assert paper_clock.interrupted_decision_words(WED) == fixture["interrupted_decision"]
    assert paper_clock.MISSED_DECISION_REASON == (
        "the engine wasn't running at 09:00 ET, when the decision is made, or couldn't begin the decision, and a "
        "missed decision isn't made later")


def test_the_alerts_words_for_a_buy_and_for_one_share():
    end = (" It won't be filled later: the strategy's next decision decides whether to place a new one. You don't need "
           "to do anything.")
    down = "for 2025-06-04 expired, because its time passed while SigmaRail's engine wasn't running."
    assert paper_clock.expired_while_down_words("BBB", 1, 0, "2025-06-04") == (
        f"BBB: the order to buy 1 share {down} None of it was filled.{end}")
    assert paper_clock.expired_while_down_words("BBB", 2, 1, "2025-06-04") == (
        f"BBB: the order to buy 2 shares {down} It had filled 1 share before that; the other 1 wasn't filled.{end}")
    assert paper_clock.not_placed_again_words("BBB", 1, "2025-06-04") == (
        "BBB: after a restart, SigmaRail couldn't place the order to buy 1 share for 2025-06-04 again, so it won't be "
        "filled. The strategy's next decision decides whether to place a new one. Tell whoever runs the server: this "
        "shouldn't happen.")
    assert paper_clock.stop_not_placed_again_words("AAA", -1, -1).startswith(
        "AAA: a protective stop had sold 1 share before a restart, and SigmaRail couldn't place it again for the other 1. ")
    assert paper_clock.late_stop_words("AAA", -1, 45.0, 41.5).startswith(
        "AAA: a protective stop sold 1 share late, at $41.50. Its stop price is $45.00. ")
