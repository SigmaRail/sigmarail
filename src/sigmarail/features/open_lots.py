"""What a run's open purchase lots are worth at its end (#1494).

A lot still held when the run ends is priced at the close in the run's final session record
for its symbol (``sessions[-1].positions[symbol].close`` of the ``v3_sessions`` artifact), never
at the symbol's last order. That close is the symbol's last bar the run saw, and
``close_session`` is that bar's date: a symbol with no bar on the last session keeps an older
close, which the run's own equity uses, so the lot is priced and the date is served with it.
Where no close can be used, the price, gain, return and win or loss are unknown and a served
sentence says why: never 0, never the entry price, never a win (principles 3-4).

The lots are rebuilt from the run's orders. ``recorded_splits`` is the one reading of the splits
the run recorded (#1499): the rebuild restates each held lot's shares and entry price with it,
and Studio's trade chart puts a symbol's fills on one share basis with it. A lot held through a
split is priced in the shares it is now, when the close is in those shares too. The final
record's ``quantity`` is the check: when a symbol's lots don't add up to it, none is priced.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

#: The served reasons an open lot has no price. The words are agreed in #1494 and #1499.
NO_CLOSE = "The run's last session recorded no close for this symbol."
NO_SESSION_RECORDS = "This run has no session records, so its open lots can't be priced."
NO_SPLIT_RECORD = "This run has no record of splits, so its open lots can't be priced."
SHARES_NOT_MATCHED = (
    "The shares in this run's orders can't be matched to the shares it recorded holding, so this lot can't be priced."
)


def close_before_split(symbol: str, session: str) -> str:
    """The served reason a lot has no price when its symbol's last close is older than a split:
    the close is in the old shares and the count in the new ones."""
    try:
        day = date.fromisoformat(session)
        written = f"{day.day} {day:%b %Y}"
    except ValueError:
        written = session
    return f"The run's last close for {symbol} is from before its split on {written}, so this lot can't be priced."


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


def recorded_splits(v3_sessions: Any) -> dict[str, list[dict[str, Any]]] | None:
    """The splits the run recorded, by symbol, oldest first: each its ``session``, its
    ``split_factor``, the ``quantity_after`` and ``reference_price`` recorded with it, and the
    ``distribution`` of a cash dividend the run recorded for the symbol on that session. The
    record lists every split LEAN applied, as an empty list when there were none; ``None`` when
    it has no such list, so whether a split happened isn't known.

    ``split_factor`` is LEAN's: one share's price after the split over its price before, so a
    2-for-1 is 0.5 and a 1-for-10 reverse split is 10. One share held before the split is
    ``1 / split_factor`` shares after it. LEAN applies a split before the open of its session,
    so a fill on that session is already in the new shares. A factor that is no number above 0
    is ``None``: that split's size isn't known.

    ``quantity_after`` is the whole shares the run held of the symbol once LEAN had applied the
    split: LEAN rounds the holding, not each lot, down to whole shares and pays the part share
    in cash. ``reference_price`` is the price of one share before the split, so one share after
    it is ``reference_price * split_factor``. Either is ``None`` when it wasn't recorded as a
    number (and the price, as one above 0). ``distribution`` is ``None`` when the run recorded
    no dividend for the symbol on the split's session (``part_share_price`` uses it).
    """
    if not isinstance(v3_sessions, dict) or not isinstance(v3_sessions.get("corporate_actions"), list):
        return None
    splits: dict[str, list[dict[str, Any]]] = {}
    dividends: dict[tuple[str, str], float] = {}
    for action in v3_sessions["corporate_actions"]:
        if isinstance(action, dict) and action.get("type") == "dividend" and action.get("session"):
            paid = _number(action.get("distribution"))
            if paid is not None:
                key = (str(action.get("symbol") or "").upper(), str(action["session"])[:10])
                dividends[key] = dividends.get(key, 0.0) + paid
    for action in v3_sessions["corporate_actions"]:
        if isinstance(action, dict) and action.get("type") == "split" and action.get("session"):
            factor = _number(action.get("split_factor"))
            price = _number(action.get("reference_price"))
            symbol, session = str(action.get("symbol") or "").upper(), str(action["session"])[:10]
            splits.setdefault(symbol, []).append({
                "session": session,
                "split_factor": factor if factor and factor > 0 else None,
                "quantity_after": _number(action.get("quantity_after")),
                "reference_price": price if price and price > 0 else None,
                "distribution": dividends.get((symbol, session)),
            })
    for rows in splits.values():
        rows.sort(key=lambda row: row["session"])
    return splits


def part_share_at_split(restated: float, quantity_after: float | None) -> float | None:
    """The part of a share a split left over: the shares the fills make of the holding once
    restated, less the whole shares the run recorded holding after the split. 0 when they are
    the same count.

    ``None`` when the two disagree, so the holding isn't known from the fills: the record names
    no count, holds more than the fills make, or holds more than one share fewer. The part can
    be a whole share: LEAN rounds with its own arithmetic, and until 2026-12-08 a factor with no
    exact decimal form made a whole count fall just short (3 shares at 38-for-1 were 113, not
    114, and 0.99999 of a share was paid in cash). So the recorded count is the holding and no
    rounding is done here.
    """
    if quantity_after is None:
        return None
    part = restated - quantity_after
    if part < -_SHARE_TOLERANCE or part > 1 + _SHARE_TOLERANCE:
        return None
    return part if part > _SHARE_TOLERANCE else 0.0


def part_share_price(split: dict[str, Any]) -> float | None:
    """What LEAN paid for one share of the part share a split left: the last close before the
    split, less a cash dividend with the same ex-date, in the new shares, never below 0.
    ``None`` when the split's reference price or factor wasn't recorded."""
    price, factor = split.get("reference_price"), split.get("split_factor")
    if price is None or factor is None:
        return None
    return max(0.0, price - (split.get("distribution") or 0.0)) * factor


def _lot_shares(lots: list[dict[str, Any]]) -> dict[str, float | None]:
    """The shares each symbol's lots are now, together; ``None`` when a lot's count is no number."""
    held: dict[str, float | None] = {}
    for lot in lots:
        symbol = str(lot.get("symbol") or "").upper()
        quantity = _number(lot["shares"] if "shares" in lot else lot.get("quantity"))
        total = held.get(symbol, 0.0)
        held[symbol] = None if quantity is None or total is None else total + quantity
    return held


def price_open_lots(lots: list[dict[str, Any]], v3_sessions: Any) -> list[dict[str, Any]]:
    """Each lot's last close, gain and return, or ``None`` for all of them with the reason.

    ``lots`` are every lot the run still holds, not a filtered part: a symbol's lots are checked
    together. Each names ``symbol``, ``entry_time`` (the fill's time), and ``entry_price`` and
    ``quantity`` in the shares the lot is now, after the splits since its entry. It may name
    ``shares``: ``quantity`` again, or ``None`` when the symbol's holding isn't known from the
    fills, and ``entry_price`` and ``quantity`` are then as traded. The answer has one row per
    lot, in order: ``last_close``,
    ``last_close_session`` (the date of that close, when recorded), ``on_last_session`` (whether
    that date is the run's last session), ``profit_loss``, ``return_pct``, ``is_win``, ``reason``
    (why the lot has no last close) and ``gain_reason`` (why it has no gain: ``reason``, or that
    it has no entry price to compare its close with).

    The reasons, first match wins: no session records; no record of splits; no close; the close
    is older than a split of the symbol (``close_before_split``); the symbol's lots, in the
    shares they are now, don't add up to the ``quantity`` the final record holds, or either
    count is no number.

    The record's ``quantity`` and ``close`` are both in the shares of the run's end only when
    the close's bar is on or after the symbol's last split: a symbol with no bar since a split
    has a close in the old shares, and its lots stay unknown. A close with no recorded date
    beside a split can't be placed, so the lots read as not matched.
    """
    unknown = {"last_close": None, "last_close_session": None, "on_last_session": None,
               "profit_loss": None, "return_pct": None, "is_win": None}
    last = _last_session(v3_sessions)
    if last is None:
        return [{**unknown, "reason": NO_SESSION_RECORDS, "gain_reason": NO_SESSION_RECORDS} for _ in lots]
    splits = recorded_splits(v3_sessions)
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
        close_session = str(position.get("close_session") or "")[:10] or None
        last_split = max((split["session"] for split in splits.get(symbol, ())), default=None)
        if last_split is not None and close_session is not None and close_session < last_split:
            reason = close_before_split(symbol, last_split)
            priced.append({**unknown, "reason": reason, "gain_reason": reason})
            continue
        held, recorded = lot_shares.get(symbol), _number(position.get("quantity"))
        undated = last_split is not None and close_session is None
        if undated or held is None or recorded is None or abs(held - recorded) > _SHARE_TOLERANCE:
            priced.append({**unknown, "reason": SHARES_NOT_MATCHED, "gain_reason": SHARES_NOT_MATCHED})
            continue
        entry = _number(lot.get("entry_price"))
        quantity = _number(lot.get("quantity"))
        known = entry is not None and entry > 0 and quantity is not None
        profit = round((close - entry) * quantity, 2) if known else None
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
