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

This module does not change the legacy ``sigmarail_lab.lean.algorithm`` runtime.
"""

# region imports
from AlgorithmImports import *
# endregion
import json
from collections import deque
from datetime import date, datetime, timedelta
from pathlib import Path

from sigmarail_lab.v3.decision import (
    Bar,
    DecisionContext,
    OrderState,
    Position,
)
from sigmarail_lab.v3.limits import SESSION_RECORD_MAX_JSON_BYTES, SESSION_RECORD_PROJECTION_AFTER
from sigmarail_lab.v3.runtime import Capture, StrategyRuntime
from sigmarail_lab.v3.run_package import (
    LEAN_PARAMETER_PATH,
    LEAN_PARAMETER_SHA256,
    load_run_package,
    resolve_package_path,
)

#: Strategy section 4.7 decides 30 minutes before the open.
DECISION_MINUTES_BEFORE_OPEN = 30
SESSIONS_ARTIFACT = "sigmarail-v3-sessions.json"
ARTIFACT_KIND = "sigmarail.v3.sessions"

_PROJECT_ROOT = Path(__file__).resolve().parents[2]



def _classification_totals(capture) -> dict | None:
    """The capture's Universe rows and those read without a point-in-time classification
    (ADR 0047), summed over its decision dates; ``None`` for a capture without counts."""
    counts = capture.get("classification") if isinstance(capture, dict) else None
    if not isinstance(counts, dict):
        return None
    return {"rows": sum(int(c.get("rows", 0)) for c in counts.values()),
            "not_pit": sum(int(c.get("not_pit", 0)) for c in counts.values())}

class SigmaRailV3StatedFeeModel(FeeModel):
    """Fee model built from the run package's stated costs (ADR 0007)."""

    def __init__(self, run_costs):
        super().__init__()
        self._run_costs = run_costs

    def GetOrderFee(self, parameters):
        fee = self._run_costs.commission(float(parameters.Order.AbsoluteQuantity))
        return OrderFee(CashAmount(fee, "USD"))


def _security_initializer_for(run_costs):
    slippage = run_costs.slippage_fraction

    def _initialize(security):
        security.SetLeverage(1.0)
        security.SetDataNormalizationMode(DataNormalizationMode.Raw)
        security.SetFeeModel(SigmaRailV3StatedFeeModel(run_costs))
        security.SetSlippageModel(ConstantSlippageModel(slippage))

    return _initialize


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


class SigmaRailV3Algorithm(QCAlgorithm):
    """Run-package-driven harness for the version 3 slot framework."""

    #: Decision hook ``decide(context) -> list[OrderIntent]``. Initialize binds the
    #: five-slot runtime for the package's strategy document unless a test replaced it.
    decide = None

    def Initialize(self):
        package_path = resolve_package_path(_PROJECT_ROOT, self.GetParameter(LEAN_PARAMETER_PATH) or "")
        # Verify the package before subscribing to any data (design section 4.11).
        self._package = load_run_package(
            package_path, expected_package_hash=self.GetParameter(LEAN_PARAMETER_SHA256) or ""
        )
        spec = self._package.run_spec
        self.Log(f"SigmaRail v3 run package {self._package.package_hash}")
        self.Log(f"SigmaRail run costs: {spec.costs.to_json()}")

        self.Settings.DailyPreciseEndTime = True
        self.SetStartDate(spec.start.year, spec.start.month, spec.start.day)
        self.SetEndDate(spec.end.year, spec.end.month, spec.end.day)
        self.SetCash(spec.cash)
        account_type = AccountType.Cash if spec.brokerage.account_type == "cash" else AccountType.Margin
        self.SetBrokerageModel(BrokerageName.Default, account_type)
        self.SetSecurityInitializer(_security_initializer_for(spec.costs))

        capture = Capture.from_json(self._package.capture)
        self._classification = _classification_totals(self._package.capture)
        self._count_record_bytes(self._classification)
        self._runtime = StrategyRuntime(
            self._package.strategy, self._package.params, capture, initial_cash=float(spec.cash)
        )
        self._decide = type(self).decide or self._runtime.decide
        # ADR 0012 and #224: a live deployment keeps the runtime's state in LEAN's object
        # store, per deployment, and continues from it after a restart. Backtests don't.
        self._state_key = None
        if getattr(self, "LiveMode", False) and type(self).decide is None:
            deployment = self.GetParameter("deployment-id") or self._package.package_hash
            self._state_key = f"sigmarail/v3-state/{deployment}.json"
            if self.ObjectStore.ContainsKey(self._state_key):
                self._runtime.restore(json.loads(self.ObjectStore.Read(self._state_key)))
                self.Log(f"SigmaRail v3: restored the live state {self._state_key}")
        # Subscribe every symbol the run could hold: the captured members and others.
        tickers = sorted(
            {str(r["ticker"]) for rows in capture.members.values() for r in rows}
            | {t for rows in capture.others.values() for t in rows}
        )
        self._symbols = {}
        for ticker in tickers:
            equity = self.AddEquity(ticker, Resolution.Daily)
            equity.SetDataNormalizationMode(DataNormalizationMode.Raw)
            self._symbols[ticker] = equity.Symbol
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
        self._orders = {}
        self._invalid_orders = 0  # orders LEAN refused before giving them an id
        self._decisions = []
        self._sessions = []
        self._corporate_actions = []
        self._decided_sessions = set()
        # The session record's size so far and the sessions the run will record (#206, #208):
        # the exchange's sessions in the run's dates, which the schedule below decides.
        self._record_bytes = 0
        self._written_at = deque(maxlen=SESSION_RECORD_PROJECTION_AFTER + 1)
        self._total_sessions = _trading_sessions(self.Securities[anchor].Exchange.Hours, spec.start, spec.end)
        if len(capture.members) != self._total_sessions:
            self.Log(f"SigmaRail v3: the capture has {len(capture.members)} data dates for "
                     f"{self._total_sessions} sessions; the record size is projected over the sessions")
        # The benchmark's raw closes and corporate actions, captured with the run (ADR 0014)
        # so its total return is computed from the run's own evidence.
        self._benchmark = {"symbol": spec.benchmark, "price_basis": "raw", "closes": [], "corporate_actions": []}
        self._pending_splits = {}
        self.Schedule.On(
            self.DateRules.EveryDay(anchor),
            self.TimeRules.BeforeMarketOpen(anchor, DECISION_MINUTES_BEFORE_OPEN),
            self._decide_session_or_record_failure,
        )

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
                "session": _as_date(self.Time).isoformat(),
                "error": f"{type(exc).__name__}: {exc}",
            })
            raise

    def _ticker_of(self, symbol) -> str:
        return str(symbol.Value)

    def _order_states(self):
        return [
            OrderState(
                order_id=r["order_id"],
                symbol=r["symbol"],
                quantity=r["quantity"],
                order_type=r["order_type"],
                status=r["status"],
                submitted_for=date.fromisoformat(r["submitted_for"]),
                message=next((e["message"] for e in reversed(r["events"]) if e["message"]), ""),
            )
            # Submission order: an order LEAN refused at submission has a negative id.
            for r in self._orders.values()
        ]

    def _decide_session(self):
        session = _as_date(self.Time)
        if session in self._decided_sessions:
            # LEAN fires a scheduled event again at the next time step when its callback raised.
            # The first error stands; deciding the session twice would only mask it.
            self.Log(f"SigmaRail v3: session {session.isoformat()} was already decided; ignoring the repeat")
            return
        self._decided_sessions.add(session)
        anchor = self._anchor
        previous = _as_date(self.Securities[anchor].Exchange.Hours.GetPreviousTradingDay(self.Time))
        record = {"session": session.isoformat(), "data_through": previous.isoformat()}
        closes = self._benchmark["closes"]
        loaded = any(b.session == previous for b in self._last_bars.values()) or (
            bool(closes) and closes[-1]["session"] == previous.isoformat())
        if not loaded:
            # ADR 0015 and 0042: with no bars at all for the data date the data is not loaded;
            # skip the session and alert. A single symbol without a bar is the rules' to handle
            # (sym.price_known, acct.stale_positions); the session is decided.
            reason = f"no completed {previous.isoformat()} bar for any symbol: data not loaded"
            record.update({"skipped": True, "reason": reason})
            self._decisions.append(record)
            self.Debug(f"SigmaRail v3 alert: session {session.isoformat()} skipped, {reason}")
            self._count_record_bytes(record)
            self._check_record_size()
            return

        orders = self._order_states()
        if getattr(self, "LiveMode", False):
            # After a restart this process knows none of the orders still open at the broker;
            # the runtime needs them to tell an open order from one that ended (#224).
            known = {o.order_id for o in orders}
            for open_order in self.Transactions.GetOpenOrders():
                if int(open_order.Id) not in known:
                    orders.append(OrderState(
                        order_id=int(open_order.Id), symbol=self._ticker_of(open_order.Symbol),
                        quantity=int(open_order.Quantity), order_type="moo", status="pending",
                        submitted_for=_as_date(open_order.Time)))
        last_orders = {}
        for state in orders:
            last_orders[state.symbol] = state
        positions = {}
        for ticker, symbol in self._symbols.items():
            holding = self.Portfolio[symbol]
            positions[ticker] = Position(
                symbol=ticker, quantity=int(holding.Quantity), average_price=float(holding.AveragePrice)
            )
        context = DecisionContext(
            session=session,
            data_through=previous,
            strategy=self._package.strategy,
            params=self._package.params,
            cash=float(self.Portfolio.Cash),
            equity=float(self.Portfolio.TotalPortfolioValue),
            bars={t: b for t, b in self._last_bars.items() if b.session == previous},
            positions=positions,
            open_orders=tuple(o for o in orders if o.is_pending),
            last_orders=last_orders,
            splits=dict(self._pending_splits),
        )
        self._pending_splits = {}
        intents = list(self._decide(context))
        if getattr(self, "_state_key", None) is not None:
            # The orders this decision records as pending are in the state: after a restart,
            # their fills explain the broker's positions (ADR 0012).
            self.ObjectStore.Save(self._state_key, json.dumps(self._runtime.snapshot(), sort_keys=True))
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
        for intent in intents:
            if intent.order_type != "moo":
                raise ValueError(f"unsupported order type {intent.order_type!r}")
            symbol = self._symbols[intent.symbol]
            ticket = self.MarketOnOpenOrder(symbol, intent.quantity, False, intent.tag)
            order_id = int(ticket.OrderId)
            if order_id <= 0:
                # LEAN refused the order before giving it an id (its pre-order checks, for
                # example a security that has never had a price: SecurityPriceZero). No order
                # event follows; record the refusal under an id of its own (ADR 0042 §3).
                self._invalid_orders += 1
                order_id = -self._invalid_orders
                self._orders[order_id] = self._rejected_at_submission(order_id, intent, session, ticket)
                self._count_record_bytes(self._orders[order_id])
            else:
                if order_id not in self._orders:
                    self._orders[order_id] = self._new_order_record(order_id, intent, session)
                    self._count_record_bytes(self._orders[order_id])
                # A submission-time rejection may already have arrived as an order event.
                if _status_name(ticket.Status) == "rejected":
                    self._orders[order_id]["status"] = "rejected"
            record["order_ids"].append(order_id)
        self._decisions.append(record)
        runtime = getattr(self, "_runtime", None)
        self._count_record_bytes(record, runtime.records[-1] if runtime is not None and runtime.records else None)
        self._check_record_size()

    def _count_record_bytes(self, *items):
        self._record_bytes = getattr(self, "_record_bytes", 0) + sum(
            len(json.dumps(item, separators=(",", ":"), default=str)) for item in items if item is not None)

    def _check_record_size(self):
        """Stop the run early when its session record would be larger than SigmaRail stores (#206).

        The record grows with universe width times sessions, and it can grow faster later in the
        run as holdings build up or turnover rises (#208). Every part it writes (decisions, slot
        records, sessions, orders and their events, corporate actions, benchmark) is counted as
        it is recorded. Once enough sessions are recorded, and after every later one, the
        remaining sessions are projected at the faster of the average rate so far and the
        recent rate; the run stops with the limit stated rather than failing after LEAN finishes.
        """
        written = getattr(self, "_record_bytes", 0)
        window = getattr(self, "_written_at", None)
        if window is None:
            window = self._written_at = deque(maxlen=SESSION_RECORD_PROJECTION_AFTER + 1)
        window.append(written)
        total = getattr(self, "_total_sessions", None)
        recorded = len(self._decisions)
        if not total or recorded < SESSION_RECORD_PROJECTION_AFTER:
            return
        rate = written / recorded
        if len(window) > 1:
            rate = max(rate, (window[-1] - window[0]) / (len(window) - 1))
        projected = int(written + rate * max(total - recorded, 0))
        if projected > SESSION_RECORD_MAX_JSON_BYTES:
            raise RuntimeError(
                f"the session record is projected at {projected / 1e6:.0f} MB over {total} sessions "
                f"({written / 1e6:.1f} MB after {recorded}), above the supported "
                f"{SESSION_RECORD_MAX_JSON_BYTES / 1e6:.0f} MB; narrow the universe or shorten the period"
            )

    def _new_order_record(self, order_id, intent, session):
        return {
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
        }

    def _rejected_at_submission(self, order_id, intent, session, ticket):
        record = self._new_order_record(order_id, intent, session)
        response = ticket.SubmitRequest.Response
        code = str(response.ErrorCode)
        message = str(response.ErrorMessage or "")
        record["status"] = "rejected"
        record["events"].append(
            {
                "time": _as_datetime(self.Time).isoformat(),
                "processed_at": _as_datetime(self.Time).isoformat(),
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
        order_id = int(order_event.OrderId)
        record = self._orders.get(order_id)
        if record is None:
            order = self.Transactions.GetOrderById(order_id)
            record = {
                "order_id": order_id,
                "symbol": self._ticker_of(order_event.Symbol),
                "quantity": int(order.Quantity) if order is not None else 0,
                "order_type": "moo",
                "tag": str(order.Tag) if order is not None else "",
                "submitted_for": _as_date(self.Time).isoformat(),
                "status": "pending",
                "fill_price": None,
                "fill_quantity": 0,
                "fees": 0.0,
                "events": [],
            }
            self._orders[order_id] = record
            self._count_record_bytes(record)
        status = _status_name(order_event.Status)
        fee = float(order_event.OrderFee.Value.Amount)
        fill_quantity = int(order_event.FillQuantity)
        record["status"] = status
        record["fees"] += fee
        if fill_quantity:
            record["fill_quantity"] += fill_quantity
            record["fill_price"] = float(order_event.FillPrice)
        processed_at = _as_datetime(self.Time)
        executed_at = processed_at
        if fill_quantity and record["order_type"] == "moo":
            # LEAN fills a market-on-open order at the daily bar's open but processes the fill
            # when that bar closes (16:00). The execution time is the session's open (ADR 0015).
            hours = self.Securities[order_event.Symbol].Exchange.Hours
            executed_at = _as_datetime(hours.GetNextMarketOpen(_as_datetime(_as_date(self.Time)), False))
        record["events"].append(
            {
                "time": executed_at.isoformat(),
                "processed_at": processed_at.isoformat(),
                "status": status,
                "fill_price": float(order_event.FillPrice),
                "fill_quantity": fill_quantity,
                "fee": fee,
                "message": str(order_event.Message or ""),
            }
        )
        self._count_record_bytes(record["events"][-1])

    def OnData(self, data):
        self._record_corporate_actions(data)
        self._record_benchmark(data)
        has_bars = False
        for ticker, symbol in self._symbols.items():
            if not data.Bars.ContainsKey(symbol):
                continue
            has_bars = True
            bar = data.Bars[symbol]
            self._last_bars[ticker] = Bar(
                session=_as_date(bar.Time),
                open=float(bar.Open),
                high=float(bar.High),
                low=float(bar.Low),
                close=float(bar.Close),
                volume=float(bar.Volume),
            )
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

    def _record_corporate_actions(self, data):
        """Record splits and dividends LEAN applied before this slice reached OnData."""
        for ticker, symbol in self._symbols.items():
            holding = self.Portfolio[symbol]
            if data.Splits.ContainsKey(symbol):
                split = data.Splits[symbol]
                if split.Type == SplitType.SplitOccurred:
                    # LEAN's SplitFactor is old/new (0.5 for 2-for-1); the runtime wants new/old.
                    ratio = 1.0 / float(split.SplitFactor)
                    self._pending_splits[ticker] = self._pending_splits.get(ticker, 1.0) * ratio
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
                    self._count_record_bytes(self._corporate_actions[-1])
            if data.Dividends.ContainsKey(symbol):
                dividend = data.Dividends[symbol]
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
                self._count_record_bytes(self._corporate_actions[-1])

    def _record_session(self):
        session = _as_date(self.Time).isoformat()
        # Held symbols only (#188): every subscribed symbol for every session grew to hundreds
        # of megabytes on a wide universe and ran LEAN out of memory at the end of the run.
        positions = {}
        for ticker, symbol in self._symbols.items():
            holding = self.Portfolio[symbol]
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
                    for r in sorted(self._orders.values(), key=lambda r: r["order_id"])
                    if r["submitted_for"] == session or any(e["time"][:10] == session for e in r["events"])
                ],
            }
        )
        self._count_record_bytes(self._sessions[-1])

    def OnEndOfAlgorithm(self):
        self._write_sessions_artifact()

    def _write_sessions_artifact(self, failure=None):
        artifact = {
            "kind": ARTIFACT_KIND,
            "version": 0,
            "run_package": dict(self._package.hashes),
            "run_spec": self._package.run_spec.to_dict(),
            "decision_minutes_before_open": DECISION_MINUTES_BEFORE_OPEN,
            "decisions": self._decisions,
            "slot_records": self._runtime.records,
            "sessions": self._sessions,
            "corporate_actions": self._corporate_actions,
            "benchmark": self._benchmark,
            "orders": [r for _, r in sorted(self._orders.items())],
        }
        classification = getattr(self, "_classification", None)
        if classification is not None:
            # ADR 0047: how many Universe rows the run read without a point-in-time label.
            artifact["universe_classification"] = classification
        if failure is not None:
            # A partial artifact: the run stopped at this decision.
            artifact["failure"] = failure
        results = Path("/Results")
        output = results if results.is_dir() else _PROJECT_ROOT
        # Streamed and compact (#188): building one indented string of a wide run doubled its
        # memory at the end of the run.
        with (output / SESSIONS_ARTIFACT).open("w", encoding="utf-8") as handle:
            json.dump(artifact, handle, separators=(",", ":"), sort_keys=True)
        self.Log(f"SigmaRail v3 sessions written: {len(self._sessions)} sessions, {len(self._orders)} orders")
