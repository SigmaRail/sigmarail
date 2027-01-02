"""Minimal version 3 LEAN algorithm driven by a run package.

The algorithm reads everything from the run package (ADR 0007): dates, cash,
benchmark, brokerage and stated costs. LEAN parameters carry only the package
path and its expected hash. Each session it decides before the open on the
prior completed session's raw bar (ADR 0015), calls a pluggable
``decide(context)`` hook, submits market-on-open orders, and records per-session
state to ``/Results/sigmarail-v3-sessions.json``.

Securities use ``DataNormalizationMode.Raw``: LEAN applies splits (quantity) and cash
dividends (cash) itself from the provider's factor files, and the artifact lists each
applied event under ``corporate_actions``.
"""

# region imports
from AlgorithmImports import *
# endregion
import gc
import hashlib
import json
import math
import os
import re
from collections import deque
from contextlib import nullcontext
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sigmarail_lab.v3.decision import (
    Bar,
    DecisionContext,
    Fill,
    OrderIntent,
    OrderState,
    Position,
    split_shares,
)
from sigmarail_lab.v3.durable_files import append_line, replace_file
from sigmarail_lab.v3.followed import FollowedStocks
from sigmarail_lab.v3.holdings import Holdings
from sigmarail_lab.v3 import fills as daily_fills
from sigmarail_lab.v3 import minute_fills, paper_actions, paper_clock, paper_sale
from sigmarail_lab.v3.order_log import OrderLog
from sigmarail_lab.v3.order_records import (
    PROTECTIVE_STOP, closed_sessions, expired_line, has_filled, is_open, last_filled_on, order_line,
)
from sigmarail_lab.v3.paper_account import PaperAccount
from sigmarail_lab.v3.paper_corporate_actions import AccountActions
from sigmarail_lab.v3.limits import (
    SESSION_RECORD_KEPT_JSON_PER_STORED_BYTE,
    SESSION_RECORD_MAX_STORED_BYTES,
    SESSION_RECORD_PROJECTION_AFTER,
)
from sigmarail_lab.v3.live_protection import AT_CLOSE_DEADLINE, BEFORE_OPEN_DEADLINE, STOP_TAG, OpenOrder, Protection
from sigmarail_lab.v3.price_loading import (
    check_actions_loaded,
    lean_listing_dates,
    lean_provider,
    preload_prices,
)
from sigmarail_lab.v3.runtime import Capture, CaptureFileError, StrategyRuntime
from sigmarail_lab.v3.run_requests import RunRequests
from sigmarail_lab.v3.session_record_file import RecordWriter
from sigmarail_lab.v3.stage_timer import StageTimer, timed
from sigmarail_lab.v3.run_package import (
    LEAN_PARAMETER_INDEX_SHA256,
    LEAN_PARAMETER_PATH,
    LEAN_PARAMETER_SHA256,
    load_run_package,
    resolve_package_path,
)

#: ``sessions/<session>.decided``: the session was decided and its orders may be at the broker.
DECIDED_SUFFIX = ".decided"
#: ``sessions/<session>.deciding``: a decision for the session began. Alone, without the marker or
#: the session's file, it says the engine stopped while the strategy was deciding (#1580).
DECIDING_SUFFIX = ".deciding"
#: Strategy section 4.7 decides 30 minutes before the open.
DECISION_MINUTES_BEFORE_OPEN = 30
SESSIONS_ARTIFACT = "sigmarail-v3-sessions.json"
ARTIFACT_KIND = "sigmarail.v3.sessions"
#: #861: the simulation's progress, rewritten as each session is recorded, for the worker to read.
PROGRESS_ARTIFACT = "sigmarail-progress.json"
PROGRESS_KIND = "sigmarail.v3.progress"
#: LEAN's results folder, which the worker mounts as the run's output; progress is written only there.
RESULTS_DIR = Path("/Results")
#: The deployment's monitor folder (#883): only the alerts and a copy of the sessions index,
#: which the backend reads; never the output folder, beside the engine's keyed config.
MONITOR_DIR = Path("/Monitor")

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
#: ADR 0099 rule 2: a paper deployment's capture files, one per data date, and their index.
CAPTURE_DIR = "capture"
CAPTURE_INDEX = "index.jsonl"
#: ADR 0099 rule 6: a paper deployment's session record, one file per decision and an index.
PAPER_SESSIONS_DIR = "sessions"
PAPER_SESSIONS_INDEX = "index.json"
#: The engine's alerts, one JSON line each, in the deployment's monitor folder; the backend
#: serves them (#883). The paper runner writes its own file there.
ALERTS_FILE = "alerts.jsonl"
#: The engine's status for the monitor (#883): its open positions and next session, replaced
#: whole (temp file, then rename) so the backend never reads half of it.
ENGINE_STATUS_FILE = "engine-status.json"



def _classification_totals(capture) -> dict | None:
    """The capture's Universe rows and those read without a point-in-time classification
    (ADR 0047), summed over its decision dates; ``None`` for a capture without counts."""
    counts = capture.get("classification") if isinstance(capture, dict) else None
    if not isinstance(counts, dict):
        return None
    return {"rows": sum(int(c.get("rows", 0)) for c in counts.values()),
            "not_pit": sum(int(c.get("not_pit", 0)) for c in counts.values())}

class SigmaRailV3StatedFeeModel(FeeModel):
    """Fee model built from the run package's stated costs (ADR 0007).

    Version 1 costs compute the commission here. Expression costs (ADR 0046) are evaluated by
    the fill model for each fill; this charges the commission and fees it computed.
    """

    def __init__(self, run_costs, algorithm=None):
        super().__init__()
        self._run_costs = run_costs
        self._algorithm = algorithm

    def GetOrderFee(self, parameters):
        if hasattr(self._run_costs, "commission"):
            fee = self._run_costs.commission(float(parameters.Order.AbsoluteQuantity))
        else:
            fee = self._algorithm._fee_for(int(parameters.Order.Id))
        return OrderFee(CashAmount(fee, "USD"))


def _security_initializer_for(run_costs, algorithm=None):
    expression_costs = not hasattr(run_costs, "slippage_fraction")
    # ADR 0046: expression slippage is applied by the fill model, so LEAN adds none.
    slippage = 0.0 if expression_costs else run_costs.slippage_fraction
    fill_model = _daily_fill_model(algorithm, market=expression_costs) if algorithm is not None else None

    def _initialize(security):
        security.SetLeverage(1.0)
        security.SetDataNormalizationMode(DataNormalizationMode.Raw)
        security.SetFeeModel(SigmaRailV3StatedFeeModel(run_costs, algorithm))
        security.SetSlippageModel(ConstantSlippageModel(slippage))
        if fill_model is not None:
            security.SetFillModel(fill_model)
        if getattr(algorithm, "_paper", False):
            # #1579: when a sale's money can be spent, by the account type. LEAN's own initializer
            # does this; this one replaces it, so a backtest spends the money at once.
            security.SetSettlementModel(algorithm.BrokerageModel.GetSettlementModel(security))

    return _initialize


#: Order kinds that rest for the session's day (ADR 0028) and expire at its close.
DAY_ORDER_TYPES = ("limit_day", "stop_day", "stop_limit_day")
#: Market orders, sure to fill: at the open (``moo``) or at the decision session's close
#: (``moc``, only under schedule.decide at_close, ADR 0096 rule 2).
MARKET_ORDER_TYPES = ("moo", "moc")
#: ADR 0087: slippage never takes these fills past their limit; market and stop fills stay uncapped.
LIMIT_CAPPED_TYPES = ("limit_day", "stop_limit_day")
#: The order record kind of a position's protective sell stop (ADR 0028 rule 3).
ASSUMED_FILL = "SigmaRail assumed fill: "


def _daily_fill_model(algorithm, market=False):
    """LEAN's equity fill model, with resting orders judged by ADR 0028 rule 4 on the daily bar.

    Market orders keep LEAN's fills. Limit, stop and stop-limit orders, and the protective
    stops, go to the algorithm, which applies ``sigmarail_lab.v3.fills``. The class is built
    here, under LEAN, so modules that import this file without LEAN don't need it.
    """
    if getattr(algorithm, "_paper", False):
        return _minute_fill_model(algorithm)

    class SigmaRailDailyFillModel(EquityFillModel):
        def LimitFill(self, asset, order):
            return algorithm._with_costs(asset, order, algorithm._resting_fill(asset, order))

        def StopMarketFill(self, asset, order):
            return algorithm._with_costs(asset, order, algorithm._resting_fill(asset, order))

        def StopLimitFill(self, asset, order):
            return algorithm._with_costs(asset, order, algorithm._resting_fill(asset, order))

        def MarketOnCloseFill(self, asset, order):
            # ADR 0096 rule 2: market at close is a LEAN market-on-close order sent at D's close.
            # The SigmaRail LEAN image takes a daily-data one sent at a close as for that close
            # and scans it in that step; it fills at the decision session's stored close.
            if algorithm._orders.get(int(order.Id), {}).get("order_type") == "moc":
                return algorithm._with_costs(asset, order, algorithm._close_fill(asset, order))
            return EquityFillModel.MarketOnCloseFill(self, asset, order)

        def MarketOnOpenFill(self, asset, order):
            event = EquityFillModel.MarketOnOpenFill(self, asset, order)
            if market:
                # ADR 0046: expression costs cap and price every fill, market-on-open orders too.
                return algorithm._with_costs(asset, order, event)
            # #865: LEAN's model added its slippage to the open; the same model gives it back.
            if event.FillQuantity:
                slip = float(asset.SlippageModel.GetSlippageApproximation(asset, order))
                algorithm._note_stated_slippage(order, event, float(event.FillPrice) - slip if order.Quantity > 0
                                                else float(event.FillPrice) + slip)
            return event

    return SigmaRailDailyFillModel()


def _bars_before_orders(followed):
    """A margin interest model that charges nothing, as LEAN's own for an equity. LEAN calls it after
    a step's bars and before it looks at the orders, which is when ``followed`` has bars to give."""

    class SigmaRailBarsBeforeOrders:
        def ApplyMarginInterestRate(self, parameters):
            followed.give_bars()

    return SigmaRailBarsBeforeOrders()


def _minute_fill_model(algorithm):
    """A paper deployment's fill model (ADR 0150 rule 3): every order type goes to
    ``_minute_fill``, so none is filled by LEAN's own rules, its last data or a daily bar."""

    class SigmaRailMinuteFillModel(EquityFillModel):
        def MarketFill(self, asset, order):
            return algorithm._minute_fill(asset, order)

        def MarketOnOpenFill(self, asset, order):
            return algorithm._minute_fill(asset, order)

        def MarketOnCloseFill(self, asset, order):
            return algorithm._minute_fill(asset, order)

        def LimitFill(self, asset, order):
            return algorithm._minute_fill(asset, order)

        def StopMarketFill(self, asset, order):
            return algorithm._minute_fill(asset, order)

        def StopLimitFill(self, asset, order):
            return algorithm._minute_fill(asset, order)

        # Never sent by this algorithm: with no order type of ours in the record, these fill nothing.
        def LimitIfTouchedFill(self, asset, order):
            return algorithm._minute_fill(asset, order)

        def TrailingStopFill(self, asset, order):
            return algorithm._minute_fill(asset, order)

    return SigmaRailMinuteFillModel()


def _enable_close_fills(decide):
    """ADR 0096 rule 2: the SigmaRail LEAN image's opt-in, on under at_close and off otherwise:
    a daily-data market-on-close order sent at a session's close (with DailyPreciseEndTime)
    fills at that close in that step. Set either way, since the setting is process-wide."""
    MarketOnCloseOrder.FillDailyDataAtSubmissionClose = decide == "at_close"


def _decision_time_rule(time_rules, anchor, decide, live):
    """When the decision runs, by ``schedule.decide`` (ADR 0015, 0096). Each known value has its
    own branch; any other value is refused, never mapped to one of these (ADR 0096)."""
    if decide == "before_open":
        return time_rules.BeforeMarketOpen(anchor, DECISION_MINUTES_BEFORE_OPEN)
    if decide == "at_close":
        if live:
            raise RuntimeError("a Trade at the close (at_close) document can't be deployed live until live trading "
                               "at the close is built (ADR 0096 rule 7, #819)")
        # ADR 0096 rule 1: at D's close, on data through that close. A daily bar arrives at the
        # close; LEAN fires this event in that step's realtime.SetTime, after D's bar reaches the
        # securities and the resting-order scan, but before OnData, so _decide_session reads D's
        # slice itself (_ingest_slice). An event before the close would still see D-1's bar.
        return time_rules.BeforeMarketClose(anchor, 0)
    raise ValueError(f"schedule.decide {decide!r} is not run by this runtime (ADR 0096)")


def _brokerage_name(model: str):
    """The run spec's brokerage model as LEAN's ``BrokerageName`` (ADR 0099 rule 5)."""
    return {"default": BrokerageName.Default, "alpaca": BrokerageName.Alpaca}[model]


_LIVE_MODELS: dict = {}


def _live_brokerage_model(base, account_type=None):
    """LEAN's brokerage model ``base`` (``DefaultBrokerageModel`` or ``AlpacaBrokerageModel``)
    for a live deployment: as LEAN's, except that a split changes no order. LEAN live sends its
    own replace of every open order at a split (``AlgorithmManager``, ``ApplySplit``), built
    from its copy of the order, which keeps a refused change's values: a second change on the
    order, and a stop that may no longer cover the shares. Only the desk changes stops: after a
    split the reconcile resizes them, one change at a time (#896 review of e270d661). A
    backtest keeps LEAN's: its raw prices need the orders rescaled. ``account_type`` is given
    to the default model only; LEAN makes Alpaca's with none."""
    model = _LIVE_MODELS.get(base)
    if model is None:
        class SigmaRailLiveBrokerageModel(base):
            def ApplySplit(self, tickets, split):
                return None  # the desk resizes the stops after the split

        model = _LIVE_MODELS[base] = SigmaRailLiveBrokerageModel
    return model() if account_type is None else model(account_type)


def _complete_lines(path):
    """A JSON-lines file's complete lines: one a crash cut short (no newline) isn't one."""
    if not path.exists():
        return []
    return [line for line in path.read_text(encoding="utf-8").split("\n")[:-1] if line.strip()]


def _append_json(path, line):
    """Append ``line`` to a JSON-lines file, on disk before this returns (#896)."""
    append_line(path, json.dumps(line, separators=(",", ":"), sort_keys=True, default=str).encode("utf-8"))


def _paper_price_source():
    """The run's minute price source, from the container's settings. A missing or unknown one
    stops the run at its start."""
    from sigmarail_lab.live.alpaca import Keys
    from sigmarail_lab.live.minute_prices import MinutePriceSource

    name, path = os.environ.get(paper_clock.PRICE_SOURCE_ENV), os.environ.get(paper_clock.DATA_KEY_ENV)
    if not name or not path:
        raise RuntimeError(f"a paper run needs {paper_clock.PRICE_SOURCE_ENV} and {paper_clock.DATA_KEY_ENV}")
    return MinutePriceSource(name, Keys(*paper_clock.read_keys(path, json.loads(Path(path).read_text("utf-8")))))


def _trading_sessions(hours, start: date, end: date) -> int:
    """The exchange's trading sessions from ``start`` to ``end``, inclusive: the run's decisions."""
    count, day = 0, start
    while day <= end:
        if hours.IsDateOpen(datetime(day.year, day.month, day.day)):
            count += 1
        day += timedelta(days=1)
    return count


def _as_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date(int(value.Year), int(value.Month), int(value.Day))


def _as_datetime(value) -> datetime:
    """A naive exchange-time ``datetime`` from a Python or .NET date/time value."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    return datetime(
        int(value.Year), int(value.Month), int(value.Day),
        int(value.Hour), int(value.Minute), int(value.Second),
    )


def _event_kind(order_event, status) -> str:
    """An order event, as live protection reads it. Our brokerage raises ``UpdateSubmitted``
    only once the broker's open orders show the replaced order (#896 plan), and LEAN reports a
    brokerage's refusal to update or cancel as an event with its message."""
    message = str(getattr(order_event, "Message", "") or "")
    if order_event.Status == OrderStatus.UpdateSubmitted:
        return "update_confirmed"
    if message.startswith("Brokerage failed to update"):
        return "update_failed"
    if message.startswith("Brokerage failed to cancel"):
        return "cancel_failed"
    return status if status in ("canceled", "filled", "partially_filled", "rejected") else "other"


def _status_name(status) -> str:
    """Map LEAN's OrderStatus to the hook's vocabulary (Invalid -> rejected)."""
    mapping = {
        OrderStatus.New: "pending",
        OrderStatus.Submitted: "pending",
        OrderStatus.UpdateSubmitted: "pending",
        OrderStatus.CancelPending: "pending",
        OrderStatus.PartiallyFilled: "partially_filled",
        OrderStatus.Filled: "filled",
        OrderStatus.Canceled: "canceled",
        OrderStatus.Invalid: "rejected",
    }
    return mapping.get(status, "pending")


def _event_client_id(order_event):
    """The client order id of the request an order event answers, when the brokerage reports
    it (#900 item 8); None until then."""
    value = getattr(order_event, "ClientOrderId", None)
    return str(value) if value else None


#: A broker's refusal of a sell stop priced on the wrong side of the market: Alpaca's says the
#: stop price must be below the base (current) price. Other refusals that mention the stop
#: price don't mean the market has passed it.
_PASSED_STOP = re.compile(r"stop[ _]price\b.*\b(less|lower|below|greater|higher|above)\b.*\b(base|current|market)"
                          r"[ _]price", re.IGNORECASE)


class _LeanDesk:
    """The algorithm and LEAN's transactions, as live protection sees them (ADR 0028 rule 6 as
    amended, #899)."""

    def __init__(self, algorithm):
        self.algorithm = algorithm
        self.symbols = {}  # tickers seen only in the broker's open orders
        self.asked = {}  # order id -> (the whole quantity, the stop price) a replace asked for (LEAN's convention)
        self.untagged = set()  # open orders with no tag, alerted once each
        # The process's mark in its client ids: a restart within the same second differs too.
        self.started = datetime.now().strftime("%y%m%d%H%M%S") + os.urandom(4).hex()
        self.count = 0

    def _symbol(self, ticker):
        return self.algorithm._symbols.get(ticker) or self.symbols.get(ticker)

    def tickers(self):
        """The strategy's tickers, and any other the broker holds shares of (ADR 0012 checks
        those too)."""
        algorithm = self.algorithm
        out = list(algorithm._symbols)
        for holding in list(getattr(algorithm.Portfolio, "Values", None) or ()):
            if int(getattr(holding, "Quantity", 0) or 0) != 0:
                ticker = algorithm._ticker_of(holding.Symbol)
                if ticker not in out:
                    self.symbols.setdefault(ticker, holding.Symbol)
                    out.append(ticker)
        return out

    def held(self, ticker):
        symbol = self._symbol(ticker)
        return int(self.algorithm.Portfolio[symbol].Quantity) if symbol is not None else 0

    def open_orders(self):
        algorithm, out = self.algorithm, []
        for order in algorithm.Transactions.GetOpenOrders():
            ticker = algorithm._ticker_of(order.Symbol)
            self.symbols.setdefault(ticker, order.Symbol)
            record = algorithm._orders.get(int(order.Id))
            # LEAN's CancelOrder with a tag rewrites the order's tag; this process's own record
            # keeps the one it was placed with.
            tag = str((record or {}).get("tag") or getattr(order, "Tag", "") or "")
            if not tag and int(order.Id) not in self.untagged:
                # Upstream's Alpaca brokerage neither sends the tag as the client order id nor
                # restores it: an order an earlier process placed comes back untagged, so a
                # protective stop counts as a working sale (#896: the brokerage must carry it).
                self.untagged.add(int(order.Id))
                algorithm._alert("order", f"{ticker}: open order {int(order.Id)} has no tag (no client order id); "
                                 "it is counted as a working sale, not as a protective stop", ticker=ticker)
            is_stop = tag.startswith(STOP_TAG)
            if is_stop:
                algorithm._adopt_stop(order, ticker)
            price = getattr(order, "StopPrice", None)
            filled = int(record.get("fill_quantity") or 0) if record is not None else 0
            quantity = int(order.Quantity) - filled
            if record is None:
                quantity, _ = algorithm._as_today(order)  # LEAN's copy may be in old shares
            if record is not None:
                # This process's record, not LEAN's copy: LEAN changes its copy when an update is
                # asked for and keeps the change if the broker refuses it, and live it doesn't
                # rescale it at a split (``_live_brokerage_model``). A stop's size and price are
                # what the broker last confirmed; any order's size follows a split (#896).
                quantity = int(record["quantity"]) - filled
                if is_stop:
                    price = record.get("stop", price)
            acknowledged = getattr(order, "Status", None) != OrderStatus.New
            out.append(OpenOrder(int(order.Id), ticker, quantity, is_stop,
                                 None if price is None else float(price), tag, acknowledged))
        return out

    def _fills(self):
        """The fills the next decision hasn't counted: this process's and, after a restart,
        those the stored state kept."""
        runtime = getattr(self.algorithm, "_runtime", None)
        return [*getattr(runtime, "_held_fills", ()), *getattr(self.algorithm, "_fills_since_decision", ())]

    def _filled_entries(self, ticker):
        algorithm = self.algorithm
        since = {fill.order_id for fill in getattr(algorithm, "_fills_since_decision", ())}
        return [r for i, r in sorted(algorithm._orders.items()) if i in since and r["symbol"] == ticker
                and r["quantity"] > 0 and r.get("attach_stop") is not None]

    def stop_price(self, ticker):
        """The stop to rest at the broker: the attached stop of the last entry filled since the
        decision, else the position's stop when an entry attached it (at the price ``set_stop``
        last moved it to), else, after a restart, the attached stop of the entry the stored state
        has pending. ``None`` for a stop set only by ``set_stop``: as in a backtest, the Risk
        rules check that price at the decision, and no stop rests (#919). A split since the
        decision, which the book applies only at the next one, divides it as LEAN divided the
        broker's prices."""
        algorithm = self.algorithm
        if algorithm._selling():
            return None  # stop and sell: every stop is cancelled, and none is placed (ADR 0150 rule 4)
        ratio = float((getattr(algorithm, "_pending_splits", None) or {}).get(ticker, 1.0))
        entries = self._filled_entries(ticker)
        if entries:
            entry = entries[-1]
            # An entry still open at a split had its record rescaled with the order (#896 review
            # of 147a48cd, 1): it is divided only by the splits that found it filled.
            divisor = 1.0
            for point in (getattr(algorithm, "_split_marks", None) or {}).get(ticker) or ():
                if entry["order_id"] not in point["rescaled"]:
                    divisor *= float(point["ratio"])
            return float(entry["attach_stop"]) / divisor
        stop = self._rules_stop(ticker)
        return None if stop is None else stop / ratio

    def _rules_stop(self, ticker):
        book = getattr(getattr(self.algorithm, "_runtime", None), "book", None)
        position = book.positions.get(ticker) if book is not None else None
        stop = getattr(position, "stop", None) if position is not None else None
        if position is not None and not position.stop_attached:
            stop = None  # set only by set_stop: the Risk rules check it at the decision (#919)
        if stop is None and book is not None:
            pending = book.orders.get(ticker)
            if pending is not None and getattr(pending, "attach_stop", None) is not None \
                    and pending.pending_quantity > 0:
                stop = pending.attach_stop
        return None if stop is None else float(stop)

    def stop_due(self, ticker):
        """An entry filled at a session's close gets its stop once the fill is reported, at or
        after that session's close (ADR 0098 rule 4), so it works from the next session (0096
        rule 5). Paper simulates close fills and may report one early; the stop then waits for
        the close, as a day's last minutes aren't the stop's."""
        entries = self._filled_entries(ticker)
        if not entries or entries[-1]["order_type"] != "moc":
            return True
        algorithm = self.algorithm
        hours = algorithm.Securities[algorithm._anchor].Exchange.Hours
        close = hours.GetNextMarketClose(_as_datetime(date.fromisoformat(entries[-1]["submitted_for"])), False)
        return algorithm._now() >= _as_datetime(close)

    def unexplained(self, ticker, held):
        runtime = getattr(self.algorithm, "_runtime", None)
        check = getattr(runtime, "unexplained_shares", None)
        if check is None:
            return None
        # A split LEAN applied to the holdings since the last decision, which the book applies
        # only at the next one, explains its shares; the fills before it are in old shares.
        algorithm = self.algorithm
        return check(ticker, held, self._fills(), dict(getattr(algorithm, "_pending_splits", None) or {}),
                     algorithm._split_points())

    def restarted(self):
        """A new process: the splits since the last decision that no process saw (#896)."""
        self.algorithm._splits_while_down()

    def fills_of(self, ticker):
        """How many of ``ticker``'s fills no decision has counted yet."""
        return sum(1 for f in self._fills() if f.symbol == ticker)

    def new_client_id(self, ticker):
        """A client order id (the LEAN tag's last part, Alpaca's ``client_order_id``), unique
        to the deployment and the process."""
        self.count += 1
        deployment = (getattr(self.algorithm, "_state_key", None) or "").rsplit("/", 1)[-1][:8]
        return f"{deployment}{self.started}-{self.count}"

    def place_stop(self, ticker, quantity, price, client_id):
        algorithm = self.algorithm
        tag = f"{STOP_TAG}{ticker}:{client_id}"
        ticket = algorithm.StopMarketOrder(self._symbol(ticker), -int(quantity), float(price), True, tag)
        order_id = int(ticket.OrderId)
        if order_id <= 0:
            return None
        early = algorithm._orders.get(order_id) or {}
        algorithm._uncount_record_bytes(early or None)
        algorithm._orders[order_id] = {
            "order_id": order_id, "symbol": ticker, "quantity": -int(quantity), "order_type": PROTECTIVE_STOP,
            "tag": tag, "setup": None, "submitted_for": algorithm._now().date().isoformat(),
            "status": early.get("status", "pending"), "fill_price": early.get("fill_price"),
            "fill_quantity": early.get("fill_quantity", 0), "fees": early.get("fees", 0.0),
            "events": early.get("events", []), "stop": float(price), "entry_order_id": None,
            "entry_session": None, "entry_bar_fill": None, "restored": "placed", **algorithm._placed_now(),
            **(account.stop_again(ticker) if (account := getattr(algorithm, "_account", None)) is not None else {}),
        }
        algorithm._count_record_bytes(algorithm._orders[order_id])
        return order_id

    def replace_stop(self, order_id, quantity, price, tag):
        """Ask the broker to replace the stop's quantity and price (Alpaca's PATCH), under the
        replace's own tag (its client order id, #900). LEAN's quantity is the order's whole, the
        part already filled included."""
        record = self.algorithm._orders.get(order_id) or {}
        total = -int(quantity) + int(record.get("fill_quantity") or 0)
        self.asked[order_id] = (total, float(price))
        fields = UpdateOrderFields()  # LEAN's
        fields.Quantity = total
        fields.StopPrice = float(price)
        fields.Tag = tag
        # Its record keeps the old size until the broker confirms the change.
        ticket = self.algorithm.Transactions.GetOrderTicket(order_id)
        before = len(list(getattr(ticket, "UpdateRequests", None) or []))
        ticket.Update(fields)
        return ("update", before)  # this request's place among the ticket's update requests

    def cancel(self, order_id, reason):
        # No tag: LEAN would write it over the stop's own (the reason stays in the record).
        self.algorithm.Transactions.CancelOrder(order_id)
        record = self.algorithm._orders.get(order_id)
        if record is not None:
            record["cancel_requested"] = True
            record["cancel_reason"] = reason
        return ("cancel", None)

    def change_refused(self, order_id, request):
        """LEAN reports some refusals with no order event, only on the request's answer on the
        ticket: the message when ``request`` (the one :meth:`replace_stop` or :meth:`cancel`
        returned) was refused. A request from an earlier process has no ticket here."""
        ticket = self.algorithm.Transactions.GetOrderTicket(order_id)
        if ticket is None or request is None:
            return None
        kind, index = request
        if kind == "cancel":
            request = getattr(ticket, "CancelRequest", None)
        else:
            updates = list(getattr(ticket, "UpdateRequests", None) or [])
            request = updates[index] if 0 <= index < len(updates) else None
        response = getattr(request, "Response", None) if request is not None else None
        if response is None or not getattr(response, "IsError", False):
            return None
        return str(getattr(response, "ErrorMessage", "") or "refused")

    def rescale_asked(self, filled_before, factor):
        """A pending update at a split, as the broker holds the order: its filled and its
        remaining shares each rounded down (``filled_before``: order id -> filled shares)."""
        for order_id, filled in filled_before.items():
            if order_id in self.asked:
                total, price = self.asked[order_id]
                self.asked[order_id] = (split_shares(filled, 1.0 / factor) + split_shares(total - filled, 1.0 / factor),
                                        price * factor)

    def events_tagged(self):
        """Whether order events carry the client order id of the request they answer (#900
        item 8). Until they do, the five-minute read never counts a change refused: a late
        answer could otherwise be credited to the next change (ADR 0028 rule 6)."""
        return False

    def adopt_read(self, order_id, order):
        """A stop's size, price and client id from the broker's order (ADR 0028 rule 6: the
        reconcile goes on from what the broker shows)."""
        record = self.algorithm._orders.get(order_id)
        if record is not None and order.open:
            record["quantity"] = int(order.quantity) + int(record.get("fill_quantity") or 0)
            record["stop"] = order.stop_price
            record["tag"] = order.tag or record.get("tag")
        # What a change still in flight on the order asked for stays: its own answer uses it.

    def read_order(self, order_id):
        """The stop order as the broker holds it (ADR 0028 rule 6, five minutes with no answer).
        Unknown (None) until the brokerage reports orders as Alpaca holds them (#900 item 5):
        LEAN's own copy keeps changes the broker refused, so it can't stand in."""

    def confirmed(self, order_id, quantity, price, tag):
        record = self.algorithm._orders.get(order_id)
        if record is not None:
            record["tag"] = tag
            asked = self.asked.pop(order_id, None)
            if asked is None:
                # A replace an earlier process asked for: shares filled since it asked change what
                # the broker applied, so the size is the broker's order as reported (#900).
                order = self.algorithm.Transactions.GetOrderById(order_id)
                asked = ((int(order.Quantity), float(order.StopPrice)) if order is not None
                         else (-int(quantity), float(price)))
            # A split since the replace was asked rescaled what it asked for (see
            # ``_rescale_open_orders``): the size and price confirmed are in today's shares.
            if asked[1] != record.get("stop"):
                record.update(self.algorithm._placed_now())  # minutes before the new price don't count for it
            record["quantity"], record["stop"] = asked

    def send_sale(self, waiting, quantity):
        algorithm, intent = self.algorithm, waiting.intent
        # The client id the protection saved, in the order's tag.
        intent = replace(intent, quantity=-int(quantity), tag=f"{intent.tag}#{waiting.client_id}")
        order_id = algorithm._submit(intent, waiting.session)
        decision = next((r for r in reversed(algorithm._decisions)
                         if r.get("session") == waiting.session.isoformat() and "order_ids" in r), None)
        if decision is not None:
            decision["order_ids"].append(order_id)
        if order_id <= 0 or algorithm._orders[order_id]["status"] == "rejected":
            return None
        return order_id

    def market_sale(self, ticker, quantity, client_id):
        return self._sell_at_market(ticker, quantity, f"v3:stop_restored_triggered#{client_id}")

    def sell_all(self, ticker, quantity, tag):
        """Stop and sell's sale of every share held (:mod:`sigmarail_lab.v3.paper_sale`)."""
        return self._sell_at_market(ticker, quantity, tag)

    def _sell_at_market(self, ticker, quantity, tag):
        algorithm = self.algorithm
        intent = OrderIntent(ticker, -int(quantity), "market", tag)
        session = algorithm._now().date()
        algorithm._placing = (intent, session)
        try:
            ticket = algorithm.MarketOrder(self._symbol(ticker), -int(quantity), True, intent.tag)
        finally:
            algorithm._placing = None
        order_id = int(ticket.OrderId)
        if order_id <= 0:
            return None
        algorithm._record_intent(order_id, intent, session)
        return order_id

    def passed(self, ticker, price, message):
        """Whether the broker refused the stop because the market is already through it: its
        rejection says so, or the last price is at or below the stop."""
        if _PASSED_STOP.search(message or ""):
            return True
        symbol = self._symbol(ticker)
        security = getattr(self.algorithm, "Securities", {}).get(symbol) if symbol is not None else None
        last = float(getattr(security, "Price", 0.0) or 0.0) if security is not None else 0.0
        return 0.0 < last <= float(price)

    def resolved(self, waiting, outcome, order_id=None):
        self.algorithm._resolve_held(waiting, outcome, order_id)

    def note(self, ticker, outcome, **facts):
        self.algorithm._note_protection(ticker, outcome, facts)

    def halt(self, message):
        algorithm = self.algorithm
        prefix = message.split(":", 1)[0]
        algorithm._alert("halt", f"{message}; the deployment stops instead of guessing (ADR 0012)",
                         ticker=prefix if prefix in algorithm._symbols or prefix in self.symbols else None)
        quit_ = getattr(algorithm, "Quit", None)
        if quit_ is not None:
            quit_(message)

    def now(self):
        return self.algorithm._now()

    def load(self):
        account = getattr(self.algorithm, "_account", None)
        if account is not None:
            try:
                return account.resume()
            except Exception as error:
                self.halt(f"the saved account couldn't be put back ({type(error).__name__}: {error})")
                raise
        key = getattr(self.algorithm, "_held_key", None)
        if key is None:
            return None
        store = self.algorithm.ObjectStore
        return store.Read(key) if store.ContainsKey(key) else None

    def save(self, payload):
        account = getattr(self.algorithm, "_account", None)
        if account is not None:
            account.protection = payload
            account.save()
            return
        key = getattr(self.algorithm, "_held_key", None)
        if key is not None:
            self.algorithm.ObjectStore.Save(key, payload)

    def alert(self, message):
        """Protection's alerts each start with the ticker they are about."""
        prefix = message.split(":", 1)[0]
        ticker = prefix if prefix in self.algorithm._symbols or prefix in self.symbols else None
        self.algorithm._alert("protection", message, ticker=ticker)

    def intent_from(self, data):
        return OrderIntent(**data)


class SigmaRailV3Algorithm(QCAlgorithm):
    """Run-package-driven harness for the version 3 slot framework."""

    #: Decision hook ``decide(context) -> list[OrderIntent]``. Initialize binds the
    #: five-slot runtime for the package's strategy document unless a test replaced it.
    decide = None
    #: A backtest's seconds by stage, for its log (#1669). A live deployment has none: its broker
    #: events come on another thread.
    _timer = None
    _holdings = None
    #: A backtest's whose rows are in capture files: the stocks it follows come and go (ADR 0159).
    _followed = None
    #: LEAN's ClickHouse data provider, in a backtest on an engine that has it.
    _provider = None

    def Initialize(self):
        if not getattr(self, "LiveMode", False):
            self._timer = StageTimer()
            self._timer.mark("initialize_start")
            self._timer.enter("initialize")
        package_path = resolve_package_path(_PROJECT_ROOT, self.GetParameter(LEAN_PARAMETER_PATH) or "")
        # Verify the package before subscribing to any data (design section 4.11).
        self._package = load_run_package(
            package_path, expected_package_hash=self.GetParameter(LEAN_PARAMETER_SHA256) or ""
        )
        spec = self._package.run_spec
        self.Log(f"SigmaRail v3 run package {self._package.package_hash}")
        self.Log(f"SigmaRail run costs: {spec.costs.to_json()}")

        # ADR 0099 rule 5: a paper spec runs only live, and a live deployment only on a paper spec.
        self._paper = bool(getattr(spec, "is_paper", False))
        if type(self).decide is None and self._paper != bool(getattr(self, "LiveMode", False)):
            raise RuntimeError("a paper run spec runs only as a live deployment" if self._paper
                               else "a live deployment needs a paper run spec (ADR 0099 rule 5)")

        self.Settings.DailyPreciseEndTime = True
        self.SetStartDate(spec.start.year, spec.start.month, spec.start.day)
        if spec.end is not None:  # a paper deployment is open-ended
            self.SetEndDate(spec.end.year, spec.end.month, spec.end.day)
        self.SetCash(spec.cash)
        account_type = AccountType.Cash if spec.brokerage.account_type == "cash" else AccountType.Margin
        if getattr(self, "LiveMode", False):
            alpaca = spec.brokerage.model == "alpaca"
            self.SetBrokerageModel(_live_brokerage_model(AlpacaBrokerageModel if alpaca else DefaultBrokerageModel,
                                                         None if alpaca else account_type))
        else:
            self.SetBrokerageModel(_brokerage_name(spec.brokerage.model), account_type)
        self.SetSecurityInitializer(_security_initializer_for(spec.costs, self))

        capture = Capture.from_json(self._package.capture)
        self._run_files = {} if self._paper or capture.members else self._read_run_index()
        if self._run_files:
            capture = replace(capture, answered={})  # its files hold listed stocks only (ADR 0159 rule 8)
        captured, self._classification = self._scan_run_files() if self._run_files else (
            capture.tickers(), _classification_totals(self._package.capture))
        self._record_bytes = 0  # the session record's size so far (#206)
        self._count_record_bytes(self._classification)
        self._runtime = StrategyRuntime(
            self._package.strategy, self._package.params, capture, initial_cash=float(spec.cash)
        )
        self._runtime.note_data_dates(self._run_files)
        self._count_record_bytes(self._runtime.params)
        self._decide = type(self).decide or self._runtime.decide
        # ADR 0012 and #224: a live deployment keeps the runtime's state, per deployment, and
        # continues from it after a restart: in LEAN's object store, or for paper in the saved
        # account (ADR 0150 rule 4). Backtests don't.
        self._state_key = self._held_key = self._account = self._actions = None
        if getattr(self, "LiveMode", False) and type(self).decide is None:
            deployment = self.GetParameter("deployment-id") or self._package.package_hash
            self._state_key = f"sigmarail/v3-state/{deployment}.json"
            # The sales waiting on their stop's shrink or cancel, kept apart from the runtime's
            # state: the only protection state a restart needs (#896 redesign).
            self._started_at = self.Time  # splits before it are read from LEAN's history
            if self._paper:
                self._open_account(deployment)
            else:
                self._held_key = f"sigmarail/v3-held/{deployment}.json"
                if self.ObjectStore.ContainsKey(self._state_key):
                    self._runtime.restore(json.loads(self.ObjectStore.Read(self._state_key)))
                    self.Log(f"SigmaRail v3: restored the live state {self._state_key}")
        # A backtest with capture files subscribes a stock when it is ordered (``FollowedStocks``).
        # Any other run subscribes every symbol it could hold: the captured members and others. A paper
        # deployment's capture starts empty; it also subscribes what its restored state holds or
        # has ordered, and each session's new tickers as their files arrive (ADR 0099 rule 4).
        tickers = sorted(
            captured
            | (set(self._runtime.book.positions) | set(self._runtime.book.orders) if self._paper else set())
            | (self._account.tickers() if self._account is not None else set())
        )
        if self._run_files:
            tickers = []
        if not getattr(self, "LiveMode", False):
            self._provider = lean_provider()
            self._preload_prices([*tickers, spec.benchmark])
        self._symbols = {}
        for ticker in tickers:
            self._symbols[ticker] = self._subscribe(ticker)
        # The benchmark is a run setting and the schedule anchor; it never trades on its own.
        if spec.benchmark not in self._symbols:
            bench = self.AddEquity(spec.benchmark, Resolution.Daily)
            bench.SetDataNormalizationMode(DataNormalizationMode.Raw)
            self._anchor = bench.Symbol
        else:
            self._anchor = self._symbols[spec.benchmark]
        anchor = self._anchor
        self.SetBenchmark(spec.benchmark)

        self._last_bars = {}
        self._orders = OrderLog(rescan=bool(getattr(self, "LiveMode", False)))
        # A backtest's positions change only with an order's event; an account at a broker can by itself.
        self._holdings = None if getattr(self, "LiveMode", False) else Holdings(self._symbols, self._read_position)
        if self._run_files:
            self._followed = FollowedStocks(
                self, self._provider, self._session_trade_bar, self._lean_day_bars, lean_listing_dates())
            self.Securities[anchor].SetMarginInterestRateModel(_bars_before_orders(self._followed))
        # ADR 0028 rule 3: each position's resting protective sell stop, by ticker.
        self._protective = {}
        self._invalid_orders = 0  # orders LEAN refused before giving them an id
        self._decisions = []
        self._sessions = []
        self._corporate_actions = []
        # A backtest's record is written to disk as the run goes; a paper run keeps its own in memory.
        self._record_file = None if self._paper or spec.end is None else RecordWriter(
            _record_path(), sort_keys=True)
        self._decided_sessions = set()
        # The sessions the run will record (#206, #208): the exchange's sessions in the run's
        # dates, which the schedule below decides.
        self._written_at = deque(maxlen=SESSION_RECORD_PROJECTION_AFTER + 1)
        # A paper deployment has no end, so no session count and no size projection (ADR 0099 rule 6).
        self._total_sessions = (None if spec.end is None else
                                _trading_sessions(self.Securities[anchor].Exchange.Hours, spec.start, spec.end))
        data_dates = len(self._run_files or capture.members)
        if self._total_sessions is not None and data_dates != self._total_sessions:
            self.Log(f"SigmaRail v3: the capture has {data_dates} data dates for "
                     f"{self._total_sessions} sessions; the record size is projected over the sessions")
        # The benchmark's raw closes and corporate actions, captured with the run (ADR 0014)
        # so its total return is computed from the run's own evidence.
        self._benchmark = {"symbol": spec.benchmark, "price_basis": "raw", "closes": [], "corporate_actions": []}
        self._restore_splits()
        self._fills_since_decision = []
        self._decide_mode = self._runtime.doc.schedule.decide
        _enable_close_fills(self._decide_mode)
        self.Schedule.On(
            self.DateRules.EveryDay(anchor),
            _decision_time_rule(self.TimeRules, anchor, self._decide_mode, getattr(self, "LiveMode", False)),
            self._decide_session_or_record_failure,
        )
        if getattr(self, "LiveMode", False):
            # Every minute, every ticker is reconciled with the broker's open orders: a stop for
            # the held shares, a held sale sent or expired at its deadline (ADR 0028 rule 6, #899).
            self.Schedule.On(self.DateRules.EveryDay(anchor), self.TimeRules.Every(timedelta(minutes=1)),
                             self._protection_pass)
        if self._paper:
            self._price_source = _paper_price_source()
            self.Schedule.On(self.DateRules.EveryDay(anchor), self.TimeRules.Every(paper_clock.PRICE_PASS_EVERY),
                             self._price_pass)
        if self._timer is not None:
            self._timer.leave()
            self._timer.mark("initialize_end")

    def _subscribe(self, ticker, **options):
        equity = self.AddEquity(ticker, Resolution.Daily, **options)
        equity.SetDataNormalizationMode(DataNormalizationMode.Raw)
        return equity.Symbol

    def _session_trade_bar(self, symbol, bar, ratio):
        """LEAN's daily bar of a session, with its prices and volume in the shares after a split of
        ``ratio`` new shares per old, as LEAN restates a security's last bar."""
        hours = self.Securities[self._anchor].Exchange.Hours
        opens = hours.GetNextMarketOpen(datetime(bar.session.year, bar.session.month, bar.session.day), False)
        closes = hours.GetNextMarketClose(opens, False)
        return TradeBar(opens, symbol, bar.open / ratio, bar.high / ratio, bar.low / ratio, bar.close / ratio,
                        bar.volume * ratio, closes - opens)

    def _lean_day_bars(self, symbols, session):
        """LEAN's bars of a session that has closed, by ticker; a stock without one isn't there.
        Regular hours, asked for by name: a stock subscribed with extended hours would have its bar
        start before an order made ahead of the open, and LEAN wouldn't fill the order with it."""
        midnight = datetime(session.year, session.month, session.day)
        history = self.History[TradeBar](symbols, midnight, midnight + timedelta(days=1), Resolution.Daily,
                                         fillForward=False, extendedMarketHours=False)
        return {self._ticker_of(bar.Symbol): bar for bars in history for bar in bars.Values}

    # -- a backtest's inputs, one file per data date (ADR 0159) -------------------

    def _read_run_index(self):
        """``{data date: sha256}`` of the run's capture files. A package without rows needs them, and
        an index that isn't the one the worker staged stops the run: a lost line would be a lost date."""
        raw = (_PROJECT_ROOT / CAPTURE_DIR / CAPTURE_INDEX).read_bytes()
        staged = self.GetParameter(LEAN_PARAMETER_INDEX_SHA256) or "no hash"
        found = "sha256:" + hashlib.sha256(raw).hexdigest()
        if found != staged:
            raise CaptureFileError(f"{CAPTURE_DIR}/{CAPTURE_INDEX} hashes to {found}; the run was staged with {staged}")
        self._requests = RunRequests(_PROJECT_ROOT / CAPTURE_DIR, raw)
        return {entry["date"]: entry["sha256"] for entry in map(json.loads, raw.splitlines())}

    @timed("check_files")
    def _scan_run_files(self):
        """Check every file against the index before the run starts; return the tickers in them and
        the classification totals. One date's rows are in memory at a time."""
        tickers, counts = set(), {}
        date_file = Capture.from_json(self._package.capture)
        for as_of, sha256 in self._run_files.items():
            date_file.forget_dates()
            date_file.add_date_file((_PROJECT_ROOT / CAPTURE_DIR / f"{as_of}.json").read_bytes(),
                                    data_date=date.fromisoformat(as_of), sha256=sha256)
            tickers |= date_file.tickers()
            counts.update(date_file.classification)
        return tickers, _classification_totals({"classification": counts} if counts else {})

    @timed("read_file")
    def _take_run_file(self, data_date):
        """Put the data date's file in the capture in place of the date before; return its hash. A
        file that can't be read stops the run. ``None`` for a date the run has no file for, which
        the runtime records as not captured."""
        as_of = data_date.isoformat()
        self._runtime.capture.forget_dates()
        if as_of not in self._run_files:
            return None
        return self._runtime.add_capture_file((_PROJECT_ROOT / CAPTURE_DIR / f"{as_of}.json").read_bytes(),
                                              data_date=data_date, sha256=self._run_files[as_of])

    @timed("read_answers")
    def _take_answers(self, data_date):
        """Add the rows of the stocks that are held, ordered or have a live signal and that the
        date's file doesn't list, asking the worker for those not asked for yet (ADR 0159 rule 8).

        Called once the day orders of the session before have expired: nothing reads a row for a
        stock whose order has ended, and most such stocks leave the list the next day."""
        capture = self._runtime.capture
        held, live = self._runtime.tickers_followed()
        held |= {fill.symbol for fill in getattr(self, "_fills_since_decision", ())}
        held = {t for t in held if t in self._symbols and self.Portfolio[self._symbols[t]].Quantity != 0}
        ordered = {record["symbol"] for record in self._order_log().open_records()}
        needed = (held | live | ordered) - {str(row["ticker"]) for row in capture.rows(data_date)}
        if not needed:
            return
        for name, raw, sha256, tickers in self._requests.files(data_date.isoformat(), needed):
            capture.add_answer(raw, data_date=data_date, name=name, sha256=sha256, tickers=tickers)

    # -- a paper deployment's inputs (ADR 0099) ---------------------------------

    def _read_capture_file(self, data_date):
        """Add the data date's capture file (rules 2 and 3); return ``(sha256, None)``, or
        ``(None, reason)`` when the session must be skipped. Stale data is never used."""
        raw, sha256, reason = self._capture_bytes(data_date.isoformat())
        if reason is not None:
            return None, reason
        try:
            return self._runtime.add_capture_file(raw, data_date=data_date, sha256=sha256), None
        except CaptureFileError as exc:
            return None, str(exc)

    @staticmethod
    def _capture_bytes(as_of):
        """``(bytes, the index's sha256, None)`` of a date's capture file, or ``(None, None, reason)``."""
        directory = _PROJECT_ROOT / CAPTURE_DIR
        try:
            lines = (directory / CAPTURE_INDEX).read_text(encoding="utf-8").splitlines()
        except OSError:
            return None, None, f"no {CAPTURE_DIR}/{CAPTURE_INDEX}: the capture for {as_of} is missing"
        entries = []
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue  # a line that names no date says nothing about this one
            if isinstance(entry, dict) and entry.get("date") == as_of:
                entries.append(entry)
        if not entries:
            return None, None, f"{CAPTURE_DIR}/{CAPTURE_INDEX} has no line for {as_of}: the capture is missing"
        if len(entries) > 1:
            return None, None, f"{CAPTURE_DIR}/{CAPTURE_INDEX} has {len(entries)} lines for {as_of}"
        try:
            return (directory / f"{as_of}.json").read_bytes(), str(entries[0].get("sha256")), None
        except OSError:
            return None, None, f"{CAPTURE_DIR}/{as_of}.json is missing"

    def _session_document(self, day):
        """A finished session's data file as it was written, for its splits and dividends; None
        while it is missing or isn't what the index says."""
        raw, sha256, reason = self._capture_bytes(day.isoformat())
        if reason is not None or "sha256:" + hashlib.sha256(raw).hexdigest() != sha256:
            return None
        document = json.loads(raw)
        return document if all(isinstance(document.get(k), dict) for k in ("actions", "bars", "benchmark")) else None

    def _subscribe_new_tickers(self, data_date):
        """Rule 4: subscribe each ticker first seen in the date's file, then take every price from
        that file (ADR 0150 rule 3). A ticker without a bar in it has no price (ADR 0042).
        Returns ``{new ticker: whether the file has its bar}``."""
        capture, as_of = self._runtime.capture, data_date.isoformat()
        tickers = ({str(r["ticker"]) for r in capture.rows(data_date) or ()}
                   | set(capture.others.get(as_of, {})) | set(capture.bars.get(as_of, {})))
        added = sorted(tickers - set(self._symbols))
        for ticker in added:
            self._symbols[ticker] = self._subscribe(ticker)
        self._take_file_prices(data_date)
        return {ticker: capture.bar(data_date, ticker) is not None for ticker in added}

    def _take_file_prices(self, data_date):
        """ADR 0150 rule 3: the decision's bars are the file's, and each ticker's LEAN price is
        its close, divided by a split effective since, so LEAN's account value and order checks
        use what the decision reads. A ticker without a bar keeps its last known close there
        (ADR 0042), but no bar."""
        runtime = self._runtime
        runtime.splits_after_data = later = self._splits_after(data_date)
        for ticker, symbol in self._symbols.items():
            bar = runtime.capture.bar(data_date, ticker)
            if bar is not None:
                self._last_bars[ticker] = bar
                self._set_lean_price(symbol, bar.close / later.get(ticker, 1.0))
            elif ticker in runtime.book.last_prices:
                self._set_lean_price(symbol, self._price_without_bar(ticker))
        # LEAN keeps its account value until the next time step unless told the prices changed.
        self.Portfolio.InvalidateTotalPortfolioValue()
        self._take_file_benchmark(data_date)

    def _price_without_bar(self, ticker):
        """What a ticker with no bar is valued at: its close at the last decision, divided by every
        split since then, or LEAN's own price when no decision had one."""
        close = self._runtime.book.last_prices.get(ticker)
        if close is None:
            return float(self.Securities[self._symbols[ticker]].Price)
        return close / self._pending_splits.get(ticker, 1.0)

    def _open_account(self, deployment):
        """Paper keeps its whole account in one file (ADR 0150 rule 4). The strategy's state
        comes back here; the rest waits until LEAN has its cash and holdings."""
        self._account = PaperAccount(self, output=self._paper_sessions_dir().parent, deployment=deployment,
                                     run_package=self._package.package_hash)
        self._actions = AccountActions(self, self._account, _PROJECT_ROOT)
        self._sale = paper_sale.Sale(self, self._account)
        # LEAN's time, not the clock's: LEAN set it just before ``Initialize`` and runs each event
        # from then on, so a start that takes past 09:00 still has that day's decision.
        self._engine_started = _as_datetime(self.Time)
        if self._account.state is not None:
            self._runtime.restore(self._account.state)
            self.Log("SigmaRail v3: continues from the saved account")

    def _set_lean_price(self, symbol, price):
        """A trade tick carries a price alone: the bar's open, high or low can be unknown."""
        tick = Tick()
        tick.Time, tick.Symbol, tick.Value = self.Time, symbol, price
        self.Securities[symbol].SetMarketPrice(tick)

    def _splits_after(self, data_date):
        """``{ticker: ratio}`` (new shares per old) of the splits noted since the last decision
        that took effect after ``data_date``: the file's close is from before them."""
        ratios = {}
        for ticker, points in (getattr(self, "_split_marks", None) or {}).items():
            for point in points:
                if point["session"] is None or point["session"] > data_date.isoformat():
                    ratios[ticker] = ratios.get(ticker, 1.0) * float(point["ratio"])
        return ratios

    def _take_file_benchmark(self, data_date):
        """ADR 0150 rule 8: the benchmark's close, splits and dividends from the date's file, in
        the record's form. What the file doesn't know is left out or ``None``."""
        self._take_benchmark(data_date.isoformat(), self._runtime.capture.benchmark.get(data_date.isoformat()))

    def _take_benchmark(self, session, found):
        """One session's benchmark, as its data file has it."""
        if found is None:
            return
        record = self._benchmark
        for action in sorted(found["actions"], key=lambda a: a["action"] != "split"):  # splits first
            value = action["value"]
            if action["action"] == "split":  # the record's factor is old/new shares, the file's ratio new/old
                entry = {"type": "split", "split_factor": 1.0 / value if value else None}
            else:
                entry = {"type": "dividend", "distribution": value}
            record["corporate_actions"].append({"session": session, **entry, "reference_price": None})
            self._count_record_bytes(record["corporate_actions"][-1])
        if found["closeunadj"] is not None:
            record["closes"].append({"session": session, "close": float(found["closeunadj"])})
            self._count_record_bytes(record["closes"][-1])

    def _write_paper_session(self, record, *, interrupted=False):
        """Rule 6: each decision of a paper deployment writes its own file and appends a line to
        the index, so the record of an open-ended run is read while it runs. No file is rewritten:
        a session decided again after a restart keeps its first file."""
        directory = self._paper_sessions_dir()
        name = f"{record['session']}.json"
        if (directory / name).exists():
            self._alert("session_record", f"{PAPER_SESSIONS_DIR}/{name} exists; the session's first record stands",
                        session=record["session"])
            self._session_recorded(record["session"])
            return
        runtime = self._runtime
        decided = not record.get("skipped")
        as_of = record.get("data_through")
        document = {
            "kind": "sigmarail.v3.paper_session",
            "version": 1,
            "run_package": dict(self._package.hashes),
            "decision": record,
            "slot_record": runtime.records[-1] if decided and runtime.records and not interrupted else None,
            "orders": [self._orders[i] for i in record.get("order_ids", ()) if i in self._orders],
            "universe_classification": _classification_totals(
                {"classification": {as_of: runtime.capture.classification[as_of]}}
                if as_of in runtime.capture.classification else {}),
        }
        text = json.dumps(document, separators=(",", ":"), sort_keys=True, default=str)
        replace_file(directory / name, text.encode("utf-8"))
        self._append_paper_index({
            "kind": "decision", "session": record["session"], "file": name, "skipped": not decided,
            **({"reason": record.get("reason")} if not decided else {}),
            "sha256": "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()})
        self._session_recorded(record["session"])
        self._write_engine_status(force=True)

    def _session_recorded(self, session):
        """The session has its record: the saved account, now with the decision's orders, says so,
        and the note that its decision began has done its work."""
        self._deciding_note(session).unlink(missing_ok=True)
        account = getattr(self, "_account", None)
        if account is not None:
            account.last_session = max(account.last_session or session, session)
            account.save()

    def _append_paper_index(self, line):
        """Append one line to the sessions index and fsync it (#896), then to the monitor's
        copy (#883). The copy catches up from the index, so a crash between the two leaves no
        line out for long."""
        _append_json(self._paper_sessions_dir() / PAPER_SESSIONS_INDEX, line)
        monitor = self._monitor_dir()
        if monitor is None:
            return
        try:
            path = monitor / PAPER_SESSIONS_DIR / PAPER_SESSIONS_INDEX
            copied = len(_complete_lines(path))
            for missing in self._read_paper_index()[copied:]:
                # A session's file is copied, the same bytes, before its line: an index line
                # never names a file the monitor doesn't have.
                name = missing.get("file")
                if name and not (path.parent / name).exists():
                    replace_file(path.parent / name, (self._paper_sessions_dir() / name).read_bytes())
                _append_json(path, missing)
        except OSError as error:
            self.Debug(f"SigmaRail v3: the monitor's sessions index couldn't be written ({error})")

    # -- result lines (ADR 0161) -------------------------------------------------

    def _take_seq(self):
        """The next result line's number. The account keeps the last one given."""
        holder = getattr(self, "_account", None) or self
        holder.results_seq = getattr(holder, "results_seq", 0) + 1
        return holder.results_seq

    def _emit(self, line, *, seq=None, save=True):
        """Write one result line to the sessions index under the next number, then save the
        account that reflects it (rule 4; ``save`` False when the caller's own save follows). A
        line that can't be written raises, and from then on this process saves nothing (LEAN
        goes on handling events after the error): no saved account holds a number without its
        line. Only the close's write is tried again, under the same number."""
        line = {**line, "seq": self._take_seq() if seq is None else seq}
        account = getattr(self, "_account", None)
        try:
            self._append_paper_index(line)
        except Exception:
            if account is not None:
                account.unwritten.add(line["seq"])
            raise
        if account is not None:
            account.unwritten.discard(line["seq"])
        if save and account is not None:
            account.save()
        return line["seq"]

    def _emit_order(self, record, kind="order", *, save=False):
        """An order's line for its last event. The order's first line gives it its ``order_ref``.
        The first one that isn't written says that saving has stopped (:meth:`_saving_stopped`)."""
        seq = self._take_seq()
        try:
            line = (expired_line if kind == "expired" else order_line)(
                {**record, "order_ref": record.get("order_ref", seq)},
                **({} if kind == "expired" else {"kind": kind}), broker_ids=self._broker_ids(record["order_id"]))
            self._emit(line, seq=seq, save=False)
        except Exception:  # ADR 0161 rule 4: the number is taken, so this is a line that wasn't written
            if getattr(self, "_account", None) is not None:
                self._account.unwritten.add(seq)
                self._saving_stopped(record["symbol"])
            raise
        record.setdefault("order_ref", seq)  # only a line that was written is named
        if save and getattr(self, "_account", None) is not None:
            self._account.save()
        return seq

    def _saving_stopped(self, ticker):
        """The first order or fill line that wasn't written: one alert, and the engine's status
        says since when nothing is saved. LEAN goes on trading (rule 4), so a person must know.
        A close line isn't said here: its write is tried again."""
        if getattr(self, "_saving_stopped_since", None) is not None:
            return
        self._saving_stopped_since = self._utc_stamp()
        self._alert(paper_clock.RESULTS_NOT_SAVED, paper_clock.results_not_saved_words(ticker, self._now()),
                    ticker=ticker)
        self._write_engine_status(force=True)

    def _broker_ids(self, order_id):
        """LEAN's ``Order.BrokerId`` for an order at a real brokerage. LEAN's paper and backtesting
        brokerages have no ids of their own, and LEAN lists its own order id there: none is written."""
        if order_id <= 0 or not self._brokerage_has_ids():
            return []
        order = self.Transactions.GetOrderById(order_id)
        return [str(i) for i in (getattr(order, "BrokerId", None) or ())]

    def _brokerage_has_ids(self):
        """Whether the launch settings name a brokerage other than LEAN's paper or backtesting one."""
        known = getattr(self, "_has_broker_ids", None)
        if known is None:
            config = globals().get("Config")
            name = str(config.Get("live-mode-brokerage") or "") if config is not None else ""
            known = self._has_broker_ids = bool(name) and name not in ("PaperBrokerage", "BacktestingBrokerage")
        return known

    def _record_close(self, session, clock):
        """One ``close`` line a session: the account's equity, and its cash, settled and not,
        once its last fills are in. Only a session whose close was priced has one (the account
        says which, so a later process knows too). Returns False when the line couldn't be
        written: every price pass tries again, under the same number, before anything expires,
        and nothing is saved until it is in the index or the next session starts."""
        account = getattr(self, "_account", None)
        if account is None:
            return True
        if account.close_priced != session.isoformat():
            self._say_close_unpriced(session)
            return True
        tried = getattr(self, "_close_tried", None)  # the number of this session's close line whose write failed
        books = self.Portfolio
        close = clock.close.astimezone(ZoneInfo("America/New_York")).replace(tzinfo=None)
        line = {"kind": "close", "session": session.isoformat(), "time": close.isoformat(),
                "equity": float(books.TotalPortfolioValue),
                "cash": float(books.CashBook["USD"].Amount) + float(books.UnsettledCashBook["USD"].Amount)}
        try:
            if tried is not None or getattr(self, "_closes_written", None) is None:
                # After a failed write the file is read again: the line may be in it all the same.
                self._closes_written = closed_sessions(self._read_paper_index())
            if session.isoformat() not in self._closes_written:
                self._close_tried = self._take_seq() if tried is None else tried
                self._emit(line, seq=self._close_tried)
                self._closes_written.add(session.isoformat())
            elif tried is not None:
                account.unwritten.discard(tried)
                account.save()
        except OSError as error:
            if tried is None:
                self.Debug(f"SigmaRail v3: the close of {session.isoformat()} couldn't be written to the "
                           f"sessions index ({error}); it is tried again")  # once, however long it lasts
            return False
        self._close_tried = None
        return True

    def _say_close_unpriced(self, session):
        """A session that ends with its close unpriced has no close line (rule 1), and says so
        once, with what kept it unpriced at the last full answer: not at each pass, and not
        again after a restart, as the alerts file already has it."""
        day = session.isoformat()
        if getattr(self, "_close_unpriced_said", None) == day:
            return
        self._close_unpriced_said = day
        monitor = self._monitor_dir()
        try:
            if monitor is not None and any(
                    json.loads(line).get("kind") == paper_clock.CLOSE_UNPRICED and json.loads(line).get("session") == day
                    for line in _complete_lines(monitor / ALERTS_FILE)):
                return
        except (OSError, ValueError):
            pass  # unreadable: said again sooner than never
        doubt = getattr(self, "_close_doubt", None)
        reason, tickers = doubt[1:] if doubt is not None and doubt[0] == day else (None, [])
        self._alert(paper_clock.CLOSE_UNPRICED, paper_clock.close_unpriced_words(session, reason, tickers),
                    ticker=tickers[0] if len(tickers) == 1 else None, session=day)

    def _give_up_close(self):
        """A close line still unwritten when the next session starts is given up: that session
        has no close line, its number names no line, and saving goes on."""
        tried = getattr(self, "_close_tried", None)
        if tried is not None:
            self._close_tried = None
            self._account.unwritten.discard(tried)
            self.Debug("SigmaRail v3: the last session's close was never written to the sessions index; "
                       "that session has no close line")

    def _write_engine_status(self, *, force=False):
        """``engine-status.json`` in the monitor folder (#883): after each session and fill
        (``force``), and at a protection pass when it changed, so a restart writes it within a
        minute. Never stops the algorithm."""
        monitor = self._monitor_dir()
        if monitor is None:
            return
        try:
            # ``saving_stopped_since``: when a result line wasn't written and the saves stopped
            # (ADR 0161 rule 4). The key is there only from then on.
            stopped = getattr(self, "_saving_stopped_since", None)
            fields = {"open_positions": sum(1 for holding in self.Portfolio.Values if int(holding.Quantity) != 0),
                      "next_session": self._next_session(),
                      **({"saving_stopped_since": stopped} if stopped is not None else {})}
            if not force and fields == getattr(self, "_engine_status", None):
                return
            status = {"at": self._utc_stamp(), **fields}
            replace_file(monitor / ENGINE_STATUS_FILE,
                         json.dumps(status, separators=(",", ":"), sort_keys=True).encode("utf-8"))
            self._engine_status = fields
        except Exception as error:  # noqa: BLE001 - a monitor file never stops a deployment
            self.Debug(f"SigmaRail v3: {ENGINE_STATUS_FILE} couldn't be written ({error})")

    def _next_session(self):
        """The next session this deployment decides, from the exchange's calendar: the next
        open whose decision time is still ahead and that isn't decided. None when unknown."""
        if getattr(self, "_decide_mode", None) != "before_open":
            return None  # the only schedule a live deployment runs (ADR 0096 rule 7)
        try:
            hours = self.Securities[self._anchor].Exchange.Hours
            now = self._now()
            opening = _as_datetime(hours.GetNextMarketOpen(now, False))
            for _ in range(3):
                decided_at = opening - timedelta(minutes=DECISION_MINUTES_BEFORE_OPEN)
                if decided_at > now and _as_date(opening) not in self._decided_sessions:
                    return _as_date(opening).isoformat()
                opening = _as_datetime(hours.GetNextMarketOpen(opening + timedelta(minutes=1), False))
        except Exception:  # noqa: BLE001 - unknown, never guessed
            return None
        return None

    def _utc_stamp(self):
        at = self._utc_now() or self.Time
        return at.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _monitor_dir(self):
        """The deployment's monitor folder, when the runner mounted one (#883)."""
        return MONITOR_DIR if getattr(self, "_paper", False) and MONITOR_DIR.is_dir() else None

    def _alert(self, kind, message, *, ticker=None, session=None):
        """An alert: LEAN's log and, for a paper deployment, a line of ``alerts.jsonl`` in its
        output folder, which the backend serves (#883). Never stops the algorithm."""
        self.Debug(f"SigmaRail v3 alert: {message}")
        monitor = self._monitor_dir()
        if monitor is None:
            return
        line = {"at": self._utc_stamp(), "source": "engine", "kind": kind, "message": message,
                **({"ticker": ticker} if ticker else {}), **({"session": session} if session else {})}
        try:
            _append_json(monitor / ALERTS_FILE, line)
        except OSError as error:
            self.Debug(f"SigmaRail v3: the alert couldn't be written to {ALERTS_FILE} ({error})")

    def _read_paper_index(self):
        """The index's lines; a last line without its newline (cut short by a crash) is skipped."""
        return [json.loads(line) for line in _complete_lines(self._paper_sessions_dir() / PAPER_SESSIONS_INDEX)]

    def _index_session_file(self, session):
        """A session file the index doesn't list (stopped between the two writes) gets its line,
        with the file's hash, as the capture producer does (#896, Architect point 2)."""
        if any(line.get("kind") == "decision" and line.get("session") == session for line in self._read_paper_index()):
            return
        name = f"{session}.json"
        raw = (self._paper_sessions_dir() / name).read_bytes()
        document = json.loads(raw)
        decision = document.get("decision") or {}
        self._append_paper_index({
            "kind": "decision", "session": session, "file": name, "skipped": bool(decision.get("skipped")),
            **({"reason": decision.get("reason")} if decision.get("skipped") else {}),
            "sha256": "sha256:" + hashlib.sha256(raw).hexdigest()})
        self._alert("session_record", f"{PAPER_SESSIONS_DIR}/{name} had no index line; added", session=session)

    def _deciding_note(self, session):
        return self._paper_sessions_dir() / f"{session}{DECIDING_SUFFIX}"

    def _note_deciding(self, now):
        """Say on disk that today's decision begins, before any of it runs: a restart that finds
        only this never decides the session again, and says why it was skipped (#1580). It is a
        file of its own, so it doesn't wait for a moment when the account can be saved. A decision
        whose note can't be written doesn't begin."""
        session, directory = now.date(), self._paper_sessions_dir()
        if session in self._decided_sessions or any(
                (directory / f"{session.isoformat()}{suffix}").exists()
                for suffix in (".json", DECIDED_SUFFIX, DECIDING_SUFFIX)):
            return
        note = {"session": session.isoformat(), "began": now.isoformat()}
        replace_file(self._deciding_note(session.isoformat()), json.dumps(note, sort_keys=True).encode("utf-8"))
        self._deciding = session

    def _decision_was_cut_short(self, session, now):
        """Whether this session's decision began and never reached its marker. Today's own note
        only says that the decision is running now."""
        running = session == now.date() and session == getattr(self, "_deciding", None)
        return not running and self._deciding_note(session.isoformat()).exists()

    def _skip_unfinished_decision(self, session, previous):
        self._runtime.note_skipped_data_date(previous)
        self._skip_session({"session": session.isoformat(), "data_through": previous.isoformat()},
                           paper_clock.UNFINISHED_DECISION_REASON,
                           message=paper_clock.unfinished_decision_words(session))

    def _write_decided_marker(self, record):
        """``sessions/<session>.decided``, written and synced before the decision's state is saved
        and its first order is sent: a restart after it never decides the session again (#896
        finding 4, #1580)."""
        path = self._paper_sessions_dir() / f"{record['session']}{DECIDED_SUFFIX}"
        replace_file(path, json.dumps(record, separators=(",", ":"), sort_keys=True, default=str).encode("utf-8"))

    def _write_interrupted_session(self, session):
        """The process stopped after deciding and before the session's file: its orders may be
        at the broker, so it isn't decided again. Its file records the decision as interrupted;
        the orders it did send come back as orders of an earlier process (#224). When it stopped
        before the decision's state was saved, the state is the one from before the decision: the
        orders it meant to send and the once rules it used up aren't in it (#1580)."""
        record = json.loads((self._paper_sessions_dir() / f"{session}{DECIDED_SUFFIX}").read_text(encoding="utf-8"))
        record.update({"interrupted": True, "order_ids": []})
        self._alert("session_record", paper_clock.interrupted_decision_words(date.fromisoformat(session)),
                    session=session)
        if getattr(self, "_account", None) is not None:
            # The session counts, also when the state is from before its decision.
            self._runtime.note_skipped_data_date(date.fromisoformat(record["data_through"]))
            self._save_state()
        self._write_paper_session(record, interrupted=True)

    def _paper_sessions_dir(self):
        """In /Results, the deployment's output folder on the host. The runner gives every start
        of a deployment the same folder, so a recreated container keeps it (#896 finding 9)."""
        return (RESULTS_DIR if RESULTS_DIR.is_dir() else _PROJECT_ROOT) / PAPER_SESSIONS_DIR

    # -- decision -------------------------------------------------------------

    def _decide_session_or_record_failure(self):
        """Decide the session; if the decision raises, write the sessions so far, then raise.

        LEAN stops the run on the error without calling ``OnEndOfAlgorithm``, so this keeps
        the partial sessions, orders and slot records for the failed run's report (#148).
        """
        try:
            self._decide_session()
        except Exception as exc:
            self._write_sessions_artifact(failure={
                "session": self._now().date().isoformat(),
                "error": f"{type(exc).__name__}: {exc}",
            })
            raise

    @timed("preload_prices")
    def _preload_prices(self, tickers):
        preload_prices(self._provider, tickers, self.Log)
        check_actions_loaded(self._provider)

    def _ticker_of(self, symbol) -> str:
        return str(symbol.Value)

    def _order_log(self):
        """The order records with the answers a session needs. Live and on paper each answer reads
        every order, since an order's event can come on another thread."""
        orders = self._orders
        if not isinstance(orders, OrderLog):
            orders = self._orders = OrderLog(orders, rescan=True)
        return orders

    def _read_position(self, ticker):
        holding = self.Portfolio[self._symbols[ticker]]
        return Position(symbol=ticker, quantity=int(holding.Quantity), average_price=float(holding.AveragePrice))

    def _positions(self):
        """Every subscribed ticker's position, as LEAN has it."""
        if self._holdings is not None:
            return self._holdings.positions()
        return {ticker: self._read_position(ticker) for ticker in self._symbols}

    def _broker_open_orders(self):
        """Open broker orders this process didn't place or record, except protective stops.
        Their type is unknown: none is assumed (#824 review)."""
        known = set(getattr(self, "_orders", {}))
        out = []
        for open_order in self.Transactions.GetOpenOrders():
            order_id = int(open_order.Id)
            tag = str(getattr(open_order, "Tag", "") or "")
            if order_id in known or tag.startswith("v3:attach_stop:"):
                continue
            # LEAN's copy: live, in old shares after a split (``_live_brokerage_model``). The
            # runtime only reports these orders; it sizes nothing from them.
            out.append(OrderState(
                order_id=order_id, symbol=self._ticker_of(open_order.Symbol),
                quantity=int(open_order.Quantity), order_type=None, status="pending",
                submitted_for=_as_date(open_order.Time)))
        return out

    def _decide_session(self):
        now = self._now()  # read once: everything this decision dates is this day's
        if getattr(self, "_paper", False) and not self._decision_due(now):
            return None
        if self._selling(read=True):
            self._sale_held_decision = now.date()  # still true if a start takes the sale back
            self.Log("SigmaRail v3: a stop and sell was asked for, so there is no decision")
            return None
        if getattr(self, "LiveMode", False):
            if getattr(self, "_paper", False):
                # Nothing ran at the last close: its orders expire before this decision reads them.
                # A pause can also have passed over whole sessions; each gets its record first.
                # The note is first, but after the account is put back: a start tells a new
                # deployment by its empty sessions folder.
                if not self._live_protection().run(lambda: self._prepare_paper_decision(now)):
                    return None  # the minute pass decides once the morning's splits are read
            # One pass at a time over the orders and the stops: the broker's events wait (#896).
            return self._live_protection().run(lambda: self._decide_session_now(now))
        return self._decide_session_now(now)

    def _prepare_paper_decision(self, now):
        """What comes before a paper decision; False while the morning's splits aren't there yet."""
        if not self._morning_splits(now):
            self._decision_waits = now.date()
            return False
        self._note_deciding(now)
        self._settle_orders(now.date())
        self._settle_cash(now)
        self._record_missed_sessions(now)
        return True

    def _morning_splits(self, now):
        """Apply the day's splits (ADR 0150 rule 3) once their list is there. True when nothing is
        left to wait for."""
        actions = getattr(self, "_actions", None)
        return actions is None or actions.morning(now)

    def _splits_unread(self, session):
        actions = getattr(self, "_actions", None)
        return actions is not None and actions.unread(session)

    def _skip_unread_splits(self, record, previous):
        """ADR 0150 rule 3: without the morning's splits nothing trades that day."""
        self._runtime.note_skipped_data_date(previous)
        self._skip_session(record, paper_actions.SPLITS_UNREAD_REASON, kind=paper_actions.SPLITS_UNREAD,
                           message=paper_actions.splits_unread_words(date.fromisoformat(record["session"])))

    def _settle_cash(self, now):
        """The sale proceeds a restart put back settle at their own time; LEAN settles the rest."""
        if getattr(self, "_account", None) is not None:
            self._account.settle(now)

    def _record_missed_sessions(self, now):
        """Record each session no decision ran for or finished, with an alert (ADR 0150 rule 7,
        #1580): those a stop or a pause passed over whole, and today's when the engine started at
        or after its decision time, since LEAN runs no event from before its start."""
        account = getattr(self, "_account", None)
        if account is None or self._decide_mode != "before_open":
            return
        # A stop and sell that waits makes no decision (ADR 0150 rule 4): each session it waits
        # through is recorded on its own day with that reason, never later as a missed one.
        asked = self._sale.asked_at.astimezone(ZoneInfo("America/New_York")).replace(tzinfo=None) \
            if self._selling() else None
        directory, day = self._paper_sessions_dir(), date.fromisoformat(account.last_session)
        while (day := self._trading_day_after(day)) <= now.date():
            name = day.isoformat()
            decides = self._opening_on(day) - timedelta(minutes=DECISION_MINUTES_BEFORE_OPEN)
            held = getattr(self, "_sale_held_decision", None) == day  # its own event found the sale waiting
            sale_waited = held or (asked is not None and asked <= decides)
            if day == now.date():
                if day in self._decided_sessions or now < decides or not self._morning_splits(now):
                    return  # decided, or not yet its time
                if self._engine_started < decides and not self._splits_unread(day):
                    if asked is None and not held:
                        return  # its own event decides it
                    sale_waited = True
            self._decided_sessions.add(day)
            if (directory / f"{name}.json").exists():
                self._index_session_file(name)
                self._session_recorded(name)
            elif (directory / f"{name}{DECIDED_SUFFIX}").exists():
                self._write_interrupted_session(name)
            else:
                previous = _as_date(self.Securities[self._anchor].Exchange.Hours.GetPreviousTradingDay(
                    datetime(day.year, day.month, day.day)))
                if self._decision_was_cut_short(day, now):
                    self._skip_unfinished_decision(day, previous)
                    continue
                if self._splits_unread(day):
                    self._skip_unread_splits({"session": name, "data_through": previous.isoformat()}, previous)
                    continue
                self._runtime.note_skipped_data_date(previous)
                if sale_waited:
                    self._skip_session({"session": name, "data_through": previous.isoformat()},
                                       paper_clock.SALE_WAITING_REASON, message=paper_clock.sale_waiting_words(day))
                    continue
                self._skip_session({"session": name, "data_through": previous.isoformat()},
                                   paper_clock.MISSED_DECISION_REASON, message=paper_clock.missed_decision_words(
                                       day, first_start=account.first_start and day == self._engine_started.date()))

    def _decision_due(self, now):
        """Whether a paper decision event that runs at ``now`` is that day's. LEAN runs the events
        missed in a pause when the engine wakes, whatever the day and hour: while the exchange is
        closed, or before the day's decision time, nothing happens and the day's own event still
        decides (#1579)."""
        opening = self._opening_on(now.date())
        if opening is None:
            self.Log(f"SigmaRail v3: the exchange is closed on {now.date().isoformat()}, so there is no decision")
            return False
        if self._decide_mode == "before_open" and now < opening - timedelta(minutes=DECISION_MINUTES_BEFORE_OPEN):
            self.Log(f"SigmaRail v3: a missed decision ran at {now:%Y-%m-%d %H:%M} ET, before the day's own; ignored")
            return False
        return True

    @timed("decide_step")
    def _decide_session_now(self, now):
        session = now.date()
        if session in self._decided_sessions:
            # LEAN fires a scheduled event again at the next time step when its callback raised.
            # The first error stands; deciding the session twice would only mask it.
            self.Log(f"SigmaRail v3: session {session.isoformat()} was already decided; ignoring the repeat")
            return
        self._decided_sessions.add(session)
        anchor = self._anchor
        mode = self._decide_mode
        if mode == "before_open":
            # ADR 0015: before D's open, on data through D-1's close.
            previous = _as_date(self.Securities[anchor].Exchange.Hours.GetPreviousTradingDay(now))
        elif mode == "at_close":
            # ADR 0096 rule 1: at D's close, on data through that close; the data date is D.
            # LEAN fires the event after D's bar reaches the securities but before OnData, so
            # the decision takes D's slice itself.
            previous = session
            if getattr(self, "CurrentSlice", None) is not None:
                self._ingest_slice(self.CurrentSlice)
        else:
            raise ValueError(f"schedule.decide {mode!r} is not run by this runtime (ADR 0096)")
        record = {"session": session.isoformat(), "data_through": previous.isoformat()}
        self._last_data_through = previous.isoformat()
        if getattr(self, "LiveMode", False):
            # The resting stops are adopted and the waiting sales settled before any sale is judged.
            self._live_protection().reconcile_all()
        if getattr(self, "_paper", False):
            directory = self._paper_sessions_dir()
            if (directory / f"{session.isoformat()}.json").exists():
                # Decided before a restart today: its orders are at the broker and in the state.
                self.Debug(f"SigmaRail v3: session {session.isoformat()} was decided before the restart")
                self._index_session_file(session.isoformat())
                self._session_recorded(session.isoformat())
                return
            if (directory / f"{session.isoformat()}{DECIDED_SUFFIX}").exists():
                # #896 finding 4: stopped while placing; what was sent stands and isn't sent again.
                return self._write_interrupted_session(session.isoformat())
            if self._decision_was_cut_short(session, now):
                return self._skip_unfinished_decision(session, previous)
            if self._splits_unread(session):
                return self._skip_unread_splits(record, previous)
            if mode == "before_open":
                hour, minute, second = BEFORE_OPEN_DEADLINE
                if now >= datetime(session.year, session.month, session.day, hour, minute, second):
                    # ADR 0150 rule 7: too late for the open, so there is no decision.
                    self._runtime.note_skipped_data_date(previous)
                    return self._skip_session(record, paper_clock.late_decision_reason(now),
                                              message=paper_clock.late_decision_words(session, now))
            # ADR 0099 rule 3: no file, no decision. Resting orders and stops keep working.
            sha256, reason = self._read_capture_file(previous)
            if reason is not None:
                self._runtime.note_skipped_data_date(previous)
                return self._skip_session(record, reason)
            record["capture_sha256"] = sha256
            if getattr(self, "_actions", None) is not None:
                self._actions.settle_files(previous)
            added = self._subscribe_new_tickers(previous)
            if added:
                record["subscribed"] = added
        elif getattr(self, "_run_files", None):
            sha256 = self._take_run_file(previous)
            if sha256 is not None:
                record["capture_sha256"] = sha256
        check_actions_loaded(self._provider)
        closes = self._benchmark["closes"]
        loaded = any(b.session == previous for b in self._last_bars.values()) or (
            bool(closes) and closes[-1]["session"] == previous.isoformat())
        if not loaded:
            # ADR 0015 and 0042: with no bars at all for the data date the data is not loaded;
            # skip the session and alert. A single symbol without a bar is the rules' to handle
            # (sym.price_known, acct.stale_positions); the session is decided.
            reason = f"no completed {previous.isoformat()} bar for any symbol: data not loaded"
            # A working order can fill in the skipped session, and its cost reads the stock's row.
            if getattr(self, "_run_files", None) and self._runtime.capture.rows(previous) is not None:
                self._take_answers(previous)
                self._followed.read_splits(previous, mode)
            return self._skip_session(record, reason)

        self._expire_day_orders(session)
        if getattr(self, "_run_files", None) and self._runtime.capture.rows(previous) is not None:
            self._take_answers(previous)
            self._followed.read_splits(previous, mode)
        others = self._followed.bars(previous) if self._followed is not None else {}
        orders = self._order_log()
        last_orders = orders.last_by_symbol()
        # After a restart this process knows none of the orders still open at the broker; the
        # runtime needs them to tell an open order from one that ended (#224). They are only
        # open orders: they never replace a known order in ``last_orders``, and a protective
        # stop is position state, not an order the target waits on (ADR 0028 rule 3).
        broker_open = self._broker_open_orders() if getattr(self, "LiveMode", False) else []
        positions = self._positions()
        context = DecisionContext(
            session=session,
            data_through=previous,
            strategy=self._package.strategy,
            params=self._package.params,
            cash=float(self.Portfolio.Cash),
            equity=float(self.Portfolio.TotalPortfolioValue),
            bars={**others, **{t: b for t, b in self._last_bars.items() if b.session == previous}},
            positions=positions,
            open_orders=(*orders.pending(), *broker_open),
            last_orders=last_orders,
            splits={**(self._followed.splits() if self._followed is not None else {}), **self._pending_splits},
            split_points=self._split_points(),
            fills=tuple(getattr(self, "_fills_since_decision", ())),
        )
        self._pending_splits = {}
        self._split_marks = {}
        self._fills_since_decision = []
        with self._timer.stage("decide") if self._timer is not None else nullcontext():
            intents = list(self._decide(context))
        record.update(
            {
                "skipped": False,
                "cash": context.cash,
                "equity": context.equity,
                "positions": {t: p.quantity for t, p in positions.items() if p.quantity},
                "open_orders": [o.order_id for o in context.open_orders],
                "intents": [i.to_dict() for i in intents],
                "order_ids": [],
            }
        )
        if getattr(self, "_paper", False):
            # #896 finding 4: the session counts as decided before its first order is sent, and
            # before its state is saved, so no restart applies the decision twice (#1580).
            self._write_decided_marker(record)
        if getattr(self, "_state_key", None) is not None:
            # The orders this decision records as pending are in the state: after a restart,
            # their fills explain the broker's positions (ADR 0012).
            if getattr(self, "_account", None) is not None:
                self._account.note_decision()
            self._save_state()
        if self._followed is not None:
            ordered = {intent.symbol for intent in intents}
            self._followed.release(ordered)
            self._followed.follow(ordered, mode)
        placed = []
        protection = self._live_protection() if getattr(self, "LiveMode", False) else None
        for intent in intents:
            if protection is not None and intent.quantity < 0 and protection.guarded(intent.symbol):
                # ADR 0028 rule 6 (live, as amended): a sale of a guarded position, closing or a
                # trim, is sent once the broker confirms the stop's replace or cancel.
                trace = {"symbol": intent.symbol, "tag": intent.tag, "outcome": "waiting"}
                stops = [o.order_id for o in protection.desk.open_orders() if o.ticker == intent.symbol and o.is_stop]
                if stops:
                    trace["stop_order_id"] = stops[0]
                record.setdefault("held_for_cancel", []).append(trace)
                protection.hold(intent, session, trace)
                continue
            if protection is not None and intent.quantity < 0:
                # No stop guards it: it goes now, for no more than is held and not already selling.
                intent = self._unguarded_sale(intent, protection, record)
                if intent is None:
                    continue
                client_id = protection.sending(intent.symbol)  # saved before it is sent
                order_id = self._submit(replace(intent, tag=f"{intent.tag}#{client_id}"), session)
                protection.sent(client_id)
                record["order_ids"].append(order_id)
                placed.append((intent, order_id))
                continue
            order_id = self._submit(intent, session)
            record["order_ids"].append(order_id)
            placed.append((intent, order_id))
        if protection is not None:
            protection.reconcile_all()  # sends what may go now; stops for the rest
        else:
            self._sync_after_placement(placed)
        self._decisions.append(record)
        if mode == "at_close":
            self._rerecord_session()  # with the orders the decision placed at the close
        runtime = getattr(self, "_runtime", None)
        self._count_listed(record, runtime.records[-1] if runtime is not None and runtime.records else None)
        self._check_record_size()
        if getattr(self, "_paper", False):
            self._write_paper_session(record)

    @staticmethod
    def _wall_clock():
        return datetime.now(timezone.utc)

    def _now(self):
        """The time in New York: the real one on paper, since LEAN's own stands still while the
        engine is paused and lags just after (#1579); LEAN's otherwise. ``self.Time`` stays only for
        what LEAN itself hands over or compares: its prices, slices, fills and split history."""
        if getattr(self, "_paper", False):
            return self._wall_clock().astimezone(ZoneInfo("America/New_York")).replace(tzinfo=None)
        return _as_datetime(self.Time)

    def _utc_now(self):
        """``_now`` in UTC, without a zone as LEAN's is; None when LEAN has none."""
        if getattr(self, "_paper", False):
            return self._wall_clock().astimezone(timezone.utc).replace(tzinfo=None)
        return getattr(self, "UtcTime", None)

    def _skip_session(self, record, reason, *, message=None, kind="session_skipped"):
        """Skip the session with an alert (ADR 0015, 0099 rule 3); ``message`` is its whole text."""
        record.update({"skipped": True, "reason": reason})
        self._decisions.append(record)
        # #896 finding 8: a paper session's file says it was skipped, so it isn't tried again today.
        retry = "; not tried again today (ADR 0099 rule 3)" if getattr(self, "_paper", False) else ""
        self._alert(kind, message or f"session {record['session']} skipped, {reason}{retry}",
                    session=record["session"])
        self._count_listed(record)
        self._check_record_size()
        if getattr(self, "_paper", False):
            if getattr(self, "_state_key", None) is not None:
                self._save_state()  # the skipped date is still counted after a restart
            self._write_paper_session(record)

    def _count_record_bytes(self, *items):
        self._record_bytes = getattr(self, "_record_bytes", 0) + self._stored_bytes(*items)

    def _uncount_record_bytes(self, *items):
        """Take back what a new record replaces, so only what is kept is counted (#1422)."""
        self._record_bytes = getattr(self, "_record_bytes", 0) - self._stored_bytes(*items)

    def _count_listed(self, *items):
        """Count items of the record's long lists, unless they are counted as the file is written."""
        if getattr(self, "_record_file", None) is None:
            self._count_record_bytes(*items)

    @timed("record")
    def _write_recorded(self):
        """Write what the run has recorded and no longer changes to the record's file, and let it go (#1669).

        The last decision, slot record and session stay: the session's fills can still change it.
        """
        writer = self._record_file
        for name, items, keep in (("decisions", self._decisions, 1), ("slot_records", self._runtime.records, 1),
                                  ("sessions", self._sessions, 1), ("corporate_actions", self._corporate_actions, 0)):
            done = len(items) - keep
            if done > 0:
                writer.add(name, items[:done])
                del items[:done]

    def _recorded(self, name, items):
        """How many items of one of the record's lists the run has recorded, written or not."""
        writer = getattr(self, "_record_file", None)
        return len(items) + (writer.count(name) if writer is not None else 0)

    @staticmethod
    def _stored_bytes(*items):
        return sum(len(json.dumps(item, separators=(",", ":"), default=str)) for item in items if item is not None)

    def _check_record_size(self):
        """Stop the run early when its session record would be larger than SigmaRail stores (#206).

        The record grows with universe width times sessions, and it can grow faster later in the
        run as holdings build up or turnover rises (#208). What a backtest has written is counted
        at its size in the file; what it keeps to the end (orders and their events, benchmark) is
        counted at a cautious estimate of its compressed size. Once enough sessions are recorded,
        and after every later one, the remaining sessions are projected at the faster of the average
        rate so far and the recent rate; the run stops with the limit stated rather than failing
        after LEAN finishes.
        """
        written = getattr(self, "_record_bytes", 0)
        if getattr(self, "_record_file", None) is not None:
            self._write_recorded()
            # Kept to the end, then written compressed like the rest.
            written = written / SESSION_RECORD_KEPT_JSON_PER_STORED_BYTE + self._record_file.bytes
        window = getattr(self, "_written_at", None)
        if window is None:
            window = self._written_at = deque(maxlen=SESSION_RECORD_PROJECTION_AFTER + 1)
        window.append(written)
        total = getattr(self, "_total_sessions", None)
        recorded = self._recorded("decisions", self._decisions)
        if not total or recorded < SESSION_RECORD_PROJECTION_AFTER:
            return
        rate = written / recorded
        if len(window) > 1:
            rate = max(rate, (window[-1] - window[0]) / (len(window) - 1))
        projected = int(written + rate * max(total - recorded, 0))
        if projected > SESSION_RECORD_MAX_STORED_BYTES:
            raise RuntimeError(
                f"This backtest was stopped after {recorded:,} of its {total:,} sessions because its session record "
                f"would reach about {math.ceil(projected / 1e6):,} MB, and SigmaRail stores up to "
                f"{SESSION_RECORD_MAX_STORED_BYTES / 1e6:,.0f} MB. Shorten the date range or narrow the universe, "
                "then run it again."
            )

    def _new_order_record(self, order_id, intent, session):
        record = {
            "order_id": order_id,
            "symbol": intent.symbol,
            "quantity": int(intent.quantity),
            "order_type": intent.order_type,
            "tag": intent.tag,
            # ADR 0040: the position's entry setup, or the candidate's for an entry.
            "setup": intent.reason.get("setup"),
            "submitted_for": session.isoformat(),
            "status": "pending",
            "fill_price": None,
            "fill_quantity": 0,
            "fees": 0.0,
            "events": [],
            **self._placed_now(),
        }
        data_through = getattr(self, "_last_data_through", None)
        if data_through is not None:
            # The decision's data date: an order works only in sessions after it (D under
            # before_open, D+1 under at_close; ADR 0096 rule 2).
            record["data_through"] = data_through
        if intent.order_type == "moc":
            # ADR 0096 rule 2: the close of the data date's bar, the fill price before costs;
            # None when the symbol had no bar that session.
            bar = getattr(self, "_last_bars", {}).get(intent.symbol)
            record["decision_close"] = (float(bar.close) if bar is not None and bar.session.isoformat() == data_through
                                        else None)
        # ADR 0028: a resting order's raw prices, recorded only when it has them.
        for name in ("limit", "stop", "attach_stop"):
            if getattr(intent, name, None) is not None:
                record[name] = float(getattr(intent, name))
        return record

    def _record_intent(self, order_id, intent, session):
        """Record a placed order. LEAN reports the submission while the order call runs, so
        OnOrderEvent may have recorded it first, without the intent: keep its events, add the intent."""
        early = self._orders.get(order_id)
        if early is not None and early.get("order_type") == intent.order_type and early.get("tag") == intent.tag:
            return  # OnOrderEvent built it from this intent (``_placing``); it may hold a fill
        record = self._new_order_record(order_id, intent, session)
        if early is None:
            self._orders[order_id] = record
            self._count_record_bytes(record)
        else:
            self._orders[order_id] = {**record, **{k: early[k] for k in
                                                   ("status", "fill_price", "fill_quantity", "fees", "events")}}
        self._note_sale(order_id)

    def _note_sale(self, order_id):
        """Index a sale order by symbol, so ``_pending_sales`` reads only open sales."""
        record = self._orders[order_id]
        if record["quantity"] < 0 and record.get("order_type") != PROTECTIVE_STOP:
            self._open_sales = getattr(self, "_open_sales", {})
            self._open_sales.setdefault(record["symbol"], set()).add(order_id)

    # -- resting orders (ADR 0028) --------------------------------------------

    def _place(self, symbol, intent):
        quantity, tag = intent.quantity, intent.tag
        # Live, sent asynchronously: the protection's lock is held while orders are placed,
        # and LEAN's synchronous wait would hold up the broker's thread (#896 redesign).
        asynchronous = bool(getattr(self, "LiveMode", False))
        if intent.order_type == "moo":
            return self.MarketOnOpenOrder(symbol, quantity, asynchronous, tag)
        if intent.order_type == "moc":
            # ADR 0096 rule 2: sent at D's close, for that close. The SigmaRail LEAN image fills
            # a daily-data market-on-close order sent at a close in that step: in the scan LEAN
            # runs as it processes this submission, before OnData (a market order would become
            # a market-on-open one). An attached stop placed at its fill rests from D+1.
            return self.MarketOnCloseOrder(symbol, quantity, asynchronous, tag)
        if intent.order_type == "limit_day":
            return self.LimitOrder(symbol, quantity, intent.limit, asynchronous, tag)
        if intent.order_type == "stop_day":
            return self.StopMarketOrder(symbol, quantity, intent.stop, asynchronous, tag)
        if intent.order_type == "stop_limit_day":
            return self.StopLimitOrder(symbol, quantity, intent.stop, intent.limit, asynchronous, tag)
        raise ValueError(f"unsupported order type {intent.order_type!r}")

    def _submit(self, intent, session):
        """Place one intent and record it; return its order id."""
        symbol = self._symbols[intent.symbol]
        # LEAN scans its orders while it processes the submission, so an order can fill
        # inside this call, a market at close one at once (ADR 0096 rule 2): its record
        # must exist, from the intent, before its first event (OnOrderEvent reads this).
        self._placing = (intent, session)
        try:
            ticket = self._place(symbol, intent)
        finally:
            self._placing = None
        order_id = int(ticket.OrderId)
        if order_id <= 0:
            # LEAN refused the order before giving it an id (its pre-order checks, for
            # example a security that has never had a price: SecurityPriceZero). No order
            # event follows; record the refusal under an id of its own (ADR 0042 §3).
            self._invalid_orders += 1
            order_id = -self._invalid_orders
            self._orders[order_id] = self._rejected_at_submission(order_id, intent, session, ticket)
            self._count_record_bytes(self._orders[order_id])
            if getattr(self, "_paper", False):
                self._emit_order(self._orders[order_id], save=True)
        else:
            self._record_intent(order_id, intent, session)
            # A submission-time rejection may already have arrived as an order event.
            if _status_name(ticket.Status) == "rejected":
                self._orders[order_id]["status"] = "rejected"
        return order_id

    # -- live stop protection (ADR 0028 rule 6, as amended; 0099 amended; #896 redesign) -----

    def _live_protection(self):
        """The live per-ticker stop protection (:mod:`sigmarail_lab.v3.live_protection`)."""
        protection = getattr(self, "_protection", None)
        if protection is None:
            mode = getattr(self, "_decide_mode", "before_open")
            protection = self._protection = Protection(
                _LeanDesk(self), deadline=BEFORE_OPEN_DEADLINE if mode == "before_open" else AT_CLOSE_DEADLINE)
        return protection

    def _protection_pass(self):
        """Every minute, live: settle every ticker against the broker's open orders."""
        protection = self._live_protection()
        protection.run(lambda: self._protect_every_minute(protection))
        if getattr(self, "_decision_waits", None) is not None and self._actions.settled(self._decision_waits):
            self._decision_waits = None
            self._decide_session()
        self._write_engine_status()

    def _protect_every_minute(self, protection):
        account = getattr(self, "_account", None)
        if account is not None:
            now = self._now()
            self._sale.read()
            self._morning_splits(now)  # first: everything after it reads today's shares
            self._settle_cash(now)
            self._record_missed_sessions(now)
            self._actions.check_orders(now)
        protection.reconcile_all(minute=True)
        if account is not None:
            account.pass_over()
            self._sale.step(protection)
            account.save()  # each minute, so a restart knows how long nothing ran

    def _selling(self, read=False):
        """Whether a stop and sell is asked for (ADR 0150 rule 4): paper only."""
        sale = getattr(self, "_sale", None)
        if sale is not None and read:
            sale.read()
        return sale is not None and sale.selling

    def _sale_can_be_placed(self):
        """A market sale placed now fills at the open of the next minute to start. That needs a
        regular session that is open, with a whole minute still to come, and the day's splits
        applied. The hours are the exchange calendar's, so a holiday and an early close are covered."""
        times = self._todays_session()
        if times is None:
            return False
        now, session_open, session_close = times
        next_minute = now.replace(second=0, microsecond=0)
        if next_minute < now:
            next_minute += timedelta(minutes=1)
        return session_open <= now and next_minute < session_close and self._morning_splits(self._now())

    def _unguarded_sale(self, intent, protection, record):
        """A live sale of a ticker no stop guards, clamped to the shares held and not already
        selling (the no-oversell invariant); None when there are none."""
        ticker = intent.symbol
        working = sum(-o.quantity for o in protection.desk.open_orders()
                      if o.ticker == ticker and not o.is_stop and o.quantity < 0)
        shares = min(-int(intent.quantity), protection.desk.held(ticker) - working)
        if shares <= 0:
            record.setdefault("held_for_cancel", []).append(
                {"symbol": ticker, "tag": intent.tag, "outcome": "already_selling" if working else "nothing_held"})
            return None
        return intent if shares == -int(intent.quantity) else replace(intent, quantity=-shares)

    def _note_protection(self, ticker, outcome, facts):
        """A protection outcome outside a decision (``stop_restored_triggered``): an alert and,
        for a paper deployment, an index line."""
        line = {"kind": "protection", "session": self._now().date().isoformat(), "symbol": ticker,
                "outcome": outcome, **facts}
        self._alert("protection", f"{ticker}: {outcome} {json.dumps(facts, default=str)}", ticker=ticker)
        if getattr(self, "_paper", False):
            self._append_paper_index(line)

    def _resolve_held(self, waiting, outcome, order_id=None):
        """A held sale's outcome: in its decision's trace and, for a paper deployment, as an
        index line with the sale's order, since the session's file is already written (#896
        finding 2)."""
        trace = waiting.trace
        trace["outcome"] = outcome
        if order_id is not None:
            trace["order_id"] = order_id
        if getattr(self, "_paper", False):
            line = {"kind": "held_sale", "session": waiting.session.isoformat(), **trace}
            if order_id is not None and order_id in self._orders:
                line["order"] = self._orders[order_id]
            self._append_paper_index(line)

    def _adopt_stop(self, open_order, ticker, order_id=None):
        """A resting protective stop this process has no record of (an earlier process's)."""
        order_id = int(open_order.Id) if order_id is None else int(order_id)
        if order_id in self._orders:
            return
        quantity, price = self._as_today(open_order, order_id)
        self._orders[order_id] = {
            "order_id": order_id, "symbol": ticker, "quantity": quantity,
            "order_type": PROTECTIVE_STOP, "tag": str(getattr(open_order, "Tag", "") or ""), "setup": None,
            "submitted_for": self._now().date().isoformat(), "status": "pending", "fill_price": None,
            "fill_quantity": 0, "fees": 0.0, "events": [], "stop": None if price is None else float(price),
            "entry_order_id": None, "entry_session": None, "entry_bar_fill": None, "restored": "adopted",
        }
        self._count_record_bytes(self._orders[order_id])

    def _expire_day_orders(self, session):
        """A day order rests for its session only (ADR 0028 rule 1): before the next decision,
        an unfilled one, or the unfilled rest of a partly filled one, expires. On paper every
        order but a protective stop does (#1579). Returns how many were cancelled."""
        paper, count = getattr(self, "_paper", False), 0
        for record in self._order_log().open_records():
            order_id = record["order_id"]
            # ADR 0046 rule 4: the rest of a market order a fill limit capped expires too. A
            # market-on-close order works at its decision session's close only (ADR 0096).
            day_order = record["order_type"] in DAY_ORDER_TYPES or record["order_type"] == "moc" or (
                record["order_type"] == "moo" and record["status"] == "partially_filled" and self._expression_costs())
            if paper:
                day_order = record["order_type"] not in (None, PROTECTIVE_STOP)
            if (day_order and order_id > 0
                    and is_open(record)
                    and record["submitted_for"] < session.isoformat()
                    and not (paper and record.get("expired"))):
                if paper:
                    self._note_expiring(record)
                count += 1
                self.Transactions.CancelOrder(
                    order_id, f"expired: day order not filled by the close of {record['submitted_for']}")
                record["status"] = "canceled"
                record["cancel_requested"] = True
                record["expired"] = True
        return count

    # -- the paper session's clock (#1579) ----------------------------------------

    def _price_pass(self):
        """Every few seconds, on paper: ask for the prices of the minute that just finished and,
        after the close, expire what is unfilled."""
        times = self._todays_session()
        if times is None:
            return
        now, session_open, session_close = times
        today, protection = _as_date(self.Time), self._live_protection()
        clock = getattr(self, "_price_clock", None)
        if clock is None or clock.open != session_open:
            self._give_up_close()
            # Nothing settled the last session: none of its orders may fill on this one's minutes.
            if protection.run(lambda: self._settle_orders(today))[0]:
                return  # the answers to the cancels still read the last session's minutes
            self._session_minutes().add((), session_open=session_open, session_close=session_close)
            self._outage().start(today)
            clock = self._price_clock = paper_clock.SessionClock(session_open, session_close)
        due = clock.due(now)
        if due == "ask":
            self._ask_prices(clock)  # outside the protection's lock: it can take seconds
        elif due == "end":
            self._session_minutes().end()
        elif due == "settle":
            def settle():
                # The last fills are in; nothing has expired yet.
                if not self._record_close(today, clock):
                    return False, False
                return self._settle_orders(today + timedelta(days=1))
            clock.settled = protection.run(settle)[1]

    def _opening_on(self, day):
        """``day``'s regular open in New York, from LEAN's exchange calendar; None when the exchange is closed."""
        hours = self.Securities[self._anchor].Exchange.Hours
        opening = _as_datetime(hours.GetNextMarketOpen(datetime(day.year, day.month, day.day), False))
        return opening if opening.date() == day else None

    def _regular_hours(self, day):
        """``day``'s regular open and close in New York; None when the exchange is closed."""
        opening = self._opening_on(day)
        if opening is None:
            return None
        return opening, _as_datetime(self.Securities[self._anchor].Exchange.Hours.GetNextMarketClose(opening, False))

    def _session_closed(self, day):
        """Whether ``day``'s regular session has closed."""
        hours = self._regular_hours(day)
        return hours is not None and self._now() >= hours[1]

    def _trading_day_after(self, day):
        return _as_date(self.Securities[self._anchor].Exchange.Hours.GetNextTradingDay(
            datetime(day.year, day.month, day.day)))

    def _todays_session(self):
        """Now, and today's regular open and close, in UTC; None when the exchange is closed today."""
        hours = self._regular_hours(_as_date(self.Time))
        if hours is None:
            return None
        new_york = ZoneInfo("America/New_York")
        return (self.UtcTime.replace(tzinfo=timezone.utc),
                *(at.replace(tzinfo=new_york).astimezone(timezone.utc) for at in hours))

    def _outage(self):
        if getattr(self, "_price_outage", None) is None:
            self._price_outage = paper_clock.PriceOutage()
        return self._price_outage

    def _ask_prices(self, clock):
        """One ask for every ticker held or with a waiting order. The new bars reach our store
        first and LEAN's price after (ADR 0156 rule 2): LEAN offers an order for the open only
        once the price is newer than it, and by then the minute it fills on is here."""
        symbols = {ticker: symbol for ticker, symbol in list(self._symbols.items())
                   if int(self.Portfolio[symbol].Quantity) != 0}
        for order in self.Transactions.GetOpenOrders():
            symbols.setdefault(self._ticker_of(order.Symbol), order.Symbol)
        try:
            prices = self._price_source.ask(sorted(symbols), session_open=clock.open, session_close=clock.close)
            no_answer, error = {*prices.unanswered, *prices.refused, *prices.unreadable}, prices.error
            self._judge_opens(symbols, prices.bars)
            self._session_minutes().add([bar for bars in prices.bars.values() for bar in bars],
                                        session_open=clock.open, session_close=clock.close)
            for ticker, bars in prices.bars.items():
                self._set_lean_minute(symbols[ticker], bars[-1])
                clock.bars[ticker] = bars[-1]
            if prices.bars:
                self.Portfolio.InvalidateTotalPortfolioValue()
        except Exception as exc:  # noqa: BLE001 - an error here is no answer; the next minute asks again
            no_answer, error = set(symbols), f"asking for minute prices failed ({type(exc).__name__})"
        if error is not None and error != getattr(self, "_price_error", None):
            self.Debug(f"SigmaRail v3: {error}")  # once, however many minutes it lasts
        self._price_error = error
        account = getattr(self, "_account", None)
        if account is not None and clock.asked >= clock.close and error is None and not no_answer:
            self._price_close(clock, symbols, prices.latest)
        out = self._outage().note(clock.asked, symbols, no_answer)
        if out:
            self._alert(paper_clock.PRICE_SOURCE, paper_clock.price_source_words(out))

    def _price_close(self, clock, symbols, latest):
        """ADR 0161 rule 1: the close is priced when every ticker held has its price from a bar
        of this session. A ticker takes its last bar of the session from the answer when that is
        later than the one this process gave LEAN, one from before this process started
        included: its last trade is its close. That bar is LEAN's price only; it never reaches
        the minutes orders fill on. A ticker with no bar of the session leaves the close
        unpriced, and so does a day whose splits aren't all applied: a price in new shares must
        never come before the split that makes them. The minute's save keeps it."""
        def held_in_todays_shares():
            now, actions = self._now(), getattr(self, "_actions", None)
            if not self._morning_splits(now) or self._splits_unread(now.date()):
                return None, ("splits_unread", [])
            held = [ticker for ticker, symbol in symbols.items() if int(self.Portfolio[symbol].Quantity) != 0]
            unsure = [] if actions is None or actions.record is None else sorted(filter(actions.record.blocked, held))
            return (None, ("share_count", unsure)) if unsure else (held, None)
        day = _as_date(self.Time).isoformat()
        held, doubt = self._live_protection().run(held_in_todays_shares)
        if held is not None:
            for ticker in held:
                bar, given = latest.get(ticker), clock.bars.get(ticker)
                if bar is not None and (given is None or bar.start > given.start):
                    self._set_lean_minute(symbols[ticker], bar)
                    clock.bars[ticker] = bar
                    self.Portfolio.InvalidateTotalPortfolioValue()
            no_bar = sorted(ticker for ticker in held if ticker not in clock.bars)
            if not no_bar:
                self._account.close_priced, self._close_doubt = day, None
                return
            doubt = ("no_bar", no_bar)
        self._close_doubt = (day, *doubt)  # what kept this ask from pricing the close; the session's end says the last

    def _judge_opens(self, symbols, bars):
        """ADR 0150 rule 3: each ticker's first price of the session against its last close, before
        an order can fill on it. The day's splits come first."""
        if getattr(self, "_account", None) is None or not bars:
            return
        def judge():
            now = self._now()
            self._morning_splits(now)
            for ticker, minutes in bars.items():
                self._actions.judge_open(now.date(), ticker, minutes[0].open,
                                         lean_price=float(self.Securities[symbols[ticker]].Price))
        self._live_protection().run(judge)

    def _set_lean_minute(self, symbol, bar):
        start = bar.start.astimezone(ZoneInfo("America/New_York")).replace(tzinfo=None)
        self.Securities[symbol].SetMarketPrice(TradeBar(
            start, symbol, bar.open, bar.high, bar.low, bar.close, bar.volume, minute_fills.MINUTE))

    def _settle_orders(self, before):
        """What ends with a session: every order from before the date ``before`` expires, and a
        protective stop the fill limit cut before then is cancelled, so the reconcile places a new
        one for all the shares held. Returns whether it cancelled anything, and whether nothing is left to."""
        cancelled, done, protection = self._expire_day_orders(before) > 0, True, self._live_protection()
        for order_id, record in list(self._orders.items()):
            if (record["order_type"] == PROTECTIVE_STOP and is_open(record)
                    and has_filled(record) and abs(record["fill_quantity"]) < abs(record["quantity"])
                    and last_filled_on(record) < before.isoformat()
                    and not record.get("cancel_requested")):
                if protection.cancel_stop(order_id, "filled in part: a new stop covers the shares still held"):
                    cancelled = True
                    self._expiring_orders()[order_id] = None
                else:
                    done = False
        return cancelled, done

    def _expiring_orders(self):
        """Order id -> the never-filled alert its cancel answers with, or None for no alert."""
        if getattr(self, "_expiring", None) is None:
            self._expiring = {}
        return self._expiring

    def _note_expiring(self, record):
        """An order at the open that no price came for all session gets an alert. It and the index
        line wait for LEAN's answer to the cancel, since a fill can still come first. The minutes here
        are still the order's session's: a new session's replace them only after its orders settle."""
        session, priced = date.fromisoformat(record["submitted_for"]), self._session_minutes().of(record["symbol"])
        self._expiring_orders()[record["order_id"]] = (
            None if priced or record["order_type"] != "moo"
            else {"failing": self._outage().failing(record["symbol"], session)})

    def _record_expiry(self, record):
        """LEAN confirmed an expired order's cancel: its index line, and its alert if it has one."""
        order_id, session, ticker = record["order_id"], record["submitted_for"], record["symbol"]
        never_filled = self._expiring_orders().pop(order_id)
        self._emit_order(record, "expired")
        if never_filled is not None and not has_filled(record):
            failing = never_filled["failing"]
            self._alert(paper_clock.NEVER_FILLED_FAILING if failing else paper_clock.NEVER_FILLED,
                        paper_clock.never_filled_words(ticker, record["quantity"], session, failing=failing),
                        ticker=ticker, session=session)

    def _protect(self, ticker, record):
        """Place or resize the protective sell stop of a filled entry that carries ``attach_stop``,
        and judge it on the entry's own bar (rule 4)."""
        symbol = self._symbols[ticker]
        # The portfolio may not show this fill yet while its event is handled: at least the
        # order's own filled shares are held.
        held = max(int(self.Portfolio[symbol].Quantity), int(record.get("fill_quantity") or 0))
        if held <= 0:
            return
        stop = float(record["attach_stop"])
        self._protective = getattr(self, "_protective", {})
        existing = self._protective.get(ticker)
        if existing is not None and not is_open(self._orders[existing]):
            existing = None
        if existing is not None and self._orders[existing].get("entry_order_id") == record["order_id"]:
            self._update_stop(existing, -held, stop)  # a later fill of the same entry
            return
        entry_session, entry_fill = self._entry_bar_stop(symbol, record, stop)
        if existing is not None and entry_fill is None:
            self._update_stop(existing, -held, stop)  # an add whose bar didn't reach its stop
            return
        stop_record = {
            "order_id": 0, "symbol": ticker, "quantity": -held, "order_type": PROTECTIVE_STOP,
            "tag": f"v3:attach_stop:{record['order_id']}", "setup": record.get("setup"),
            "submitted_for": record["submitted_for"], "status": "pending", "fill_price": None,
            "fill_quantity": 0, "fees": 0.0, "events": [], "stop": stop, "entry_order_id": record["order_id"],
            "entry_session": entry_session,
            "entry_bar_fill": None if entry_fill is None else {
                "price": entry_fill.price, "assumed": entry_fill.assumed, "reason": entry_fill.reason},
        }
        if record.get("data_through") is not None:
            # It works only in sessions after its entry's data date, as the entry did (ADR 0096).
            stop_record["data_through"] = record["data_through"]
        if entry_fill is not None:
            if existing is not None:
                self._cancel_replaced_stop(existing)
            self._submit_stop_in_this_bar(symbol, stop_record, replaces=existing is not None)
            return
        ticket = self.StopMarketOrder(symbol, -held, stop, False, stop_record["tag"])
        order_id = int(ticket.OrderId)
        if order_id <= 0:
            return
        early = self._orders.get(order_id)  # the submission event may already have been recorded
        self._uncount_record_bytes(early)
        stop_record["order_id"] = order_id
        if early is not None:
            stop_record.update({k: early[k] for k in ("status", "fill_price", "fill_quantity", "fees", "events")})
        self._keep_stop_record(stop_record)

    def _entry_bar_stop(self, symbol, record, stop):
        """``(session, fill)`` of a filled entry's own bar for its attached ``stop``; the fill is
        None when that bar didn't reach the stop (rule 4)."""
        if record["order_type"] == "moc":
            # ADR 0096 rule 5: the entry filled at its decision session's close, after that
            # session's bar; the stop rests from the next session and is never judged on it.
            return record["submitted_for"], None
        bar = self._last_bar_of(self.Securities[symbol])
        if bar is None:
            return None, None
        if record.get("fill_price") is None:
            return bar[0], None
        # #248: the fill judgement says whether the entry filled at the open; its recorded
        # price carries slippage and costs. A market-on-open entry always fills at the open.
        # An entry of unknown type (no record, #224) isn't known to have filled at the open.
        at_open = record.get("entry_at_open")
        if at_open is None:
            at_open = record["order_type"] == "moo"
        return bar[0], daily_fills.attached_stop_in_entry_bar(stop, bool(at_open), bar[1], record["order_type"])

    def _keep_stop_record(self, stop_record):
        self._orders[stop_record["order_id"]] = stop_record
        self._protective[stop_record["symbol"]] = stop_record["order_id"]
        self._count_record_bytes(stop_record)

    def _cancel_replaced_stop(self, order_id):
        """#1545: an add's stop that the add's own bar reached is a new order in place of the
        resting one. LEAN only queues an update to a resting stop, and works the queue when the
        decision submits its first order: too late, the decision has already sold the same
        shares."""
        self.Transactions.CancelOrder(order_id, "replaced by the stop of an add")
        self._orders[order_id]["status"] = "canceled"
        self._orders[order_id]["cancel_requested"] = True

    def _submit_stop_in_this_bar(self, symbol, stop_record, *, replaces):
        """#1545, #1552: a stop that its entry's own bar reached sells in that bar (ADR 0028
        rule 4), before the next decision: the one at that bar's close (ADR 0096 rule 5), or
        the one before the next open.

        LEAN works a submission at once, but passes over an order whose time is the current
        step's, so this one is timed a second earlier. It can fill inside its submission, so its
        record is written first. A refused stop would leave the shares with none, so it ends the
        run. ``replaces`` says whether it takes the place of a resting stop."""
        request = SubmitOrderRequest(  # noqa: F405 (LEAN)
            OrderType.StopMarket, SecurityType.Equity, symbol, stop_record["quantity"],  # noqa: F405 (LEAN)
            stop_record["stop"], 0, self.UtcTime - timedelta(seconds=1), stop_record["tag"])
        self.Transactions.SetOrderId(request)
        stop_record["order_id"] = int(request.OrderId)
        self._keep_stop_record(stop_record)
        ticket = self.SubmitOrderRequest(request)
        if ticket.Status == OrderStatus.Invalid:
            why = "replaces the resting stop after an add" if replaces else "the entry's own bar reached"
            raise RuntimeError(
                f"{stop_record['symbol']}: LEAN refused the stop at {stop_record['stop']:g} for {-stop_record['quantity']} "
                f"shares that {why}, so the shares would have no stop: "
                f"{ticket.SubmitRequest.Response.ErrorMessage}")

    def _sync_after_placement(self, placed):
        """#763: sync the protective stops with this decision's ``(intent, order_id)`` pairs; an
        order refused at submission sells nothing, so it doesn't close a position."""
        self._sync_protective_stops([intent for intent, order_id in placed
                                     if self._orders[order_id]["status"] != "rejected"])

    def _sync_protective_stops(self, intents):
        """Keep each protective stop at the position's stop and remaining quantity after this
        decision's orders: Risk's ``set_stop`` moves it from the next session (rule 3).

        The stop protects the position until it fills or the position is sold (#763), and the
        sales and the stop together never sell more than is held (#807). In a backtest only a
        market sale is sure to fill: the stop rests at what the market sales leave, shrinking
        by them and cancelled when they close the position. A resting sale (a day sell limit)
        may not fill, so it doesn't shrink the stop: the fill model lets only one of the stop
        and the limit fill in a bar (rule 4), and a stop never sells more than is held and the
        pending market sales leave (``_resting_fill``). A market sale that doesn't fill gives the
        stop its shares back at once (``_restore_stop``); a position a closing sale didn't close
        gets its stop back at the next decision. Backtests only: live, the broker fills both, and
        the per-ticker protection keeps the stops (``_live_protection``, #896 redesign)."""
        market_selling = {}
        for intent in intents:
            if intent.quantity < 0 and intent.order_type in MARKET_ORDER_TYPES:
                market_selling[intent.symbol] = market_selling.get(intent.symbol, 0) + int(intent.quantity)
        book = getattr(getattr(self, "_runtime", None), "book", None)
        self._protective = getattr(self, "_protective", {})
        self._replace_stops_of_unclosed_positions(book, market_selling)
        for ticker, order_id in list(self._protective.items()):
            record = self._orders[order_id]
            if not is_open(record):
                del self._protective[ticker]
                continue
            held = int(self.Portfolio[self._symbols[ticker]].Quantity)
            certain = held + market_selling.get(ticker, 0)
            position = book.positions.get(ticker) if book is not None else None
            if certain <= 0 or position is None:
                self.Transactions.CancelOrder(order_id, "the position is closing")
                record["status"] = "canceled"
                record["cancel_requested"] = True  # LEAN's pending-cancel event doesn't undo it (#807)
                del self._protective[ticker]
                if position is not None and position.stop is not None:
                    self._closed_by_sale = getattr(self, "_closed_by_sale", {})
                    self._closed_by_sale[ticker] = record
                continue
            stop = position.stop if position.stop is not None else record["stop"]
            if certain != -record["quantity"] or stop != record["stop"]:
                self._update_stop(order_id, -certain, stop)

    def _pending_sales(self, ticker, exclude=None):
        """Shares the symbol's open market sales have yet to sell, for the backtest's stops (see
        ``_sync_protective_stops``). Protective stops aren't sales here, and an order this
        algorithm canceled sells nothing (#807). A stop whose submission event arrived before its
        record was written was indexed as an unknown sale; its record now says it is a stop, so
        it leaves the index (#824 review)."""
        open_sales = getattr(self, "_open_sales", {}).get(ticker, set())
        pending = 0
        for order_id in list(open_sales):
            record = self._orders[order_id]
            if (not is_open(record) or record.get("cancel_requested")
                    or record.get("order_type") == PROTECTIVE_STOP):
                open_sales.discard(order_id)  # ended, or a stop: it sells nothing more as a sale
                continue
            if order_id == exclude or record.get("order_type") not in MARKET_ORDER_TYPES:
                continue
            pending += -int(record["quantity"]) + int(record.get("fill_quantity") or 0)
        return max(pending, 0)

    def _restore_stop(self, ticker, sale_id):
        """#807: a sale that ended without filling gives the stop back the shares it was
        shrunk by, at once rather than at the next decision."""
        order_id = getattr(self, "_protective", {}).get(ticker)
        record = self._orders.get(order_id) if order_id is not None else None
        if record is None or not is_open(record):
            return  # none, or cancelled for a closing sale: the next decision re-places it
        keep = int(self.Portfolio[self._symbols[ticker]].Quantity) - self._pending_sales(ticker, exclude=sale_id)
        if keep > 0 and keep != -record["quantity"]:
            self._update_stop(order_id, -keep, record["stop"])

    def _replace_stops_of_unclosed_positions(self, book, market_selling):
        """#763: re-place the protective stop a market sale canceled when the sale didn't close
        the position (rejected or unfilled), at the position's stop and held quantity."""
        closed = getattr(self, "_closed_by_sale", {})
        for ticker, canceled in list(closed.items()):
            symbol = self._symbols.get(ticker)
            held = int(self.Portfolio[symbol].Quantity) if symbol is not None else 0
            position = book.positions.get(ticker) if book is not None else None
            if held <= 0 or position is None or position.stop is None:
                del closed[ticker]  # sold, or no stop to keep
                continue
            if held + market_selling.get(ticker, 0) <= 0 or ticker in self._protective:
                continue  # this decision sells it at the open again; judge it at the next one
            del closed[ticker]
            tag = f"v3:attach_stop:replaced-{ticker}"
            ticket = self.StopMarketOrder(symbol, -held, float(position.stop), False, tag)
            order_id = int(ticket.OrderId)
            if order_id <= 0:
                continue
            self._uncount_record_bytes(self._orders.get(order_id))  # its submission event's record
            self._orders[order_id] = {
                "order_id": order_id, "symbol": ticker, "quantity": -held, "order_type": PROTECTIVE_STOP,
                "tag": tag, "setup": canceled.get("setup"), "submitted_for": _as_date(self.Time).isoformat(),
                "status": "pending", "fill_price": None, "fill_quantity": 0, "fees": 0.0, "events": [],
                "stop": float(position.stop), "entry_order_id": canceled.get("entry_order_id"),
                "entry_session": None, "entry_bar_fill": None, "restored": "replaced",
            }
            self._protective[ticker] = order_id
            self._count_record_bytes(self._orders[order_id])

    def _update_stop(self, order_id, quantity, stop):
        fields = UpdateOrderFields()  # noqa: F405 (LEAN)
        fields.Quantity = int(quantity)
        fields.StopPrice = float(stop)
        self.Transactions.GetOrderTicket(order_id).Update(fields)
        self._orders[order_id]["quantity"], self._orders[order_id]["stop"] = int(quantity), float(stop)

    def _last_bar_of(self, security):
        """``(session ISO date, DailyBar)`` of the security's latest daily trade bar, or None."""
        data = security.GetLastData()
        if data is None or not hasattr(data, "Open"):
            return None
        return (_as_date(data.EndTime).isoformat(),
                daily_fills.DailyBar(float(data.Open), float(data.High), float(data.Low), float(data.Close)))

    def _resting_fill(self, asset, order):
        """The fill event of a resting order on the bar after it was placed (rule 4)."""
        # The algorithm's clock is the fill's time (asset.LocalTime is a Python datetime here).
        event = OrderEvent(order, self.UtcTime, OrderFee.Zero)
        record = self._orders.get(int(order.Id), {})
        if order.Status in (OrderStatus.Canceled, OrderStatus.CancelPending) or record.get("cancel_requested"):
            # #807: an order this algorithm canceled fills nothing, even while LEAN still has
            # the cancel pending. A full exit's market sale and the stop it canceled then can't
            # both sell on a gap down below the stop.
            return event
        latest = self._last_bar_of(asset)
        if latest is None or latest[0] < record.get("submitted_for", "") or latest[0] <= record.get("data_through", ""):
            return event  # no bar of a session the order works in yet (ADR 0096 rule 2)
        session, bar = latest
        fill = self._judge(record, order, session, bar)
        if fill is None:
            return event
        if record.get("attach_stop") is not None:
            # Rule 4: the attached stop's entry-bar judgement needs this, not the slipped price (#248).
            record["entry_at_open"] = fill.at_open
        quantity = int(order.Quantity)
        if record.get("order_type") == PROTECTIVE_STOP:
            # #763: a stop kept beside a resting sale never sells more than is held, even when
            # the sale filled on an earlier bar and no decision has shrunk the stop since.
            # #807: nor more than the pending market sales leave, even when LEAN offers the stop
            # before the decision's update to its quantity takes effect.
            held = int(self.Portfolio[asset.Symbol].Quantity) - self._pending_sales(record.get("symbol"))
            if held <= 0:
                return event
            quantity = -min(-quantity, held)
        slip = float(asset.SlippageModel.GetSlippageApproximation(asset, order))
        event.Status = OrderStatus.Filled if quantity == int(order.Quantity) else OrderStatus.PartiallyFilled
        event.FillQuantity = quantity
        event.FillPrice = _capped_at_limit(record, order, fill.price + slip if order.Quantity > 0 else fill.price - slip)
        event.Message = (ASSUMED_FILL if fill.assumed else "SigmaRail fill: ") + fill.reason
        self._note_stated_slippage(order, event, fill.price)
        return event

    def _close_fill(self, asset, order):
        """ADR 0096 rule 2: a market-on-close order fills at its decision session's stored close,
        with the run's slippage on top, whichever bar LEAN offers it with. Unfilled when the
        symbol had no bar that session; it expires at the next decision."""
        event = OrderEvent(order, self.UtcTime, OrderFee.Zero)
        record = self._orders.get(int(order.Id), {})
        if (order.Status in (OrderStatus.Canceled, OrderStatus.CancelPending) or record.get("cancel_requested")
                or has_filled(record) or record.get("decision_close") is None):
            return event
        close = float(record["decision_close"])
        # Version 1 slippage is a fraction of the price; LEAN's model would take today's.
        costs = getattr(getattr(getattr(self, "_package", None), "run_spec", None), "costs", None)
        slip = float(getattr(costs, "slippage_fraction", 0.0) or 0.0) * close
        event.Status = OrderStatus.Filled
        event.FillQuantity = int(order.Quantity)
        event.FillPrice = close + slip if order.Quantity > 0 else close - slip
        event.Message = "SigmaRail fill: market on close at the decision session's close"
        self._note_stated_slippage(order, event, close)
        return event

    # -- paper fills on one-minute bars (ADR 0150 rule 3, #1579) ----------------

    def _placed_now(self, name="placed_at"):
        """On paper, the record's ``placed_at``: when the order was placed, in UTC. Only the
        minutes that start from then on can fill it. An order a restart placed again keeps it,
        with its own ``placed_again_at``."""
        if not getattr(self, "_paper", False):
            return {}
        at = self._utc_now()
        return {name: at.replace(tzinfo=timezone.utc).isoformat() if isinstance(at, datetime) else None}

    def _session_minutes(self):
        """The session's one-minute bars, the only prices a paper order fills at."""
        if getattr(self, "_minutes", None) is None:
            self._minutes = minute_fills.SessionMinutes()
        return self._minutes

    def _waiting(self, record):
        """An order's record as the minute rules read it. Its stop is the one the broker last
        confirmed; LEAN's copy of the order changes as soon as a change is asked for."""
        tried, filled = getattr(self, "_minutes_tried", {}).get(record["order_id"], (None, None))
        # Nothing worked while the engine was down, so an order placed again counts from then.
        placed = [datetime.fromisoformat(at) for at in (record.get("placed_at"), record.get("placed_again_at")) if at]
        return minute_fills.Waiting(
            kind=record.get("order_type"), side="buy" if record["quantity"] > 0 else "sell",
            placed_at=max(placed, default=None),
            stop=record.get("stop"), limit=record.get("limit"), tried=tried, filled=filled,
            open=record["status"] == "pending" and not record.get("cancel_requested") and not has_filled(record))

    def _minute_fill(self, asset, order):
        """The fill event of any paper order, from the session's minutes alone. LEAN offers each
        waiting order about once a second, on its own thread, so this takes no lock of ours; the
        order's record can lag the fills already given, so what each order was offered is kept
        here (``_minutes_tried``: order id -> the last minute it was offered and the last it
        filled in)."""
        event = OrderEvent(order, self.UtcTime, OrderFee.Zero)
        order_id = int(order.Id)
        record = self._orders.get(order_id)
        if record is None or order.Status in (OrderStatus.Canceled, OrderStatus.CancelPending):
            return event
        if getattr(self, "_account", None) is not None and not self._actions.fills(record, self._now().date()):
            return event  # its splits aren't applied, or the ticker doesn't trade today (ADR 0150 rule 3)
        waiting, minutes, others = self._waiting(record), self._session_minutes(), []
        if waiting.side == "sell" and waiting.kind in (PROTECTIVE_STOP, "limit_day"):
            other_kind = "limit_day" if waiting.kind == PROTECTIVE_STOP else PROTECTIVE_STOP
            others = [self._waiting(other) for other in list(self._orders.values())
                      if other["symbol"] == record["symbol"] and other.get("order_type") == other_kind
                      and other["quantity"] < 0]
        judged = minute_fills.judge(waiting, minutes.of(record["symbol"]), others=others,
                                    session_close=minutes.close, over=minutes.over)
        late = self._late_stop(record, waiting, minutes.of(record["symbol"]), judged)
        if judged is None:
            return event
        fill, minute = judged
        self._minutes_tried = getattr(self, "_minutes_tried", {})
        self._minutes_tried[order_id] = (minute.start, waiting.filled)
        quantity = int(order.Quantity)
        if quantity < 0:
            # LEAN's holdings, which already show every fill given: no paper sale sells more.
            quantity = -min(-quantity, max(int(self.Portfolio[asset.Symbol].Quantity), 0))
        if quantity == 0:
            return event
        # Version 1 slippage is a fraction of the price; LEAN's model would take its last data's.
        costs = getattr(getattr(getattr(self, "_package", None), "run_spec", None), "costs", None)
        slip = float(getattr(costs, "slippage_fraction", 0.0) or 0.0) * fill.price
        event.Status = OrderStatus.Filled if quantity == int(order.Quantity) else OrderStatus.PartiallyFilled
        event.FillQuantity = quantity
        event.FillPrice = _capped_at_limit(record, order, fill.price + slip if quantity > 0 else fill.price - slip)
        if fill.reason:
            event.Message = (ASSUMED_FILL if fill.assumed else "SigmaRail fill: ") + fill.reason
        self._note_stated_slippage(order, event, fill.price)
        event = self._with_costs(asset, order, event)
        if event.FillQuantity:
            self._minutes_tried[order_id] = (minute.start, minute.start)
            if late:
                self._late_fills = {*getattr(self, "_late_fills", ()), order_id}
        return event

    @staticmethod
    def _late_stop(record, waiting, minutes, judged):
        """ADR 0150 rule 4: whether this fill is a stop that the price was already through at the
        first minute after a restart, the market having been open while no stop worked."""
        if not record.get("missed_market"):
            return False
        first = next((minute for minute in minutes if waiting.counts(minute)), None)
        if first is None:
            return False
        if first.open > waiting.stop:
            record["missed_market"] = False  # it works from here on as any stop does
            return False
        return judged is not None and judged[1] is first

    def _minute_filled_at(self, order_id):
        """The end of the minute a paper order's last fill came from, in exchange time, or None."""
        _, filled = getattr(self, "_minutes_tried", {}).get(order_id, (None, None))
        if filled is None:
            return None
        # From the minute itself: LEAN's UtcTime may have a zone where its Time has none.
        return (filled + minute_fills.MINUTE).astimezone(ZoneInfo("America/New_York")).replace(tzinfo=None)

    def _save_state(self):
        """Persist the runtime's live state with the fills no decision has counted yet: paper's
        with the rest of its account, in one file."""
        fills = tuple(getattr(self, "_fills_since_decision", ()))
        splits = {t: [{k: p[k] for k in ("fills_before", "ratio", "session")} for p in points]
                  for t, points in (getattr(self, "_split_marks", None) or {}).items() if points}
        if getattr(self, "_account", None) is not None:
            self._account.note_state(self._runtime.snapshot(splits=splits), fills)
            self._account.save()
            return
        self.ObjectStore.Save(self._state_key, json.dumps(self._runtime.snapshot(fills, splits=splits), sort_keys=True))

    def _note_stated_slippage(self, order, event, before):
        """#865: the costs block of a fill under version 1 costs, as expression costs record it
        (ADR 0046): the slippage in dollars is the fill price's distance from ``before``, the
        price before slippage, times the shares; the commission is the fee model's for the
        order. Expression costs record their own in ``_with_costs``."""
        costs = getattr(getattr(getattr(self, "_package", None), "run_spec", None), "costs", None)
        if costs is None or not hasattr(costs, "commission") or not event.FillQuantity:
            return
        fraction = float(getattr(costs, "slippage_fraction", 0.0) or 0.0)
        self._fill_costs = getattr(self, "_fill_costs", {})
        self._fill_costs[int(order.Id)] = {
            "slippage_bps": fraction * 10000,
            "slippage": abs(float(event.FillPrice) - float(before)) * abs(int(event.FillQuantity)),
            "commission": float(costs.commission(abs(int(order.Quantity)))),
            "fees": 0.0,
        }

    def _judge(self, record, order, session, bar):
        kind = record.get("order_type")
        ticker = record.get("symbol")
        if kind == PROTECTIVE_STOP:
            entry_fill = record.get("entry_bar_fill")
            if session == record.get("entry_session") or (entry_fill is not None and not record.get("entry_bar_done")):
                # The entry's own bar decides, once. A stop it reached is offered, and fills, in the
                # entry's own step (_submit_stop_in_this_bar, #1552); a later bar never reprices it.
                record["entry_bar_done"] = True
                return None if entry_fill is None else daily_fills.Fill(**entry_fill)
            limit = self._sibling_limit(ticker, sell=True)
            if limit is not None:
                decided = daily_fills.sell_stop_and_limit(float(order.StopPrice), limit, bar)
                return decided[1] if decided is not None and decided[0] == "stop" else None
            return daily_fills.sell_stop(float(order.StopPrice), bar)
        if kind == "stop_day":
            return daily_fills.buy_stop(float(order.StopPrice), bar)
        if kind == "stop_limit_day":
            stop, limit = float(order.StopPrice), float(order.LimitPrice)
            miss = daily_fills.stop_limit_miss(stop, limit, bar)
            if miss is not None:
                # #815: why it didn't fill, read from the session's bar, for the record.
                record["unfilled"] = {"session": session, "outcome": miss[0], "reason": miss[1],
                                      "open": bar.open, "high": bar.high, "stop": stop, "limit": limit}
                return None
            return daily_fills.buy_stop_limit(stop, limit, bar)
        if kind == "limit_day":
            side = "buy" if order.Quantity > 0 else "sell"
            protective = getattr(self, "_protective", {}).get(ticker)
            if side == "sell" and protective is not None:
                decided = daily_fills.sell_stop_and_limit(float(self._orders[protective]["stop"]),
                                                          float(order.LimitPrice), bar)
                return decided[1] if decided is not None and decided[0] == "limit" else None
            return daily_fills.limit_day(side, float(order.LimitPrice), bar)
        return None

    def _with_costs(self, asset, order, event):
        """ADR 0046: cap the fill's quantity and apply slippage, commission and fees, as the run's
        expression costs state. Version 1 costs pass the event through (LEAN applies them)."""
        costs = self._package.run_spec.costs if getattr(self, "_package", None) is not None else None
        if costs is None or hasattr(costs, "commission") or not event.FillQuantity:
            return event
        record = self._orders.get(int(order.Id), {})
        if has_filled(record):
            # ADR 0046 rule 4: a capped order's rest expires. LEAN may offer the order again
            # before the next decision cancels it; it takes no second fill.
            return OrderEvent(order, self.UtcTime, OrderFee.Zero)
        ticker = self._ticker_of(asset.Symbol)
        side = "buy" if order.Quantity > 0 else "sell"
        authored = {"moo": ("market", "open"), "moc": ("market", "close"), "limit_day": ("limit", "day"), "stop_day": ("stop", "day"),
                    "stop_limit_day": ("stop_limit", "day"), PROTECTIVE_STOP: ("stop", "day")}
        order_type, session = authored.get(record.get("order_type"), ("market", "open"))
        row = self._runtime.capture.cost_row(getattr(self, "_last_data_through", ""), ticker)
        try:
            fill = costs.apply(symbol=ticker, side=side, opens=side == "buy", order_type=order_type, session=session,
                               # The fill model's quantity: a protective stop never sells more
                               # than is held (#763), so costs and the fill use that cap too.
                               ordered_quantity=abs(int(event.FillQuantity)), price=float(event.FillPrice), row=row,
                               limit=_limit_of(record, order))
        except Exception as exc:  # CostEvaluationError: the run fails, naming the term and symbol
            self._cost_failure = f"{type(exc).__name__}: {exc}"
            self._write_sessions_artifact(failure={"session": self._now().date().isoformat(), "error": self._cost_failure})
            raise
        self._fill_costs = getattr(self, "_fill_costs", {})
        self._fill_costs[int(order.Id)] = {"slippage_bps": fill.slippage_bps,
                                           "slippage": abs(fill.fill_price - float(event.FillPrice)) * fill.quantity,
                                           "commission": fill.commission, "fees": fill.fees}
        if fill.quantity == 0:
            return OrderEvent(order, self.UtcTime, OrderFee.Zero)  # the limit allows no shares
        if fill.quantity < abs(int(order.Quantity)):
            event.Status = OrderStatus.PartiallyFilled  # the rest expires (rule 4)
        event.FillQuantity = fill.quantity if side == "buy" else -fill.quantity
        event.FillPrice = fill.fill_price
        # LEAN's market fill may have charged the fee model before these costs existed; the
        # event carries the stated commission and fees itself (the fee model agrees, _fee_for).
        event.OrderFee = OrderFee(CashAmount(fill.commission + fill.fees, "USD"))
        return event

    def _expression_costs(self) -> bool:
        costs = getattr(getattr(getattr(self, "_package", None), "run_spec", None), "costs", None)
        return costs is not None and not hasattr(costs, "commission")

    def _fee_for(self, order_id):
        costs = getattr(self, "_fill_costs", {}).get(order_id)
        return 0.0 if costs is None else costs["commission"] + costs["fees"]

    def _sibling_limit(self, ticker, *, sell):
        for record in self._orders.values():
            if (record["symbol"] == ticker and record["order_type"] == "limit_day"
                    and is_open(record) and (record["quantity"] < 0) == sell):
                return float(record["limit"])
        return None

    def _rejected_at_submission(self, order_id, intent, session, ticket):
        record = self._new_order_record(order_id, intent, session)
        response = ticket.SubmitRequest.Response
        code = str(response.ErrorCode)
        message = str(response.ErrorMessage or "")
        record["status"] = "rejected"
        record["events"].append(
            {
                "time": self._now().isoformat(),
                "processed_at": self._now().isoformat(),
                "status": "rejected",
                "fill_price": 0.0,
                "fill_quantity": 0,
                "fee": 0.0,
                "error_code": code,
                "message": f"{code}: {message}" if message else code,
            }
        )
        return record

    # -- LEAN events ----------------------------------------------------------

    def OnOrderEvent(self, order_event):
        if getattr(self, "LiveMode", False):
            # LEAN calls this on the broker's thread, holding its order-event lock: the event is
            # queued and handled by whoever holds the protection's lock (#896 redesign).
            self._live_protection().post(lambda: self._handle_order_event(order_event))
            return
        self._handle_order_event(order_event)

    @timed("order_events")
    def _handle_order_event(self, order_event):
        """Record one order event; live, return the ticker to reconcile."""
        live = getattr(self, "LiveMode", False)
        order_id = int(order_event.OrderId)
        if self._holdings is not None:
            self._holdings.changed(self._ticker_of(order_event.Symbol))
        record = self._orders.get(order_id)
        if record is None:
            order = self.Transactions.GetOrderById(order_id)
        placing = getattr(self, "_placing", None)
        if record is None and placing is not None and order is not None \
                and str(order.Tag) == placing[0].tag and self._ticker_of(order_event.Symbol) == placing[0].symbol:
            # The order the decision is placing: its record is the intent's, so a fill in the
            # submission itself is priced, costed and dated as that order (_record_intent keeps it).
            record = self._new_order_record(order_id, *placing)
            self._orders[order_id] = record
            self._count_record_bytes(record)
            self._note_sale(order_id)
        elif record is None and live and order is not None and str(getattr(order, "Tag", "") or "").startswith(STOP_TAG):
            # An earlier process's protective stop, before the protection's pass adopted it.
            self._adopt_stop(order, self._ticker_of(order_event.Symbol), order_id)
            record = self._orders[order_id]
        elif record is None:
            # An order with no record: an earlier process's, or one whose submission event
            # arrived before its record was written (which the record then replaces). Its type
            # is unknown, and none is assumed (#824 review).
            record = {
                "order_id": order_id,
                "symbol": self._ticker_of(order_event.Symbol),
                "quantity": self._as_today(order, order_id)[0] if order is not None else 0,
                "order_type": None,
                "tag": str(order.Tag) if order is not None else "",
                "submitted_for": self._now().date().isoformat(),
                "status": "pending",
                "fill_price": None,
                "fill_quantity": 0,
                "fees": 0.0,
                "events": [],
            }
            if record["quantity"] > 0:
                # #224: an entry an earlier process placed. Its attached stop is in the
                # restored state's pending order, so the fill below still places the stop.
                book = getattr(getattr(self, "_runtime", None), "book", None)
                pending = book.orders.get(record["symbol"]) if book is not None else None
                if pending is not None and pending.attach_stop is not None and pending.pending_quantity > 0:
                    record["attach_stop"] = float(pending.attach_stop)
            self._orders[order_id] = record
            self._count_record_bytes(record)
            self._note_sale(order_id)
        status = _status_name(order_event.Status)
        fee = float(order_event.OrderFee.Value.Amount)
        fill_quantity = int(order_event.FillQuantity)
        record["status"] = status
        record["fees"] += fee
        if fill_quantity:
            record["fill_quantity"] += fill_quantity
            record["fill_price"] = float(order_event.FillPrice)
        processed_at = self._now()
        executed_at = processed_at
        if fill_quantity and getattr(self, "_paper", False):
            # #1579: a paper fill's time is the end of the minute its price came from.
            executed_at = self._minute_filled_at(order_id) or processed_at
        elif fill_quantity and record["order_type"] == "moo":
            # LEAN fills a market-on-open order at the daily bar's open but processes the fill
            # when that bar closes (16:00). The execution time is the session's open (ADR 0015).
            hours = self.Securities[order_event.Symbol].Exchange.Hours
            executed_at = _as_datetime(hours.GetNextMarketOpen(_as_datetime(_as_date(self.Time)), False))
        elif fill_quantity and record["order_type"] == "moc":
            # ADR 0096 rule 2: it executed at the close of the session it was decided in, an
            # early close included (rule 3 dates the fill there).
            hours = self.Securities[order_event.Symbol].Exchange.Hours
            decided = _as_datetime(date.fromisoformat(record["submitted_for"]))
            executed_at = _as_datetime(hours.GetNextMarketClose(decided, False))
        message = str(order_event.Message or "")
        record["events"].append(
            {
                "time": executed_at.isoformat(),
                "processed_at": processed_at.isoformat(),
                "status": status,
                "fill_price": float(order_event.FillPrice),
                "fill_quantity": fill_quantity,
                "fee": fee,
                "message": message,
            }
        )
        term_costs = getattr(self, "_fill_costs", {}).get(order_id)
        if fill_quantity and term_costs is not None:
            # ADR 0046: each term's dollars for this fill, for the report's totals.
            record["events"][-1]["costs"] = dict(term_costs)
        if fill_quantity:
            # ADR 0091 rule 3: the next decision counts closed trades from each fill and its fee.
            if not hasattr(self, "_fills_since_decision"):
                self._fills_since_decision = []
            self._fills_since_decision.append(Fill(
                order_id=order_id, symbol=record["symbol"], quantity=fill_quantity,
                price=float(order_event.FillPrice), fee=fee, session=executed_at.date()))
            late = order_id in getattr(self, "_late_fills", ())
            if late:  # ADR 0150 rule 4: the price was through the stop before the restart
                record["late"] = record["events"][-1]["late"] = True
                self._alert(paper_clock.LATE_STOP, paper_clock.late_stop_words(
                    record["symbol"], fill_quantity, record["stop"], float(order_event.FillPrice)),
                    ticker=record["symbol"], session=executed_at.date().isoformat())
            if getattr(self, "_account", None) is not None and fill_quantity < 0:
                self._account.note_sale(-fill_quantity * float(order_event.FillPrice), processed_at)
            if getattr(self, "_paper", False):
                # ADR 0099 rule 6: the record is written after each fill as well as each decision.
                # ADR 0161 rule 4: the line first, then the save that reflects it.
                self._emit_order(record, "fill")
            if getattr(self, "_state_key", None) is not None:
                # ADR 0012: live state persists after each fill as well as each decision, so a
                # restart before the next decision still counts this fill's trade (#804).
                self._save_state()
            if getattr(self, "_paper", False):
                self._write_engine_status(force=True)
        if fill_quantity and message.startswith(ASSUMED_FILL):
            # ADR 0028 rule 4: the bar couldn't say whether this fill happened.
            record["assumed_fill"] = True
        if (status == "canceled" and getattr(self, "_paper", False) and record["order_type"] == "stop_limit_day"
                and not has_filled(record)):
            miss = minute_fills.stop_limit_miss(self._waiting(record), self._session_minutes().of(record["symbol"]))
            if miss is not None:
                record["unfilled"] = {"session": record["submitted_for"], **miss}
        if status == "canceled" and order_id in (getattr(self, "_expiring", None) or {}):
            self._record_expiry(record)
        elif getattr(self, "_paper", False) and not fill_quantity and (
                status in ("canceled", "rejected") or "order_ref" not in record):
            # ADR 0161 rule 1: placed, cancelled or refused. A change the order answers while it
            # still works (an update, a cancel on its way) is no new status.
            self._emit_order(record)
        if getattr(self, "_account", None) is not None and not fill_quantity:
            self._account.save()  # placed, cancelled or refused; a fill has saved already
        self._count_record_bytes(record["events"][-1])
        if fill_quantity > 0 and record.get("attach_stop") is not None and not live:
            self._protect(record["symbol"], record)  # live: reconcile places the stop
        if fill_quantity and record["order_type"] == "moc":
            self._rerecord_session()  # the session's state includes its close's fills
        if (not live and status in ("canceled", "rejected") and record["quantity"] < 0
                and record.get("order_type") != PROTECTIVE_STOP
                and record["quantity"] < (record.get("fill_quantity") or 0)):
            self._restore_stop(record["symbol"], order_id)  # a sale ended with shares unsold
        if not live:
            return None
        self._live_protection().on_event(order_id, record["symbol"], _event_kind(order_event, status), message,
                                         is_stop=record.get("order_type") == PROTECTIVE_STOP,
                                         tag=_event_client_id(order_event))
        return record["symbol"]

    def OnData(self, data):
        self._ingest_slice(data)
        if self._timer is not None:
            self._timer.mark("first_data", first=True)
            self._timer.mark("last_data")

    @timed("ingest")
    def _ingest_slice(self, data):
        """Record a slice's corporate actions, benchmark close and bars, once per slice: a
        decision at the close takes its slice before OnData does (ADR 0096 rule 1)."""
        if getattr(self, "_ingested_slice_time", None) == data.Time:
            return
        self._ingested_slice_time = data.Time
        paper = getattr(self, "_paper", False)
        if not paper:  # a paper account's splits and dividends are its own (ADR 0150 rules 3 and 8)
            self._record_corporate_actions(data)
            self._record_benchmark(data)
        has_bars, bars = False, data.Bars
        # LEAN sends a date's splits and dividends, and its end, in slices without bars.
        for ticker, symbol in self._symbols.items() if len(bars) else ():
            if not bars.ContainsKey(symbol):
                continue
            has_bars = True
            if paper:
                continue  # its bars and benchmark come from each date's file (ADR 0150 rules 3 and 8)
            bar = bars[symbol]
            self._last_bars[ticker] = Bar(
                session=_as_date(bar.Time),
                open=float(bar.Open),
                high=float(bar.High),
                low=float(bar.Low),
                close=float(bar.Close),
                volume=float(bar.Volume),
            )
        if self._followed is not None and len(bars) and bars.ContainsKey(self._anchor):
            has_bars = True  # with no stock followed, the benchmark's bar is the session's
            self._followed.repeat_bars()
        # Split and dividend slices arrive before the session's bar; record one state per session.
        if has_bars:
            self._record_session()

    def _record_benchmark(self, data):
        """Record the benchmark's raw close and any split or dividend LEAN applied to it."""
        anchor = self._anchor
        session = _as_date(self.Time).isoformat()
        if data.Splits.ContainsKey(anchor):
            split = data.Splits[anchor]
            if split.Type == SplitType.SplitOccurred:
                self._benchmark["corporate_actions"].append(
                    {"session": session, "type": "split", "split_factor": float(split.SplitFactor),
                     "reference_price": float(split.ReferencePrice)}
                )
                self._count_record_bytes(self._benchmark["corporate_actions"][-1])
        if data.Dividends.ContainsKey(anchor):
            dividend = data.Dividends[anchor]
            self._benchmark["corporate_actions"].append(
                {"session": session, "type": "dividend", "distribution": float(dividend.Distribution),
                 "reference_price": float(dividend.ReferencePrice)}
            )
            self._count_record_bytes(self._benchmark["corporate_actions"][-1])
        if data.Bars.ContainsKey(anchor):
            bar = data.Bars[anchor]
            self._benchmark["closes"].append({"session": _as_date(bar.Time).isoformat(), "close": float(bar.Close)})
            self._count_record_bytes(self._benchmark["closes"][-1])

    def _rescale_open_orders(self, ticker, factor, *, stops=True):
        """An open order's record at a split: its prices times ``factor`` (old/new shares), and
        its remaining and filled shares each divided by it and rounded down, as the broker holds
        the order live (#900 item 10). The fill model and the protective-stop sync read these
        records (ADR 0096 Consequences: a split between D and D+1). LEAN's own ``ApplySplit``,
        which a backtest keeps, truncates the ticket's whole quantity instead and leaves its
        filled quantity in old shares, so a partly filled order's LEAN copy can differ from its
        record by a share; the record is what this algorithm reads. ``stops=False`` leaves the
        protective stops as they are: on paper the broker doesn't rescale them, the protection does."""
        rescaled = {}  # order id -> its filled shares before the split
        for record in self._order_log().open_records():
            if record.get("symbol") != ticker or not is_open(record):
                continue
            if not stops and record["order_type"] == PROTECTIVE_STOP:
                continue
            for name in ("limit", "stop", "attach_stop"):
                if record.get(name) is not None:
                    record[name] = float(record[name]) * factor
            # One rule, as the broker holds the order (#900 item 10): its remaining shares and
            # its filled shares each rounded down in today's shares (cash in lieu).
            quantity, filled = int(record["quantity"]), int(record.get("fill_quantity") or 0)
            remaining = split_shares(quantity - filled, 1.0 / factor)
            record["fill_quantity"] = split_shares(filled, 1.0 / factor)
            if filled and not record["fill_quantity"]:
                record["filled_before_split"] = True
            record["quantity"] = record["fill_quantity"] + remaining
            rescaled[record["order_id"]] = filled
        return rescaled

    def _restore_splits(self):
        """The splits since the last decision, as the restored live state holds them (#896
        review of 147a48cd, 7); none for a new run."""
        held = getattr(self._runtime, "_held_splits", None) or {}
        self._split_marks = {t: [{"fills_before": int(p["fills_before"]), "ratio": float(p["ratio"]),
                                  "session": p.get("session"), "rescaled": []} for p in points]
                             for t, points in held.items()}
        self._pending_splits = {}
        for ticker, points in self._split_marks.items():
            for point in points:
                self._pending_splits[ticker] = self._pending_splits.get(ticker, 1.0) * point["ratio"]

    def _split_points(self):
        """Each ticker's splits since the last decision, in order: how many of its fills came
        before each, and its ratio (new shares per old)."""
        return {t: tuple((int(p["fills_before"]), float(p["ratio"])) for p in points)
                for t, points in (getattr(self, "_split_marks", None) or {}).items() if points}

    def _note_split(self, ticker, ratio, rescaled=(), session=None):
        """A split since the last decision (``ratio`` new shares per old): its place among the
        ticker's fills, so only those before it count in its old shares, and the records it
        rescaled. Each split of a ticker is its own point (#896 review of e270d661, m-b). Kept
        in the live state, so a restart before the next decision still applies it (review of
        147a48cd, 2 and 7). Returns False for a split already noted for that session."""
        marks = getattr(self, "_split_marks", None)
        if marks is None:
            marks = self._split_marks = {}
        points = marks.setdefault(ticker, [])
        if session is not None and any(p["session"] == session for p in points):
            return False
        rescaled = dict(rescaled) if isinstance(rescaled, dict) else dict.fromkeys(rescaled, 0)
        self._pending_splits[ticker] = self._pending_splits.get(ticker, 1.0) * ratio
        protection = getattr(self, "_protection", None)
        desk = protection.desk if protection is not None else _LeanDesk(self)
        points.append({"fills_before": desk.fills_of(ticker), "ratio": float(ratio), "session": session,
                       "rescaled": sorted(rescaled)})
        if protection is not None:
            desk.rescale_asked(rescaled, 1.0 / ratio)
            protection.split(ticker, ratio, session)  # the waiting sales and a change in flight, in new shares
        if getattr(self, "LiveMode", False) and getattr(self, "_state_key", None) is not None:
            self._save_state()
        return True

    def _on_split(self, ticker, split_factor, at=None):
        """A split LEAN applied (``split_factor`` old/new shares, its time ``at``). Live, it is
        handled under the protection's lock, after the protection has loaded what the last
        process left (#896 review of e270d661, m-a); a split already noted (by its time, as LEAN's
        split history has it) changes nothing."""
        session = _as_date(at if at is not None else self.Time).isoformat()
        if not getattr(self, "LiveMode", False):
            self._note_split(ticker, 1.0 / split_factor, self._rescale_open_orders(ticker, split_factor), session)
            return
        def note():
            if any(p["session"] == session for p in (getattr(self, "_split_marks", None) or {}).get(ticker, ())):
                return
            # LEAN live leaves its copies of the orders in old shares: an order this process has
            # no record of (an earlier process's) keeps its size in today's shares here.
            factors = getattr(self, "_split_factors", None)
            if factors is None:
                factors = self._split_factors = {}
            for order in self.Transactions.GetOpenOrders():
                if self._ticker_of(order.Symbol) == ticker and int(order.Id) not in self._orders:
                    factors[int(order.Id)] = factors.get(int(order.Id), 1.0) * split_factor
            self._note_split(ticker, 1.0 / split_factor, self._rescale_open_orders(ticker, split_factor), session)

        # Under the lock, after the protection's load; then the ticker is reconciled at once: the
        # split rounds the broker's stop and sales down, and can leave a share uncovered.
        self._live_protection().run(note)

    def _as_today(self, order, order_id=None):
        """LEAN's copy of an order this process has no record of, in today's shares: its size
        and stop price. Live, LEAN doesn't rescale its copies at a split
        (``_live_brokerage_model``); the splits since this process saw the order do."""
        order_id = int(order.Id) if order_id is None else int(order_id)
        factor = (getattr(self, "_split_factors", None) or {}).get(order_id, 1.0)
        price = getattr(order, "StopPrice", None)
        quantity = int(order.Quantity) if factor == 1.0 else split_shares(int(order.Quantity), 1.0 / factor)
        return quantity, (None if price is None else float(price) * factor)

    def _apply_lean_split(self, ticker, day, factor, *, priced_after):
        """Have LEAN split a paper holding (``factor`` old/new shares): its shares rounded down, its
        average and last price, and cash for the part of a share left over. LEAN emits no split
        itself on paper (#1581). ``priced_after``: LEAN's price is already in new shares. Returns
        the price before the split."""
        symbol = self._symbols[ticker]
        security = self.Securities[symbol]
        if priced_after:
            self._set_lean_price(symbol, float(security.Price) / factor)
        reference = float(security.Price)
        split = Split(symbol, datetime(day.year, day.month, day.day), security.Price, factor, SplitType.SplitOccurred)
        self.Portfolio.ApplySplit(split, security, True, DataNormalizationMode.Raw)
        return reference

    def _split_history(self, symbol, start, end):
        """LEAN's splits of ``symbol`` from ``start`` to before ``end``, as its data has them."""
        return list(self.History[Split](symbol, start, end))

    def _splits_while_down(self):
        """At a restart, the splits since the last decision that no process saw: LEAN emits a
        split only to a process that saw its warning, so a split while none ran would leave
        shares the book can't explain (#896 review of e270d661, m-c). Read from LEAN's split
        history up to this process's start (a later one reaches OnData), each is noted once, by
        its session, before the shares are checked. A paper account applies its own (#1581)."""
        if getattr(self, "_account", None) is not None:
            return
        book = getattr(getattr(self, "_runtime", None), "book", None)
        decided = getattr(book, "decision_date", None)
        if decided is None:
            return
        start = datetime(decided.year, decided.month, decided.day) + timedelta(days=1)
        end = getattr(self, "_started_at", None) or self.Time
        if end < start:
            return
        # Every ticker that may hold shares: held at the last decision, entered or ordered since
        # (the book's orders and the saved fills), or held at the broker (#896 review of 1e2bb195).
        protection = getattr(self, "_protection", None)
        desk = protection.desk if protection is not None else _LeanDesk(self)
        tickers = (set(book.positions) | set(getattr(book, "orders", None) or {})
                   | {f.symbol for f in desk._fills()} | set(desk.tickers()))
        for ticker in sorted(tickers):
            symbol = self._symbols.get(ticker) or desk.symbols.get(ticker)
            if symbol is None:
                continue
            try:
                splits = self._split_history(symbol, start, end)
            except Exception as error:  # noqa: BLE001 - the shares check then halts, with this alert
                self._alert("split_history", f"{ticker}: LEAN's split history couldn't be read ({error})", ticker=ticker)
                continue
            for split in sorted(splits, key=lambda s: s.Time):
                if split.Type == SplitType.SplitOccurred:
                    self._note_split(ticker, 1.0 / float(split.SplitFactor), (), _as_date(split.Time).isoformat())

    def _record_corporate_actions(self, data):
        """Record splits and dividends LEAN applied before this slice reached OnData."""
        splits, dividends = data.Splits, data.Dividends
        if not len(splits) and not len(dividends):
            return
        acted = {*splits.keys(), *dividends.keys()}
        for ticker, symbol in self._symbols.items():
            if symbol not in acted:
                continue
            holding = self.Portfolio[symbol]
            if splits.ContainsKey(symbol):
                split = splits[symbol]
                if split.Type == SplitType.SplitOccurred:
                    # LEAN's SplitFactor is old/new (0.5 for 2-for-1); the runtime wants new/old.
                    self._on_split(ticker, float(split.SplitFactor), getattr(split, "Time", None))
                    self._corporate_actions.append(
                        {
                            "session": _as_date(self.Time).isoformat(),
                            "symbol": ticker,
                            "type": "split",
                            "split_factor": float(split.SplitFactor),
                            "reference_price": float(split.ReferencePrice),
                            "quantity_after": int(holding.Quantity),
                            "cash_after": float(self.Portfolio.Cash),
                        }
                    )
                    self._count_listed(self._corporate_actions[-1])
            if dividends.ContainsKey(symbol):
                dividend = dividends[symbol]
                self._corporate_actions.append(
                    {
                        "session": _as_date(self.Time).isoformat(),
                        "symbol": ticker,
                        "type": "dividend",
                        "distribution": float(dividend.Distribution),
                        "reference_price": float(dividend.ReferencePrice),
                        "quantity_after": int(holding.Quantity),
                        "cash_after": float(self.Portfolio.Cash),
                    }
                )
                self._count_listed(self._corporate_actions[-1])

    @timed("record")
    def _record_session(self):
        session = _as_date(self.Time).isoformat()
        # Held symbols only (#188): every subscribed symbol for every session grew to hundreds
        # of megabytes on a wide universe and ran LEAN out of memory at the end of the run.
        positions = {}
        for ticker in self._symbols if self._holdings is None else self._holdings.held():
            holding = self.Portfolio[self._symbols[ticker]]
            if holding.Quantity == 0:
                continue
            last = self._last_bars.get(ticker)
            positions[ticker] = {
                "quantity": int(holding.Quantity),
                "average_price": float(holding.AveragePrice),
                "close": last.close if last is not None else None,
                "volume": last.volume if last is not None else None,
                "close_session": last.session.isoformat() if last is not None else None,
                "value": float(holding.HoldingsValue),
            }
        self._sessions.append(
            {
                "session": session,
                "cash": float(self.Portfolio.Cash),
                "equity": float(self.Portfolio.TotalPortfolioValue),
                "total_fees": float(self.Portfolio.TotalFees),
                "positions": positions,
                "orders": [
                    {k: v for k, v in r.items() if k != "events"}
                    for r in self._order_log().of_day(session)
                ],
            }
        )
        self._count_listed(self._sessions[-1])
        self._write_progress()

    def _write_progress(self):
        """#861: the session just recorded, out of the run's sessions, in a small file the worker
        reads while the run goes on. Written whole and renamed into place, so a reader never sees
        half a file; only when the count of recorded sessions changes."""
        done = self._recorded("sessions", self._sessions)
        if done == getattr(self, "_progress_written", None):
            return
        output = RESULTS_DIR
        if not output.is_dir():
            return  # not under LEAN: nobody is waiting on it
        progress = {"kind": PROGRESS_KIND, "version": 1, "session": self._sessions[-1]["session"],
                    "sessions_done": done, "sessions_total": getattr(self, "_total_sessions", None),
                    "decide": getattr(self, "_decide_mode", None)}
        try:
            partial = output / (PROGRESS_ARTIFACT + ".tmp")
            partial.write_text(json.dumps(progress, separators=(",", ":")), encoding="utf-8")
            partial.replace(output / PROGRESS_ARTIFACT)
        except OSError:
            return  # progress is for the display; the run goes on without it
        self._progress_written = done

    def _rerecord_session(self):
        """Record the session again after the decision at its close and its market-on-close
        fills. The decision recorded D's session as it took D's slice, before OnData, and its
        orders and fills come after that record in the same step (ADR 0096 rules 1-2)."""
        sessions = getattr(self, "_sessions", None)
        if sessions and sessions[-1]["session"] == _as_date(self.Time).isoformat():
            replaced = sessions.pop()
            if getattr(self, "_record_file", None) is None:
                self._uncount_record_bytes(replaced)
            self._record_session()

    def OnEndOfAlgorithm(self):
        try:
            check_actions_loaded(self._provider)
        except Exception as exc:
            self._write_sessions_artifact(failure={"session": self._now().date().isoformat(),
                                                   "error": f"{type(exc).__name__}: {exc}"})
            raise
        self._write_sessions_artifact()
        if self._timer is not None:
            self._timer.mark("end")
            self.Log(self._timer.line())
        if not getattr(self, "LiveMode", False):
            # As the process exits, Python.NET has Python look for garbage again and again. Each
            # pass reads all the run still holds, 40 seconds in all for 633 sessions; frozen
            # objects are left out, and the exit frees them anyway (#1669).
            gc.freeze()

    @timed("write_record")
    def _write_sessions_artifact(self, failure=None):
        lists = {
            "decisions": self._decisions,
            "slot_records": self._runtime.records,
            "sessions": self._sessions,
            "corporate_actions": self._corporate_actions,
            "orders": [r for _, r in sorted(self._orders.items())],
        }
        artifact = {
            "kind": ARTIFACT_KIND,
            "version": 0,
            "run_package": dict(self._package.hashes),
            "run_spec": self._package.run_spec.to_dict(),
            # ADR 0147 rule 14: the values the run used, once; no rule's record repeats them.
            "params": dict(self._runtime.params),
            "decide": self._decide_mode,
            "decision_minutes_before_open": DECISION_MINUTES_BEFORE_OPEN if self._decide_mode == "before_open" else None,
            "benchmark": self._benchmark,
        }
        classification = getattr(self, "_classification", None)
        if classification is not None:
            # ADR 0047: how many Universe rows the run read without a point-in-time label.
            artifact["universe_classification"] = classification
        if failure is not None:
            # A partial artifact: the run stopped at this decision.
            artifact["failure"] = failure
        writer = getattr(self, "_record_file", None)
        if writer is not None:
            writer.finish(artifact, lists)
        else:
            # Streamed and compact (#188): building one indented string of a wide run doubled its
            # memory at the end of the run.
            with _record_path().open("w", encoding="utf-8") as handle:
                json.dump({**artifact, **lists}, handle, separators=(",", ":"), sort_keys=True)
        sessions = self._recorded("sessions", self._sessions)
        self.Log(f"SigmaRail v3 sessions written: {sessions} sessions, {len(self._orders)} orders")


def _record_path():
    results = Path("/Results")
    return (results if results.is_dir() else _PROJECT_ROOT) / SESSIONS_ARTIFACT


def _limit_of(record, order):
    """ADR 0087: the limit a fill of this order may not pass, or None for market and stop fills."""
    return float(order.LimitPrice) if record.get("order_type") in LIMIT_CAPPED_TYPES else None


def _capped_at_limit(record, order, price):
    """ADR 0087: a buy pays at most its limit and a sell gets at least it, after slippage."""
    limit = _limit_of(record, order)
    if limit is None:
        return price
    return min(price, limit) if order.Quantity > 0 else max(price, limit)
