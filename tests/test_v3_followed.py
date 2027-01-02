"""The stocks a backtest has LEAN simulate: those ordered or held, and what LEAN is given for them (#1669).

``_Lean`` keeps securities as LEAN does: one dropped stays readable but counts in no total until it is
added again. What LEAN itself does with a subscription (fills at the open and the close, dividends,
splits) a fake can't show; the runs compared on #1669 show that.
"""

from __future__ import annotations

import sys
import types
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from sigmarail_lab.run_failure import failure_reason
from sigmarail_lab.v3 import followed, price_loading
from sigmarail_lab.v3.decision import Bar
from sigmarail_lab.v3.followed import FollowedStocks
from sigmarail_lab.v3.holdings import Holdings
from sigmarail_lab.v3.order_log import OrderLog
from sigmarail_lab.v3.runtime import Capture, CaptureFileError
from tests.test_v3_lean_harness_unpriced import harness  # noqa: F401
from tests.test_v3_run_files import _Symbol

MON, TUE, WED, THU = (date(2032, 3, day) for day in (1, 2, 3, 4))


class _Totals(SimpleNamespace):
    """A security's holding totals, which LEAN changes only by adding."""

    def __init__(self):
        super().__init__(Quantity=0, TotalFees=0, TotalDividends=0, Profit=0, TotalSaleVolume=0)

    def AddNewFee(self, value):
        self.TotalFees += value

    def AddNewDividend(self, value):  # LEAN counts a dividend as profit too
        self.TotalDividends += value
        self.Profit += value

    def AddNewProfit(self, value):
        self.Profit += value

    def AddNewSale(self, value):
        self.TotalSaleVolume += value


class _Securities(dict):
    def __init__(self):
        super().__init__()
        self.counted = set()

    def Add(self, symbol, security):
        self.setdefault(symbol, security)
        self.counted.add(symbol)


class _Lean:
    """The harness's side of ``FollowedStocks``, over a fake engine."""

    def __init__(self, bars, actions=None, next_splits=None):
        days = [d.isoformat() for d in (MON, TUE, WED, THU)]
        capture = Capture.from_json({
            "kind": "sigmarail.universe_capture", "version": 2, "fields": ["ticker"],
            "members": {d: [{"ticker": t} for t in bars.get(d, {})] for d in days},
            "others": {}, "classification": {}, "query_sql_hash": "sha256:q",
            "bars": {d: {t: None if b is None else dict(zip(("open", "high", "low", "closeunadj", "volume"), b))
                         for t, b in bars.get(d, {}).items()} for d in days},
            "actions": actions or {}, "next_splits": next_splits if next_splits is not None else {d: {} for d in days}})
        self.added, self.removed, self.queries, self.own_bars, self.orders = [], [], [], {}, {}
        self.asked = []
        self.Securities, self._symbols, self._last_bars = _Securities(), {}, {}
        self._fills_since_decision, self._anchor = [], _Symbol("sym-SPY")
        self._runtime = SimpleNamespace(capture=capture, tickers_followed=lambda: (set(), set()))
        self._holdings = Holdings([], lambda t: SimpleNamespace(
            quantity=self.Securities[self._symbols[t]].Holdings.Quantity))
        self._subscribe("SPY")
        self.added.clear()

    def _subscribe(self, ticker, **options):
        symbol = _Symbol(f"sym-{ticker}")
        self.added.append((ticker, options))
        if symbol not in self.Securities:
            self.Securities.Add(symbol, SimpleNamespace(Symbol=symbol, Holdings=_Totals(), last=None))
            self.Securities[symbol].SetMarketPrice = lambda bar, s=self.Securities[symbol]: setattr(s, "last", bar)
        return symbol

    def RemoveSecurity(self, symbol):
        self.removed.append(symbol.Value)
        self.Securities.counted.discard(symbol)
        self.Securities[symbol].last, self.Securities[symbol].Holdings = None, _Totals()

    def _ticker_of(self, symbol):
        return symbol.Value

    def _last_bar_of(self, security):
        return None if security.last is None else (security.last.session.isoformat(), security.last)

    def _order_log(self):
        return OrderLog(self.orders)

    def _preload_prices(self, tickers):
        self.queries.append(list(tickers))

    def session(self, day):
        """The benchmark has the day's bar, as it has in every session."""
        self.Securities[self._anchor].last = Bar(day, 500.0, 500.0, 500.0, 500.0, 1.0)

    def day_bars(self, symbols, day):
        self.asked.append((sorted(s.Value for s in symbols), day))
        found = {t: b for t, b in self.own_bars.get(day, {}).items() if _Symbol(f"sym-{t}") in symbols}
        return {t: SimpleNamespace(session=day, Open=b[0], High=b[1], Low=b[2], Close=b[3], Volume=b[4])
                for t, b in found.items()}


def _trade_bar(symbol, bar, ratio):
    return Bar(bar.session, bar.open / ratio, bar.high / ratio, bar.low / ratio, bar.close / ratio, bar.volume * ratio)


def _made(bars, listed=None, **capture):
    lean = _Lean({d.isoformat(): rows for d, rows in bars.items()}, **capture)
    stocks = FollowedStocks(lean, None, _trade_bar, lean.day_bars, (listed or {}).get)
    return lean, stocks


def _decide(stocks, day, mode, ordered=()):
    """One decision, in the harness's order; what it read."""
    stocks.read_splits(day, mode)
    read = stocks.bars(day), stocks.splits()
    stocks.release(ordered)
    stocks.follow(ordered, mode)
    return read


def _order(lean, ticker, order_type, status="pending"):
    lean.orders[len(lean.orders) + 1] = {
        "order_id": len(lean.orders) + 1, "symbol": ticker, "quantity": 5, "order_type": order_type,
        "status": status, "submitted_for": "2032-03-02", "events": []}


A_MON, A_TUE, A_WED = (10.0, 11.0, 9.0, 10.5, 1000.0), (11.0, 12.0, 10.0, 11.5, 2000.0), (12.0, 13.0, 11.0, 12.5, 3000.0)


# ----- the first order -----------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["before_open", "at_close"])  # filled at the next open, or at this close
def test_a_stock_is_subscribed_when_ordered_with_the_decisions_bar(mode):
    lean, stocks = _made({MON: {"A": A_MON, "B": A_TUE}})

    assert _decide(stocks, MON, mode, ["A"]) == ({"A": Bar(MON, *A_MON), "B": Bar(MON, *A_TUE)}, {})

    # Extended hours: LEAN then reads the next session's split or dividend, as for a stock followed before.
    assert lean.added == [("A", {"extendedMarketHours": True})]
    assert lean.Securities["sym-A"].last == Bar(MON, *A_MON)
    assert lean._symbols == {"A": "sym-A"} and lean._last_bars == {"A": Bar(MON, *A_MON)}
    assert "sym-A" in lean.Securities.counted


def test_an_order_the_session_before_a_split_has_its_bar_in_the_new_shares():
    """LEAN has applied the split when a decision before the open orders; at the close it hasn't."""
    capture = {"next_splits": {"2032-03-01": {"A": 2.0}, "2032-03-02": {}}}
    lean, stocks = _made({MON: {"A": A_MON}}, **capture)
    bars, splits = _decide(stocks, MON, "before_open", ["A"])
    assert (bars["A"], splits) == (Bar(MON, *A_MON), {"A": 2.0})  # the decision restates its own copy
    assert lean.Securities["sym-A"].last == Bar(MON, 5.0, 5.5, 4.5, 5.25, 2000.0)

    lean, stocks = _made({MON: {"A": A_MON}}, **capture)
    assert _decide(stocks, MON, "at_close", ["A"])[1] == {}
    assert lean.Securities["sym-A"].last == Bar(MON, *A_MON)


def test_the_bar_lean_is_given_runs_from_the_sessions_open_to_its_close(harness):  # noqa: F811
    harness.TradeBar = lambda *values: values
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm._anchor = "SPY"
    hours = SimpleNamespace(GetNextMarketOpen=lambda at, extended: at + timedelta(hours=9, minutes=30),
                            GetNextMarketClose=lambda at, extended: at.replace(hour=13, minute=0))  # a short session
    algorithm.Securities = {"SPY": SimpleNamespace(Exchange=SimpleNamespace(Hours=hours))}

    assert algorithm._session_trade_bar("sym-A", Bar(MON, *A_MON), 2.0) == (
        datetime(2032, 3, 1, 9, 30), "sym-A", 5.0, 5.5, 4.5, 5.25, 2000.0, timedelta(hours=3, minutes=30))


def test_the_sessions_own_bars_are_asked_for_in_regular_hours(harness):  # noqa: F811
    """A stock subscribed with extended hours would otherwise get a bar that starts before the order."""
    asked = []

    class _History:
        def __getitem__(self, kind):
            return lambda *args, **named: asked.append((args, named)) or [
                SimpleNamespace(Values=[SimpleNamespace(Symbol=_Symbol("sym-A"), Open=11.0)])]

    harness.TradeBar, harness.Resolution = "bars", SimpleNamespace(Daily="daily")
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm.History, algorithm._ticker_of = _History(), lambda symbol: symbol.Value

    assert algorithm._lean_day_bars(["sym-A"], TUE)["A"].Open == 11.0
    assert asked == [((["sym-A"], datetime(2032, 3, 2), datetime(2032, 3, 3), "daily"),
                      {"fillForward": False, "extendedMarketHours": False})]


def test_lean_has_the_bars_before_it_looks_at_the_orders_and_charges_no_interest(harness):  # noqa: F811
    asked = []
    model = harness._bars_before_orders(SimpleNamespace(give_bars=lambda: asked.append("bars")))
    assert model.ApplyMarginInterestRate("parameters") is None
    assert asked == ["bars"]


def test_a_benchmark_that_is_ordered_keeps_its_subscription():
    lean, stocks = _made({MON: {"SPY": A_MON}, TUE: {"SPY": A_TUE}})
    _decide(stocks, MON, "at_close", ["SPY"])
    assert lean._symbols == {"SPY": "sym-SPY"}
    _decide(stocks, TUE, "at_close")
    assert lean._symbols == {} and (lean.added, lean.removed) == ([], [])


# ----- a session with no bar, or one the subscription began after ---------------------------------------


def test_an_order_before_the_open_gets_the_sessions_own_bar_from_lean():
    """The subscription starts after that bar, so the stock's security doesn't get it."""
    lean, stocks = _made({MON: {"A": A_MON}})
    _decide(stocks, MON, "before_open", ["A"])
    lean.session(TUE)
    lean.own_bars = {TUE: {"A": A_TUE}}

    stocks.give_bars()

    given = lean.Securities["sym-A"].last
    assert (given.session, given.Open, given.High, given.Low, given.Close, given.Volume) == (TUE, *A_TUE)
    stocks.repeat_bars()
    assert lean._last_bars["A"] == Bar(TUE, *A_TUE)
    assert lean.asked == [(["A"], TUE)]  # one question for the session


def test_a_stock_with_no_bar_on_its_first_day_repeats_the_last_one_until_its_own_come():
    lean, stocks = _made({MON: {"A": A_MON, "B": A_TUE}})
    _decide(stocks, MON, "at_close", ["A", "B"])
    lean.session(TUE)
    lean.own_bars = {TUE: {"B": A_WED}}

    stocks.give_bars()  # asks for both at once
    assert lean.asked == [(["A", "B"], TUE)]
    assert lean.Securities["sym-A"].last == Bar(TUE, 10.0, 11.0, 9.0, 10.5, 0.0)
    stocks.repeat_bars()
    assert lean._last_bars == {"A": Bar(TUE, 10.0, 11.0, 9.0, 10.5, 0.0), "B": Bar(TUE, *A_WED)}

    lean.session(WED)
    lean.Securities["sym-A"].last = Bar(WED, *A_WED)  # its subscription's first
    stocks.repeat_bars()
    lean.session(THU)
    stocks.give_bars()
    assert lean.Securities["sym-A"].last == Bar(WED, *A_WED)  # LEAN repeats it from now on


# ----- while a stock isn't followed ----------------------------------------------------------------------


def test_the_rules_read_every_stocks_bar_and_a_day_without_one_repeats_the_last():
    lean, stocks = _made({MON: {"A": A_MON, "N": None}, TUE: {"A": None, "B": A_TUE}, WED: {"A": None}})
    assert _decide(stocks, MON, "at_close")[0] == {"A": Bar(MON, *A_MON)}  # N has never had a price
    assert _decide(stocks, TUE, "at_close")[0] == {"A": Bar(TUE, 10.0, 11.0, 9.0, 10.5, 0.0), "B": Bar(TUE, *A_TUE)}
    assert _decide(stocks, WED, "at_close")[0] == {
        "A": Bar(WED, 10.0, 11.0, 9.0, 10.5, 0.0), "B": Bar(WED, 11.0, 12.0, 10.0, 11.5, 0.0)}
    assert lean.added == lean.queries == []


def test_splits_of_a_stock_not_followed_reach_the_next_decision_and_dividends_do_not():
    actions = {"2032-03-02": {"A": [{"action": "dividend", "value": 0.5}, {"action": "split", "value": 2.0},
                                    {"action": "split", "value": 3.0}],
                              "B": [{"action": "dividend", "value": 0.25}]}}
    lean, stocks = _made({TUE: {"A": A_TUE, "B": A_TUE}, WED: {"A": A_WED}}, actions=actions)
    assert _decide(stocks, TUE, "at_close")[1] == {"A": 6.0}
    assert _decide(stocks, WED, "at_close")[1] == {}  # once

    # A decision that was skipped leaves the split for the next.
    lean, stocks = _made({TUE: {"A": A_TUE}, WED: {"A": A_WED}}, actions=actions)
    stocks.read_splits(TUE, "at_close")
    assert _decide(stocks, WED, "at_close")[1] == {"A": 6.0}

    # LEAN gives a followed stock's itself.
    lean, stocks = _made({MON: {"A": A_MON}, TUE: {"A": A_TUE}}, actions=actions)
    _decide(stocks, MON, "at_close", ["A"])
    stocks.read_splits(TUE, "at_close")
    assert stocks.splits() == {}


def test_a_stock_has_no_bar_or_split_outside_its_listing_dates():
    lean, stocks = _made({MON: {"A": A_MON, "B": A_MON}, TUE: {"A": A_TUE, "B": A_TUE}, WED: {"A": A_WED, "B": A_WED}},
                         listed={"A": (TUE, TUE)}, next_splits={d.isoformat(): {"A": 2.0} for d in (MON, TUE, WED)})
    read = [_decide(stocks, day, "before_open") for day in (MON, TUE, WED)]
    assert [sorted(bars) for bars, _ in read] == [["B"], ["A", "B"], ["B"]]
    assert [splits for _, splits in read] == [{}, {"A": 2.0}, {}]


def test_a_file_without_the_next_splits_stops_a_decision_before_the_open():
    _, stocks = _made({MON: {"A": A_MON}}, next_splits={})
    with pytest.raises(CaptureFileError, match="^capture/2032-03-01.json does not say which splits come next"):
        stocks.read_splits(MON, "before_open")


# ----- letting go, and coming back ------------------------------------------------------------------------


def test_a_stock_sold_out_is_dropped_and_a_rebuy_keeps_its_totals():
    lean, stocks = _made({MON: {"A": A_MON}, TUE: {"A": A_TUE}, WED: {"A": A_WED}})
    _decide(stocks, MON, "at_close", ["A"])
    held = lean.Securities["sym-A"].Holdings
    held.Quantity = 5
    lean._holdings.changed("A")
    lean._last_bars["A"] = Bar(TUE, *A_TUE)
    _decide(stocks, TUE, "at_close")
    assert lean.removed == []  # held

    held.Quantity = 0
    held.AddNewFee(2.5), held.AddNewDividend(4.0), held.AddNewProfit(30.0), held.AddNewSale(625.0)
    lean._holdings.changed("A")
    _decide(stocks, TUE, "at_close")
    assert lean.removed == ["A"] and lean._symbols == lean._last_bars == {}
    assert lean.Securities.counted == {"sym-SPY"}

    _decide(stocks, WED, "at_close", ["A"])
    again = lean.Securities["sym-A"].Holdings
    assert again is not held
    assert (again.TotalFees, again.TotalDividends, again.Profit, again.TotalSaleVolume) == (2.5, 4.0, 34.0, 625.0)
    assert lean.Securities["sym-A"].last == Bar(WED, *A_WED)
    # LEAN itself would count it from its next step: the account's value would lack a fill at this close.
    assert lean.Securities.counted == {"sym-SPY", "sym-A"}


@pytest.mark.parametrize("order_type", ["limit_day", "stop_day", "protective_stop"])
def test_a_working_order_keeps_its_stock_followed(order_type):
    lean, stocks = _made({MON: {"A": A_MON}, TUE: {"A": A_TUE}, WED: {"A": A_WED}})
    _decide(stocks, MON, "at_close", ["A"])
    _order(lean, "A", order_type)
    _decide(stocks, TUE, "at_close")
    assert lean._symbols == {"A": "sym-A"}

    lean.orders[1]["status"] = "canceled"
    _decide(stocks, WED, "at_close")
    assert lean._symbols == {} and lean.removed == ["A"]


def test_a_stock_with_a_fill_to_count_or_about_to_be_ordered_stays():
    lean, stocks = _made({MON: {"A": A_MON, "B": A_MON, "C": A_MON, "D": A_MON}})
    _decide(stocks, MON, "at_close", ["A", "B", "C", "D"])
    lean._fills_since_decision = [SimpleNamespace(symbol="A")]
    lean._runtime.tickers_followed = lambda: ({"B"}, {"D"})  # B held by the strategy's book, D only signalled
    stocks.release(["C"])
    assert list(lean._symbols) == ["A", "B", "C"] and lean.removed == ["D"]


# ----- the prices that are loaded --------------------------------------------------------------------------


def test_an_order_loads_the_days_other_stocks_with_it_once():
    lean, stocks = _made({MON: {"A": A_MON, "B": A_MON, "C": A_MON}, TUE: {"A": A_TUE, "B": A_TUE, "D": A_TUE}})
    _decide(stocks, MON, "at_close", ["B"])
    _decide(stocks, TUE, "at_close", ["A"])  # loaded already
    _decide(stocks, TUE, "at_close", ["D"])
    assert [sorted(query) for query in lean.queries] == [["A", "B", "C"], ["D"]]


def test_the_stocks_used_longest_ago_are_let_go_and_a_followed_one_never(monkeypatch):
    gone = []
    monkeypatch.setattr(followed, "evict_prices", lambda provider, tickers: gone.append(list(tickers)))
    monkeypatch.setattr(followed, "PRICES_KEPT", 4)
    lean, stocks = _made({MON: {"A": A_MON}})
    stocks._loaded = dict.fromkeys(["X", "A", "Z", "Y"])
    lean._symbols["A"] = "sym-A"  # held
    stocks._bars = dict.fromkeys(["E", "D", "Y"])
    stocks._load(["D"])

    assert lean.queries == [["E", "D"]]
    assert gone == [["X", "Z"]]
    assert list(stocks._loaded) == ["A", "Y", "E", "D"]


def test_a_day_with_more_stocks_than_are_kept_loads_no_more_than_that(monkeypatch):
    gone = []
    monkeypatch.setattr(followed, "evict_prices", lambda provider, tickers: gone.append(list(tickers)))
    monkeypatch.setattr(followed, "PRICES_KEPT", 3)
    lean, stocks = _made({MON: {"A": A_MON}})
    stocks._bars = dict.fromkeys(["F", "E", "D", "C", "B"])
    for ticker in ("E", "F", "B"):
        stocks._load([ticker])

    # The day's others fill the room once; after that an order loads its own stock alone.
    assert lean.queries == [["B", "C", "E"], ["F"], ["B"]]
    assert gone == [[], ["B"], ["C"]]
    assert len(stocks._loaded) == 3


class _Private:
    """The engine's data provider seen through .NET reflection."""

    def __init__(self, **fields):
        self._fields = fields

    def GetType(self):
        return SimpleNamespace(GetField=lambda name, flags: SimpleNamespace(
            GetValue=lambda provider: provider._fields[name]) if name in self._fields else None)


class _Dictionary(dict):
    def Remove(self, key):
        self.pop(key, None)


@pytest.fixture
def dotnet(monkeypatch):
    reflection = types.ModuleType("System.Reflection")
    reflection.BindingFlags = SimpleNamespace(NonPublic=1, Instance=2, Static=4)
    collections = types.ModuleType("System.Collections")
    collections.IDictionary = lambda value: value
    monkeypatch.setitem(sys.modules, "System", types.ModuleType("System"))
    monkeypatch.setitem(sys.modules, "System.Reflection", reflection)
    monkeypatch.setitem(sys.modules, "System.Collections", collections)


def test_prices_let_go_leave_the_engines_two_caches(dotnet):
    bars = _Dictionary({"equity/usa/daily/a.zip": 1, "equity/usa/daily/b.zip": 2})
    factors = _Dictionary({"equity/usa/factor_files/a.csv": 3, "equity/usa/factor_files/b.csv": 4})
    price_loading.evict_prices(_Private(_zipBytesCache=bars, _factorFileCache=factors), ["A"])
    assert (bars, factors) == ({"equity/usa/daily/b.zip": 2}, {"equity/usa/factor_files/b.csv": 4})

    with pytest.raises(RuntimeError, match="^this engine's ClickHouse data provider has no _zipBytesCache$"):
        price_loading.evict_prices(_Private(), ["A"])


# ----- splits and dividends the engine could not read --------------------------------------------------------


def test_a_failed_read_of_the_splits_and_dividends_stops_the_backtest(dotnet):
    price_loading.check_actions_loaded(None)
    price_loading.check_actions_loaded(_Private(_actionsUnavailableLogged=0))
    with pytest.raises(price_loading.ActionsNotLoaded) as stopped:
        price_loading.check_actions_loaded(_Private(_actionsUnavailableLogged=1))
    assert str(stopped.value) == ("ClickHouseDataProvider could not read the splits and dividends, so this "
                                  "backtest was stopped. Start it again.")
    # Studio says the data service failed, not the strategy, and that another try may help.
    reason = failure_reason("failed", f"lean exited rc=1: ActionsNotLoaded : {stopped.value}")
    assert (reason["code"], reason["retry_may_help"]) == ("data_service_error", True)


def test_a_read_that_fails_after_the_last_decision_still_fails_the_run(harness, dotnet):  # noqa: F811
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm._provider = _Private(_actionsUnavailableLogged=1)
    algorithm.Time = datetime(2032, 3, 4, 16, 0)
    written = []
    algorithm._write_sessions_artifact = lambda failure=None: written.append(failure)

    with pytest.raises(price_loading.ActionsNotLoaded):
        algorithm.OnEndOfAlgorithm()
    assert written == [{"session": "2032-03-04", "error": (
        "ActionsNotLoaded: ClickHouseDataProvider could not read the splits and dividends, so this "
        "backtest was stopped. Start it again.")}]
