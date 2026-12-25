"""What a run's open purchase lots are worth at its end (#1494).

A lot still held when the run ends is priced at the close in the run's final session record
for its symbol (``sessions[-1].positions[symbol].close`` of the ``v3_sessions`` artifact), never
at the symbol's last order. That close is the symbol's last bar the run saw, and
``close_session`` is that bar's date: a symbol with no bar on the last session keeps an older
close, which the run's own equity uses, so the lot is priced and the date is served with it.
Where no close can be used, the price, gain, return and win or loss are unknown and a served
sentence says why: never 0, never the entry price, never a win (principles 3-4).

The lots are rebuilt from the run's orders with no adjustment for splits, so a symbol's lots can
hold a different number of shares than the run did. The final record's ``quantity`` is the
check: when a symbol's lots don't add up to it, none of them is priced.
"""

from __future__ import annotations

import math
from typing import Any

#: The served reasons an open lot has no price. The words are agreed in #1494.
NO_CLOSE = "The run's last session recorded no close for this symbol."
NO_SESSION_RECORDS = "This run has no session records, so its open lots can't be priced."
SPLIT_WHILE_HELD = (
    "A split happened while this lot was held, so its entry price and the last close may not be on the same basis."
)
NO_SPLIT_RECORD = "This run has no record of splits, so its open lots can't be priced."
SHARES_NOT_MATCHED = (
    "The shares in this run's orders can't be matched to the shares it held at the end, so this lot can't be priced."
)
#: Why a lot with a last close has no gain or return.
NO_ENTRY_PRICE = "The run's orders show no entry price above $0 for this lot, so its gain and return are unknown."

#: Shares are whole; this is the order replay's own tolerance.
_SHARE_TOLERANCE = 0.0001


def _number(value: Any) -> float | None:
    """A recorded number, or ``None``: a boolean, text, NaN or infinity is not a price."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _last_session(v3_sessions: Any) -> dict[str, Any] | None:
    """The last session a version 3 run recorded, or ``None`` when it recorded none."""
    sessions = v3_sessions.get("sessions") if isinstance(v3_sessions, dict) else None
    recorded = [s for s in sessions if isinstance(s, dict) and s.get("session")] if isinstance(sessions, list) else []
    return max(recorded, key=lambda s: str(s["session"])) if recorded else None


def _split_sessions(v3_sessions: dict[str, Any]) -> dict[str, list[str]] | None:
    """The sessions on which the run recorded a split, by symbol. The record lists every split
    LEAN applied, as an empty list when there were none; ``None`` when it has no such list, so
    whether a split happened isn't known."""
    if not isinstance(v3_sessions.get("corporate_actions"), list):
        return None
    splits: dict[str, list[str]] = {}
    for action in v3_sessions["corporate_actions"]:
        if isinstance(action, dict) and action.get("type") == "split" and action.get("session"):
            splits.setdefault(str(action.get("symbol") or "").upper(), []).append(str(action["session"])[:10])
    return splits


def _lot_shares(lots: list[dict[str, Any]]) -> dict[str, float | None]:
    """The shares each symbol's lots hold together; ``None`` when a lot's quantity is no number."""
    held: dict[str, float | None] = {}
    for lot in lots:
        symbol = str(lot.get("symbol") or "").upper()
        quantity = _number(lot.get("quantity"))
        total = held.get(symbol, 0.0)
        held[symbol] = None if quantity is None or total is None else total + quantity
    return held


def price_open_lots(lots: list[dict[str, Any]], v3_sessions: Any) -> list[dict[str, Any]]:
    """Each lot's last close, gain and return, or ``None`` for all of them with the reason.

    ``lots`` are every lot the run still holds, not a filtered part: a symbol's lots are checked
    together. Each names ``symbol``, ``entry_time`` (the fill's time), ``entry_price`` and
    ``quantity``. The answer has one row per lot, in order: ``last_close``,
    ``last_close_session`` (the date of that close, when recorded), ``on_last_session`` (whether
    that date is the run's last session), ``profit_loss``, ``return_pct``, ``is_win``, ``reason``
    (why the lot has no last close) and ``gain_reason`` (why it has no gain: ``reason``, or that
    it has no entry price to compare its close with).

    The reasons, first match wins: no session records; no record of splits; no close; this lot
    spans a split; the symbol's lots don't add up to the ``quantity`` the final record holds, or
    that quantity is no number.

    A lot spans a split when a split for its symbol has a session after the lot's entry date
    and on or before the run's last session. LEAN applies a split before the open, so a lot
    bought on the split's session is already in the new shares and is priced. The end is the
    last session, not the close's date: a split after an older close leaves the quantity and
    the close on different bases.
    """
    unknown = {"last_close": None, "last_close_session": None, "on_last_session": None,
               "profit_loss": None, "return_pct": None, "is_win": None}
    last = _last_session(v3_sessions)
    if last is None:
        return [{**unknown, "reason": NO_SESSION_RECORDS, "gain_reason": NO_SESSION_RECORDS} for _ in lots]
    splits = _split_sessions(v3_sessions)
    if splits is None:
        return [{**unknown, "reason": NO_SPLIT_RECORD, "gain_reason": NO_SPLIT_RECORD} for _ in lots]
    session = str(last["session"])[:10]
    positions = {str(ticker).upper(): position for ticker, position in (last.get("positions") or {}).items()
                 if isinstance(position, dict)} if isinstance(last.get("positions"), dict) else {}
    lot_shares = _lot_shares(lots)

    priced = []
    for lot in lots:
        symbol = str(lot.get("symbol") or "").upper()
        position = positions.get(symbol) or {}
        close = _number(position.get("close"))
        if close is None or close <= 0:
            priced.append({**unknown, "reason": NO_CLOSE, "gain_reason": NO_CLOSE})
            continue
        # A lot with no recorded entry day can't be placed after a split, so any split counts.
        entry_day = str(lot.get("entry_time") or "")[:10]
        if any(entry_day < day <= session for day in splits.get(symbol, ())):
            priced.append({**unknown, "reason": SPLIT_WHILE_HELD, "gain_reason": SPLIT_WHILE_HELD})
            continue
        held, recorded = lot_shares.get(symbol), _number(position.get("quantity"))
        if held is None or recorded is None or abs(held - recorded) > _SHARE_TOLERANCE:
            priced.append({**unknown, "reason": SHARES_NOT_MATCHED, "gain_reason": SHARES_NOT_MATCHED})
            continue
        entry = _number(lot.get("entry_price"))
        quantity = _number(lot.get("quantity"))
        known = entry is not None and entry > 0 and quantity is not None
        profit = round((close - entry) * quantity, 2) if known else None
        close_session = str(position.get("close_session") or "")[:10] or None
        priced.append({
            "last_close": close,
            "last_close_session": close_session,
            "on_last_session": close_session == session if close_session else None,
            "profit_loss": profit,
            "return_pct": round((close - entry) / entry, 4) if known else None,
            "is_win": profit > 0 if profit is not None else None,
            "reason": None,
            "gain_reason": None if known else NO_ENTRY_PRICE,
        })
    return priced
