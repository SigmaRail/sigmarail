"""A paper deployment reads each session's capture file and writes its record as it goes (ADR 0099).

Rule 3: no file, no decision. Rule 4: a ticker new in a file is subscribed. Every price a decision
reads is the file's, and LEAN's own prices are set to it (ADR 0150 rule 3). Rule 6: each decision writes ``sessions/<session>.json`` and an index
line, and each fill an index line; no file is rewritten. ``AlgorithmImports`` is stubbed.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from sigmarail_lab.v3.decision import Bar, OrderIntent
from sigmarail_lab.v3.runtime import Capture, StrategyRuntime
from tests.test_v3_lean_harness_unpriced import _algorithm, harness  # noqa: F401
from tests.test_v3_pyramiding import _pyramid_doc

DATA_DATE = "2025-06-03"


@pytest.fixture
def paper(harness, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(harness, "_PROJECT_ROOT", tmp_path / "project")
    monkeypatch.setattr(harness, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(harness, "MONITOR_DIR", tmp_path / "monitor")
    (tmp_path / "results").mkdir()
    (tmp_path / "monitor").mkdir()
    (tmp_path / "project" / "capture").mkdir(parents=True)
    return harness, tmp_path


def _bar(close, **changed):
    """A file's bar: its close, and an open, high and low of their own."""
    if close is None:
        return None
    return {"open": close - 1, "high": close + 2, "low": close - 3, "closeunadj": close, "volume": 1e5, **changed}


def _write_file(root, *, as_of=DATA_DATE, tickers=("AAA", "NEW"), index_sha=None, lines=1, bars=None, **sections):
    """``bars`` is each ticker's bar; by default each of ``tickers`` closes at 50."""
    bars = {t: _bar(50.0) for t in tickers} if bars is None else bars
    raw = json.dumps({"kind": "sigmarail.universe_capture", "version": 2, "fields": ["ticker", "closeunadj"],
                      "members": {as_of: [{"ticker": t, "closeunadj": 50.0} for t in tickers]},
                      "classification": {as_of: {"rows": len(tickers), "not_pit": 0}},
                      "bars": {as_of: bars}, **{name: {as_of: value} for name, value in sections.items()}}).encode()
    capture = root / "project" / "capture"
    (capture / f"{as_of}.json").write_bytes(raw)
    sha = index_sha or "sha256:" + hashlib.sha256(raw).hexdigest()
    with (capture / "index.jsonl").open("a") as handle:
        for _ in range(lines):
            handle.write(json.dumps({"date": as_of, "sha256": sha}) + "\n")
    return sha


class _Tick:
    """LEAN's trade tick: ``Value`` is its price."""


class _Security:
    """LEAN's security as an order check reads it: no data and price 0 until it is given one."""

    def __init__(self, price=0.0):
        self.Price, self.HasData = price, price > 0

    def SetMarketPrice(self, data):
        self.Price, self.HasData = data.Value, True


class _Portfolio:
    """LEAN's portfolio: its value is kept until it is told that a price changed."""

    def __init__(self, securities, cash, held):
        self.securities, self.Cash, self.held, self._value = securities, cash, dict(held), None
        self.average = 50.0

    def __getitem__(self, symbol):
        quantity = self.held.get(symbol, 0)
        value = quantity * self.securities[symbol].Price if quantity else 0.0
        return SimpleNamespace(Quantity=quantity, AveragePrice=self.average if quantity else 0.0, HoldingsValue=value)

    @property
    def TotalPortfolioValue(self):
        if self._value is None:
            self._value = self.Cash + sum(self[s].HoldingsValue for s in self.held)
        return self._value

    def InvalidateTotalPortfolioValue(self):
        self._value = None


class _History:
    """LEAN's history: it notes what it is asked, since a caller could catch what it raised."""

    def __init__(self):
        self.asked = []

    def __getitem__(self, kind):
        self.asked.append(kind)
        return lambda *args: []


class _Slices(dict):
    ContainsKey = dict.__contains__


def _feed(algorithm, day, price):
    """A slice of LEAN's own feed, with ``day``'s bar for AAA and the benchmark at ``price``."""
    algorithm._record_session = lambda: None
    algorithm._record_corporate_actions = lambda data: None
    bar = SimpleNamespace(Time=datetime(day.year, day.month, day.day), Open=price, High=price, Low=price,
                          Close=price, Volume=1.0)
    algorithm._ingest_slice(SimpleNamespace(Time=bar.Time, Bars=_Slices({"sym-AAA": bar, "SPY": bar}),
                                            Splits=_Slices(), Dividends=_Slices()))


def _live_prices(harness, algorithm, *, cash, held, prices):
    """Give the algorithm securities at LEAN's own ``prices`` and a portfolio valued at them."""
    harness.Tick = _Tick
    algorithm.Securities.update({s: _Security(prices.get(s, 0.0)) for s in algorithm._symbols.values()})
    algorithm.Portfolio = _Portfolio(algorithm.Securities, cash, held)
    algorithm.Portfolio.Values = [SimpleNamespace(Quantity=q) for q in (*held.values(), 0)]
    assert algorithm.Portfolio.TotalPortfolioValue >= cash  # valued, and kept, before any decision


def _open_doc():
    """Enter at a 0.3 weight, decided before the open and filled at it."""
    doc = _pyramid_doc(max_entries=1, max_exposure=0.95)
    doc["schedule"] = {"decide": "before_open", "minutes": 30}
    doc["execution"]["rules"][0]["then"][0]["session"] = "open"
    return doc


def _paper_algorithm(harness, *, held=10, price=70.0):
    """AAA is held, and LEAN's own feed has it at ``price``, which is in no file."""
    algorithm = _algorithm(harness, {"AAA": Bar(date(2025, 6, 3), price, price, price, price, 1.0)})
    algorithm._paper = True
    algorithm._package = SimpleNamespace(strategy={}, params={}, hashes={"package": "sha256:pkg"})
    capture = Capture.from_json({"kind": "sigmarail.universe_capture", "version": 2,
                                 "fields": ["ticker", "closeunadj"], "members": {}})
    algorithm._runtime = StrategyRuntime(_open_doc(), {}, capture, initial_cash=1000.0)
    algorithm._benchmark["corporate_actions"] = []
    algorithm._count_record_bytes = lambda *items: None
    algorithm.subscribed = []

    def subscribe(ticker):
        algorithm.subscribed.append(ticker)
        algorithm.Securities[f"sym-{ticker}"] = _Security()
        return f"sym-{ticker}"

    algorithm._subscribe = subscribe
    algorithm.History = _History()
    _live_prices(harness, algorithm, cash=500.0, held={"sym-AAA": held}, prices={"sym-AAA": price})
    hours = algorithm.Securities["SPY"].Exchange.Hours
    hours.GetNextMarketOpen = _next_open
    hours.GetPreviousTradingDay = lambda at: at - timedelta(days=1)  # Tuesday to Friday in these tests
    return algorithm


def _next_open(at, extended):
    """The next weekday's 9:30 strictly after ``at`` (no holidays in these tests)."""
    day = at.date() if at.time() < datetime(2000, 1, 1, 9, 30).time() else at.date() + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return datetime(day.year, day.month, day.day, 9, 30)


def _index(root):
    return [json.loads(line) for line in (root / "results" / "sessions" / "index.json").read_text().splitlines()]


def test_a_session_decides_on_its_file_and_records_its_hash(paper):
    harness, root = paper
    sha = _write_file(root)
    algorithm = _paper_algorithm(harness)

    algorithm._decide_session()

    (record,) = algorithm._decisions
    assert record["skipped"] is False and record["capture_sha256"] == sha
    (context,) = algorithm.contexts
    assert context.bars == {t: Bar(date(2025, 6, 3), 49.0, 52.0, 47.0, 50.0, 1e5) for t in ("AAA", "NEW")}
    assert record["subscribed"] == {"NEW": True} and algorithm.subscribed == ["NEW"]
    assert [r["ticker"] for r in algorithm._runtime.capture.rows(date(2025, 6, 3))] == ["AAA", "NEW"]
    # Rule 6: the decision's own file and its index line.
    (line,) = _index(root)
    written = (root / "results" / "sessions" / "2025-06-04.json").read_text()
    assert line == {"kind": "decision", "session": "2025-06-04", "file": "2025-06-04.json", "skipped": False,
                    "sha256": "sha256:" + hashlib.sha256(written.encode()).hexdigest()}
    document = json.loads(written)
    assert document["decision"]["capture_sha256"] == sha
    assert document["universe_classification"] == {"rows": 2, "not_pit": 0}


# ----- every price is the file's (ADR 0150 rule 3) --------------------------------------------------


@pytest.mark.parametrize("restarted", [False, True])
def test_a_held_tickers_price_is_the_files_whatever_leans_feed_has(paper, restarted):
    harness, root = paper
    _write_file(root, tickers=("NEW",), bars={"AAA": _bar(50.0), "NEW": _bar(9.5)})  # AAA has no screener row
    algorithm = _paper_algorithm(harness, price=70.0)
    if restarted:
        algorithm._last_bars = {}
    assert algorithm.Portfolio.TotalPortfolioValue == 1200.0  # at LEAN's own 70

    algorithm._decide_session()

    (context,) = algorithm.contexts
    assert context.bars["AAA"] == Bar(date(2025, 6, 3), 49.0, 52.0, 47.0, 50.0, 1e5)
    assert algorithm.Securities["sym-AAA"].Price == 50.0
    assert (context.cash, context.equity) == (500.0, 1000.0)  # 500 + 10 x 50


def test_a_held_ticker_the_run_has_not_seen_since_a_restart_is_priced_from_the_file(paper):
    harness, root = paper
    _write_file(root, tickers=("NEW",), bars={"AAA": _bar(50.0), "NEW": _bar(9.5)})
    algorithm = _paper_algorithm(harness, price=0.0)  # LEAN has no price yet
    algorithm._last_bars = {}
    del algorithm._symbols["AAA"]

    algorithm._decide_session()

    assert algorithm.contexts[0].bars["AAA"].close == 50.0
    assert algorithm.contexts[0].equity == 1000.0


def test_a_paper_decision_never_asks_leans_history(paper, monkeypatch):
    harness, root = paper
    monkeypatch.setattr(harness, "TradeBar", object(), raising=False)
    monkeypatch.setattr(harness, "Resolution", SimpleNamespace(Daily="daily"), raising=False)
    _write_file(root, bars={"AAA": _bar(50.0), "NEW": None})  # a new ticker, and one without a bar
    algorithm = _paper_algorithm(harness)

    algorithm._decide_session()

    assert algorithm._decisions[0]["skipped"] is False
    assert algorithm.History.asked == []


def test_a_bar_from_leans_feed_changes_no_decision_price_and_no_benchmark(paper):
    harness, root = paper
    algorithm = _paper_algorithm(harness)
    _write_file(root)
    algorithm._decide_session()

    _feed(algorithm, date(2025, 6, 4), 70.0)
    _write_file(root, as_of="2025-06-04", bars={"AAA": None, "NEW": _bar(51.0)})
    algorithm.Time = datetime(2025, 6, 5, 9, 0)
    algorithm._decide_session()

    assert set(algorithm.contexts[1].bars) == {"NEW"}  # the file has no bar for AAA, and LEAN's isn't used
    assert algorithm._benchmark["closes"] == []


@pytest.mark.parametrize("known", [False, True])
def test_a_new_tickers_first_order_is_accepted(paper, known):
    """On its first day, and days later or after a restart, when it is subscribed already."""
    harness, root = paper
    _write_file(root, bars={"AAA": _bar(50.0), "NEW": _bar(9.5, open=None, high=None, low=None)})
    algorithm = _paper_algorithm(harness)
    if known:
        algorithm._symbols["NEW"] = algorithm._subscribe("NEW")
    algorithm._decide = lambda context: [OrderIntent("NEW", 10, "moo", "v3:p1", {"setup": None})]
    sent = []

    def market_on_open(symbol, quantity, asynchronous, tag):
        security = algorithm.Securities[symbol]
        accepted = security.HasData and security.Price > 0  # LEAN's pre-order checks
        sent.append((symbol, quantity, security.Price, accepted))
        return SimpleNamespace(OrderId=7, Status=harness.OrderStatus.Submitted)

    algorithm.MarketOnOpenOrder = market_on_open

    algorithm._decide_session()

    assert sent == [("sym-NEW", 10, 9.5, True)]
    assert algorithm.subscribed == ["NEW"]


def test_a_ticker_the_file_has_no_bar_for_has_no_price(paper):
    """ADR 0042: no bar, and a holding stays valued at the last close the run knows."""
    harness, root = paper
    _write_file(root, tickers=("AAA", "NEW", "SATS"), bars={"AAA": None, "NEW": None, "SATS": _bar(20.0)})
    algorithm = _paper_algorithm(harness)
    algorithm._last_bars = {}
    algorithm._runtime.book.last_prices["AAA"] = 48.0

    algorithm._decide_session()

    (context,) = algorithm.contexts
    assert set(context.bars) == {"SATS"}
    assert algorithm._decisions[0]["subscribed"] == {"NEW": False}
    assert algorithm.Securities["sym-NEW"].HasData is False
    assert context.equity == 980.0  # 500 + 10 x 48


@pytest.mark.parametrize("bars", [{"AAA": None, "NEW": None}, {}])
def test_a_file_without_any_bar_skips_the_session(paper, bars):
    harness, root = paper
    _write_file(root, bars=bars)
    algorithm = _paper_algorithm(harness)
    algorithm._last_bars = {}
    _feed(algorithm, date(2025, 6, 3), 70.0)  # LEAN's own bars don't make the date loaded

    algorithm._decide_session()

    (record,) = algorithm._decisions
    assert (record["skipped"], record["reason"]) == (
        True, "no completed 2025-06-03 bar for any symbol: data not loaded")


def test_a_split_after_the_files_date_changes_the_lean_price_once(paper):
    """A made-up 2-for-1 split effective on the session: LEAN's portfolio already has 20 shares."""
    harness, root = paper
    _write_file(root)
    algorithm = _paper_algorithm(harness, held=20)
    algorithm._note_split("AAA", 2.0, (), "2025-06-04")

    algorithm._decide_session()

    (context,) = algorithm.contexts
    assert context.bars["AAA"].close == 50.0  # as it traded on the file's date
    assert algorithm.Securities["sym-AAA"].Price == 25.0
    assert context.equity == 1000.0  # 500 + 20 x 25

    _write_file(root, as_of="2025-06-04", bars={"AAA": _bar(26.0), "NEW": _bar(9.5)})
    algorithm.Time = datetime(2025, 6, 5, 9, 0)
    algorithm._decide_session()

    assert algorithm.Securities["sym-AAA"].Price == 26.0  # the next file's close includes it
    assert algorithm.contexts[1].equity == 1020.0  # 500 + 20 x 26


def test_a_split_rescales_the_last_known_close_of_a_holding_without_a_bar(paper):
    harness, root = paper
    _write_file(root, bars={"AAA": None, "NEW": _bar(9.5)})
    algorithm = _paper_algorithm(harness, held=20)
    algorithm._runtime.book.last_prices["AAA"] = 48.0
    algorithm._note_split("AAA", 2.0, (), "2025-06-04")

    algorithm._decide_session()

    assert algorithm.contexts[0].equity == 980.0  # 500 + 20 x 24


def test_a_split_the_file_lists_does_not_change_its_close(paper):
    """The split took effect on the file's date, and the run hasn't decided since: the file's 50 is
    already the price after it, for LEAN and for the order's size."""
    harness, root = paper
    _write_file(root, tickers=("AAA",), actions={"AAA": [{"action": "split", "value": 2.0}]})
    algorithm = _paper_algorithm(harness, held=0)
    algorithm.Portfolio.Cash = 1000.0
    algorithm._note_split("AAA", 2.0, (), "2025-06-03")
    intents = []
    algorithm._decide = lambda context: intents.extend(algorithm._runtime.decide(context)) or []

    algorithm._decide_session()

    assert algorithm.Securities["sym-AAA"].Price == 50.0
    assert [(i.symbol, i.quantity) for i in intents] == [("AAA", 6)]  # 0.3 x 1000 / 50


@pytest.mark.parametrize("held, close, splits, after", [
    # 2-for-1: 10 shares bought at 100 are 20 at 50. Equity 500 + 20 x 51.
    pytest.param(10, 51.0, [("2025-06-05", 2.0)], (20, 50.0, 51.0, 50.0, 1520.0), id="2-for-1"),
    # 1-for-10: 100 shares bought at 100 are 10 at 1000. Equity 500 + 10 x 990.
    pytest.param(100, 990.0, [("2025-06-05", 0.1)], (10, 1000.0, 1000.0, 990.0, 10400.0), id="1-for-10"),
    # A second 2-for-1 after the file's date: 40 shares at 25, and the 51 is 25.5. 500 + 40 x 25.5.
    pytest.param(10, 51.0, [("2025-06-05", 2.0), ("2025-06-06", 2.0)], (40, 25.0, 25.5, 25.0, 1520.0),
                 id="2-for-1-and-another-after-the-file"),
    # 3-for-1 to a new high: it is the file's close exactly, though 43.58 x 3 / 3 isn't 43.58.
    pytest.param(10, 43.58, [("2025-06-05", 3.0)], (30, 100 / 3, 43.58, 100 / 3, 500 + 30 * 43.58), id="3-for-1"),
    # Then a 2-for-1 after the file's date: 60 shares, and the 43.58 is 21.79.
    pytest.param(10, 43.58, [("2025-06-05", 3.0), ("2025-06-06", 2.0)],
                 (60, 100 / 6, 21.79, 100 / 6, 500 + 60 * 21.79), id="3-for-1-and-another-after-the-file"),
])
def test_shares_held_across_a_split_in_the_files_close_keep_their_highest_and_lowest_price(
        paper, held, close, splits, after):
    """The session between has no file, so the split is still to apply to the book when the file
    whose close includes it is read."""
    harness, root = paper
    algorithm = _paper_algorithm(harness, held=held)
    algorithm.Portfolio.average = 100.0
    algorithm._decide = lambda context: algorithm._runtime.decide(context) and []
    _write_file(root, tickers=("AAA",), bars={"AAA": _bar(100.0)})
    algorithm._decide_session()
    book = algorithm._runtime.book
    position = book.positions["AAA"]
    assert (position.quantity, position.entry_price, position.highest_price, position.lowest_price) == (
        held, 100.0, 100.0, 100.0)

    algorithm.Time = datetime(2025, 6, 5, 9, 0)
    algorithm._decide_session()
    assert algorithm._decisions[1]["skipped"] is True
    quantity, average, highest, lowest, equity = after
    for session, ratio in splits:
        algorithm._note_split("AAA", ratio, (), session)
    algorithm.Portfolio.held["sym-AAA"], algorithm.Portfolio.average = quantity, average  # as LEAN rescales them
    _write_file(root, as_of="2025-06-05", tickers=("AAA",), bars={"AAA": _bar(close)})
    algorithm.Time = datetime(2025, 6, 6, 9, 0)
    algorithm._decide_session()

    position = book.positions["AAA"]
    assert (position.quantity, position.entry_price, position.highest_price, position.lowest_price) == (
        quantity, average, highest, lowest)
    assert algorithm._decisions[2]["equity"] == book.equity() == equity


def test_the_benchmark_is_the_files(paper):
    harness, root = paper
    _write_file(root, benchmark={"ticker": "SPY", "closeunadj": 600.0, "actions": [
        {"action": "dividend", "value": 1.5}, {"action": "split", "value": 2.0}, {"action": "dividend", "value": None}]})
    algorithm = _paper_algorithm(harness)

    algorithm._decide_session()

    assert algorithm._benchmark["closes"] == [{"session": "2025-06-03", "close": 600.0}]
    assert algorithm._benchmark["corporate_actions"] == [  # the split first: a dividend is per share after it
        {"session": "2025-06-03", "type": "split", "split_factor": 0.5, "reference_price": None},
        {"session": "2025-06-03", "type": "dividend", "distribution": 1.5, "reference_price": None},
        {"session": "2025-06-03", "type": "dividend", "distribution": None, "reference_price": None}]


@pytest.mark.parametrize("sections", [{}, {"benchmark": {"ticker": "SPY", "closeunadj": None, "actions": []}}])
def test_a_benchmark_close_the_file_does_not_know_is_not_recorded(paper, sections):
    harness, root = paper
    _write_file(root, **sections)
    algorithm = _paper_algorithm(harness)
    _feed(algorithm, date(2025, 6, 3), 590.0)  # LEAN's own close isn't used in its place

    algorithm._decide_session()

    assert algorithm._decisions[0]["skipped"] is False
    assert algorithm._benchmark["closes"] == [] and algorithm._benchmark["corporate_actions"] == []


def test_a_decision_before_the_open_reads_the_same_prices_and_equity_as_a_backtests(paper):
    """Two sessions on the same closes. The backtest's bars and prices come from LEAN's data; on
    paper LEAN's feed is at 99 throughout."""
    harness, root = paper
    closes = {date(2025, 6, 3): 50.0, date(2025, 6, 4): 52.0}

    def run(on_paper):
        algorithm = _paper_algorithm(harness, held=0, price=99.0)
        algorithm._paper = on_paper
        algorithm.Portfolio.Cash = 1000.0
        capture = {"kind": "sigmarail.universe_capture", "version": 2, "fields": ["ticker", "closeunadj"],
                   "members": {} if on_paper else {
                       d.isoformat(): [{"ticker": "AAA", "closeunadj": 50.0}] for d in closes}}
        algorithm._runtime = StrategyRuntime(_open_doc(), {}, Capture.from_json(capture), initial_cash=1000.0)
        seen = []

        def decide(context):
            intents = algorithm._runtime.decide(context)
            seen.append((context.session, context.bars, context.cash, context.equity,
                         {t: p.quantity for t, p in context.positions.items()},
                         [(i.symbol, i.quantity, i.order_type) for i in intents]))
            return []

        algorithm._decide = decide
        for day, close in closes.items():
            if on_paper:
                _write_file(root, as_of=day.isoformat(), tickers=("AAA",), bars={"AAA": _bar(close)})
            else:
                algorithm._last_bars = {"AAA": Bar(day, close - 1, close + 2, close - 3, close, 1e5)}
                algorithm.Securities["sym-AAA"].Price = close
                algorithm.Portfolio.InvalidateTotalPortfolioValue()
            algorithm.Time = datetime(day.year, day.month, day.day + 1, 9, 0)
            algorithm._decide_session()
            algorithm.Portfolio.held["sym-AAA"], algorithm.Portfolio.Cash = 6, 700.0  # filled at 50
            algorithm.Securities["sym-AAA"].Price = 99.0
        return seen

    backtest, on_paper = run(False), run(True)

    assert on_paper == backtest
    assert [(cash, equity, held["AAA"]) for _, _, cash, equity, held, _ in on_paper] == [
        (1000.0, 1000.0, 0), (700.0, 1012.0, 6)]  # 700 + 6 x 52
    assert on_paper[0][5] == [("AAA", 6, "moo")]  # 0.3 x 1000 / 50


@pytest.mark.parametrize("setup, reason", [
    (lambda root: None, "no capture/index.jsonl: the capture for 2025-06-03 is missing"),
    (lambda root: _write_file(root, as_of="2025-06-02"), "capture/index.jsonl has no line for 2025-06-03"),
    (lambda root: _write_file(root, lines=2), "capture/index.jsonl has 2 lines for 2025-06-03"),
    (lambda root: _write_file(root, index_sha="sha256:" + "0" * 64), "but the index says sha256:000"),
])
def test_no_file_no_decision(paper, setup, reason):
    harness, root = paper
    setup(root)
    algorithm = _paper_algorithm(harness)

    algorithm._decide_session()

    (record,) = algorithm._decisions
    assert record["skipped"] is True and reason in record["reason"]
    assert algorithm.contexts == [] and algorithm.alerts[0].startswith("SigmaRail v3 alert: session 2025-06-04 skipped")
    assert algorithm._runtime._data_dates == ["2025-06-03"]  # still a session, for counting
    assert _index(root) == [{"kind": "decision", "session": "2025-06-04", "file": "2025-06-04.json",
                             "skipped": True, "reason": record["reason"], "sha256": _index(root)[0]["sha256"]}]


def test_a_session_decided_before_a_restart_is_not_decided_again(paper):
    harness, root = paper
    _write_file(root)
    _paper_algorithm(harness)._decide_session()
    first = (root / "results" / "sessions" / "2025-06-04.json").read_text()

    restarted = _paper_algorithm(harness)
    restarted._decide_session()

    assert restarted.contexts == [] and restarted._decisions == []
    assert (root / "results" / "sessions" / "2025-06-04.json").read_text() == first
    assert len(_index(root)) == 1


def test_a_backtest_with_its_rows_in_its_package_reads_no_capture_files_and_writes_no_session_files(paper):
    harness, root = paper
    algorithm = _algorithm(harness, {"AAA": Bar(date(2025, 6, 3), 50.0, 51.0, 49.0, 50.0, 1e5)})

    algorithm._decide_session()

    assert algorithm._decisions[0]["skipped"] is False and "capture_sha256" not in algorithm._decisions[0]
    assert not (root / "results" / "sessions").exists()


@pytest.mark.parametrize("paper_spec, live, problem", [
    (True, False, "runs only as a live deployment"),
    (False, True, "needs a paper run spec"),
])
def test_a_paper_spec_and_live_mode_go_together(harness, paper_spec, live, problem):  # noqa: F811
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm.LiveMode = live
    algorithm.GetParameter = lambda name: "x"
    spec = SimpleNamespace(is_paper=paper_spec, costs=SimpleNamespace(to_json=lambda: {}))
    package = SimpleNamespace(run_spec=spec, package_hash="sha256:p")
    harness.load_run_package, harness.resolve_package_path = (lambda *a, **k: package), (lambda *a: "x")
    algorithm.Log = lambda message: None
    with pytest.raises(RuntimeError, match=problem):
        algorithm.Initialize()


def test_each_fill_appends_an_index_line(paper):
    harness, root = paper
    algorithm = _algorithm(harness, {})
    algorithm._paper = True
    algorithm._fills_since_decision = []
    algorithm._count_record_bytes = lambda *items: None
    algorithm._orders = {7: {"order_id": 7, "symbol": "AAA", "quantity": 10, "order_type": "market",
                             "status": "submitted", "submitted_for": "2025-06-04", "tag": "p_entry",
                             "fill_price": None, "fill_quantity": 0, "fees": 0.0, "events": []}}
    event = SimpleNamespace(OrderId=7, Symbol="sym-AAA", Status=harness.OrderStatus.Filled, FillQuantity=10,
                            FillPrice=50.5, Message="", OrderFee=SimpleNamespace(Value=SimpleNamespace(Amount=1.0)))

    algorithm.OnOrderEvent(event)

    (line,) = _index(root)
    assert (line["kind"], line["session"], line["order_id"], line["fill_quantity"], line["fill_price"]) == (
        "fill", "2025-06-04", 7, 10, 50.5)


# ----- alerts the backend reads (#883, step 10's monitor) -----------------------------------------


def _alerts(root):
    """The monitor tree's alerts (#883): never in the output folder, beside the engine's config."""
    assert not (root / "results" / "alerts.jsonl").exists()
    return [json.loads(line) for line in (root / "monitor" / "alerts.jsonl").read_text().splitlines()]


def _monitor_index(root):
    return [json.loads(line) for line in (root / "monitor" / "sessions" / "index.json").read_text().splitlines()]


def test_a_skipped_session_is_an_alert_line_and_its_index_line_says_why(paper):
    harness, root = paper
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 20)

    algorithm._decide_session()  # no capture file: skipped

    (line,) = _alerts(root)
    assert line["kind"] == "session_skipped" and line["session"] == "2025-06-04" and line["source"] == "engine"
    assert line["at"] == "2025-06-04T13:20:00Z" and "the capture for 2025-06-03 is missing" in line["message"]
    assert "ticker" not in line
    assert "the capture for 2025-06-03 is missing" in _index(root)[0]["reason"]
    assert _monitor_index(root) == _index(root)  # the monitor's copy of the index


def test_a_protection_alert_names_its_ticker(paper):
    harness, root = paper
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 31)
    algorithm._symbols = {"AAA": "sym-AAA"}

    algorithm._live_protection().desk.alert("AAA: the broker refused the stop's change (refused)")

    assert _alerts(root) == [{"at": "2025-06-04T13:31:00Z", "source": "engine", "kind": "protection",
                              "ticker": "AAA", "message": "AAA: the broker refused the stop's change (refused)"}]
    assert algorithm.alerts == ["SigmaRail v3 alert: AAA: the broker refused the stop's change (refused)"]


def test_an_alert_after_a_line_a_crash_cut_short_starts_a_line_of_its_own(paper):
    harness, root = paper
    (root / "monitor" / "alerts.jsonl").write_text('{"at": "2025-06-04T13:00:00Z", "kind": "prot')
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 31)

    algorithm._alert("split_history", "AAA: LEAN's split history couldn't be read (timeout)", ticker="AAA")

    assert [line["kind"] for line in _alerts(root)] == ["split_history"]


def test_a_backtest_writes_no_alerts_file(paper):
    harness, root = paper
    algorithm = _algorithm(harness, {"AAA": Bar(date(2025, 6, 3), 50.0, 51.0, 49.0, 50.0, 1e5)})

    algorithm._alert("protection", "AAA: something")

    assert not (root / "monitor" / "alerts.jsonl").exists() and algorithm.alerts == ["SigmaRail v3 alert: AAA: something"]


def test_the_monitors_index_copy_catches_up_a_line_a_crash_left_out(paper):
    """Stopped between the index's line and its copy's: the next line brings the copy up to date."""
    harness, root = paper
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 20)
    algorithm._decide_session()  # skipped: one index line, copied
    (root / "monitor" / "sessions" / "index.json").write_text("")  # the copy lost it
    algorithm._append_paper_index({"kind": "fill", "order_id": 7})

    assert _monitor_index(root) == _index(root) and len(_index(root)) == 2


def test_without_a_monitor_folder_nothing_is_written_there(paper):
    harness, root = paper
    (root / "monitor").rmdir()
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 20)

    algorithm._decide_session()

    assert not (root / "monitor").exists() and len(_index(root)) == 1



# ----- the monitor's status and session copies (#883) ---------------------------------------------

MONITOR_FILES = {"alerts.jsonl", "engine-status.json", "sessions/index.json"}


def _status(root):
    return json.loads((root / "monitor" / "engine-status.json").read_text())


def test_a_decided_session_is_copied_to_the_monitor_before_its_index_line(paper, monkeypatch):
    harness, root = paper
    _write_file(root)
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 0)
    real = harness._append_line
    seen = []

    def append(path, line):
        if path == root / "monitor" / "sessions" / "index.json" and line.get("file"):
            seen.append((root / "monitor" / "sessions" / line["file"]).exists())
        real(path, line)

    monkeypatch.setattr(harness, "_append_line", append)
    algorithm._decide_session()

    copy = root / "monitor" / "sessions" / "2025-06-04.json"
    assert seen == [True]  # the copy was there before its line
    assert copy.read_bytes() == (root / "results" / "sessions" / "2025-06-04.json").read_bytes()
    assert _monitor_index(root) == _index(root)


def test_a_session_copy_a_crash_left_out_is_made_with_the_next_line(paper):
    harness, root = paper
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 0)
    algorithm._decide_session()  # skipped: its file, copied
    (root / "monitor" / "sessions" / "2025-06-04.json").unlink()
    (root / "monitor" / "sessions" / "index.json").write_text("")

    algorithm._append_paper_index({"kind": "fill", "order_id": 7})

    assert (root / "monitor" / "sessions" / "2025-06-04.json").read_bytes() == (
        root / "results" / "sessions" / "2025-06-04.json").read_bytes()
    assert _monitor_index(root) == _index(root)


def test_the_engine_status_after_a_session(paper):
    harness, root = paper
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 0)

    algorithm._decide_session()  # 2025-06-04 (a Wednesday), decided before its open

    assert _status(root) == {"at": "2025-06-04T13:00:00Z", "open_positions": 1, "next_session": "2025-06-05"}
    assert not list((root / "monitor").glob("*.tmp"))


def test_the_engine_status_after_a_fill_and_only_on_a_change_at_a_pass(paper):
    harness, root = paper
    algorithm = _paper_algorithm(harness)
    algorithm.Time = datetime(2025, 6, 6, 15, 0)  # a Friday, after the open
    algorithm.UtcTime = datetime(2025, 6, 6, 19, 0)
    algorithm._write_engine_status()
    assert _status(root) == {"at": "2025-06-06T19:00:00Z", "open_positions": 1, "next_session": "2025-06-09"}

    algorithm.UtcTime = datetime(2025, 6, 6, 19, 1)
    algorithm._write_engine_status()  # nothing changed: not rewritten
    assert _status(root)["at"] == "2025-06-06T19:00:00Z"

    algorithm.Portfolio.Values = [SimpleNamespace(Quantity=0), SimpleNamespace(Quantity=0)]  # the stop filled
    algorithm._write_engine_status()
    assert _status(root) == {"at": "2025-06-06T19:01:00Z", "open_positions": 0, "next_session": "2025-06-09"}


def test_a_fill_rewrites_the_engine_status(paper):
    harness, root = paper
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 14, 0)
    algorithm._fills_since_decision = []
    algorithm._count_record_bytes = lambda *items: None
    algorithm._orders = {7: {"order_id": 7, "symbol": "AAA", "quantity": 10, "order_type": "market",
                             "status": "submitted", "submitted_for": "2025-06-04", "tag": "p_entry",
                             "fill_price": None, "fill_quantity": 0, "fees": 0.0, "events": []}}
    event = SimpleNamespace(OrderId=7, Symbol="sym-AAA", Status=harness.OrderStatus.Filled, FillQuantity=10,
                            FillPrice=50.5, Message="", OrderFee=SimpleNamespace(Value=SimpleNamespace(Amount=1.0)))

    algorithm.OnOrderEvent(event)

    assert _status(root)["at"] == "2025-06-04T14:00:00Z" and _status(root)["open_positions"] == 1


def test_an_unknown_next_session_is_null(paper):
    harness, root = paper
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 0)
    del algorithm.Securities["SPY"].Exchange.Hours.GetNextMarketOpen

    algorithm._write_engine_status()

    assert _status(root)["next_session"] is None and _status(root)["open_positions"] == 1


def test_the_engine_writes_only_the_monitors_files_and_a_backtest_none(paper):
    harness, root = paper
    _write_file(root)
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 0)
    algorithm._decide_session()
    algorithm._alert("protection", "AAA: something", ticker="AAA")

    written = {p.relative_to(root / "monitor").as_posix() for p in (root / "monitor").rglob("*") if p.is_file()}
    assert written == MONITOR_FILES | {"sessions/2025-06-04.json"}

    backtest = _algorithm(harness, {})
    backtest._write_engine_status()
    assert written == {p.relative_to(root / "monitor").as_posix() for p in (root / "monitor").rglob("*")
                       if p.is_file()}
