"""A run whose session record would exceed the supported size stops early (#206, #208).

The harness counts every part of the record as it records it, projects the record's size once
enough sessions are recorded, and stops the run before LEAN finishes. The partial artifact
states the limit.
``AlgorithmImports`` is stubbed: the decision and the failure wrapper run here.
"""

from __future__ import annotations

import importlib
import json
import sys
import types
from datetime import date, datetime
from unittest.mock import MagicMock

import pytest

from sigmarail_lab.v3.decision import Bar
from tests.test_v3_pyramiding import SPY_DOC


@pytest.fixture
def harness(monkeypatch):
    stub = types.ModuleType("AlgorithmImports")

    class _Base:
        def __init__(self, *args, **kwargs):
            pass

    stub.QCAlgorithm = _Base
    stub.FeeModel = _Base
    stub.OrderStatus = types.SimpleNamespace(New=0, Submitted=1, UpdateSubmitted=2, CancelPending=3,
                                             PartiallyFilled=4, Filled=5, Canceled=6, Invalid=7)
    stub.__all__ = ["QCAlgorithm", "FeeModel", "OrderStatus"]
    monkeypatch.setitem(sys.modules, "AlgorithmImports", stub)
    monkeypatch.delitem(sys.modules, "sigmarail_lab.v3.lean_algorithm", raising=False)
    module = importlib.import_module("sigmarail_lab.v3.lean_algorithm")
    monkeypatch.setattr(module, "lean_provider", lambda: None)  # LEAN's engine isn't here
    yield module
    sys.modules.pop("sigmarail_lab.v3.lean_algorithm", None)


def _place_order(algorithm, order_id, events):
    """An order and its fill events, recorded as LEAN reports them: a high-turnover run's orders."""
    algorithm._orders[order_id] = {
        "order_id": order_id, "symbol": "AAA", "quantity": events, "order_type": "moo", "tag": "v3:p1",
        "setup": None, "submitted_for": "2025-06-02", "status": "pending", "fill_price": None,
        "fill_quantity": 0, "fees": 0.0, "events": []}
    algorithm._count_record_bytes(algorithm._orders[order_id])
    fee = types.SimpleNamespace(Value=types.SimpleNamespace(Amount=0.01))
    for _ in range(events):
        algorithm.OnOrderEvent(types.SimpleNamespace(
            OrderId=order_id, Symbol="sym-AAA", Status=4, OrderFee=fee, FillQuantity=1, FillPrice=20.0,
            Message="x" * 120))


def _algorithm(harness, tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "_PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(harness, "Path", lambda p: tmp_path / "absent" if p == "/Results" else harness.Path(p))
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm._decide_mode = "before_open"  # Initialize sets it from the document's schedule
    algorithm.Time = datetime(2025, 6, 4, 9, 0)
    hours = types.SimpleNamespace(GetPreviousTradingDay=lambda t: datetime(2025, 6, 3, 0, 0),
                                  GetNextMarketOpen=lambda t, extended: datetime(2025, 6, 3, 9, 30))
    algorithm._anchor = "SPY"
    exchange = types.SimpleNamespace(Exchange=types.SimpleNamespace(Hours=hours))
    algorithm.Securities = {"SPY": exchange, "sym-AAA": exchange}
    algorithm._symbols = {"AAA": "sym-AAA"}
    holding = types.SimpleNamespace(Quantity=0, AveragePrice=0.0, HoldingsValue=0.0)
    algorithm.Portfolio = type("P", (), {"Cash": 1000.0, "TotalPortfolioValue": 1000.0,
                                         "__getitem__": lambda self, s: holding})()
    algorithm._package = types.SimpleNamespace(
        strategy={}, params={}, hashes={"package": "sha256:x"},
        run_spec=types.SimpleNamespace(to_dict=lambda: {"benchmark": "SPY"}))
    algorithm._runtime = types.SimpleNamespace(records=[], params={})
    algorithm._decide = lambda context: []
    algorithm._last_bars = {"AAA": Bar(date(2025, 6, 3), 20.0, 21.0, 19.0, 20.0, 1e5)}
    algorithm._benchmark = {"symbol": "SPY", "price_basis": "raw", "closes": [], "corporate_actions": []}
    algorithm._orders = {}
    algorithm._sessions, algorithm._corporate_actions, algorithm._pending_splits = [], [], {}
    algorithm._decided_sessions, algorithm._invalid_orders = set(), 0
    algorithm.Log = algorithm.Debug = lambda message: None
    # 19 sessions already recorded, small ones: 10 KB each.
    algorithm._decisions = [{"session": f"2025-05-{i + 1:02d}", "skipped": False} for i in range(19)]
    algorithm._record_bytes = 19 * 10_000
    algorithm._total_sessions = 500
    return algorithm


def test_orders_count_toward_the_projection_and_the_partial_artifact_states_the_limit(harness, tmp_path, monkeypatch):
    algorithm = _algorithm(harness, tmp_path, monkeypatch)
    # The decisions and slot records alone project to about 5 MB. The orders' events, counted
    # as LEAN reports them (about 11 MB after 20 sessions), project the record past 200 MB.
    for order_id in range(1, 201):
        _place_order(algorithm, order_id, events=200)

    with pytest.raises(RuntimeError, match="SigmaRail stores up to 200 MB"):
        algorithm._decide_session_or_record_failure()

    artifact = json.loads((tmp_path / harness.SESSIONS_ARTIFACT).read_text())
    assert artifact["failure"]["session"] == "2025-06-04"
    assert "sessions because its session record would reach about " in artifact["failure"]["error"]
    assert "Shorten the date range or narrow the universe, then run it again." in artifact["failure"]["error"]
    assert len(artifact["decisions"]) == 20  # the partial record keeps the decisions so far


def test_each_order_event_is_counted_as_it_is_recorded(harness, tmp_path, monkeypatch):
    algorithm = _algorithm(harness, tmp_path, monkeypatch)
    before = algorithm._record_bytes

    _place_order(algorithm, 1, events=3)

    order = algorithm._orders[1]
    assert len(order["events"]) == 3
    counted = algorithm._record_bytes - before
    stored = len(json.dumps(order, separators=(",", ":")))
    # Status, fill and fee fields change in place by a few bytes; the events are the growth.
    assert abs(counted - stored) < 100


def test_what_a_backtest_keeps_to_the_end_is_projected_at_its_compressed_size(harness, tmp_path, monkeypatch):
    """A burst of orders that the file stores in a fraction of its plain JSON doesn't stop the run (#1669)."""
    algorithm = _algorithm(harness, tmp_path, monkeypatch)
    algorithm._record_bytes, algorithm._total_sessions = 0, 5_000
    algorithm._record_file = harness.RecordWriter(tmp_path / "record.json")
    for order_id in range(1, 1_201):
        _place_order(algorithm, order_id, events=2)
    plain = algorithm._record_bytes
    assert plain / 20 * 5_000 > harness.SESSION_RECORD_MAX_STORED_BYTES  # as plain JSON it would be stopped

    algorithm._decide_session_or_record_failure()

    with (tmp_path / "orders.json").open("w+b") as file:
        harness.RecordWriter(file).finish({}, {"orders": list(algorithm._orders.values())})
    stored = (tmp_path / "orders.json").stat().st_size
    assert stored < plain / harness.SESSION_RECORD_KEPT_JSON_PER_STORED_BYTE


def test_a_run_without_heavy_orders_is_decided(harness, tmp_path, monkeypatch):
    algorithm = _algorithm(harness, tmp_path, monkeypatch)
    _place_order(algorithm, 1, events=200)

    algorithm._decide_session_or_record_failure()

    assert len(algorithm._decisions) == 20
    assert not (tmp_path / harness.SESSIONS_ARTIFACT).exists()


def test_the_record_carries_the_captures_classification_totals(harness):
    """ADR 0047 rule 4: the report states the share of Universe rows read without a
    point-in-time classification; the harness sums the capture's per-date counts."""
    counts = {"2025-01-02": {"rows": 30, "not_pit": 30}, "2025-01-03": {"rows": 20, "not_pit": 5}}
    assert harness._classification_totals({"classification": counts}) == {"rows": 50, "not_pit": 35}
    # A capture made before the counts carries none.
    assert harness._classification_totals({"members": {}}) is None


def test_what_setup_records_once_stays_in_the_count(harness, monkeypatch):
    """The classification totals and the parameters are in the file before the first session."""
    for name in ("AccountType", "Resolution", "DataNormalizationMode", "_security_initializer_for",
                 "_brokerage_name", "_enable_close_fills", "_decision_time_rule"):
        monkeypatch.setattr(harness, name, MagicMock(), raising=False)
    monkeypatch.setattr(harness, "_trading_sessions", lambda *args: 1)
    package = types.SimpleNamespace(
        strategy=SPY_DOC, params={"target": 0.5}, package_hash="sha256:p", run_spec=MagicMock(
            is_paper=False, cash=100_000, benchmark="SPY", start=date(2025, 1, 2), end=date(2025, 1, 2)),
        capture={"kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker"],
                 "members": {"2025-01-02": [{"ticker": "SPY"}]},
                 "classification": {"2025-01-02": {"rows": 30, "not_pit": 5}}})
    monkeypatch.setattr(harness, "load_run_package", lambda *args, **kwargs: package)
    monkeypatch.setattr(harness, "resolve_package_path", lambda *args: "x")
    algorithm = harness.SigmaRailV3Algorithm()
    for name in ("GetParameter", "Log", "SetStartDate", "SetEndDate", "SetCash", "SetTimeZone", "SetBrokerageModel",
                 "SetSecurityInitializer", "AddEquity", "SetBenchmark", "Schedule", "DateRules", "TimeRules",
                 "Securities", "Settings", "_restore_splits"):
        setattr(algorithm, name, MagicMock())

    algorithm.Initialize()

    assert algorithm._record_bytes == _stored({"rows": 30, "not_pit": 5}) + _stored({"target": 0.5})


def _stored(item):
    return len(json.dumps(item, separators=(",", ":"), default=str))


def test_a_session_recorded_again_replaces_its_size_in_the_count(harness, tmp_path, monkeypatch):
    # #1422: a decision at the close records its session again, and so does each fill at the close.
    algorithm = _algorithm(harness, tmp_path, monkeypatch)
    algorithm._sessions, algorithm._record_bytes = [], 0
    algorithm.Portfolio.TotalFees = 0.0
    algorithm._record_session()

    for cash in (900.0, 80.0, 7.0):
        algorithm.Portfolio.Cash = cash
        algorithm._rerecord_session()

    (session,) = algorithm._sessions
    assert session["cash"] == 7.0
    # {"session":"2025-06-04","cash":7.0,"equity":1000.0,"total_fees":0.0,"positions":{},"orders":[]}
    assert algorithm._record_bytes == _stored(session) == 95


def _submitted_inside(algorithm, order_id, tag):
    """LEAN's StopMarketOrder, reporting the submission before the call returns."""
    order = types.SimpleNamespace(Id=order_id, Quantity=-10, Tag=tag)
    algorithm.Transactions = types.SimpleNamespace(GetOrderById=lambda asked: order)
    algorithm._as_today = lambda order, order_id: (order.Quantity, 18.0)
    algorithm._ticker_of = lambda symbol: "AAA"
    algorithm.Securities["sym-AAA"].GetLastData = lambda: None
    fee = types.SimpleNamespace(Value=types.SimpleNamespace(Amount=0.0))

    def place(*args):
        algorithm.OnOrderEvent(types.SimpleNamespace(
            OrderId=order_id, Symbol="sym-AAA", Status=1, OrderFee=fee, FillQuantity=0, FillPrice=0.0,
            Message="x" * 500))
        return types.SimpleNamespace(OrderId=order_id)

    algorithm.StopMarketOrder = place


def _attached_stop(harness, algorithm):
    _submitted_inside(algorithm, 2, "v3:attach_stop:1")
    algorithm._protect("AAA", {
        "order_id": 1, "symbol": "AAA", "order_type": "moc", "setup": None, "submitted_for": "2025-06-03",
        "fill_quantity": 10, "attach_stop": 18.0})


def _live_stop(harness, algorithm):
    algorithm._live_protection = lambda: types.SimpleNamespace(on_event=lambda *args, **kwargs: None)
    desk = harness._LeanDesk(algorithm)
    tag = f"{harness.STOP_TAG}AAA:c1"
    _submitted_inside(algorithm, 2, tag)
    assert desk.place_stop("AAA", 10, 18.0, "c1") == 2


def _replaced_stop(harness, algorithm):
    _submitted_inside(algorithm, 2, "v3:attach_stop:replaced-AAA")
    algorithm.Portfolio["sym-AAA"].Quantity = 10
    algorithm._protective, algorithm._closed_by_sale = {}, {"AAA": {"setup": None, "entry_order_id": 1}}
    book = types.SimpleNamespace(positions={"AAA": types.SimpleNamespace(stop=18.0)})
    algorithm._replace_stops_of_unclosed_positions(book, {})


@pytest.mark.parametrize("place", [_attached_stop, _live_stop, _replaced_stop])
def test_a_stop_recorded_over_its_submission_event_is_counted_once(harness, tmp_path, monkeypatch, place):
    # #1422: the event arrives inside the order call and is recorded first; the stop's own
    # record then replaces that one.
    algorithm = _algorithm(harness, tmp_path, monkeypatch)
    algorithm._record_bytes = 0

    place(harness, algorithm)

    assert list(algorithm._orders) == [2]
    assert algorithm._orders[2]["order_type"] == harness.PROTECTIVE_STOP
    # The event's message alone is 500 bytes; status and fee fields change in place by a few.
    assert abs(algorithm._record_bytes - _stored(algorithm._orders[2])) < 20
