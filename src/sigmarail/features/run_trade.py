"""One trade of a version 3 run, explained from what the run recorded (ADR 0147 rules 12 and 13).

:func:`explain_trade` joins a trade's records in order: the screen and the Alpha rule behind the
signal, the Portfolio target and any limit that cut it, the orders and fills, every stop change,
and the rule that closed it. It evaluates no rule again. Three gaps stay apart: a value the run
didn't record, a value it recorded as missing, and a rule it skipped, with why.

What the records don't hold (market signals, parameter values and the screen's row for the ticker)
reads as not recorded until runs record it (#1560). An order records only its Execution rule, so its
Portfolio, Risk or Alpha rule is named only when the trace holds exactly one candidate (ADR 0084, #668).
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator, Mapping
from datetime import date
from functools import lru_cache
from typing import Any

from .backtest_report import _is_delisting_sale, v3_trades
from .session_record import SessionRecord

NOT_RECORDED = "Not recorded"
NO_VALUE = "No value"
NOT_CHECKED = "Not checked: {reason}"
NOT_CHECKED_NO_REASON = "Not checked: no reason was recorded"
ACTED_FIRST = 'the rule "{rule}" acted first and ended this slot\'s rules for the stock in that session'
#: A stopped rule the runtime still checked, for the record: its condition was true (``also_true``).
NOT_USED = "Not used: " + ACTED_FIRST + ". This rule's condition was also true."
ALREADY_FIRED = {"position": "this rule acts at most once per position, and it already had",
                 "symbol": "this rule acts at most once per stock in a run, and it already had",
                 "strategy": "this rule acts at most once in a run, and it already had"}
NO_STOP = "No stop was set."
STILL_OPEN = "The trade was still open at the end of the run."
DELISTED = "The stock was delisted, so the backtest engine sold the position."
NO_TRADE = ("This run opened no trade in {ticker} on {day}. Read the run's orders and fills to find the "
            "session of the trade's first fill.")
NO_STRATEGY_COPY = ("No copy of the strategy is stored with this run, so rules are named by their IDs. "
                    "Whether a rule read the risk switch, a market signal or a parameter can't be shown.")

SLOTS = ("universe", "alpha", "portfolio", "risk", "execution")
#: Allocation statuses that mean a limit lowered or refused what the rule asked for.
_CUT = frozenset({"capped_max_weight", "capped_room", "scaled", "clipped", "skipped"})
_TARGETS = ("exit", "target_weight", "target_quantity")
#: The reasons the runtime records on a skipped rule.
_STOPPED_BY = re.compile(r"stopped by terminal effect of rule '([^']+)'")
_ONCE = re.compile(r"once per (position|symbol|strategy): already fired")


def no_trade(ticker: str, entry_session: str, text: str = NO_TRADE) -> str:
    day = date.fromisoformat(entry_session)
    return text.format(ticker=ticker, day=f"{day.day} {day:%B %Y}")


def strategy_copy(snapshot: Any) -> dict[str, Any] | None:
    """The version 3 strategy stored with a run when it was submitted, or None."""
    is_v3 = isinstance(snapshot, dict) and snapshot.get("kind") == "sigmarail.strategy" and snapshot.get("version") == 3
    return snapshot if is_v3 else None


@lru_cache(maxsize=1)
def _titles() -> dict[str, str]:
    from sigmarail_spec.document import MARKET_FIELDS, REGIME_FIELDS, STATE_FIELDS
    from sigmarail_spec.lang.screener import screener_catalog

    return {f"{f.ns}.{f.name}": f.title
            for f in (*screener_catalog(), *STATE_FIELDS, *MARKET_FIELDS, *REGIME_FIELDS) if f.title}


def _refs(node: Any) -> Iterator[str]:
    """The fields a stored condition names, in reading order."""
    if isinstance(node, dict):
        if node.get("type") == "ref":
            yield f"{node.get('ns')}.{node.get('field')}"
            return
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            yield from _refs(child)


def _value(field: str, value: Any = None, gap: str | None = None) -> dict[str, Any]:
    return {"field": field, "title": _titles().get(field), "value": value,
            "gap": gap or (NO_VALUE if value is None else None)}


def _setup_effects(trace_rule: Mapping[str, Any], kinds: tuple[str, ...]) -> list[dict[str, Any]]:
    return [e for e in trace_rule.get("effects") or [] if isinstance(e, dict) and e.get("kind") in kinds]


def _rule_id(tag: Any) -> str | None:
    """The Execution rule in an order's tag, ``v3:<rule id>``."""
    tag = str(tag or "")
    if not tag.startswith("v3:") or tag.startswith("v3:attach_stop"):
        return None
    return tag[3:].split("#")[0] or None


def _same_price(a: float | None, b: float | None) -> bool:
    """Whether two stops are one price; a split's rescaling can move the last digit."""
    return a is b if a is None or b is None else math.isclose(a, b)


def _sees_buy(session: str, filled: str, order: Mapping[str, Any]) -> bool:
    """Whether a session's decision came after a buy's fill.

    An order works only after the decision that placed it. Under ``at_open`` it fills in that same
    session, so the next decision is the first to see it. Under ``at_close`` a day order fills
    during the next session, whose own decision, at the close, already sees it (ADR 0096).
    """
    return session > str(order.get("submitted_for") or filled) and session >= filled


def _is_protective(order: Mapping[str, Any]) -> bool:
    return order.get("order_type") == "protective_stop" or str(order.get("tag") or "").startswith("v3:attach_stop")


class _Records(Mapping[str, dict[str, Any]]):
    """Each session's slot record, read when it is asked for and kept with only one ticker's items."""

    def __init__(self, record: SessionRecord, ticker: str) -> None:
        self._record, self._ticker = record, ticker
        self._days = record.days("slot_records")
        self._read: dict[str, dict[str, Any]] = {}

    def __getitem__(self, session: str) -> dict[str, Any]:
        if session not in self._read:
            found = self._record.part(("slot_records",), (session,)).get("slot_records")
            if not found:
                raise KeyError(session)
            self._read[session] = {
                key: [i for i in value if isinstance(i, dict) and i.get("symbol") == self._ticker]
                if isinstance(value, list) else value for key, value in found[-1].items()}
        return self._read[session]

    def __iter__(self) -> Iterator[str]:
        return iter(self._days)

    def __len__(self) -> int:
        return len(self._days)


class _Run:
    """The run's record, indexed for one ticker, and the strategy copy stored with it."""

    def __init__(self, record: Mapping[str, Any], records: Mapping[str, dict[str, Any]], ticker: str,
                 doc: Mapping[str, Any] | None) -> None:
        self.ticker = ticker
        self.records = records
        self.splits = {str(a.get("session")) for a in record.get("corporate_actions") or []
                       if isinstance(a, dict) and a.get("type") == "split" and a.get("symbol") == ticker}
        from sigmarail_spec.document import inline_defs

        # Conditions as the runtime read them, each definition replaced by its expression.
        doc = inline_defs({k: v for k, v in doc.items() if k != "defs"}, doc.get("defs") or {}) if doc else None
        self.regime = doc.get("regime") if doc else None
        self.rules: dict[str, dict[str, dict[str, Any]]] = {slot: {} for slot in SLOTS}
        for slot in SLOTS if doc else ():
            rules = (doc.get(slot) or {}).get("rules") or []
            self.rules[slot] = {str(r["id"]): r for r in rules if isinstance(r, dict) and r.get("id")}

    def _mine(self, session: str, key: str) -> list[dict[str, Any]]:
        items = (self.records.get(session) or {}).get(key)
        return [i for i in items if isinstance(i, dict) and i.get("symbol") == self.ticker] \
            if isinstance(items, list) else []

    def trace(self, session: str, slot: str) -> list[dict[str, Any]]:
        """The ticker's rules in one slot, as the run traced them."""
        return [r for t in self._mine(session, slot) for r in t.get("rules") or [] if isinstance(r, dict)]

    def named(self, slot: str | None, rule_id: str) -> dict[str, Any]:
        label = str((self.rules.get(slot or "", {}).get(rule_id) or {}).get("label") or "").strip()
        return {"slot": slot, "id": rule_id, "label": label or rule_id}

    def explain(self, slot: str, session: str, rule: Mapping[str, Any]) -> dict[str, Any]:
        """One traced rule: its label, its result and each value its condition read."""
        out = self.named(slot, str(rule.get("id") or "")) | {
            "status": rule.get("status"), "gap": None, "effects": rule.get("effects") or [],
            "dropped": rule.get("dropped") or [], "values": []}
        if rule.get("status") == "skipped":
            return out | {"gap": self._skipped(slot, session, out["id"], str(rule.get("skipped") or "").strip())}
        read = rule.get("read") if isinstance(rule.get("read"), dict) else {}
        authored = self.rules[slot].get(out["id"])
        fields = list(dict.fromkeys([*(_refs(authored.get("when")) if authored else ()), *read]))
        out["values"] = [_value(f, read[f]) if f in read else self._joined(f, session, rule) for f in fields]
        if not fields and authored is None:
            out["gap"] = NOT_RECORDED
        return out

    def _skipped(self, slot: str, session: str, rule_id: str, reason: str) -> str:
        """Why a rule was skipped, from the reason the run recorded."""
        if not reason:
            return NOT_CHECKED_NO_REASON
        if stopped := _STOPPED_BY.fullmatch(reason):
            first = self.named(slot, stopped[1])["label"]
            if any(rule_id in (t.get("also_true") or []) for t in self._mine(session, slot)):
                return NOT_USED.format(rule=first)
            return NOT_CHECKED.format(reason=ACTED_FIRST.format(rule=first))
        once = _ONCE.fullmatch(reason)
        return NOT_CHECKED.format(reason=ALREADY_FIRED[once[1]] if once else reason)

    def _joined(self, field: str, session: str, rule: Mapping[str, Any]) -> dict[str, Any]:
        """A value the run doesn't keep beside the rule: the risk switch, a market signal or a parameter."""
        ns, _, name = field.partition(".")
        regime = (self.records.get(session) or {}).get("regime")
        regime = regime if isinstance(regime, dict) else {}
        if ns == "regime" and name in regime:
            return _value(field, regime[name])
        # A session with no market row read every market signal as missing.
        if field in (rule.get("unknown") or []) or (ns == "mkt" and regime.get("market_row") is False):
            return _value(field)
        return _value(field, gap=NOT_RECORDED)

    def explained(self, slot: str, session: str) -> list[dict[str, Any]]:
        return [self.explain(slot, session, r) for r in self.trace(session, slot)]

    def risk_switch(self, session: str) -> dict[str, Any] | None:
        """The risk switch a session's rules saw, and the market signals behind its score."""
        record = (self.records.get(session) or {}).get("regime")
        if not isinstance(record, dict):
            return None
        weights = self.regime.get("weights") if isinstance(self.regime, dict) else None
        signals = [self._joined(f"mkt.{name}", session, {}) for name in weights] if isinstance(weights, dict) else None
        return {"on": record.get("on"), "score": record.get("score"),
                "gap": NO_VALUE if record.get("score") is None else None,
                "signals": signals, "signals_gap": NOT_RECORDED if signals is None else None}

    def matched(self, session: str, slot: str, kinds: tuple[str, ...]) -> list[dict[str, Any]]:
        """The ticker's rules in one slot that matched with one of these effects."""
        return [r for r in self.trace(session, slot) if r.get("status") == "matched" and _setup_effects(r, kinds)]

    def deciders(self, order: Mapping[str, Any]) -> list[tuple[str, dict[str, Any]]]:
        """The Portfolio and Risk rules traced as setting or cutting the order's target.

        The order doesn't record which one it carried out, so only a single rule is an answer
        (ADR 0084). A full Portfolio exit is alone: Risk has nothing left to cut.
        """
        session = str(order.get("submitted_for") or "")
        targets = self.matched(session, "portfolio", _TARGETS)
        full = len(targets) == 1 and any(e["kind"] == "exit" or e.get("weight", e.get("quantity")) == 0
                                         for e in _setup_effects(targets[0], _TARGETS))
        cuts = [] if full else self.matched(session, "risk", ("exit_fraction",))
        return [("portfolio", r) for r in targets] + [("risk", r) for r in cuts]

    def intent(self, order: Mapping[str, Any]) -> dict[str, Any]:
        """What the deciding session asked of the order: its target weight or share count."""
        found = next((i for i in self._mine(str(order.get("submitted_for") or ""), "orders")
                      if i.get("tag") == order.get("tag")), {})
        reason = found.get("reason")
        return reason if isinstance(reason, dict) else {}

    # -- the five steps --------------------------------------------------------------------

    def screen(self, session: str) -> dict[str, Any]:
        trace = next(iter(self._mine(session, "universe")), {})
        return {"step": "screen", "session": session, "row": None, "row_gap": NOT_RECORDED,
                "included": trace.get("included"), "rules": self.explained("universe", session)}

    def signal(self, session: str | None, setup: Any, source: str) -> dict[str, Any]:
        rules = self.explained("alpha", session) if session else []
        insights = self.matched(session, "alpha", ("insight",)) if session else []
        rule_id = insights[0].get("id") if len(insights) == 1 else None
        return {"step": "alpha", "session": session, "setup": setup, "setup_source": source,
                "rule": next((r for r in rules if r["id"] == rule_id), None),
                "gap": None if rule_id else NOT_RECORDED, "rules": rules,
                "risk_switch": self.risk_switch(session) if session else None}

    def target(self, order: Mapping[str, Any]) -> dict[str, Any]:
        session = str(order.get("submitted_for") or "")
        record, reason = self.records.get(session) or {}, self.intent(order)
        allocation = record.get("allocation") if isinstance(record.get("allocation"), dict) else {}
        decisions = [d for d in allocation.get("decisions") or []
                     if isinstance(d, dict) and d.get("symbol") == self.ticker]
        kinds = ("target_weight", "target_quantity")
        asked = [e for r in self.matched(session, "portfolio", kinds) for e in _setup_effects(r, kinds)]
        request = asked[0] if len(asked) == 1 else {}
        limited_by = [d for d in decisions if d.get("status") in _CUT or d.get("requested_quantity") is not None
                      or (d.get("requested") is not None and d["requested"] > d.get("weight", 0.0))]
        # "Nothing cut it" needs both what was asked and the allocation's decision on it.
        known = bool(limited_by or (asked and decisions))
        weight, shares = reason.get("target_weight"), reason.get("target_quantity")
        return {"step": "portfolio", "session": session,
                "requested_weight": request.get("weight"), "requested_quantity": request.get("quantity"),
                "requested_gap": None if request else NOT_RECORDED,
                "target_weight": weight, "target_quantity": shares,
                "gap": NOT_RECORDED if weight is None and shares is None else None,
                "limited_by": limited_by if known else None, "limited_by_gap": None if known else NOT_RECORDED,
                "decisions": decisions, "limits": allocation.get("limits"),
                "rules": self.explained("portfolio", session), "risk_switch": self.risk_switch(session)}

    def orders(self, trade: Mapping[str, Any]) -> dict[str, Any]:
        grouped: dict[Any, tuple[dict[str, Any], list[dict[str, Any]]]] = {}
        for fill in trade["fills"]:
            grouped.setdefault(id(fill["order"]), (fill["order"], []))[1].append(fill["event"])
        rows = []
        for order, events in grouped.values():
            session, rule_id = str(order.get("submitted_for") or ""), _rule_id(order.get("tag"))
            traced = next((r for r in self.trace(session, "execution") if r.get("id") == rule_id), None)
            # The engine's own sale and a resting stop carry out no target.
            by_target = not _is_protective(order) and not any(_is_delisting_sale(order, e) for e in events)
            decided = [self.named(slot, str(r.get("id"))) for slot, r in self.deciders(order)] if by_target else []
            reason = self.intent(order)
            fills = [_fill(order, e) for e in events]
            costs = [f["slippage"] for f in fills]
            rows.append({
                "order_id": order.get("order_id"), "session": order.get("submitted_for"),
                "order_type": order.get("order_type"), "status": order.get("status"),
                "quantity": order.get("quantity"), "limit": order.get("limit"), "stop": order.get("stop"),
                "fill_quantity": sum(f["quantity"] for f in fills), "fill_price": order.get("fill_price"),
                "slippage": None if None in costs else sum(costs),
                "slippage_gap": NOT_RECORDED if None in costs else None,
                "assumed_fill": bool(order.get("assumed_fill")),
                "target_weight": reason.get("target_weight"), "target_quantity": reason.get("target_quantity"),
                "decided_by": decided[0] if len(decided) == 1 else None,
                "decided_by_gap": NOT_RECORDED if by_target and len(decided) != 1 else None, "traced_rules": decided,
                "rule": self.explain("execution", session, traced) if traced
                else self.named("execution", rule_id) if rule_id else None,
                "fills": fills})
        return {"step": "orders", "orders": rows}

    def stops(self, trade: Mapping[str, Any], following: Mapping[str, Any] | None) -> dict[str, Any]:
        """Each change of the stop in force: a buy's attached stop at its fill, and the stop after each decision.

        ``following`` is the ticker's next trade: a decision that sees its opening buy records its stop, not this one's.
        """
        entry, end = trade["entry_time"][:10], trade["exit_time"][:10] if trade["exit_time"] else None
        buys: dict[int, tuple[str, dict[str, Any]]] = {}  # each buy with its first fill's session
        for fill in trade["fills"]:
            if fill["event"]["fill_quantity"] > 0:
                buys.setdefault(id(fill["order"]), (str(fill["event"]["time"])[:10], fill["order"]))
        opening = next(iter(buys.values()))
        attached = [b for b in buys.values() if b[1].get("attach_stop") is not None]
        order_rules = {_rule_id(order.get("tag")) for _, order in buys.values()}
        changes: list[dict[str, Any]] = []
        price = rule = None

        def change(session: str, to: float | None, by_id: str | None, by: dict[str, Any] | None, split: bool) -> None:
            nonlocal price, rule
            price, rule = to, by_id
            changes.append({"session": session, "stop": to, "rule": by, "split": split})

        def fills_before(session: str | None) -> None:
            """Apply the attached stops of the buys filled before a decision, which sees their fills."""
            while attached and (session is None or _sees_buy(session, *attached[0])):
                filled, order = attached.pop(0)
                by_id = _rule_id(order.get("tag"))
                if not (_same_price(order["attach_stop"], price) and by_id == rule):
                    by = self.named("execution", by_id) if by_id else None
                    change(filled, order["attach_stop"], by_id, by, False)

        reopening = following["fills"][0]["order"] if following else None
        # A record with no decisions says nothing of stops.
        recorded, before = bool(self.records), entry
        for session in sorted(s for s in self.records if _sees_buy(s, *opening) and (end is None or s <= end)):
            if reopening and _sees_buy(session, following["entry_time"][:10], reopening):
                break
            fills_before(session)
            record = self.records[session]
            if record.get("skipped") is not None:
                continue
            if not isinstance(record.get("stops"), list):
                recorded = False
                continue
            mine = self._mine(session, "stops")
            if mine and not (_same_price(mine[-1].get("stop"), price) and mine[-1].get("rule") == rule):
                by_id = mine[-1].get("rule")
                change(session, mine[-1].get("stop"), by_id, self._stop_rule(session, by_id, changes, order_rules),
                       any(before < s <= session for s in self.splits))
            before = session
        fills_before(None)
        closing = trade["fills"][-1]["order"]
        if end is not None and _is_protective(closing) and _closing_change(closing, changes) is None:
            recorded = False  # a stop closed the trade, and no record says what set it
        return {"step": "stops", "changes": changes, "gap": None if recorded else NOT_RECORDED,
                "text": NO_STOP if recorded and not changes else None}

    def _stop_rule(self, session: str, rule_id: str | None, changes: list[dict[str, Any]],
                   order_rules: set[str | None]) -> dict[str, Any] | None:
        """The recorded rule of the stop in force, in the slot that set it."""
        if not rule_id:
            return None
        traced = next((r for r in self.matched(session, "risk", ("set_stop",)) if r.get("id") == rule_id), None)
        if traced:
            return self.explain("risk", session, traced)
        slot = next((c["rule"]["slot"] for c in reversed(changes) if c["rule"] and c["rule"]["id"] == rule_id),
                    "execution" if rule_id in order_rules else None)
        return self.named(slot, rule_id)

    def close(self, trade: Mapping[str, Any], changes: list[dict[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {"step": "close", "session": None, "decided_on": None, "how": None, "stop": None,
                               "rule": None, "rules": [], "risk_switch": None, "gap": None, "text": None}
        if trade["exit_time"] is None:
            return out | {"how": "open", "text": STILL_OPEN}
        order, event = trade["fills"][-1]["order"], trade["fills"][-1]["event"]
        out |= {"session": trade["exit_time"][:10], "decided_on": order.get("submitted_for")}
        if _is_delisting_sale(order, event):
            return out | {"how": "delisted", "decided_on": None, "text": DELISTED}
        if _is_protective(order):
            rule = (_closing_change(order, changes) or {}).get("rule")
            return out | {"how": "stop", "stop": order.get("stop"), "rule": rule,
                          "gap": None if rule else NOT_RECORDED}
        decided = self.deciders(order)
        if not decided:
            return out | {"gap": NOT_RECORDED}
        session = str(order.get("submitted_for"))
        out |= {"how": "rule", "risk_switch": self.risk_switch(session)}
        if len(decided) > 1:
            return out | {"gap": NOT_RECORDED, "rules": [self.explain(slot, session, r) for slot, r in decided]}
        slot, rule = decided[0]
        return out | {"rule": self.explain(slot, session, rule), "rules": self.explained(slot, session)}


def _closing_change(order: Mapping[str, Any], changes: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The latest stop change at the price of the protective order that sold."""
    return next((c for c in reversed(changes)
                 if c["stop"] is not None and _same_price(c["stop"], order.get("stop"))), None)


def _fill(order: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
    costs = event.get("costs") if isinstance(event.get("costs"), dict) else {}
    slippage, bps = costs.get("slippage"), costs.get("slippage_bps")
    if not costs and _is_delisting_sale(order, event):
        slippage = bps = 0.0  # the engine's own sale is made outside the fill model, at no cost
    return {"time": event.get("time"), "quantity": event.get("fill_quantity"), "price": event.get("fill_price"),
            "fee": event.get("fee"), "slippage": slippage, "slippage_bps": bps,
            "slippage_gap": NOT_RECORDED if slippage is None or bps is None else None}


def explain_trade(kept: SessionRecord, ticker: str, entry_session: str,
                  doc: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The trade in ``ticker`` whose first fill was on ``entry_session``, or None if there is none.

    ``doc`` is the strategy copy stored with the run; without it rules are named by their IDs.
    """
    record, insights = kept.part(("orders",)), kept.insights(ticker)
    # In the order they opened. Only this ticker's trades are used, so only its insights are needed.
    in_ticker = [t for t in v3_trades(record, {ticker: insights}) if t["symbol"] == ticker]
    trades = [t for t in in_ticker if t["entry_time"][:10] == entry_session]
    if not trades:
        return None
    trade = trades[0]
    run = _Run(record, _Records(kept, ticker), ticker, doc)
    opening = trade["fills"][0]["order"]
    decided_on = str(opening.get("submitted_for") or entry_session)
    setup, source = trade["entry_setup"], trade["setup_source"]
    # A new insight replaces the live one, so the entry acted on the latest, if its setup is the order's.
    latest = next((i for i in reversed(insights) if i[0] <= decided_on), None)
    if latest and opening.get("setup") is not None and (latest[2] or latest[1]) != opening["setup"]:
        latest = None
    signal_session = latest[0] if latest else None
    if latest and source != "order" and len(run.matched(latest[0], "alpha", ("insight",))) > 1:
        setup, source = None, "not_recorded"  # several rules gave an insight; the record doesn't say whose stood
    stops = run.stops(trade, next(iter(in_ticker[in_ticker.index(trade) + 1:]), None))
    return {
        "trade": {"ticker": ticker, "entry_session": entry_session,
                  "exit_session": trade["exit_time"][:10] if trade["exit_time"] else None,
                  "open": trade["exit_time"] is None, "setup": setup,
                  # The first opened is shown, so 1 of the count.
                  "trades_opened_in_session": len(trades), "trade_shown": 1, "strategy_copy": doc is not None,
                  "note": None if doc is not None else NO_STRATEGY_COPY},
        "rows": [run.screen(signal_session or decided_on), run.signal(signal_session, setup, source),
                 run.target(opening), run.orders(trade), stops, run.close(trade, stops["changes"])],
    }
