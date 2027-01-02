"""A backtest's session reads only what can have changed (#1669), and answers as reading all does."""

from __future__ import annotations

import types
from datetime import date

import pytest

from sigmarail_lab.run_failure import failure_reason
from sigmarail_lab.v3 import price_loading
from sigmarail_lab.v3.decision import Position
from sigmarail_lab.v3.holdings import Holdings
from sigmarail_lab.v3.order_log import OrderLog
from sigmarail_lab.v3.price_loading import preload_prices
from tests.test_v3_at_close import D, _algorithm, _close, _fill_event, _Keyed, harness  # noqa: F401


class _Record(dict):
    """An order record that counts the times its status is read."""

    reads = 0

    def get(self, key, default=None):
        type(self).reads += key == "status"
        return super().get(key, default)


@pytest.fixture(autouse=True)
def _no_reads():
    _Record.reads = 0


def _order(order_id, symbol="AAA", status="filled", day="2024-12-02", order_type="moc", event_days=()):
    return _Record(order_id=order_id, symbol=symbol, quantity=10, order_type=order_type, status=status,
                   submitted_for=day, events=[{"time": f"{d}T16:00:00", "message": "", "fill_quantity": 0}
                                              for d in event_days])


def _ids(log):
    return ([s.order_id for s in log.pending()], {t: s.order_id for t, s in log.last_by_symbol().items()},
            [r["order_id"] for r in log.open_records()])


@pytest.mark.parametrize("rescan", [False, True])
def test_the_log_answers_with_the_open_the_last_and_the_days_orders(rescan):
    log = OrderLog(rescan=rescan)
    log[1] = _order(1, "BBB", "pending")
    log[2] = _order(2, "AAA", "filled", event_days=["2024-12-02"])
    log[3] = _order(3, "AAA", "pending", order_type="protective_stop")
    log[-1] = _order(-1, "AAA", "rejected", day="2024-12-03")
    # The stop is open but no decision waits on it; the refused order is AAA's last, whatever its id.
    assert _ids(log) == ([1], {"BBB": 1, "AAA": -1}, [1, 3])
    assert list(log.last_by_symbol()) == ["BBB", "AAA"]
    assert [r["order_id"] for r in log.of_day("2024-12-02")] == [1, 2, 3]

    # An open order changes through any reference; it was decided on the 2nd and filled on the 3rd.
    record = next(r for r in log.values() if r["order_id"] == 1)
    record["status"] = "filled"
    record["events"].append({"time": "2024-12-03T16:00:00", "message": "done", "fill_quantity": 10})
    assert _ids(log) == ([], {"BBB": 1, "AAA": -1}, [3])
    assert log.last_by_symbol()["BBB"].message == "done"
    assert [r["order_id"] for r in log.of_day("2024-12-03")] == [-1, 1]

    # A closed order changes when read by its id, as an order event does.
    log.get(2)["events"].append({"time": "2024-12-04T16:00:00", "message": "", "fill_quantity": 0})
    assert [r["order_id"] for r in log.of_day("2024-12-04")] == [2]


@pytest.mark.parametrize("rescan", [False, True])
def test_an_order_recorded_before_its_type_becomes_a_stop(rescan):
    """LEAN's event can come before the intent: the order before it is then the ticker's last again."""
    log = OrderLog({1: _order(1), 2: _order(2, status="pending")}, rescan=rescan)
    assert _ids(log) == ([2], {"AAA": 2}, [2])
    log[2]["order_type"] = "protective_stop"
    assert _ids(log) == ([], {"AAA": 1}, [2])


def _reads_of_a_session(past, rescan=False):
    log = OrderLog({i: _order(i, f"T{i}") for i in range(1, past + 1)}, rescan=rescan)
    log[past + 1] = _order(past + 1, "AAA", "pending", day="2024-12-03")
    _ids(log), log.of_day("2024-12-03")
    _Record.reads = 0
    answer = _ids(log)[0], [r["order_id"] for r in log.of_day("2024-12-03")]
    assert answer == ([past + 1], [past + 1])
    return _Record.reads


def test_a_sessions_reads_do_not_grow_with_the_orders_already_closed():
    assert _reads_of_a_session(10) == _reads_of_a_session(1000) == 4  # the one open order, once an answer
    assert _reads_of_a_session(1000, rescan=True) > 4000  # live and on paper, every order each time


def test_a_live_runs_answers_are_not_rebuilt_under_another_thread():
    """The broker's thread can ask while the algorithm's thread reads an earlier answer."""
    log = OrderLog({1: _order(1), 2: _order(2, status="pending")}, rescan=True)
    kept = (log._states, log._by_day, log._last, log._days)
    before = [(id(part), len(part)) for part in kept]
    _ids(log)
    assert [(id(part), len(part)) for part in (log._states, log._by_day, log._last, log._days)] == before


def test_holdings_read_again_what_is_held_or_had_an_event():
    shares, read = {"A": 0, "B": 5, "C": 0}, []

    def reader(ticker):
        read.append(ticker)
        return Position(ticker, shares[ticker], 1.0)

    holdings = Holdings(shares, reader)
    assert [(t, p.quantity) for t, p in holdings.positions().items()] == [("A", 0), ("B", 5), ("C", 0)]
    assert sorted(read) == ["A", "B", "C"]
    read.clear()
    shares.update(B=10, C=3)  # a split of the held B; a fill of C
    holdings.changed("C")
    holdings.changed("SPY")  # the benchmark, which the run doesn't trade
    assert [(t, p.quantity) for t, p in holdings.positions().items()] == [("A", 0), ("B", 10), ("C", 3)]
    assert sorted(read) == ["B", "C"]
    shares.update(B=0)
    assert holdings.held() == ["C"]
    read.clear()
    assert holdings.held() == ["C"] and read == ["C"]


class _Portfolio(dict):
    Cash = 1_000.0

    def __init__(self, *args):
        super().__init__(*args)
        self.read = []

    def __getitem__(self, symbol):
        self.read.append(symbol)
        return super().__getitem__(symbol)


def _three(harness):  # noqa: F811
    algorithm = _algorithm(harness, _close(D[3]))
    algorithm._symbols = {t: f"sym-{t}" for t in ("AAA", "BBB", "CCC")}
    algorithm.Portfolio = _Portfolio({s: types.SimpleNamespace(Quantity=7, AveragePrice=2.0)
                                      for s in algorithm._symbols.values()})
    return algorithm


def test_a_slices_actions_read_only_their_own_tickers(harness):  # noqa: F811
    algorithm = _three(harness)
    algorithm._on_split = lambda *args: None
    paid = types.SimpleNamespace(Distribution=0.5, ReferencePrice=20.0)
    split = types.SimpleNamespace(Type=harness.SplitType.SplitOccurred, SplitFactor=0.5, ReferencePrice=40.0)
    algorithm._record_corporate_actions(types.SimpleNamespace(
        Splits=_Keyed({"sym-CCC": split}), Dividends=_Keyed({"sym-SPY": paid, "sym-CCC": paid, "sym-AAA": paid})))
    day = {"session": "2024-12-03", "quantity_after": 7, "cash_after": 1000.0}
    assert algorithm._corporate_actions == [
        {**day, "symbol": "AAA", "type": "dividend", "distribution": 0.5, "reference_price": 20.0},
        {**day, "symbol": "CCC", "type": "split", "split_factor": 0.5, "reference_price": 40.0},
        {**day, "symbol": "CCC", "type": "dividend", "distribution": 0.5, "reference_price": 20.0}]
    assert algorithm.Portfolio.read == ["sym-AAA", "sym-CCC"]


def test_an_order_event_has_its_tickers_position_read_again(harness):  # noqa: F811
    algorithm = _three(harness)
    for holding in algorithm.Portfolio.values():
        holding.Quantity = 0
    algorithm._ticker_of = lambda symbol: symbol.removeprefix("sym-")
    algorithm._holdings = Holdings(algorithm._symbols, algorithm._read_position)
    algorithm._orders = OrderLog({1: {**_order(1, status="pending", day="2024-12-03"), "fill_quantity": 0,
                                       "fill_price": None, "fees": 0.0}})
    assert algorithm._positions()["AAA"].quantity == 0
    algorithm.Portfolio["sym-AAA"].Quantity = 10
    algorithm.Portfolio.read.clear()
    algorithm.Transactions.GetOrderById = lambda order_id: types.SimpleNamespace(Quantity=10)
    algorithm._handle_order_event(_fill_event(harness, 1, 10, 2.0))
    algorithm.Portfolio.read.clear()
    assert algorithm._positions() == {"AAA": Position("AAA", 10, 2.0), "BBB": Position("BBB", 0, 2.0),
                                      "CCC": Position("CCC", 0, 2.0)}
    assert algorithm.Portfolio.read == ["sym-AAA"]


def test_live_and_paper_read_every_position_and_order_each_time(harness):  # noqa: F811
    """An account at a broker changes by itself, and its events come on another thread."""
    algorithm = _three(harness)
    assert algorithm._holdings is None and algorithm._order_log()._rescan
    algorithm._positions(), algorithm.Portfolio.read.clear()
    assert [p.quantity for p in algorithm._positions().values()] == [7, 7, 7]
    assert algorithm.Portfolio.read == ["sym-AAA", "sym-BBB", "sym-CCC"]


class _Provider:
    """LEAN's data provider: the tickers of each query, and the query that fails."""

    def __init__(self, fails_at=None, times=1):
        self.queries, self.fails_at, self.times = [], fails_at, times

    def PreHydrate(self, tickers):
        if len(self.queries) == self.fails_at and self.times:
            self.times -= 1
            raise RuntimeError("no connection")
        self.queries.append(tickers)
        return len(tickers) - ("T000" in tickers)  # T000 has no prices


def test_prices_load_250_tickers_a_query_each_ticker_once():
    provider, logged = _Provider(), []
    tickers = [f"T{i:03}" for i in range(501)]
    assert preload_prices(provider, [*reversed(tickers), "T007"], logged.append) == 500
    assert provider.queries == [tickers[:250], tickers[250:500], ["T500"]]
    assert logged == []


def test_a_failed_query_is_sent_once_more_and_a_second_failure_stops_the_run(monkeypatch):
    waits = []
    monkeypatch.setattr(price_loading.time, "sleep", waits.append)
    tickers, failed = [f"T{i:03}" for i in range(501)], "SigmaRail v3: a query for prices failed after 249 tickers: no connection"
    provider, logged = _Provider(fails_at=1), []
    assert preload_prices(provider, tickers, logged.append) == 500
    assert (len(provider.queries), logged, waits) == (3, [failed], [5.0])

    provider, logged = _Provider(fails_at=1, times=2), []
    with pytest.raises(price_loading.PricesNotLoaded) as stopped:
        preload_prices(provider, tickers, logged.append)
    assert (len(provider.queries), logged) == (1, [failed, failed])
    reason = failure_reason("failed", f"lean exited rc=1: PricesNotLoaded : {stopped.value}")
    assert (reason["code"], reason["retry_may_help"]) == ("data_service_error", True)
    assert preload_prices(None, ["AAA"], logged.append) == 0  # an engine with another provider


@pytest.mark.parametrize("live, steps", [(False, ["written", "frozen"]), (True, ["written"])])
def test_a_backtest_leaves_its_objects_out_of_the_exits_collections(harness, monkeypatch, live, steps):  # noqa: F811
    algorithm, done = _three(harness), []
    algorithm.LiveMode = live
    algorithm._write_sessions_artifact = lambda: done.append("written")
    monkeypatch.setattr(harness.gc, "freeze", lambda: done.append("frozen"))
    algorithm.OnEndOfAlgorithm()
    assert done == steps
