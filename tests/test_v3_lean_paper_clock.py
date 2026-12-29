"""The paper session's clock in the LEAN harness: the ask each minute, and the close (#1579).

The world is stubbed at its edges: Alpaca's answers, the clock, and LEAN's brokerage
(``tests.v3_fake_broker``), whose scan offers each open order to our fill model once a second and
skips an order for the open until the ticker's price is newer than the order, as LEAN does. The
session is Wednesday 2025-06-04, 09:30 to 16:00 in New York (UTC-4), unless a test closes it early.
"""

from __future__ import annotations

import json
import types
from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from sigmarail_spec.run_costs import parse_run_costs

from sigmarail_lab.live.alpaca import Keys
from sigmarail_lab.live.minute_prices import MinuteBar, MinutePrices, MinutePriceSource
from sigmarail_lab.v3 import paper_clock
from sigmarail_lab.v3.decision import Bar as DailyBar
from sigmarail_lab.v3.decision import OrderIntent
from tests.test_v3_lean_harness_unpriced import PREVIOUS, _algorithm, harness  # noqa: F401
from tests.test_v3_lean_minute_fills import METHOD, _lit, _stubs
from tests.test_v3_pyramiding import SPY_DOC
from tests.v3_fake_broker import FakeBroker

SUMMER, WINTER = timedelta(hours=-4), timedelta(hours=-5)
WED = date(2025, 6, 4)


class World:
    """A paper run, 09:00 on ``WED``. ``trades``: (ticker, New York minute) -> (open, high, low, close)."""

    new_york = SUMMER

    def __init__(self, harness, held):  # noqa: F811
        self.harness, self.trades, self.down, self.asks = harness, {}, set(), []
        self.close, self.late = "16:00", timedelta(0)
        algorithm = self.algorithm = _algorithm(harness, {"AAA": DailyBar(PREVIOUS, 50.0, 51.0, 49.0, 50.0, 1e5)})
        algorithm.LiveMode = algorithm._paper = True
        algorithm._package = types.SimpleNamespace(run_spec=types.SimpleNamespace(costs=None))
        algorithm._count_record_bytes = algorithm._uncount_record_bytes = lambda *items: None
        self.at(WED, "09:00")
        self.broker = FakeBroker(algorithm, harness, held=held, first_id=20)
        self.valued = 0
        algorithm.Portfolio.InvalidateTotalPortfolioValue = self._value_again
        hours = types.SimpleNamespace(
            GetNextMarketOpen=lambda t, extended: self._on(t.date() + timedelta(days=(7 - t.weekday()) % 7 if
                                                                               t.weekday() > 4 else 0), "09:30"),
            GetNextMarketClose=lambda t, extended: self._on(t.date(), self.close),
            GetPreviousTradingDay=lambda t: datetime(2025, 6, 3))
        self.lean_price, self.fills = {}, []
        for name, security in algorithm.Securities.items():
            security.Exchange = types.SimpleNamespace(Hours=hours)
            security.SetMarketPrice = lambda bar, name=name: self._set_price(name, bar)
        algorithm._price_source = MinutePriceSource("alpaca_iex", Keys("k", "s"), fetch=self._alpaca, now=self._now)
        self.model = harness._daily_fill_model(algorithm)

    def _value_again(self):
        self.valued += 1

    def _set_price(self, name, bar):
        stored = self.algorithm._session_minutes().of(self.algorithm._ticker_of(name))
        assert (stored[-1].end + self.new_york).replace(tzinfo=None) == bar.EndTime, "LEAN's price came before our minute"
        self.lean_price[name] = bar

    @staticmethod
    def _on(day, clock):
        return datetime.combine(day, datetime.strptime(clock, "%H:%M").time())

    def _now(self):
        return self.algorithm.UtcTime.replace(tzinfo=timezone.utc)

    def at(self, day, clock, second=0):
        self.algorithm.Time = self._on(day, clock) + timedelta(seconds=second)
        self.algorithm.UtcTime = self.algorithm.Time - self.new_york

    def _alpaca(self, request, timeout=15.0):
        """The latest bar of each ticker that has one, ``late`` after its minute ended."""
        assert not self.algorithm._live_protection().lock._is_owned(), "asked while holding the protection's lock"
        tickers = request.full_url.split("symbols=")[1].split("&")[0].split("%2C")
        self.asks.append((self.algorithm.Time.strftime("%H:%M:%S"), tickers))
        if self.down & set(tickers):
            raise TimeoutError
        bars = {}
        for ticker in tickers:
            done = [(at, prices) for (name, at), prices in self.trades.items()
                    if name == ticker and at + timedelta(minutes=1) + self.late <= self.algorithm.Time]
            if done:
                at, (o, h, low, c) = max(done)
                bars[ticker] = {"t": (at - self.new_york).isoformat() + "Z", "o": o, "h": h, "l": low, "c": c, "v": 100}
        return {"bars": bars}

    def trade(self, ticker, clock, *prices, day=WED):
        self.trades[ticker, self._on(day, clock)] = prices

    def place(self, order_type, quantity, ticker="AAA", **prices):
        """An order of this morning's decision."""
        symbol = self.broker.symbols[ticker]
        order_id = self.algorithm.MarketOnOpenOrder(symbol, quantity, True, "v3:order").OrderId
        self.algorithm._orders[order_id] = self.algorithm._new_order_record(
            order_id, OrderIntent(ticker, quantity, order_type, **prices), self.algorithm.Time.date())
        return order_id

    def second(self):
        """One second of LEAN: its scan, then the broker's answers, then the schedule."""
        for order_id, order in sorted(self.broker.local.items()):
            kind = self.algorithm._orders[order_id]["order_type"]
            priced = self.lean_price.get(order.Symbol)
            if order_id in self.broker.pending_cancel or (
                    kind == "moo" and (priced is None or self.algorithm.orders_at >= priced.EndTime)):
                continue
            order.Status = 1
            order.LimitPrice = self.algorithm._orders[order_id].get("limit")
            event = getattr(self.model, METHOD[kind])(types.SimpleNamespace(Symbol=order.Symbol), order)
            if event.FillQuantity:
                self.fills.append((self.algorithm.Time.strftime("%a %H:%M"), kind, event.FillQuantity, event.FillPrice))
                self.broker.fill(order_id, abs(event.FillQuantity), event.FillPrice)
        for order_id in sorted(self.broker.pending_cancel):
            self.broker.confirm_cancel(order_id)
        if self.algorithm.Time.second % 5 == 0:
            self.algorithm._price_pass()

    def run(self, day, start, end):
        """Every second from ``start`` until ``end``."""
        self.at(day, start)
        self.algorithm.orders_at = self._on(day, "09:00")
        stop = self._on(day, end)
        while self.algorithm.Time < stop:
            self.second()
            self.algorithm.Time += timedelta(seconds=1)
            self.algorithm.UtcTime += timedelta(seconds=1)

    def stops(self):
        return [(shares, price) for _, shares, price in self.broker.stops()]


@pytest.fixture
def world(harness, tmp_path, monkeypatch):  # noqa: F811
    _stubs(harness)
    harness.TradeBar = lambda start, symbol, o, h, low, c, volume, period: types.SimpleNamespace(
        Time=start, EndTime=start + period, Symbol=symbol, Open=o, High=h, Low=low, Close=c, Volume=volume)
    for name in ("RESULTS_DIR", "MONITOR_DIR"):
        monkeypatch.setattr(harness, name, tmp_path / name)
        (tmp_path / name).mkdir()

    def make(**held):
        made = World(harness, held)
        made.results, made.monitor = tmp_path / "RESULTS_DIR", tmp_path / "MONITOR_DIR"
        return made
    return make


def _lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def _alerts(world):
    return [(line["kind"], line.get("ticker"), line.get("session")) for line in _lines(world.monitor / "alerts.jsonl")]


def _expired(world):
    return [(line["order_id"], line["session"], line["symbol"], line["quantity"], line["status"], line["order_type"])
            for line in _lines(world.results / "sessions" / "index.json") if line["kind"] == "expired"]


def _with_stop(world, price):
    """The rules' price for a stop that guards all of AAA, placed by the protection."""
    world.algorithm._runtime = types.SimpleNamespace(
        book=types.SimpleNamespace(positions={"AAA": types.SimpleNamespace(stop=price, stop_attached=True)}, orders={}),
        capture=types.SimpleNamespace(cost_row=lambda day, ticker: {"avg_vol_20d": 400.0}), records=[])
    world.algorithm._protection_pass()


def _limit_of_4(world):
    world.algorithm._package.run_spec.costs = parse_run_costs({
        "schema_version": 2, "slippage_bps": _lit(0), "commission": _lit(0), "fees": _lit(0),
        "max_fill_quantity": {"type": "mul", "left": _lit(0.01),
                              "right": {"type": "ref", "ns": "row", "field": "avg_vol_20d"}}})


# ----- the ask ---------------------------------------------------------------------------------------


def test_prices_are_asked_for_once_a_minute_after_the_delay_for_what_is_held_or_waiting(world):
    paper = world(AAA=10)
    paper.place("moo", 5, "BBB")
    paper.run(WED, "09:28", "09:33")
    assert paper.asks == [("09:31:10", ["AAA", "BBB"]), ("09:32:10", ["AAA", "BBB"])]


def test_nothing_held_or_waiting_asks_for_nothing(world):
    paper = world()
    paper.run(WED, "09:30", "09:33")
    assert paper.asks == []


def test_a_weekend_asks_for_nothing(world):
    paper = world(AAA=10)
    paper.run(date(2025, 6, 7), "09:30", "09:33")
    assert paper.asks == []


def test_a_late_first_trade_fills_an_order_at_the_open_at_that_minutes_open(world):
    paper = world()
    order_id = paper.place("moo", 5)
    paper.trade("AAA", "10:16", 50.25, 50.5, 50.0, 50.4)
    paper.run(WED, "09:30", "10:19")
    assert paper.fills == [("Wed 10:17", "moo", 5, 50.25)]
    paper.run(WED, "15:59", "16:03")
    assert paper.algorithm._orders[order_id]["status"] == "filled"
    assert _expired(paper) == [] and _alerts(paper) == []


def test_leans_price_is_the_newest_bar_at_its_own_time_in_new_york(world):
    paper = world(AAA=10)
    paper.trade("AAA", "09:30", 50.0, 51.0, 49.0, 50.5)
    paper.run(WED, "09:30", "09:32")
    bar = paper.lean_price[paper.broker.symbols["AAA"]]
    assert (bar.Time, bar.EndTime, bar.Open, bar.High, bar.Low, bar.Close, bar.Volume) == (
        datetime(2025, 6, 4, 9, 30), datetime(2025, 6, 4, 9, 31), 50.0, 51.0, 49.0, 50.5, 100.0)
    assert paper.valued == 1  # the account is worth something else now


def test_a_winter_session_is_five_hours_behind_utc(world):
    paper = world()
    paper.new_york, day = WINTER, date(2025, 12, 10)
    paper.at(day, "09:00")
    order_id = paper.place("moo", 5)
    paper.place("moo", 5, "BBB")
    paper.trade("AAA", "09:30", 50.0, 51.0, 49.0, 50.5, day=day)
    paper.run(day, "09:29", "09:32")
    assert paper.algorithm._todays_session()[1:] == (
        datetime(2025, 12, 10, 14, 30, tzinfo=timezone.utc), datetime(2025, 12, 10, 21, 0, tzinfo=timezone.utc))
    assert paper.asks == [("09:31:10", ["AAA", "BBB"])]
    bar = paper.lean_price[paper.broker.symbols["AAA"]]
    assert (bar.Time, bar.EndTime) == (datetime(2025, 12, 10, 9, 30), datetime(2025, 12, 10, 9, 31))
    assert paper.fills == [("Wed 09:31", "moo", 5, 50.0)]
    assert paper.algorithm._orders[order_id]["status"] == "filled"
    paper.run(day, "16:01", "16:02")
    assert _expired(paper) == []
    paper.run(day, "16:02", "16:03")
    assert [(line[1], line[2]) for line in _expired(paper)] == [("2025-12-10", "BBB")]


def _answers(**prices):
    return types.SimpleNamespace(ask=lambda *args, **session: MinutePrices(**prices))


def test_when_one_ask_brings_two_bars_leans_price_is_the_later(world):
    paper = world(AAA=10)
    start = datetime(2025, 6, 4, 13, 30, tzinfo=timezone.utc)
    paper.algorithm._price_source = _answers(bars={"AAA": (
        MinuteBar("AAA", start, 50.0, 51.0, 49.0, 50.5, 100.0),
        MinuteBar("AAA", start + timedelta(minutes=1), 50.5, 52.0, 50.0, 51.5, 100.0))})
    paper.run(WED, "09:32", "09:33")
    assert paper.lean_price[paper.broker.symbols["AAA"]].Close == 51.5
    assert [bar.close for bar in paper.algorithm._session_minutes().of("AAA")] == [50.5, 51.5]


@pytest.mark.parametrize("kind", ["unanswered", "refused", "unreadable"])
def test_five_minutes_without_an_answer_alert_whatever_the_reason(world, kind):
    paper = world(AAA=10)
    paper.algorithm._price_source = _answers(bars={}, **{kind: ("AAA",)})
    paper.run(WED, "09:30", "09:35")
    assert _alerts(paper) == []
    paper.run(WED, "09:35", "09:36")
    assert _alerts(paper) == [("price_source", None, None)]


def test_the_clock_waits_for_the_last_fills_and_settles_until_it_is_done():
    opened, close = datetime(2025, 6, 4, 13, 30, tzinfo=timezone.utc), datetime(2025, 6, 4, 20, tzinfo=timezone.utc)
    clock = paper_clock.SessionClock(opened, close)
    assert clock.due(close + timedelta(seconds=119)) == "ask"  # the minute that ended at 16:01
    assert clock.due(close + timedelta(seconds=121)) == "end"
    assert clock.due(close + timedelta(seconds=125)) is None
    assert [clock.due(close + timedelta(seconds=second)) for second in (126, 131)] == ["settle", "settle"]
    clock.settled = True
    assert clock.due(close + timedelta(seconds=136)) is None


def test_a_failed_ask_fills_nothing_and_the_next_one_recovers(world):
    paper = world()
    paper.place("moo", 5)
    paper.trade("AAA", "09:30", 50.0, 51.0, 49.0, 50.5)
    paper.down = {"AAA"}
    paper.run(WED, "09:30", "09:32")
    assert len(paper.asks) == 1 and paper.fills == []
    paper.down = set()
    paper.run(WED, "09:32", "09:33")
    assert paper.fills == [("Wed 09:32", "moo", 5, 50.0)]


def test_an_error_in_the_source_itself_never_stops_the_run(world):
    paper = world(AAA=10)
    paper.algorithm._price_source = types.SimpleNamespace(ask=MagicMock(side_effect=KeyError("secret")))
    paper.run(WED, "09:30", "09:36")
    assert _alerts(paper) == [("price_source", None, None)]
    debugged = [line for line in paper.algorithm.alerts if "failed" in line]
    assert debugged == ["SigmaRail v3: asking for minute prices failed (KeyError)"]  # once, and never quoted


# ----- the close -------------------------------------------------------------------------------------


@pytest.mark.parametrize(("close", "before", "after"), [("16:00", "16:02", "16:03"), ("13:00", "13:02", "13:03")])
def test_an_order_no_trade_came_for_expires_once_with_one_alert(world, close, before, after):
    paper = world()
    paper.close = close
    order_id = paper.place("moo", 5)
    paper.run(WED, "09:30", before)
    assert paper.broker.cancels == [] and _alerts(paper) == []
    paper.run(WED, before, after)
    paper.run(WED, after, "17:00")
    assert paper.broker.cancels == [order_id]
    assert _expired(paper) == [(order_id, "2025-06-04", "AAA", 5, "canceled", "moo")]
    assert _alerts(paper) == [("never_filled", "AAA", "2025-06-04")]
    assert _lines(paper.monitor / "alerts.jsonl")[0]["message"] == (
        "AAA: the order to buy 5 shares at the open on 2025-06-04 was never filled, and it expired at the close. "
        "SigmaRail got no live price for AAA during that session. The order isn't carried over: the strategy's next "
        "decision decides whether to place a new one. You don't need to do anything.")


def test_the_last_bar_may_arrive_after_the_close(world):
    paper = world()
    paper.late = timedelta(seconds=70)  # the minute from 15:59 is served at 16:01:10
    order_id = paper.place("moo", 5)
    paper.trade("AAA", "15:59", 50.0, 51.0, 49.0, 50.5)
    paper.run(WED, "15:58", "16:03")
    assert paper.fills == [("Wed 16:01", "moo", 5, 50.0)]
    assert paper.algorithm._orders[order_id]["status"] == "filled" and _expired(paper) == []


def test_a_sale_at_the_close_fills_before_the_orders_expire(world):
    paper = world(AAA=10)
    paper.place("moc", -10)
    paper.trade("AAA", "15:56", 50.0, 51.0, 49.0, 50.5)  # the last trade of the day
    paper.run(WED, "15:55", "16:03")
    assert paper.fills == [("Wed 16:02", "moc", -10, 50.5)]
    assert _expired(paper) == []


def test_after_an_expired_sale_the_stop_is_back_for_all_the_shares(world):
    paper = world(AAA=10)
    order_id = paper.place("moo", -10)
    _with_stop(paper, 45.0)
    assert paper.stops() == []  # the sale covers every share
    paper.run(WED, "09:30", "16:03")
    assert _expired(paper) == [(order_id, "2025-06-04", "AAA", -10, "canceled", "moo")]
    assert _alerts(paper) == [("never_filled", "AAA", "2025-06-04")]
    assert paper.stops() == [(10, 45.0)]


def test_an_order_filled_in_part_expires_without_an_alert(world):
    paper = world()
    _with_stop(paper, 45.0)
    _limit_of_4(paper)
    order_id = paper.place("moo", 5)
    paper.trade("AAA", "09:30", 50.0, 51.0, 49.0, 50.5)
    paper.run(WED, "09:30", "09:33")
    paper.run(WED, "15:59", "16:03")
    assert paper.fills == [("Wed 09:31", "moo", 4, 50.0)]
    assert [line[0] for line in _expired(paper)] == [order_id] and _alerts(paper) == []


def test_a_fill_that_comes_before_the_cancel_is_no_expiry(world):
    paper = world()
    order_id = paper.place("moo", 5)
    paper.run(WED, "16:01", "16:02")
    paper.at(WED, "16:02")
    paper.algorithm._price_pass()
    paper.at(WED, "16:02", 5)
    paper.algorithm._price_pass()
    assert paper.broker.cancels == [order_id]
    paper.broker.fill(order_id, price=50.0)
    assert _expired(paper) == [] and _alerts(paper) == []


def test_a_part_that_fills_before_the_cancel_expires_once_and_without_the_alert(world):
    paper = world()
    _with_stop(paper, 45.0)
    order_id = paper.place("moo", 5)
    paper.at(WED, "16:03")
    settle = lambda: paper.algorithm._settle_orders(WED + timedelta(days=1))  # noqa: E731
    settle()
    paper.broker.fill(order_id, 2, 50.0)
    settle()
    assert paper.broker.cancels == [order_id]
    paper.broker.confirm_cancel(order_id)
    assert [line[0] for line in _expired(paper)] == [order_id] and _alerts(paper) == []


def test_an_order_at_the_open_that_had_a_price_but_got_no_shares_has_no_alert(world):
    paper = world()
    _with_stop(paper, 45.0)
    _limit_of_4(paper)
    paper.algorithm._runtime.capture.cost_row = lambda day, ticker: {"avg_vol_20d": 40.0}  # 0.4 shares: none
    order_id = paper.place("moo", 5)
    paper.trade("AAA", "09:30", 50.0, 51.0, 49.0, 50.5)
    paper.run(WED, "09:30", "09:33")
    paper.run(WED, "15:59", "16:03")
    assert paper.fills == [] and _alerts(paper) == []
    assert [line[0] for line in _expired(paper)] == [order_id]


def test_only_an_order_at_the_open_has_the_never_filled_alert(world):
    paper = world()
    order_id = paper.place("limit_day", 5, limit=49.0)
    paper.run(WED, "15:59", "16:03")
    assert [line[0] for line in _expired(paper)] == [order_id] and _alerts(paper) == []


# ----- a stop the fill limit cut ---------------------------------------------------------------------

MON, TUE = date(2025, 6, 9), date(2025, 6, 10)


def _cut_on_monday(paper):
    paper.at(MON, "09:00")
    _limit_of_4(paper)
    _with_stop(paper, 50.0)
    paper.trade("AAA", "10:16", 51.0, 51.0, 49.5, 49.6, day=MON)
    paper.trade("AAA", "10:17", 49.0, 49.5, 48.0, 48.5, day=MON)
    paper.trade("AAA", "09:30", 49.0, 49.5, 48.0, 48.5, day=TUE)


def test_a_cut_stop_sells_once_a_day_and_a_new_one_guards_the_rest_from_the_next_session(world):
    paper = world(AAA=10)
    _cut_on_monday(paper)
    paper.run(MON, "10:15", "16:02")
    assert paper.fills == [("Mon 10:17", "protective_stop", -4, 50.0)]
    assert paper.broker.cancels == []  # not before the last minute is judged
    paper.run(MON, "16:02", "16:03")
    assert paper.stops() == [(6, 50.0)]
    assert [line[1:] for line in _expired(paper)] == [("2025-06-09", "AAA", -10, "canceled", "protective_stop")]
    assert _alerts(paper) == []

    paper.run(TUE, "09:30", "16:02")
    assert paper.fills[1:] == [("Tue 09:31", "protective_stop", -4, 49.0)]
    paper.run(TUE, "16:02", "16:03")
    assert paper.stops() == [(2, 50.0)]


def test_a_cut_stop_whose_last_answer_was_to_a_change_is_replaced_too(world):
    """LEAN's answer to a change says "submitted", so the record of a stop filled in part reads pending again."""
    paper = world(AAA=10)
    _cut_on_monday(paper)
    paper.run(MON, "10:15", "16:02")
    ((stop_id, _, _),) = paper.broker.stops()
    paper.broker._event(stop_id, paper.harness.OrderStatus.UpdateSubmitted)
    assert paper.algorithm._orders[stop_id]["status"] == "pending"
    paper.run(MON, "16:02", "16:03")
    assert paper.broker.cancels == [stop_id] and paper.stops() == [(6, 50.0)]


def test_a_cut_stop_is_replaced_before_the_next_decision_when_nothing_ran_at_the_close(world):
    paper = world(AAA=10)
    _cut_on_monday(paper)
    paper.run(MON, "10:15", "10:20")
    paper.at(TUE, "09:00")
    decided = []
    paper.algorithm._decide_session_now = lambda now: decided.append(list(paper.broker.cancels))
    paper.algorithm._decide_session()
    (cut,) = paper.broker.cancels
    assert decided == [[cut]]
    paper.broker.confirm_cancel(cut)
    assert paper.stops() == [(6, 50.0)]


def test_a_cut_stop_with_a_change_in_flight_is_cancelled_once_that_is_answered(world):
    paper = world(AAA=10)
    _cut_on_monday(paper)
    paper.run(MON, "10:15", "16:01")
    protection = paper.algorithm._live_protection()
    protection.changes["AAA"] = change = MagicMock()
    protection.run = lambda work: work()  # the change's own answers aren't this test's
    paper.run(MON, "16:01", "16:03")
    assert paper.broker.cancels == []
    del protection.changes["AAA"], protection.run
    assert change.method_calls == []
    paper.run(MON, "16:03", "16:04")
    assert len(paper.broker.cancels) == 1 and paper.stops() == [(6, 50.0)]


@pytest.mark.parametrize("why", ["halted", "suspect"])
def test_a_cut_stop_stays_while_the_ticker_gets_no_stop_action(world, why):
    paper = world(AAA=10)
    _cut_on_monday(paper)
    paper.run(MON, "10:15", "16:01")
    protection = paper.algorithm._live_protection()
    if why == "halted":
        protection.halted = True
    else:
        protection.suspect["AAA"] = "made up"
    protection.run = lambda work: work()
    paper.run(MON, "16:01", "16:04")
    assert paper.broker.cancels == []


def test_an_order_left_from_a_missed_close_expires_before_the_next_sessions_minutes(world):
    paper = world()
    paper.place("moo", 5)
    paper.run(WED, "09:30", "09:32")
    thursday = WED + timedelta(days=1)
    paper.trade("AAA", "09:30", 50.0, 51.0, 49.0, 50.5, day=thursday)
    paper.run(thursday, "09:31", "09:33")
    assert paper.fills == []
    assert [line[1] for line in _expired(paper)] == ["2025-06-04"]
    assert _alerts(paper) == [("never_filled", "AAA", "2025-06-04")]


def test_a_stop_limit_left_from_a_missed_close_says_why_from_its_own_sessions_minutes(world):
    paper = world()
    paper.place("stop_limit_day", 5, stop=52.0, limit=53.0)
    paper.trade("AAA", "09:30", 50.0, 51.0, 49.0, 50.5)
    paper.run(WED, "09:30", "09:32")
    thursday = WED + timedelta(days=1)
    paper.trade("AAA", "09:30", 60.0, 61.0, 59.0, 60.5, day=thursday)
    paper.run(thursday, "09:31", "09:33")
    (line,) = [line for line in _lines(paper.results / "sessions" / "index.json") if line["kind"] == "expired"]
    assert line["unfilled"] == {
        "session": "2025-06-04", "outcome": "never_triggered", "reason": "the high 51 stayed below the stop 52",
        "open": 50.0, "high": 51.0, "stop": 52.0, "limit": 53.0}


def test_a_closed_day_starts_no_session(world):
    paper = world()
    paper.run(date(2025, 6, 7), "09:30", "09:31")  # a Saturday
    paper.at(MON, "09:00")
    paper.place("moo", 5)
    paper.down = {"AAA"}
    paper.run(MON, "09:30", "09:40")
    paper.run(MON, "16:01", "16:03")
    assert _alerts(paper) == [("price_source", None, None), ("never_filled_failing", "AAA", "2025-06-09")]


# ----- the price source's alert ----------------------------------------------------------------------


def test_an_outage_alerts_once_and_the_order_it_covered_says_so(world):
    paper = world()
    paper.place("moo", 5)
    paper.down = {"AAA"}
    paper.run(WED, "09:30", "09:35")
    assert _alerts(paper) == []  # four asks
    paper.run(WED, "09:35", "10:30")
    assert _alerts(paper) == [("price_source", None, None)]
    paper.down = set()
    paper.run(WED, "10:30", "16:03")
    assert _alerts(paper) == [("price_source", None, None), ("never_filled_failing", "AAA", "2025-06-04")]


def test_a_stock_that_has_not_traded_is_no_outage(world):
    paper = world(AAA=10)
    paper.run(WED, "09:30", "10:30")
    assert len(paper.asks) == 59 and _alerts(paper) == []


T0 = datetime(2025, 6, 4, 13, 31, tzinfo=timezone.utc)


def _note(outage, minute, asked, silent):
    return outage.note(T0 + timedelta(minutes=minute), asked, silent)


def test_an_answer_ends_an_outage_and_the_next_one_alerts_again():
    outage = paper_clock.PriceOutage()
    outage.start(WED)
    assert [_note(outage, i, ["A", "B"], ["A"]) for i in range(6)] == [[], [], [], [], ["A"], []]
    assert _note(outage, 6, ["A", "B"], []) == []
    assert [_note(outage, i, ["A", "B"], ["A"]) for i in range(7, 12)] == [[], [], [], [], ["A"]]
    assert outage.failing("A", WED) and not outage.failing("B", WED)
    assert not outage.failing("A", WED + timedelta(days=1))


def test_an_outage_over_the_close_is_not_alerted_again_and_a_short_one_starts_over():
    outage = paper_clock.PriceOutage()
    outage.start(WED)
    for i in range(5):
        _note(outage, i, ["A", "B"], ["A", "B"] if i > 2 else ["A"])
    day = 24 * 60
    outage.start(WED + timedelta(days=1))
    assert not outage.failing("A", WED + timedelta(days=1))
    assert [_note(outage, day + i, ["A", "B"], ["A", "B"]) for i in range(5)] == [[], [], [], [], ["A", "B"]]
    assert outage.failing("A", WED + timedelta(days=1))


def test_a_stock_no_longer_asked_for_leaves_the_outage():
    outage = paper_clock.PriceOutage()
    outage.start(WED)
    for i in range(5):
        _note(outage, i, ["A"], ["A"])
    _note(outage, 5, [], [])
    assert _note(outage, 6, ["A"], ["A"]) == []
    assert _note(outage, 11, ["A"], ["A"]) == ["A"]


# ----- the words, and the start ----------------------------------------------------------------------


def test_the_alerts_words_are_the_agreed_ones():
    words = paper_clock.never_filled_words
    assert words("AAA", 5, "2025-06-04", failing=True) == (
        "AAA: the order to buy 5 shares at the open on 2025-06-04 was never filled, and it expired at the close. "
        "SigmaRail got no live price for AAA during that session, and its price source was failing for at least part of "
        "it. The order isn't carried over: the strategy's next decision decides whether to place a new one. Check that "
        "live prices are working before the next session; the price source alert says how.")
    assert words("AAA", -5, "2025-06-04", failing=False) == (
        "AAA: the order to sell 5 shares at the open on 2025-06-04 was never filled, and it expired at the close, so the "
        "shares are still held. SigmaRail got no live price for AAA during that session. If a protective stop was "
        "cancelled or reduced for this sale, it is placed again for all the shares and works from the next session. The "
        "order isn't carried over: the strategy's next decision decides whether to place a new one. You don't need to do "
        "anything.")
    assert words("AAA", -5, "2025-06-04", failing=True) == (
        "AAA: the order to sell 5 shares at the open on 2025-06-04 was never filled, and it expired at the close, so the "
        "shares are still held. SigmaRail got no live price for AAA during that session, and its price source was failing "
        "for at least part of it. If a protective stop was cancelled or reduced for this sale, it is placed again for all "
        "the shares and works from the next session. The order isn't carried over: the strategy's next decision decides "
        "whether to place a new one. Check that live prices are working before the next session; the price source alert "
        "says how.")
    assert paper_clock.price_source_words(list("ABCDEFG")) == (
        "SigmaRail has had no answer from its live price source for five minutes for: A, B, C, D, E and 2 more. Until "
        "prices come back, orders and protective stops for these stocks can't fill, and a stop price reached in the "
        "meantime can be missed. SigmaRail keeps asking each minute. Check that the server is online, that the price "
        "provider has no outage, and that the key for market prices still works. If you don't run the server, tell "
        "whoever does.")
    assert "for: A, B, C, D, E. Until" in paper_clock.price_source_words(list("ABCDE"))


@pytest.mark.parametrize("is_paper", [True, False])
def test_only_a_paper_run_schedules_the_ask(harness, monkeypatch, is_paper):  # noqa: F811
    for name in ("AccountType", "Resolution", "DataNormalizationMode", "_security_initializer_for", "_brokerage_name",
                 "_live_brokerage_model", "AlpacaBrokerageModel", "DefaultBrokerageModel", "_enable_close_fills",
                 "_decision_time_rule"):
        monkeypatch.setattr(harness, name, MagicMock(), raising=False)
    monkeypatch.setattr(harness, "_trading_sessions", lambda *args: 1)
    monkeypatch.setattr(harness, "_paper_price_source", lambda: "the source")
    package = types.SimpleNamespace(
        strategy=SPY_DOC, params={"target": 0.5}, package_hash="sha256:p", run_spec=MagicMock(
            is_paper=is_paper, cash=100_000, benchmark="SPY", start=WED, end=None if is_paper else WED),
        capture={"kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker"],
                 "members": {"2025-06-03": [{"ticker": "SPY"}]}})
    monkeypatch.setattr(harness, "load_run_package", lambda *args, **kwargs: package)
    monkeypatch.setattr(harness, "resolve_package_path", lambda *args: "x")
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm.LiveMode = is_paper
    for name in ("GetParameter", "Log", "SetStartDate", "SetEndDate", "SetCash", "SetTimeZone", "SetBrokerageModel",
                 "SetSecurityInitializer", "AddEquity", "SetBenchmark", "Schedule", "DateRules", "TimeRules",
                 "Securities", "Settings", "_restore_splits", "ObjectStore"):
        setattr(algorithm, name, MagicMock())
    algorithm.Time = datetime(2025, 6, 4, 9, 0)
    algorithm.ObjectStore.ContainsKey.return_value = False
    algorithm.TimeRules.Every = lambda every: every

    algorithm.Initialize()

    asks = [call.args[1] for call in algorithm.Schedule.On.call_args_list if call.args[2] == algorithm._price_pass]
    assert asks == ([timedelta(seconds=5)] if is_paper else [])
    assert getattr(algorithm, "_price_source", None) == ("the source" if is_paper else None)


def test_the_price_source_comes_from_the_containers_settings(harness, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.delenv(paper_clock.PRICE_SOURCE_ENV, raising=False)
    monkeypatch.delenv(paper_clock.DATA_KEY_ENV, raising=False)
    with pytest.raises(RuntimeError, match="SIGMARAIL_PAPER_PRICE_SOURCE and SIGMARAIL_ALPACA_CREDENTIALS_FILE"):
        harness._paper_price_source()
    keys = tmp_path / "key.json"
    keys.write_text('{"api_key": "made-up-id", "api_secret": ""}')
    monkeypatch.setenv(paper_clock.PRICE_SOURCE_ENV, "alpaca_iex")
    monkeypatch.setenv(paper_clock.DATA_KEY_ENV, str(keys))
    with pytest.raises(RuntimeError, match="has no api_key and api_secret") as refused:
        harness._paper_price_source()
    assert "made-up-id" not in str(refused.value)
    keys.write_text('{"api_key": "made-up-id", "api_secret": "made-up-secret"}')
    source = harness._paper_price_source()
    assert (source.name, source._keys) == ("alpaca_iex", Keys("made-up-id", "made-up-secret"))
    monkeypatch.setenv(paper_clock.PRICE_SOURCE_ENV, "other")
    with pytest.raises(ValueError, match="unknown minute price source 'other'"):
        harness._paper_price_source()
