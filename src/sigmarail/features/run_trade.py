"""One trade of a version 3 run, explained from what the run recorded (ADR 0147 rules 12 and 13).

:func:`explain_trade` joins a trade's records in order: the screen and the Alpha rule behind the
signal, the Portfolio target and any limit that cut it, the orders and fills, every stop change,
and the rule that closed it. It evaluates no rule again. Three gaps stay apart: a value the run
didn't record, a value it recorded as missing, and a rule it skipped, with why.

What the records don't hold (market signals, parameter values and the screen's row for the ticker)
reads as not recorded until runs record it (#1560).
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from datetime import date
from functools import lru_cache
from typing import Any

from .backtest_report import _is_delisting_sale, _v3_alpha_insight_rules, v3_trades

NOT_RECORDED = "Not recorded"
NO_VALUE = "No value"
NOT_CHECKED = "Not checked: {reason}"
NOT_CHECKED_NO_REASON = "Not checked: no reason was recorded"
NO_STOP = "No stop was set."
STILL_OPEN = "Still open at the end of the run."
DELISTED = "The stock was delisted, so the backtest engine sold the position."
NO_TRADE = ("This run opened no trade in {ticker} on {day}. Read the run's trades to find the session of its "
            "first fill.")
NO_STRATEGY_COPY = ("No copy of the strategy is stored with this run, so rules are named by their IDs, and "
                    "market signals and parameters they read can't be listed.")

SLOTS = ("universe", "alpha", "portfolio", "risk", "execution")
#: Allocation statuses that mean a limit lowered or refused what the rule asked for.
_CUT = frozenset({"capped_max_weight", "capped_room", "scaled", "clipped", "skipped"})


def no_trade(ticker: str, entry_session: str) -> str:
    day = date.fromisoformat(entry_session)
    return NO_TRADE.format(ticker=ticker, day=f"{day.day} {day:%B %Y}")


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


def _is_protective(order: Mapping[str, Any]) -> bool:
    return order.get("order_type") == "protective_stop" or str(order.get("tag") or "").startswith("v3:attach_stop")


class _Run:
    """The run's record, indexed for one ticker, and the strategy copy stored with it."""

    def __init__(self, record: Mapping[str, Any], ticker: str, doc: Mapping[str, Any] | None) -> None:
        self.ticker = ticker
        self.records = {str(r["session"]): r for r in record.get("slot_records") or []
                        if isinstance(r, dict) and r.get("session")}
        self.splits = {str(a.get("session")) for a in record.get("corporate_actions") or []
                       if isinstance(a, dict) and a.get("type") == "split" and a.get("symbol") == ticker}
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
            reason = str(rule.get("skipped") or "").strip()
            out["gap"] = NOT_CHECKED.format(reason=reason) if reason else NOT_CHECKED_NO_REASON
            return out
        read = rule.get("read") if isinstance(rule.get("read"), dict) else {}
        authored = self.rules[slot].get(out["id"])
        fields = list(dict.fromkeys([*(_refs(authored.get("when")) if authored else ()), *read]))
        out["values"] = [_value(f, read[f]) if f in read else self._joined(f, session, rule) for f in fields]
        if not fields and authored is None:
            out["gap"] = NOT_RECORDED
        return out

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

    def decided_by(self, order: Mapping[str, Any]) -> tuple[str, dict[str, Any]] | None:
        """The Portfolio or Risk rule whose target the order carried out, as traced."""
        session = str(order.get("submitted_for") or "")
        targets = [r for r in self.trace(session, "portfolio") if r.get("status") == "matched"
                   and _setup_effects(r, ("exit", "target_weight", "target_quantity"))]
        cuts = [r for r in self.trace(session, "risk") if r.get("status") == "matched"
                and _setup_effects(r, ("exit_fraction",))]
        full = [r for r in targets for e in _setup_effects(r, ("exit", "target_weight", "target_quantity"))
                if e["kind"] == "exit" or e.get("weight", e.get("quantity")) == 0]
        if full:
            return "portfolio", full[0]
        if cuts and int(order.get("quantity") or 0) < 0:
            return "risk", cuts[-1]
        return ("portfolio", targets[0]) if targets else None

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

    def signal(self, session: str | None, rule_id: str | None, setup: Any, source: str) -> dict[str, Any]:
        rules = self.explained("alpha", session) if session else []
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
        asked = [e for r in self.trace(session, "portfolio") if r.get("status") == "matched"
                 for e in _setup_effects(r, ("target_weight", "target_quantity"))]
        weight, shares = reason.get("target_weight"), reason.get("target_quantity")
        return {"step": "portfolio", "session": session,
                "requested_weight": asked[0].get("weight") if asked else None,
                "requested_quantity": asked[0].get("quantity") if asked else None,
                "target_weight": weight, "target_quantity": shares,
                "gap": NOT_RECORDED if weight is None and shares is None else None,
                "limited_by": [d for d in decisions if d.get("status") in _CUT
                               or d.get("requested_quantity") is not None
                               or (d.get("requested") is not None and d["requested"] > d.get("weight", 0.0))],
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
            decided = None if _is_protective(order) else self.decided_by(order)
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
                "decided_by": self.named(decided[0], str(decided[1].get("id"))) if decided else None,
                "rule": self.explain("execution", session, traced) if traced
                else self.named("execution", rule_id) if rule_id else None,
                "fills": fills})
        return {"step": "orders", "orders": rows}

    def stops(self, trade: Mapping[str, Any]) -> dict[str, Any]:
        """Each change of the stop in force, from the opening order's attached stop to the last exit."""
        opening = trade["fills"][0]["order"]
        opened, entry = str(opening.get("submitted_for") or ""), trade["entry_time"][:10]
        end = trade["exit_time"][:10] if trade["exit_time"] else None
        entry_rule = _rule_id(opening.get("tag"))
        changes: list[dict[str, Any]] = []
        price = rule = None
        if opening.get("attach_stop") is not None:
            price, rule = opening["attach_stop"], entry_rule
            changes.append({"session": entry, "stop": price, "split": False,
                            "rule": self.named("execution", rule) if rule else None})
        recorded, before = True, opened
        for session in sorted(s for s in self.records if s > opened and (end is None or s <= end)):
            record = self.records[session]
            if record.get("skipped") is not None:
                continue
            if not isinstance(record.get("stops"), list):
                recorded = False
                continue
            mine = self._mine(session, "stops")
            if mine and (mine[-1].get("stop"), mine[-1].get("rule")) != (price, rule):
                price, rule = mine[-1].get("stop"), mine[-1].get("rule")
                traced = next((r for r in self.trace(session, "risk") if r.get("id") == rule
                               and r.get("status") == "matched" and _setup_effects(r, ("set_stop",))), None)
                if traced:
                    by = self.explain("risk", session, traced)
                else:
                    slot = next((c["rule"]["slot"] for c in reversed(changes)
                                 if c["rule"] and c["rule"]["id"] == rule),
                                "execution" if rule is not None and rule == entry_rule else None)
                    by = self.named(slot, str(rule)) if rule else None
                changes.append({"session": session, "stop": price, "rule": by,
                                "split": any(before < s <= session for s in self.splits)})
            before = session
        return {"step": "stops", "changes": changes, "gap": None if recorded else NOT_RECORDED,
                "text": NO_STOP if recorded and not changes else None}

    def close(self, trade: Mapping[str, Any], changes: list[dict[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {"step": "close", "session": None, "decided_on": None, "how": None, "rule": None,
                               "rules": [], "risk_switch": None, "gap": None, "text": None}
        if trade["exit_time"] is None:
            return out | {"how": "open", "text": STILL_OPEN}
        order, event = trade["fills"][-1]["order"], trade["fills"][-1]["event"]
        out |= {"session": trade["exit_time"][:10], "decided_on": order.get("submitted_for")}
        if _is_delisting_sale(order, event):
            return out | {"how": "delisted", "decided_on": None, "text": DELISTED}
        if _is_protective(order):
            rule = changes[-1]["rule"] if changes else None
            return out | {"how": "stop", "rule": rule, "gap": None if rule else NOT_RECORDED}
        decided = self.decided_by(order)
        if decided is None:
            return out | {"gap": NOT_RECORDED}
        slot, rule = decided
        session = str(order.get("submitted_for"))
        return out | {"how": "rule", "rule": self.explain(slot, session, rule),
                      "rules": self.explained(slot, session), "risk_switch": self.risk_switch(session)}


def _fill(order: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
    costs = event.get("costs") if isinstance(event.get("costs"), dict) else {}
    slippage, bps = costs.get("slippage"), costs.get("slippage_bps")
    if not costs and _is_delisting_sale(order, event):
        slippage = bps = 0.0  # the engine's own sale is made outside the fill model, at no cost
    return {"time": event.get("time"), "quantity": event.get("fill_quantity"), "price": event.get("fill_price"),
            "fee": event.get("fee"), "slippage": slippage, "slippage_bps": bps,
            "slippage_gap": NOT_RECORDED if slippage is None or bps is None else None}


def explain_trade(record: Mapping[str, Any], ticker: str, entry_session: str,
                  doc: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The trade in ``ticker`` whose first fill was on ``entry_session``, or None if there is none.

    ``doc`` is the strategy copy stored with the run; without it rules are named by their IDs.
    """
    trades = [t for t in v3_trades(record) if t["symbol"] == ticker and t["entry_time"][:10] == entry_session]
    if not trades:
        return None
    trade = trades[0]
    run = _Run(record, ticker, doc)
    opening = trade["fills"][0]["order"]
    decided_on = str(opening.get("submitted_for") or entry_session)
    insights = _v3_alpha_insight_rules(dict(record)).get(ticker)
    setup, source = trade["entry_setup"], trade["setup_source"]
    # A new insight replaces the live one, so the entry acted on the latest, if its setup is the order's.
    latest = next((i for i in reversed(insights or []) if i[0] <= decided_on), None)
    if latest and opening.get("setup") is not None and (latest[2] or latest[1]) != opening["setup"]:
        latest = None
    signal_session, rule_id = (latest[0], latest[1]) if latest else (None, None)
    stops = run.stops(trade)
    return {
        "trade": {"ticker": ticker, "entry_session": entry_session,
                  "exit_session": trade["exit_time"][:10] if trade["exit_time"] else None,
                  "open": trade["exit_time"] is None, "setup": setup,
                  "trades_opened_in_session": len(trades), "strategy_copy": doc is not None,
                  "note": None if doc is not None else NO_STRATEGY_COPY},
        "rows": [run.screen(signal_session or decided_on), run.signal(signal_session, rule_id, setup, source),
                 run.target(opening), run.orders(trade), stops, run.close(trade, stops["changes"])],
    }
