import bisect
import json
import logging
import math
from datetime import date
from typing import Any

logger = logging.getLogger(__name__)


def _row_dict(columns: list[str], row: tuple) -> dict[str, Any]:
    return dict(zip(columns, row))


def _parse_json(raw: Any) -> Any:
    if raw is None:
        return None
    if isinstance(raw, (dict, list)):
        return raw
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", errors="replace")
    if isinstance(raw, str):
        # #187: large artifacts are stored compressed (sigmarail.artifact_codec).
        from sigmarail.artifact_codec import loads

        return loads(raw)
    raise ValueError(f"unsupported artifact payload type: {type(raw)!r}")


def _normalize_orders(payload: Any) -> list[Any]:
    """Lean may store orders as a list or id→order dict in backtest_results."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        values = list(payload.values())
        if values and all(isinstance(v, dict) for v in values):
            return values
    return []


def _extract_orders_from_payload(payload: Any) -> list[Any]:
    if isinstance(payload, list):
        return _normalize_orders(payload)
    if isinstance(payload, dict):
        if isinstance(payload.get("orders"), (list, dict)):
            return _normalize_orders(payload["orders"])
    return []


#: Shown under a curve drawn from a run's ``summary``, which LEAN thins to as little as one point a week
#: (#1394). ``backtest_results`` has a point every midnight, so its curve needs no note.
SUMMARY_POINTS_NOTE = (
    "This chart uses equity from a backtest's summary. Those points can be up to about a week apart, "
    "so a short rise or fall may not show."
)


def _extract_chart_series(
    payload: dict[str, Any], chart_name: str, series_name: str
) -> list[dict[str, Any]]:
    charts = payload.get("charts")
    if not isinstance(charts, dict):
        return []
    chart = charts.get(chart_name)
    if chart is None:
        for key, val in charts.items():
            if isinstance(key, str) and key.strip().lower() == chart_name.strip().lower():
                chart = val
                break
    if not isinstance(chart, dict):
        return []
    series = chart.get("series")
    if not isinstance(series, dict):
        return []
    target = series.get(series_name) or series.get(series_name.lower())
    if not isinstance(target, dict):
        return []
    values = target.get("values")
    if not isinstance(values, list):
        return []
    points: list[dict[str, Any]] = []
    for item in values:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        try:
            t = int(item[0])
            # A LEAN candle is [time, open, high, low, close] and reads its close; other points are
            # [time, value] (#1394).
            y = float(item[4] if len(item) == 5 else item[1])
        except (TypeError, ValueError):
            continue
        points.append({"t": t, "value": y})
    return points


def _extract_equity_points(payload: dict[str, Any]) -> list[dict[str, Any]]:
    raw = _extract_chart_series(payload, "Strategy Equity", "Equity")
    return [{"t": p["t"], "equity": p["value"]} for p in raw]


def _load_backtest_results_payload(client: Any, run_id: str) -> dict[str, Any] | None:
    rows = client.query(
        "SELECT artifact_json FROM strategy_run_artifacts FINAL"
        " WHERE run_id = %(run_id)s AND artifact_type = 'backtest_results'"
        " LIMIT 1",
        parameters={"run_id": run_id},
    )
    if not rows.result_rows:
        return None
    try:
        payload = _parse_json(rows.result_rows[0][0])
    except (json.JSONDecodeError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def list_run_artifacts(client: Any, run_id: str) -> dict[str, Any]:
    """List artifact types + sizes for a run (no JSON bodies)."""
    run_id = (run_id or "").strip()
    if not run_id:
        raise ValueError("run_id is required")
    rows = client.query(
        "SELECT artifact_type, length(artifact_json) AS json_bytes, created_at"
        " FROM strategy_run_artifacts FINAL"
        " WHERE run_id = %(run_id)s"
        " ORDER BY artifact_type",
        parameters={"run_id": run_id},
    )
    artifacts = [_row_dict(rows.column_names, r) for r in rows.result_rows]
    return {"run_id": run_id, "artifacts": artifacts, "count": len(artifacts)}


def get_run_equity_curve(client: Any, run_id: str) -> dict[str, Any]:
    """Extract Strategy Equity points from backtest_results (fallback: summary).

    A run with neither has no points: none is built from its start, end and total return (#1450).
    """
    run_id = (run_id or "").strip()
    if not run_id:
        raise ValueError("run_id is required")

    source = None
    points: list[dict[str, Any]] = []
    for artifact_type in ("backtest_results", "summary"):
        rows = client.query(
            "SELECT artifact_json FROM strategy_run_artifacts FINAL"
            " WHERE run_id = %(run_id)s AND artifact_type = %(atype)s"
            " LIMIT 1",
            parameters={"run_id": run_id, "atype": artifact_type},
        )
        if not rows.result_rows:
            continue
        try:
            payload = _parse_json(rows.result_rows[0][0])
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        points = _extract_equity_points(payload)
        if points:
            source = artifact_type
            break

    return {
        "run_id": run_id,
        "source": source,
        "points_note": SUMMARY_POINTS_NOTE if source == "summary" else None,
        "points": points,
        "count": len(points),
        "error": None if points else "equity series not found in artifacts",
    }


def get_run_chart_series(
    client: Any,
    run_id: str,
    *,
    chart: str,
    series: str,
) -> dict[str, Any]:
    """Extract one chart series from backtest_results (drawdown, benchmark, …)."""
    run_id = (run_id or "").strip()
    if not run_id:
        raise ValueError("run_id is required")
    payload = _load_backtest_results_payload(client, run_id)
    if payload is None:
        return {
            "run_id": run_id,
            "chart": chart,
            "series": series,
            "points": [],
            "count": 0,
            "error": "backtest_results artifact not found",
        }
    points = _extract_chart_series(payload, chart, series)
    return {
        "run_id": run_id,
        "chart": chart,
        "series": series,
        "points": points,
        "count": len(points),
        "error": None if points else f"series {chart}/{series} not found",
    }


def get_run_orders(
    client: Any,
    run_id: str,
    *,
    limit: int = 200,
    symbol: str | None = None,
    order_id: str | None = None,
) -> dict[str, Any]:
    """Return truncated order_events (or orders from backtest_results), optionally filtered by symbol or order_id."""
    run_id = (run_id or "").strip()
    if not run_id:
        raise ValueError("run_id is required")
    limit = max(1, min(int(limit), 2000))

    rows = client.query(
        "SELECT artifact_json FROM strategy_run_artifacts FINAL"
        " WHERE run_id = %(run_id)s AND artifact_type = 'order_events'"
        " LIMIT 1",
        parameters={"run_id": run_id},
    )
    orders: list[Any] = []
    source = None
    if rows.result_rows:
        try:
            payload = _parse_json(rows.result_rows[0][0])
            orders = _extract_orders_from_payload(payload)
            if orders:
                source = "order_events"
        except (json.JSONDecodeError, ValueError):
            pass

    if not orders:
        payload = _load_backtest_results_payload(client, run_id)
        if payload is not None:
            orders = _extract_orders_from_payload(payload)
            if orders:
                source = "backtest_results.orders"

    if symbol:
        sym_clean = symbol.strip().upper()
        def _matches_sym(o: Any) -> bool:
            if not isinstance(o, dict):
                return False
            val = ""
            for k in ("symbolValue", "symbolPermtick", "Symbol"):
                if o.get(k):
                    val = str(o[k])
                    break
            if not val:
                s = o.get("symbol")
                if isinstance(s, dict):
                    val = str(s.get("value") or s.get("id") or "")
                else:
                    val = str(s or "")
            clean_val = val.strip().upper()
            return clean_val == sym_clean or (clean_val.split()[0] if clean_val else "") == sym_clean
        orders = [o for o in orders if _matches_sym(o)]

    if order_id:
        oid_clean = str(order_id).strip()
        orders = [
            o for o in orders
            if isinstance(o, dict) and (str(o.get("id") or "") == oid_clean or str(o.get("orderId") or "") == oid_clean)
        ]

    truncated = len(orders) > limit
    return {
        "run_id": run_id,
        "source": source,
        "orders": orders[:limit],
        "count": len(orders[:limit]),
        "truncated": truncated,
        "total": len(orders),
    }


def _normalize_closed_trade(raw: dict[str, Any]) -> dict[str, Any]:
    symbols = raw.get("symbols") or []
    sym_val = "—"
    if symbols and isinstance(symbols, list) and isinstance(symbols[0], dict):
        sym_val = symbols[0].get("value") or symbols[0].get("id") or "—"
    elif raw.get("symbol"):
        sym_val = str(raw["symbol"])

    entry_px = float(raw.get("entryPrice") or 0.0)
    exit_px = float(raw.get("exitPrice") or 0.0)
    pnl = float(raw.get("profitLoss") or 0.0)
    direction = "buy" if raw.get("direction") == 0 else "sell"
    ret_pct = 0.0
    if entry_px > 0:
        ret_pct = (exit_px - entry_px) / entry_px if direction == "buy" else (entry_px - exit_px) / entry_px

    return {
        "id": str(raw.get("id") or ""),
        "symbol": sym_val,
        "entry_time": raw.get("entryTime") or "",
        "exit_time": raw.get("exitTime") or "",
        "entry_price": entry_px,
        "exit_price": exit_px,
        "direction": direction,
        "quantity": float(raw.get("quantity") or 0.0),
        "profit_loss": pnl,
        "return_pct": ret_pct,
        "total_fees": float(raw.get("totalFees") or 0.0),
        "mae": float(raw.get("mae") or 0.0),
        "mfe": float(raw.get("mfe") or 0.0),
        "duration": str(raw.get("duration") or ""),
        "is_win": bool(raw.get("isWin", pnl > 0)),
    }


#: Served as the reason wherever a run's closed-trade count is unknown (#1486).
CLOSED_TRADES_NOT_RECORDED = "Closed trades weren't recorded for this run, so their count isn't known."


def _drop_spent_lot(held: list[dict[str, Any]]) -> None:
    """Drop the oldest lot once its shares are gone. Its last shares can leave float dust:
    0.3 sold of lots of 0.1 and 0.2 leaves 0.00000000000000003 of a share."""
    if held[0]["shares"] <= 0.0001:
        held.pop(0)


def _take_shares(held: list[dict[str, Any]], shares: float) -> float:
    """Take shares off the held lots, oldest first; the shares taken. A lot's ``shares`` are
    what it is now and are never rounded; ``each`` is the shares one share it was bought as is
    now, and ``qty`` what is left of it in the shares it was bought in. ``bought`` and
    ``paid_out`` are the whole purchase and the part shares splits took from it, whatever was
    sold later."""
    left = shares
    while left > 0 and held:
        lot = held[0]
        matched = min(left, lot["shares"])
        # What is left is the same part of the shares bought.
        kept = (lot["shares"] - matched) / lot["shares"]
        lot["shares"] -= matched
        lot["qty"] *= kept
        left -= matched
        _drop_spent_lot(held)
    return shares - left


def _settle_part_share(held: list[dict[str, Any]], part: float, session: str) -> None:
    """A split left the holding ``part`` of a share, which LEAN paid in cash: which lots lose it.
    The oldest first, as a sale would (the ruling on #1499). A lot that gave some up and is
    still held keeps in ``paid_out`` the split's session and the shares it took, in the shares
    as they were after that split."""
    left = part
    while left > 0 and held:
        lot = held[0]
        matched = min(left, lot["shares"])
        lot["shares"] -= matched
        lot["paid_out"].append({"session": session, "shares": matched})
        left -= matched
        _drop_spent_lot(held)


def _replay_filled_orders(
    payload: Any, splits: dict[str, list[dict[str, Any]]] | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], bool]:
    """The purchase lots still held after the stored fills, oldest shares sold first, and whether
    any filled sale reduced a held lot (so a trade closed). A symbol's last order is no price for
    a lot still held (#1494).

    ``splits`` are the run's recorded splits (``open_lots.recorded_splits``). With them a sale is
    taken off the held lots in the shares it was made in (#1499): the held lots are restated at
    every split whose session is on or before the fill's day, and at the splits after the last
    fill. After a split the symbol's lots add up to the whole shares the run recorded holding:
    the part share LEAN paid in cash leaves the lots (``_settle_part_share``). A record that
    differs from the restated lots by more than one share, a record of no shares included, is
    not a part share: the lots stay and the symbol's holding is unknown.

    A lot keeps ``qty`` and ``price`` as traded; ``shares`` is what it is now and ``each`` the
    shares one share it was bought as is now, so its entry price now is ``price / each``.
    ``splits`` are the sessions of the splits it was held through and ``paid_out`` the part
    share those took from it. ``shares`` is ``None`` when the symbol's holding isn't known from
    the fills: a split it was held through has no usable size, or the restated lots and the
    recorded count disagree (``open_lots.part_share_at_split``). That lasts until a later split
    records no shares held; a symbol the fills alone show sold out stays unknown. Without
    ``splits`` nothing is restated.
    """
    from sigmarail.features.open_lots import part_share_at_split

    lots: dict[str, list[dict[str, Any]]] = {}
    sale_reduced_lot = False
    pending: dict[str, list[dict[str, Any]]] = {}
    holding_unknown: set[str] = set()

    def restate(sym: str, through: str | None) -> None:
        """Apply the symbol's splits not yet applied, up to a day (``None``: all of them)."""
        rows = pending.setdefault(sym, list((splits or {}).get(sym.upper(), ())))
        held = lots.setdefault(sym, [])
        while rows and (through is None or rows[0]["session"] <= through):
            split = rows.pop(0)
            if not held:
                # Nothing to restate. A record of no shares held agrees with the fills, so what
                # is bought from here on is known again.
                if split.get("quantity_after") == 0:
                    holding_unknown.discard(sym)
                if split["split_factor"] is None or split.get("quantity_after") is None:
                    continue
            if split["split_factor"] is None:
                holding_unknown.add(sym)
                continue
            for lot in held:
                lot["each"] /= split["split_factor"]
                lot["shares"] /= split["split_factor"]
                lot["splits"].append(split["session"])
            part = part_share_at_split(sum(lot["shares"] for lot in held), split.get("quantity_after"))
            if part is None:
                holding_unknown.add(sym)
            elif part:
                _settle_part_share(held, part, split["session"])

    orders = _extract_orders_from_payload(payload)
    for o in sorted(orders, key=lambda x: str(x.get("lastFillTime") or x.get("time") or "")):
        if o.get("status") not in (3, "filled", "Filled", 2):
            continue
        sym_obj = o.get("symbol")
        sym = sym_obj.get("value") if isinstance(sym_obj, dict) else str(sym_obj or "")
        if not sym:
            continue
        qty = float(o.get("quantity") or 0.0)
        px = float(o.get("price") or 0.0)
        t = str(o.get("lastFillTime") or o.get("time") or "")

        restate(sym, t[:10])
        held = lots[sym]
        if qty > 0:  # Buy
            held.append({"qty": qty, "price": px, "time": t, "id": str(o.get("id") or ""), "each": 1.0,
                         "shares": qty, "splits": [], "paid_out": [], "bought": qty})
        elif qty < 0:  # Sell
            sale_reduced_lot = _take_shares(held, abs(qty)) > 0 or sale_reduced_lot
    for sym, held in lots.items():
        restate(sym, None)
        if sym in holding_unknown:
            for lot in held:
                lot["shares"] = None
    return lots, sale_reduced_lot


def _open_lot(sym: str, lot: dict[str, Any]) -> dict[str, Any]:
    """A held lot as it is served: in the shares it is now, at its entry price in those shares
    (#1499). ``restated_from`` is what it was bought as, when it was held through a split: the
    whole purchase as traded (whatever was sold since), the splits' sessions, and each part
    share a split paid out of it in cash, in the shares as they were after that split. A lot of
    a symbol whose holding isn't known stays as traded, with no ``shares``."""
    row = {"id": f"open_{lot['id'] or sym}", "symbol": sym, "entry_time": lot["time"],
           "entry_price": lot["price"], "quantity": lot["qty"], "shares": lot["shares"], "restated_from": None}
    if lot["shares"] is not None and lot["splits"]:
        row.update({
            "entry_price": lot["price"] / lot["each"], "quantity": lot["shares"],
            "restated_from": {"quantity": lot["bought"], "entry_price": lot["price"], "splits": list(lot["splits"]),
                              "paid_out": list(lot["paid_out"])},
        })
    return row


def _closed_trades_recorded(payload: Any, recorded: int, sale_reduced_lot: bool) -> bool:
    """Whether the stored result tells how many trades closed (#1486). It does when it lists closed
    trades, or lists none and no filled sale reduced a held lot: then none closed. With no stored
    result, or an empty list beside such a sale, the count isn't known."""
    if payload is None:
        return False
    return recorded > 0 or not sale_reduced_lot


def get_run_closed_trades(
    client: Any,
    run_id: str,
    *,
    limit: int = 500,
    symbol: str | None = None,
    trade_id: str | None = None,
    with_open_lots: bool = True,
) -> dict[str, Any]:
    """Return normalized closed trades and reconstructed open trades from backtest_results, optionally filtered by symbol or trade_id.

    ``with_open_lots=False`` is for a caller that reads only the closed trades: the open lots
    aren't priced, so the run's session record isn't read, and ``open_trades`` and ``open_count``
    are ``None``."""
    run_id = (run_id or "").strip()
    if not run_id:
        raise ValueError("run_id is required")
    limit = max(1, min(int(limit), 2000))
    payload = _load_backtest_results_payload(client, run_id)
    raw_trades: list[Any] = []
    source = None
    if payload is not None:
        tot_perf = payload.get("totalPerformance")
        if isinstance(tot_perf, dict) and isinstance(tot_perf.get("closedTrades"), list):
            raw_trades = tot_perf["closedTrades"]
            source = "backtest_results.totalPerformance.closedTrades"
        else:
            for key in ("closedTrades", "closed_trades", "Closed Trades"):
                raw = payload.get(key)
                if isinstance(raw, list):
                    raw_trades = raw
                    source = f"backtest_results.{key}"
                    break
                if isinstance(raw, dict):
                    raw_trades = list(raw.values())
                    source = f"backtest_results.{key}"
                    break

    normalized = [_normalize_closed_trade(t) for t in raw_trades if isinstance(t, dict)]

    # Open lots rebuilt from the stored fills, oldest shares sold first, each priced at the close
    # the run's last session stored for its symbol, or unknown with the reason (#1494).
    open_trades: list[dict[str, Any]] = []
    sale_reduced_lot = False
    splits: dict[str, list[dict[str, Any]]] | None = None
    if payload is not None:
        from sigmarail.features.backtest_report import _read_v3_sessions
        from sigmarail.features.open_lots import price_open_lots, recorded_splits

        # The session record is read only when the caller wants the lots and the run has orders or
        # closed trades: its splits decide which lots are still held, and put a trade's chart on
        # one share basis, with or without orders (#1499). Whether a sale reduced a lot doesn't
        # depend on them.
        wants_splits = with_open_lots and bool(raw_trades or _extract_orders_from_payload(payload))
        v3_sessions = (
            _read_v3_sessions(client, run_id, ["v3_sessions"], ("sessions", "corporate_actions")) if wants_splits
            else None)
        splits = recorded_splits(v3_sessions)
        lots, sale_reduced_lot = _replay_filled_orders(payload, splits)
        held = [_open_lot(sym, lot) for sym, remaining_lots in sorted(lots.items()) for lot in remaining_lots
                ] if with_open_lots else []
        # Every held lot is priced, before the filters below: a symbol's lots are checked together.
        prices = price_open_lots(held, v3_sessions) if held else []
        for lot, priced in zip(held, prices):
            open_trades.append({
                **{key: value for key, value in lot.items() if key != "shares"},
                "exit_time": None,
                "exit_price": None,
                "current_price": priced["last_close"],
                "current_price_session": priced["last_close_session"],
                "current_price_on_last_session": priced["on_last_session"],
                "current_price_reason": priced["reason"],
                "direction": "buy",
                "profit_loss": priced["profit_loss"],
                "profit_loss_reason": priced["gain_reason"],
                "return_pct": priced["return_pct"],
                "duration": f"Open ({lot['entry_time'][:10]})" if lot["entry_time"] else "",
                "is_win": priced["is_win"],
                "status": "OPEN",
            })

    # Decided before the filters: a filter that matches nothing is not an unknown count (#1486).
    recorded = _closed_trades_recorded(payload, len(normalized), sale_reduced_lot)
    filtered = bool(symbol or trade_id)

    if symbol:
        sym_clean = symbol.strip().upper()
        normalized = [t for t in normalized if str(t.get("symbol") or "").upper() == sym_clean]
        open_trades = [t for t in open_trades if str(t.get("symbol") or "").upper() == sym_clean]

    if trade_id:
        tid_clean = str(trade_id).strip()
        normalized = [t for t in normalized if str(t.get("id") or "") == tid_clean]
        open_trades = [t for t in open_trades if str(t.get("id") or "") == tid_clean]

    truncated = len(normalized) > limit
    return {
        "run_id": run_id,
        "source": source,
        "trades": normalized[:limit],
        "open_trades": open_trades if with_open_lots else None,
        "count": len(normalized[:limit]),
        "open_count": len(open_trades) if with_open_lots else None,
        # The splits the run recorded, by symbol, for the trade chart's campaign (#1499); None
        # when the run has no record of splits, or the caller asked for no open lots.
        "splits": splits,
        "truncated": truncated,
        # Unknown is no count and a reason, never 0 and never an error (principles 3-4, ADR 0003).
        "total": len(normalized) if recorded else None,
        "total_reason": None if recorded else CLOSED_TRADES_NOT_RECORDED,
        "error": "trades not found in backtest_results" if filtered and not (normalized or open_trades) else None,
    }


def _months_inside_run(client: Any, run_id: str, months: set[tuple[int, int]]) -> set[tuple[int, int]]:
    """Those of ``months`` between the run's stored first and last days; a day that isn't stored rules none out.

    The engine stamps a session's equity at midnight New York time, so a run that ends on the last day
    of a month has one point in the next.
    """
    rows = client.query(
        "SELECT period_start, period_end FROM strategy_runs FINAL WHERE run_id = %(run_id)s",
        parameters={"run_id": run_id},
    ).result_rows
    start, end = (str(day or "")[:7] for day in rows[0]) if rows else ("", "")
    return {(yr, mo) for yr, mo in months if (not start or start <= f"{yr}-{mo:02d}") and (not end or f"{yr}-{mo:02d}" <= end)}


def get_run_monthly_returns(client: Any, run_id: str) -> dict[str, Any]:
    """Extract monthly performance matrix (years x months + YTD).

    A year with a month of the run left out, because its return isn't known, has no YTD (#1459).
    """
    run_id = (run_id or "").strip()
    if not run_id:
        raise ValueError("run_id is required")

    payload = _load_backtest_results_payload(client, run_id)
    matrix: dict[str, dict[str, float]] = {}
    years_set: set[int] = set()
    left_out: set[tuple[int, int]] = set()

    # 1. Prefer rollingWindow if available
    rw = payload.get("rollingWindow") if payload else None
    if isinstance(rw, dict) and rw:
        for k, slice_data in rw.items():
            if not isinstance(slice_data, dict):
                continue
            if k.startswith("M1_") and len(k) >= 11:
                try:
                    yr = int(k[3:7])
                    mo = int(k[7:9])
                    pstats = slice_data.get("portfolioStatistics") or {}
                    stored = pstats.get("totalNetProfit")
                    if stored is None:
                        left_out.add((yr, mo))  # not recorded: never shown as 0%
                        continue
                    net_profit = float(stored)
                    years_set.add(yr)
                    yr_str = str(yr)
                    if yr_str not in matrix:
                        matrix[yr_str] = {}
                    matrix[yr_str][str(mo)] = net_profit
                except (ValueError, TypeError):
                    continue

    # 2. Fallback: compute from Strategy Equity curve
    if not matrix and payload:
        eq_points = _extract_equity_points(payload)
        if eq_points:
            left_out.clear()  # the curve decides each month from here
            from datetime import datetime, timezone
            from collections import defaultdict
            grouped = defaultdict(list)
            for pt in eq_points:
                t = pt["t"]
                ms = t if t > 1e12 else t * 1000
                dt = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)
                grouped[(dt.year, dt.month)].append(pt["equity"])

            for (yr, mo), eqs in sorted(grouped.items()):
                # A return needs two points; a month with one is left out, never shown as 0%.
                if len(eqs) > 1 and eqs[0] > 0:
                    ret = (eqs[-1] - eqs[0]) / eqs[0]
                    years_set.add(yr)
                    yr_str = str(yr)
                    if yr_str not in matrix:
                        matrix[yr_str] = {}
                    matrix[yr_str][str(mo)] = round(ret, 4)
                else:
                    left_out.add((yr, mo))

    # Compute YTD for each year in matrix with every month of the run known
    no_total = {str(yr) for yr, _ in _months_inside_run(client, run_id, left_out)} if left_out and matrix else set()
    total_months = 0
    win_months = 0
    for yr_str, months in matrix.items():
        cum = 1.0
        for mo_str, val in sorted(months.items(), key=lambda x: int(x[0])):
            if mo_str != "YTD":
                cum *= (1.0 + val)
                total_months += 1
                if val > 0:
                    win_months += 1
        if yr_str not in no_total:
            months["YTD"] = cum - 1.0

    return {
        "run_id": run_id,
        "years": sorted(years_set),
        "matrix": matrix,
        "total_months": total_months,
        "win_months": win_months,
        "win_rate_months": (win_months / total_months) if total_months > 0 else None,
    }


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def get_run_trade_analytics(client: Any, run_id: str) -> dict[str, Any]:
    """Extract trade performance quality metrics and MAE / MFE excursion scatter points."""
    run_id = (run_id or "").strip()
    if not run_id:
        raise ValueError("run_id is required")

    payload = _load_backtest_results_payload(client, run_id)
    if not payload:
        # #598: without LEAN's results there are no trade statistics; none are made up.
        return {
            "run_id": run_id,
            "trade_statistics": None,
            "excursions": [],
            "error": "trade statistics not recorded: the run has no backtest results",
        }
    tot_perf = payload.get("totalPerformance") or {}
    tstats = tot_perf.get("tradeStatistics") or payload.get("statistics") or {}
    pstats = tot_perf.get("portfolioStatistics") or {}

    raw_trades = tot_perf.get("closedTrades") or payload.get("closedTrades") or []
    if isinstance(raw_trades, dict):
        raw_trades = list(raw_trades.values())

    normalized_trades = [_normalize_closed_trade(t) for t in raw_trades if isinstance(t, dict)]
    recorded = _closed_trades_recorded(payload, len(normalized_trades), _replay_filled_orders(payload)[1])
    if not recorded and not _int_or_none(tstats.get("totalNumberOfTrades")):
        # #1486: with no closed-trade record and no trade count of the engine's, no statistic of
        # the closed trades is known; none reads 0.
        return {
            "run_id": run_id,
            "trade_statistics": None,
            "excursions": [],
            "count": 0,
            "reason": CLOSED_TRADES_NOT_RECORDED,
        }

    excursions = []
    for t in normalized_trades:
        entry_px = t["entry_price"]
        mae_pct = (t["mae"] / entry_px) if entry_px > 0 else 0.0
        mfe_pct = (t["mfe"] / entry_px) if entry_px > 0 else 0.0
        excursions.append({
            "id": t["id"],
            "symbol": t["symbol"],
            "profit_loss": t["profit_loss"],
            "return_pct": t["return_pct"],
            "mae": t["mae"],
            "mfe": t["mfe"],
            "mae_pct": mae_pct,
            "mfe_pct": mfe_pct,
            "is_win": t["is_win"],
            "exit_time": t["exit_time"],
        })

    return {
        "run_id": run_id,
        "trade_statistics": {
            "total_trades": int(tstats.get("totalNumberOfTrades") or len(normalized_trades)),
            "winning_trades": int(tstats.get("numberOfWinningTrades") or sum(1 for t in normalized_trades if t["is_win"])),
            "losing_trades": int(tstats.get("numberOfLosingTrades") or sum(1 for t in normalized_trades if not t["is_win"])),
            "win_rate": float(pstats.get("winRate") or (sum(1 for t in normalized_trades if t["is_win"]) / len(normalized_trades) if normalized_trades else 0.0)),
            "profit_factor": float(pstats.get("profitLossRatio") or tstats.get("profitFactor") or 0.0),
            "expectancy": float(pstats.get("expectancy") or tstats.get("expectancy") or 0.0),
            "average_profit": float(tstats.get("averageProfit") or 0.0),
            "average_loss": float(tstats.get("averageLoss") or 0.0),
            "largest_profit": float(tstats.get("largestProfit") or 0.0),
            "largest_loss": float(tstats.get("largestLoss") or 0.0),
            "average_trade_duration": str(tstats.get("averageTradeDuration") or "—"),
            # #598: a streak LEAN didn't record is unknown, not zero.
            "max_consecutive_wins": _int_or_none(tstats.get("maxConsecutiveWinningTrades")),
            "max_consecutive_losses": _int_or_none(tstats.get("maxConsecutiveLosingTrades")),
            "average_mae": float(tstats.get("averageMAE") or 0.0),
            "average_mfe": float(tstats.get("averageMFE") or 0.0),
            "largest_mae": float(tstats.get("largestMAE") or 0.0),
            "largest_mfe": float(tstats.get("largestMFE") or 0.0),
        },
        "excursions": excursions,
        "count": len(excursions),
    }


def get_run_day_snapshots(client: Any, run_id: str) -> dict[str, Any]:
    """Daily backtest snapshots (equity, holdings, universe candidates)."""
    run_id = (run_id or "").strip()
    if not run_id:
        raise ValueError("run_id is required")
    rows = client.query(
        "SELECT artifact_json FROM strategy_run_artifacts FINAL"
        " WHERE run_id = %(run_id)s AND artifact_type = 'backtest_day_snapshots'"
        " LIMIT 1",
        parameters={"run_id": run_id},
    )
    if rows.result_rows:
        try:
            payload = _parse_json(rows.result_rows[0][0])
            if isinstance(payload, list):
                snapshots = payload
            elif isinstance(payload, dict) and isinstance(payload.get("snapshots"), list):
                snapshots = payload["snapshots"]
            else:
                snapshots = []
            decision_events = []
            for snapshot in snapshots:
                if not isinstance(snapshot, dict):
                    continue
                raw_events = snapshot.get("decision_events")
                if not isinstance(raw_events, list):
                    continue
                decision_events.extend(event for event in raw_events if isinstance(event, dict))
            return {
                "run_id": run_id,
                "snapshots": snapshots,
                "decision_events": decision_events,
                "count": len(snapshots),
                "error": None,
            }
        except (json.JSONDecodeError, ValueError):
            pass

    # Fallback: Synthesize daily snapshots dynamically from backtest_results
    payload = _load_backtest_results_payload(client, run_id)
    if not payload:
        return {"run_id": run_id, "snapshots": [], "decision_events": [], "count": 0, "error": "backtest_results artifact not found"}

    from collections import defaultdict
    from datetime import datetime, timezone

    equity_points = _extract_equity_points(payload)
    orders = _extract_orders_from_payload(payload)

    # Index filled orders by date
    fills_by_date = defaultdict(list)
    for o in orders:
        if o.get("status") in (3, "filled", "Filled", 2):
            t = str(o.get("lastFillTime") or o.get("time") or "")
            if t:
                d = t[:10]
                fills_by_date[d].append(o)

    # Group equity points by calendar date
    eq_by_date: dict[str, float] = {}
    for pt in equity_points:
        t = pt["t"]
        ms = t if t > 1e12 else t * 1000
        dt_str = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d")
        eq_by_date[dt_str] = pt["equity"]

    running_holdings: dict[str, float] = {}
    snapshots: list[dict[str, Any]] = []

    # Iterate through chronological dates
    all_dates = sorted(set(eq_by_date.keys()) | set(fills_by_date.keys()))
    for dt_str in all_dates:
        # Process order executions on this date
        for o in fills_by_date.get(dt_str, []):
            sym_obj = o.get("symbol")
            sym = sym_obj.get("value") if isinstance(sym_obj, dict) else str(sym_obj or "")
            qty = float(o.get("quantity") or 0.0)
            if sym:
                running_holdings[sym] = running_holdings.get(sym, 0.0) + qty
                if abs(running_holdings[sym]) < 0.001:
                    running_holdings.pop(sym, None)

        current_holdings = [
            {"ticker": s, "quantity": q} for s, q in sorted(running_holdings.items()) if q > 0.001
        ]
        eq_val = eq_by_date.get(dt_str)

        snapshots.append({
            "date": dt_str,
            "as_of": dt_str,
            "equity": round(eq_val, 2) if eq_val is not None else None,
            "holdings": current_holdings,
            "candidates": [
                {"ticker": h["ticker"], "decision": "bought"} for h in current_holdings
            ],
        })

    return {
        "run_id": run_id,
        "snapshots": snapshots,
        "decision_events": [],
        "count": len(snapshots),
        "error": None,
    }


def _preview_payload(raw: Any) -> Any:
    """A backtest's record is a file of compressed parts: what it opens with, and how long each list is (#1669)."""
    from sigmarail.artifact_codec import decode
    from sigmarail_lab.v3.session_record_file import LISTS, RecordFile, is_record_file

    stored = decode(raw)
    if not is_record_file(stored):
        return _parse_json(raw)
    record = RecordFile.of_text(stored)
    head = record.head()
    return {**head, **{name: f"{record.count(name)} items, not shown in this preview"
                       for name in LISTS if name in head}}


def get_run_artifact_preview(
    client: Any,
    run_id: str,
    artifact_type: str,
    *,
    max_chars: int = 40_000,
) -> dict[str, Any]:
    """Return a size-capped JSON preview for one artifact type (Studio expand UI)."""
    run_id = (run_id or "").strip()
    artifact_type = (artifact_type or "").strip()
    if not run_id:
        raise ValueError("run_id is required")
    if not artifact_type:
        raise ValueError("artifact_type is required")
    max_chars = max(1_000, min(int(max_chars), 200_000))

    rows = client.query(
        "SELECT artifact_json FROM strategy_run_artifacts FINAL"
        " WHERE run_id = %(run_id)s AND artifact_type = %(atype)s"
        " LIMIT 1",
        parameters={"run_id": run_id, "atype": artifact_type},
    )
    if not rows.result_rows:
        return {
            "run_id": run_id,
            "artifact_type": artifact_type,
            "preview": None,
            "truncated": False,
            "error": "artifact not found",
        }
    try:
        payload = _preview_payload(rows.result_rows[0][0])
    except (json.JSONDecodeError, ValueError) as exc:
        return {
            "run_id": run_id,
            "artifact_type": artifact_type,
            "preview": None,
            "truncated": False,
            "error": f"invalid artifact json: {exc}",
        }
    text = json.dumps(payload, indent=2, default=str)
    truncated = len(text) > max_chars
    if truncated:
        text = text[:max_chars] + "\n… [truncated]"
    return {
        "run_id": run_id,
        "artifact_type": artifact_type,
        "preview": text,
        "truncated": truncated,
        "error": None,
    }


def compare_runs(client: Any, run_ids: list[str]) -> dict[str, Any]:
    """Compare multiple strategy runs with rebased normalized equity curves ($100 base) and scorecards."""
    if not run_ids:
        return {"runs": [], "count": 0, "error": "No run_ids provided"}

    clean_ids = [r.strip() for r in run_ids if r and r.strip()][:6]
    if not clean_ids:
        return {"runs": [], "count": 0, "error": "No valid run_ids provided"}

    rows = client.query(
        "SELECT run_id, ir_id, total_return, annual_return, sharpe_ratio, sortino_ratio, "
        "max_drawdown, win_rate, profit_factor, total_orders, total_fees, start_equity, end_equity, "
        "period_start, period_end, trigger, run_timestamp, git_commit, git_branch "
        "FROM strategy_runs FINAL WHERE run_id IN %(run_ids)s",
        parameters={"run_ids": clean_ids},
    )
    runs_map: dict[str, Any] = {}
    for r in rows.result_rows:
        d = dict(zip(rows.column_names, r))
        runs_map[d["run_id"]] = d

    results: list[dict[str, Any]] = []
    for rid in clean_ids:
        meta = runs_map.get(rid, {"run_id": rid})
        eq_data = get_run_equity_curve(client, rid)
        points = eq_data.get("points") or []

        # A point with no equity is left out. The curve is rebased on the first equity recorded, never
        # on the run's starting cash or a stand-in.
        recorded = [(pt["t"], float(pt["equity"])) for pt in points if pt.get("equity") is not None]
        base_eq = recorded[0][1] if recorded else 0.0
        norm_points = [
            {"t": t, "equity": eq, "normalized": (eq / base_eq) * 100.0} for t, eq in recorded
        ] if base_eq > 0 else []

        ta_data = get_run_trade_analytics(client, rid)
        tstats = ta_data.get("trade_statistics") if isinstance(ta_data, dict) else {}

        results.append({
            "run_id": rid,
            "ir_id": meta.get("ir_id"),
            "period_start": str(meta.get("period_start") or ""),
            "period_end": str(meta.get("period_end") or ""),
            "run_timestamp": str(meta.get("run_timestamp") or ""),
            "metrics": {
                "total_return": meta.get("total_return"),
                "annual_return": meta.get("annual_return"),
                "sharpe_ratio": meta.get("sharpe_ratio"),
                "sortino_ratio": meta.get("sortino_ratio"),
                "max_drawdown": meta.get("max_drawdown"),
                "win_rate": meta.get("win_rate"),
                # The stored value is gross profit over gross loss on closed trades, as the run report
                # shows it. The trade panel's figure under this name is another measure (#1379).
                "profit_factor": meta.get("profit_factor"),
                "expectancy": tstats.get("expectancy") if tstats else None,
                "total_orders": meta.get("total_orders"),
                "total_trades": tstats.get("total_trades") if tstats else None,
                "total_fees": meta.get("total_fees"),
                "start_equity": meta.get("start_equity"),
                "end_equity": meta.get("end_equity"),
                "max_consecutive_wins": tstats.get("max_consecutive_wins") if tstats else None,
                "max_consecutive_losses": tstats.get("max_consecutive_losses") if tstats else None,
            },
            "points": norm_points,
            "points_note": eq_data.get("points_note"),
            "point_count": len(norm_points),
        })

    return {
        "runs": results,
        "count": len(results),
    }


def get_run_attribution(client: Any, run_id: str) -> dict[str, Any]:
    """Sector, industry, and market regime alpha attribution for a backtest run."""
    run_id = (run_id or "").strip()
    if not run_id:
        raise ValueError("run_id is required")

    payload = _load_backtest_results_payload(client, run_id)
    if not payload:
        return {"run_id": run_id, "error": "backtest_results artifact not found"}

    tot_perf = payload.get("totalPerformance") or {}
    raw_trades = tot_perf.get("closedTrades") or payload.get("closedTrades") or []
    if isinstance(raw_trades, dict):
        raw_trades = list(raw_trades.values())

    normalized_trades = [_normalize_closed_trade(t) for t in raw_trades if isinstance(t, dict)]
    if not normalized_trades:
        # #1486: none closed is 0 trades and $0.00; not recorded is neither figure, with the reason.
        recorded = _closed_trades_recorded(payload, 0, _replay_filled_orders(payload)[1])
        return {
            "run_id": run_id,
            "sectors": [],
            "industries": [],
            "regimes": [],
            "summary": {
                "total_pnl": 0.0 if recorded else None,
                "total_trades": 0 if recorded else None,
                "top_sector": "—",
                "top_sector_pnl": 0.0 if recorded else None,
                "best_regime": "—",
            },
            "reason": None if recorded else CLOSED_TRADES_NOT_RECORDED,
        }

    symbols = list({t["symbol"].upper() for t in normalized_trades if t.get("symbol")})

    # Sector / industry lookup
    sec_map: dict[str, tuple[str, str]] = {}
    if symbols:
        try:
            sec_rows = client.query(
                "SELECT ticker, argMax(sector, lastupdated) AS sector, argMax(industry, lastupdated) AS industry"
                " FROM tickers FINAL WHERE `table` IN ('SEP', 'stocks', 'SFP', 'funds') AND ticker IN %(syms)s GROUP BY ticker",
                parameters={"syms": symbols},
            ).result_rows
            sec_map = {r[0]: (r[1] or "Unclassified", r[2] or "Unclassified") for r in sec_rows}
        except Exception:
            pass

    # Market regime signals
    reg_rows: list[tuple] = []
    reg_dates: list[date] = []
    try:
        reg_rows = client.query(
            "SELECT date, pct_stocks_above_sma200, is_bear_market_active, market_regime_signal"
            " FROM market_regime_signals FINAL ORDER BY date ASC"
        ).result_rows
        reg_dates = [r[0] for r in reg_rows]
    except Exception:
        pass

    def _regime_for_date(d: date) -> tuple[str, str]:
        if not reg_dates:
            return "Neutral / Moderate", "Moderate Breadth (40% - 60%)"
        idx = bisect.bisect_right(reg_dates, d) - 1
        if idx < 0:
            return "Neutral / Moderate", "Moderate Breadth (40% - 60%)"
        row = reg_rows[idx]
        breadth = float(row[1] or 0.0)
        is_bear = int(row[2] or 0)
        if is_bear == 1 or breadth < 40.0:
            return "Bear / Weak Breadth", f"Weak Breadth ({breadth:.0f}% < 40%)"
        elif breadth >= 60.0:
            return "Bull / Strong Breadth", f"Strong Breadth ({breadth:.0f}% ≥ 60%)"
        else:
            return "Neutral / Moderate", f"Moderate Breadth ({breadth:.0f}%)"

    sectors_data: dict[str, dict[str, Any]] = {}
    industries_data: dict[str, dict[str, Any]] = {}
    regimes_data: dict[str, dict[str, Any]] = {}
    total_run_pnl = 0.0

    for t in normalized_trades:
        sym = t["symbol"].upper()
        sec, ind = sec_map.get(sym, ("Unclassified", "Unclassified"))
        pnl = float(t["profit_loss"] or 0.0)
        ret_pct = float(t["return_pct"] or 0.0)
        is_win = bool(t["is_win"])
        total_run_pnl += pnl

        # 1. Sector
        if sec not in sectors_data:
            sectors_data[sec] = {
                "sector": sec,
                "total_pnl": 0.0,
                "total_trades": 0,
                "win_trades": 0,
                "loss_trades": 0,
                "win_pnl": 0.0,
                "loss_pnl": 0.0,
                "ret_sum": 0.0,
                "symbols": set(),
            }
        s = sectors_data[sec]
        s["total_pnl"] += pnl
        s["total_trades"] += 1
        s["ret_sum"] += ret_pct
        s["symbols"].add(sym)
        if is_win:
            s["win_trades"] += 1
            s["win_pnl"] += pnl
        else:
            s["loss_trades"] += 1
            s["loss_pnl"] += abs(pnl)

        # 2. Industry
        ind_key = f"{sec}::{ind}"
        if ind_key not in industries_data:
            industries_data[ind_key] = {
                "industry": ind,
                "sector": sec,
                "total_pnl": 0.0,
                "total_trades": 0,
                "win_trades": 0,
                "win_pnl": 0.0,
                "loss_pnl": 0.0,
            }
        i_item = industries_data[ind_key]
        i_item["total_pnl"] += pnl
        i_item["total_trades"] += 1
        if is_win:
            i_item["win_trades"] += 1
            i_item["win_pnl"] += pnl
        else:
            i_item["loss_pnl"] += abs(pnl)

        # 3. Regime
        entry_str = t.get("entry_time", "")[:10]
        try:
            entry_d = date.fromisoformat(entry_str)
        except Exception:
            entry_d = date.today()
        reg_label, reg_desc = _regime_for_date(entry_d)
        if reg_label not in regimes_data:
            regimes_data[reg_label] = {
                "regime": reg_label,
                "description": reg_desc,
                "total_pnl": 0.0,
                "total_trades": 0,
                "win_trades": 0,
                "loss_trades": 0,
                "win_pnl": 0.0,
                "loss_pnl": 0.0,
                "ret_sum": 0.0,
            }
        r = regimes_data[reg_label]
        r["total_pnl"] += pnl
        r["total_trades"] += 1
        r["ret_sum"] += ret_pct
        if is_win:
            r["win_trades"] += 1
            r["win_pnl"] += pnl
        else:
            r["loss_trades"] += 1
            r["loss_pnl"] += abs(pnl)

    sector_list = []
    for s in sectors_data.values():
        pf = s["win_pnl"] / s["loss_pnl"] if s["loss_pnl"] > 0 else (99.0 if s["win_pnl"] > 0 else None)
        sector_list.append({
            "sector": s["sector"],
            "total_pnl": round(s["total_pnl"], 2),
            "total_trades": s["total_trades"],
            "win_trades": s["win_trades"],
            "win_rate": round(s["win_trades"] / s["total_trades"], 4) if s["total_trades"] > 0 else 0.0,
            "profit_factor": round(pf, 2) if pf is not None else None,
            "avg_return_pct": round(s["ret_sum"] / s["total_trades"], 4) if s["total_trades"] > 0 else 0.0,
            "symbols": sorted(list(s["symbols"])),
        })
    sector_list.sort(key=lambda x: x["total_pnl"], reverse=True)

    industry_list = []
    for i_item in industries_data.values():
        pf = i_item["win_pnl"] / i_item["loss_pnl"] if i_item["loss_pnl"] > 0 else (99.0 if i_item["win_pnl"] > 0 else None)
        industry_list.append({
            "industry": i_item["industry"],
            "sector": i_item["sector"],
            "total_pnl": round(i_item["total_pnl"], 2),
            "total_trades": i_item["total_trades"],
            "win_trades": i_item["win_trades"],
            "win_rate": round(i_item["win_trades"] / i_item["total_trades"], 4) if i_item["total_trades"] > 0 else 0.0,
            "profit_factor": round(pf, 2) if pf is not None else None,
        })
    industry_list.sort(key=lambda x: x["total_pnl"], reverse=True)

    regime_order = ["Bull / Strong Breadth", "Neutral / Moderate", "Bear / Weak Breadth"]
    regime_list = []
    for r_key in regime_order:
        r = regimes_data.get(r_key)
        if not r:
            continue
        pf = r["win_pnl"] / r["loss_pnl"] if r["loss_pnl"] > 0 else (99.0 if r["win_pnl"] > 0 else None)
        win_rate = r["win_trades"] / r["total_trades"] if r["total_trades"] > 0 else 0.0
        avg_win = r["win_pnl"] / r["win_trades"] if r["win_trades"] > 0 else 0.0
        avg_loss = r["loss_pnl"] / r["loss_trades"] if r["loss_trades"] > 0 else 0.0
        loss_rate = 1.0 - win_rate
        expectancy = round((win_rate * avg_win - loss_rate * avg_loss) / (avg_loss or 1.0), 3) if avg_loss > 0 else None
        regime_list.append({
            "regime": r["regime"],
            "description": r["description"],
            "total_pnl": round(r["total_pnl"], 2),
            "total_trades": r["total_trades"],
            "win_trades": r["win_trades"],
            "win_rate": round(win_rate, 4),
            "profit_factor": round(pf, 2) if pf is not None else None,
            "avg_return_pct": round(r["ret_sum"] / r["total_trades"], 4) if r["total_trades"] > 0 else 0.0,
            "expectancy": expectancy,
        })

    best_regime = max(regime_list, key=lambda x: x["total_pnl"])["regime"] if regime_list else "—"

    return {
        "run_id": run_id,
        "sectors": sector_list,
        "industries": industry_list[:15],
        "regimes": regime_list,
        "summary": {
            "total_pnl": round(total_run_pnl, 2),
            "total_trades": len(normalized_trades),
            "top_sector": sector_list[0]["sector"] if sector_list else "—",
            "top_sector_pnl": sector_list[0]["total_pnl"] if sector_list else 0.0,
            "best_regime": best_regime,
        },
    }


def get_ticker_candles(
    client: Any,
    ticker: str,
    start_date: str,
    end_date: str,
) -> dict[str, Any]:
    """Retrieve OHLCV candlestick bars from ClickHouse for visual trade inspection."""
    ticker = (ticker or "").strip().upper()
    if not ticker:
        raise ValueError("ticker is required")
    start_date = (start_date or "").strip()
    end_date = (end_date or "").strip()
    if not start_date or not end_date:
        raise ValueError("start_date and end_date are required")

    # Tables in order of coverage. Each keeps the close as traded (closeunadj) beside prices
    # adjusted for every later split.
    candidate_tables = [
        "daily_prices",
        "screener_price_tech_daily",
        "sep",
    ]

    rows = None
    resolved_table = "daily_prices"
    for tbl in candidate_tables:
        try:
            sql = (
                f"SELECT date, open, high, low, close, volume, closeadj, closeunadj"
                f" FROM {tbl} FINAL"
                f" WHERE ticker = %(ticker)s AND date >= %(start)s AND date <= %(end)s"
                f" ORDER BY date ASC"
            )
            res = client.query(sql, parameters={"ticker": ticker, "start": start_date, "end": end_date})
            if res.result_rows:
                rows = res.result_rows
                resolved_table = tbl
                break
        except Exception:
            continue

    candles = []
    if rows:
        for r in rows:
            d_val = r[0]
            d_str = d_val.isoformat() if hasattr(d_val, "isoformat") else str(d_val)
            candles.append({
                "date": d_str,
                "open": float(r[1] or 0.0),
                "high": float(r[2] or 0.0),
                "low": float(r[3] or 0.0),
                "close": float(r[4] or 0.0),
                "volume": float(r[5] or 0.0),
                "closeadj": float(r[6] or 0.0),
                "closeunadj": float(r[7]) if r[7] else None,
            })

    meta = {"name": "", "sector": "", "industry": "", "category": ""}
    try:
        t_rows = client.query(
            "SELECT argMax(name, lastupdated), argMax(sector, lastupdated), argMax(industry, lastupdated), argMax(category, lastupdated)"
            " FROM tickers FINAL WHERE `table` IN ('SEP', 'stocks', 'SFP', 'funds') AND ticker = %(ticker)s GROUP BY ticker",
            parameters={"ticker": ticker},
        ).result_rows
        if t_rows:
            meta["name"] = t_rows[0][0] or ""
            meta["sector"] = t_rows[0][1] or ""
            meta["industry"] = t_rows[0][2] or ""
            meta["category"] = t_rows[0][3] if len(t_rows[0]) > 3 and t_rows[0][3] else ""
    except Exception:
        pass

    return {
        "ticker": ticker,
        "meta": meta,
        "candles": candles,
        "count": len(candles),
        "source": resolved_table,
    }


def get_run_drawdown_analytics(client: Any, run_id: str) -> dict[str, Any]:
    """Compute underwater drawdown timeseries and top drawdown episodes."""
    run_id = (run_id or "").strip()
    if not run_id:
        raise ValueError("run_id is required")

    eq_curve = get_run_equity_curve(client, run_id)
    points = eq_curve.get("points", [])
    if not points:
        return {
            "run_id": run_id,
            "series": [],
            "episodes": [],
            "max_drawdown": None,
            "current_drawdown": None,
            "count": 0,
            "error": "equity series not available",
        }

    from datetime import datetime, timezone

    peak = float(points[0]["equity"])
    dd_series: list[dict[str, Any]] = []
    episodes: list[dict[str, Any]] = []
    current_episode: dict[str, Any] | None = None

    for pt in points:
        t = pt["t"]
        eq = float(pt["equity"])
        ms = t if t > 1e12 else t * 1000
        dt_str = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d")

        if eq >= peak:
            if current_episode and current_episode["depth_pct"] < -0.001:
                current_episode["recovery_date"] = dt_str
                current_episode["status"] = "Recovered"
                try:
                    d_p = datetime.fromisoformat(current_episode["peak_date"])
                    d_r = datetime.fromisoformat(dt_str)
                    current_episode["duration_days"] = max(1, (d_r - d_p).days)
                except Exception:
                    current_episode["duration_days"] = 1
                episodes.append(current_episode)
                current_episode = None
            peak = eq
            dd_pct = 0.0
        else:
            dd_pct = (eq - peak) / peak if peak > 0 else 0.0
            if current_episode is None:
                current_episode = {
                    "peak_date": dt_str,
                    "peak_equity": peak,
                    "trough_date": dt_str,
                    "trough_equity": eq,
                    "depth_pct": round(dd_pct, 4),
                    "recovery_date": None,
                    "duration_days": 1,
                    "status": "Active",
                }
            else:
                if eq < current_episode["trough_equity"]:
                    current_episode["trough_equity"] = eq
                    current_episode["trough_date"] = dt_str
                    current_episode["depth_pct"] = round(dd_pct, 4)

        dd_series.append({
            "t": t,
            "date": dt_str,
            "equity": round(eq, 2),
            "peak": round(peak, 2),
            "drawdown_pct": round(dd_pct, 4),
        })

    if current_episode and current_episode["depth_pct"] < -0.001:
        try:
            d_p = datetime.fromisoformat(current_episode["peak_date"])
            d_last = datetime.fromisoformat(dd_series[-1]["date"])
            current_episode["duration_days"] = max(1, (d_last - d_p).days)
        except Exception:
            current_episode["duration_days"] = 1
        episodes.append(current_episode)

    episodes.sort(key=lambda x: x["depth_pct"])
    max_dd = min(pt["drawdown_pct"] for pt in dd_series)
    cur_dd = dd_series[-1]["drawdown_pct"]

    return {
        "run_id": run_id,
        "points_note": eq_curve.get("points_note"),
        "series": dd_series,
        "episodes": episodes[:10],
        "max_drawdown": max_dd,
        "current_drawdown": cur_dd,
        "count": len(dd_series),
        "error": None,
    }


#: The sentence the run's verdict shows for the same gap (``RunVerdict.tsx``).
NO_TOTAL_RETURN = "The run recorded no total return."


def _stored_total_return(client: Any, run_id: str) -> float | None:
    """The run's stored ``total_return`` (ADR 0089 rule 1), as the run report reads it; None when it has none."""
    rows = client.query(
        "SELECT total_return FROM strategy_runs FINAL WHERE run_id = %(run_id)s LIMIT 1",
        parameters={"run_id": run_id},
    )
    if not rows.result_rows:
        return None
    value = _row_dict(rows.column_names, rows.result_rows[0]).get("total_return")
    return float(value) if value is not None and math.isfinite(value) else None


def get_run_benchmark_comparison(
    client: Any, run_id: str, *, benchmark: str = "SPY"
) -> dict[str, Any]:
    """Compare Strategy Equity curve vs market benchmark (SPY / QQQ / IWM) and compute active risk metrics.

    With nothing to compare, ``metrics`` is None and ``reason`` says why: ``no_run_equity``,
    ``no_benchmark_prices`` or ``benchmark_read_failed``. ``reason`` is None when it is served.
    """
    run_id = (run_id or "").strip()
    benchmark = (benchmark or "SPY").strip().upper()
    if not run_id:
        raise ValueError("run_id is required")

    from datetime import datetime, timezone

    from sigmarail.features.backtest_report import v3_captured_benchmark, v3_session_equity

    def unavailable(reason: str, error: str) -> dict[str, Any]:
        return {"run_id": run_id, "benchmark": benchmark, "series": [], "metrics": None, "count": 0,
                "reason": reason, "error": error}

    # The equity the run recorded at each session: what the run report reads (#1379).
    strat_map = dict(v3_session_equity(client, run_id))
    recorded_daily = bool(strat_map)
    points_note = None
    if not recorded_daily:
        # No such record: the chart is still drawn from LEAN's Strategy Equity points. They aren't one
        # per session (backtest_results also has midnights; a summary's can be a week apart), so no
        # daily measure is calculated from them.
        curve = get_run_equity_curve(client, run_id)
        points_note = curve.get("points_note")
        for p in curve.get("points", []):
            ms = p["t"] if p["t"] > 1e12 else p["t"] * 1000
            strat_map[datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d")] = float(p["equity"])
    if not strat_map:
        return unavailable("no_run_equity", "strategy equity series not available")

    sorted_dates = sorted(strat_map.keys())
    start_date = sorted_dates[0]
    end_date = sorted_dates[-1]

    # A version 3 run captured its benchmark with the run (ADR 0014). Chart and total return come
    # from the reader the run report uses, so the two show one number for one period and basis.
    from sigmarail.features.benchmark_statistics import (
        DEFINITIONS as BENCHMARK_STATISTIC_DEFINITIONS, REASONS as BENCHMARK_STATISTIC_REASONS,
        benchmark_statistics, reason_text, unknown_statistics,
    )

    captured = v3_captured_benchmark(client, run_id)
    captured_metrics: dict[str, Any] | None = None
    if captured is not None and str(captured.get("ticker") or "").upper() == benchmark:
        captured_metrics = captured["metrics"]
        if captured_metrics.get("status") != "available":
            return unavailable(
                "no_benchmark_prices",
                f"The run's captured {benchmark} benchmark is unavailable: {captured_metrics.get('reason')}.")
        bench_map = {row["date"]: float(row["close"]) for row in captured["index"] if row.get("close") is not None}
        bench_level = {row["date"]: float(row["value"]) for row in captured["index"]}
    else:
        # Runs without a captured benchmark (and other benchmarks than the run's) read the
        # warehouse's raw close: a price return, without dividends.
        period = {"sym": benchmark, "s": start_date, "e": end_date}
        try:
            bench_rows = client.query(
                "SELECT date, close FROM screener_price_tech_daily"
                " WHERE ticker = %(sym)s AND date >= %(s)s AND date <= %(e)s"
                " ORDER BY date",
                parameters=period,
            ).result_rows
            if not bench_rows:
                bench_rows = client.query(
                    "SELECT date, close FROM sep"
                    " WHERE ticker = %(sym)s AND date >= %(s)s AND date <= %(e)s"
                    " ORDER BY date",
                    parameters=period,
                ).result_rows
        except Exception:
            logger.exception("reading %s prices for the benchmark comparison failed", benchmark)
            return unavailable("benchmark_read_failed", f"The {benchmark} prices could not be read.")

        # A close that is missing or not above 0 is no price to compare with.
        bench_map = {str(r[0]): float(r[1]) for r in bench_rows if r[1] is not None and float(r[1]) > 0}
        bench_level = dict(bench_map)

    if not any(d in bench_map and d in bench_level for d in sorted_dates):
        return unavailable(
            "no_benchmark_prices",
            f"No {benchmark} price was found on any of the run's dates between {start_date} and {end_date}.")

    # Align dates
    aligned: list[dict[str, Any]] = []
    strat_start_eq = strat_map[sorted_dates[0]]
    bench_start_px = bench_level.get(sorted_dates[0]) or list(bench_level.values())[0]
    aligned_levels: list[float] = []

    for d in sorted_dates:
        s_eq = strat_map[d]
        b_px = bench_map.get(d)
        b_level = bench_level.get(d)
        if b_px is not None and b_level is not None:
            aligned.append({
                "date": d,
                "strategy_equity": round(s_eq, 2),
                "strategy_normalized": round((s_eq / strat_start_eq) * 100.0, 2),
                "benchmark_price": round(b_px, 2),
                "benchmark_normalized": round((b_level / bench_start_px) * 100.0, 2),
            })
            aligned_levels.append(b_level)

    # Compute Active Risk & Return Metrics
    if captured_metrics is not None:
        bench_tot_ret = round(float(captured_metrics["benchmark_return"]), 4)
    else:
        bench_tot_ret = round(aligned_levels[-1] / aligned_levels[0] - 1.0, 4)

    # One calculation serves this panel and the run report (#1379). A value that can't be
    # calculated is None, with its reason in "unknown"; it is never a stand-in number.
    if not recorded_daily:
        statistics = unknown_statistics("no_daily_equity")
    else:
        statistics = benchmark_statistics(
            {row["date"]: strat_map[row["date"]] for row in aligned},
            {row["date"]: level for row, level in zip(aligned, aligned_levels)},
        )
    # The report's figure, not first to last recorded equity: a run that decides at the close can
    # trade in its first session, so its first recorded equity needn't be its starting cash (#1546).
    strategy_return = _stored_total_return(client, run_id)
    metrics: dict[str, Any] = {
        "strategy_total_return": strategy_return,
        "benchmark_total_return": bench_tot_ret,
        "alpha": statistics["alpha"],
        "beta": statistics["beta"],
        "annualized_excess_return": statistics["annualized_excess_return"],
        "correlation": statistics["correlation"],
        "up_market_capture": None,
        "down_market_capture": None,
        "tracking_error": statistics["tracking_error"],
        "information_ratio": statistics["information_ratio"],
        "var_95": None,
        "cvar_95": None,
        "unknown": reason_text(statistics),
        "definitions": BENCHMARK_STATISTIC_DEFINITIONS,
    }
    if strategy_return is None:
        metrics["unknown"]["strategy_total_return"] = NO_TOTAL_RETURN
    if statistics["reasons"].get("beta") in ("too_few_sessions", "no_daily_equity"):
        reason = BENCHMARK_STATISTIC_REASONS[statistics["reasons"]["beta"]]
        metrics["unknown"].update({name: reason for name in (
            "up_market_capture", "down_market_capture", "var_95", "cvar_95")})
    else:
        strat_rets = []
        bench_rets = []
        for i in range(1, len(aligned)):
            s_r = strat_map[aligned[i]["date"]] / strat_map[aligned[i - 1]["date"]] - 1.0
            b_r = (aligned_levels[i] - aligned_levels[i - 1]) / aligned_levels[i - 1]
            strat_rets.append(s_r)
            bench_rets.append(b_r)

        # Up / Down Capture Ratios
        up_s = [strat_rets[i] for i in range(len(bench_rets)) if bench_rets[i] > 0]
        up_b = [bench_rets[i] for i in range(len(bench_rets)) if bench_rets[i] > 0]
        down_s = [strat_rets[i] for i in range(len(bench_rets)) if bench_rets[i] < 0]
        down_b = [bench_rets[i] for i in range(len(bench_rets)) if bench_rets[i] < 0]

        # A benchmark that never rose (or never fell) has no such capture: unknown, never 0.
        up_cap = round(sum(up_s) / sum(up_b) * 100.0, 1) if up_b else None
        down_cap = round(sum(down_s) / sum(down_b) * 100.0, 1) if down_b else None
        if up_cap is None:
            metrics["unknown"]["up_market_capture"] = BENCHMARK_STATISTIC_REASONS["no_rising_sessions"]
        if down_cap is None:
            metrics["unknown"]["down_market_capture"] = BENCHMARK_STATISTIC_REASONS["no_falling_sessions"]

        # Value at Risk & CVaR (95%)
        sorted_rets = sorted(strat_rets)
        var_idx = max(0, int(len(sorted_rets) * 0.05))
        var_95 = abs(sorted_rets[var_idx]) if sorted_rets else 0.0
        tail_losses = [abs(r) for r in sorted_rets[:var_idx + 1]]
        cvar_95 = (sum(tail_losses) / len(tail_losses)) if tail_losses else var_95

        metrics.update({
            "up_market_capture": up_cap,
            "down_market_capture": down_cap,
            "var_95": round(var_95, 4),
            "cvar_95": round(cvar_95, 4),
        })

    return {
        "run_id": run_id,
        "benchmark": benchmark,
        "points_note": points_note,
        "series": aligned,
        "metrics": metrics,
        "count": len(aligned),
        "reason": None,
        "error": None,
    }


def get_run_asset_allocation_treemap(client: Any, run_id: str) -> dict[str, Any]:
    """Computes asset volume treemap, turnover, and PnL contribution per symbol."""
    run_id = (run_id or "").strip()
    if not run_id:
        raise ValueError("run_id is required")

    trade_res = get_run_trade_analytics(client, run_id)
    raw_trades = trade_res.get("excursions") or []

    # Also fetch closed trades for full volume
    ct_res = get_run_closed_trades(client, run_id, limit=2000, with_open_lots=False)
    trades = ct_res.get("trades") or []

    # Symbol-level aggregation
    sym_map: dict[str, dict[str, Any]] = {}
    total_vol = 0.0
    total_pnl = 0.0

    for t in trades:
        sym = t.get("symbol") or "UNKNOWN"
        qty = abs(float(t.get("quantity") or 0.0))
        entry_px = float(t.get("entry_price") or 0.0)
        exit_px = float(t.get("exit_price") or 0.0)
        pnl = float(t.get("profit_loss") or 0.0)
        is_win = bool(t.get("is_win"))
        duration_days = float(t.get("duration_days") or 0.0)

        traded_dollars = qty * max(entry_px, exit_px, 1.0)
        total_vol += traded_dollars
        total_pnl += pnl

        if sym not in sym_map:
            sym_map[sym] = {
                "symbol": sym,
                "traded_volume": 0.0,
                "total_trades": 0,
                "winning_trades": 0,
                "losing_trades": 0,
                "realized_pnl": 0.0,
                "total_duration_days": 0.0,
                "entries": [],
            }

        s = sym_map[sym]
        s["traded_volume"] += traded_dollars
        s["total_trades"] += 1
        if is_win:
            s["winning_trades"] += 1
        else:
            s["losing_trades"] += 1
        s["realized_pnl"] += pnl
        s["total_duration_days"] += duration_days

    items = []
    for sym, s in sym_map.items():
        vol = s["traded_volume"]
        vol_pct = (vol / total_vol * 100.0) if total_vol > 0 else 0.0
        n = s["total_trades"]
        win_rate = (s["winning_trades"] / n * 100.0) if n > 0 else 0.0
        avg_dur = (s["total_duration_days"] / n) if n > 0 else 0.0

        items.append({
            "symbol": sym,
            "traded_volume": round(vol, 2),
            "volume_pct": round(vol_pct, 1),
            "total_trades": n,
            "winning_trades": s["winning_trades"],
            "losing_trades": s["losing_trades"],
            "win_rate": round(win_rate, 1),
            "realized_pnl": round(s["realized_pnl"], 2),
            "avg_duration_days": round(avg_dur, 1),
        })

    # Sort descending by traded volume
    items.sort(key=lambda x: x["traded_volume"], reverse=True)

    return {
        "run_id": run_id,
        "total_volume": round(total_vol, 2),
        "total_pnl": round(total_pnl, 2),
        "symbol_count": len(items),
        "items": items,
        "error": None,
    }


def get_run_portfolio_exposure(client: Any, run_id: str) -> dict[str, Any]:
    """The share of equity in stocks and in cash after each session's close, as the run recorded it.

    One point per recorded session that carries an equity above 0 and its cash. A share is not
    capped: borrowed cash puts stocks above 100%. A run with no session record has no points and
    no summary figures (#1450).
    """
    run_id = (run_id or "").strip()
    if not run_id:
        raise ValueError("run_id is required")

    from sigmarail.features.backtest_report import account_exposure, v3_session_accounts

    series: list[dict[str, Any]] = []
    shares: list[float] = []
    for account in v3_session_accounts(client, run_id):
        equity, cash = account["equity"], account["cash"]
        share = account_exposure(equity, cash)
        if share is None:
            continue
        shares.append(share)
        series.append({
            "date": account["session"],
            "equity": round(equity, 2),
            "long_value": round(equity - cash, 2),
            "cash_value": round(cash, 2),
            "long_pct": round(share * 100.0, 1),
            "cash_pct": round((1.0 - share) * 100.0, 1),
            "holdings_count": account["positions"],
        })

    return {
        "run_id": run_id,
        "series": series,
        "count": len(series),
        "max_holdings": max((p["holdings_count"] for p in series if p["holdings_count"] is not None), default=None),
        "avg_long_pct": round(sum(shares) / len(shares) * 100.0, 1) if shares else None,
        "error": None,
    }


def get_run_rolling_statistics(client: Any, run_id: str) -> dict[str, Any]:
    """Calculates rolling Sharpe, Win Rate, Volatility, and Beta across 1M, 3M, 6M windows.

    ``reason`` is the benchmark comparison's when that has nothing to serve, ``too_few_sessions``
    when the run and SPY share fewer than 5 sessions, and None when the statistics are served.
    """
    run_id = (run_id or "").strip()
    if not run_id:
        raise ValueError("run_id is required")

    bench_res = get_run_benchmark_comparison(client, run_id, benchmark="SPY")
    series = bench_res.get("series") or []

    if len(series) < 5:
        return {
            "run_id": run_id,
            "windows": ["1M (21d)", "3M (63d)", "6M (126d)"],
            "metrics": {},
            "rolling_series": [],
            "reason": bench_res.get("reason") or "too_few_sessions",
            # #598 review: say why, e.g. the benchmark wasn't available, not always "too short".
            "error": bench_res.get("error") or "Insufficient history for rolling statistics",
        }

    # #598: the comparison series carries the strategy's equity and the benchmark's level as
    # `strategy_equity` and `benchmark_normalized`. Reading other keys with a default of 100
    # made every return zero, so every run showed Sharpe 0, volatility 0% and beta 1.
    strat_vals = [p.get("strategy_equity") for p in series]
    bench_vals = [p.get("benchmark_normalized") for p in series]
    dates = [p.get("date") for p in series]

    def _ret(vals: list[Any], i: int) -> float | None:
        a, b = vals[i - 1], vals[i]
        if not isinstance(a, (int, float)) or not isinstance(b, (int, float)) or a <= 0:
            return None
        return (float(b) - float(a)) / float(a)

    strat_rets = [_ret(strat_vals, i) for i in range(1, len(series))]
    bench_rets = [_ret(bench_vals, i) for i in range(1, len(series))]

    # A window longer than the run has no value: it is not recorded, never the whole run renamed.
    windows = [{"name": "1M", "days": 21}, {"name": "3M", "days": 63}, {"name": "6M", "days": 126}]

    rolling_points = []
    for i in range(len(strat_rets)):
        dt = dates[i + 1]
        pt: dict[str, Any] = {"date": dt}

        for w in windows:
            w_name = w["name"]
            w_days = w["days"]
            if i + 1 < w_days:
                continue
            sub_s = strat_rets[i + 1 - w_days: i + 1]
            sub_b = bench_rets[i + 1 - w_days: i + 1]
            if any(r is None for r in sub_s):
                continue  # a missing session leaves the window not recorded

            mean_s = sum(sub_s) / len(sub_s)
            var_s = sum((r - mean_s) ** 2 for r in sub_s) / len(sub_s)
            std_s = math.sqrt(var_s)

            # Annualized Sharpe (Rf = 4%); undefined when the window's returns never vary.
            ann_ret = mean_s * 252
            ann_vol = std_s * math.sqrt(252)
            pt[f"sharpe_{w_name}"] = round((ann_ret - 0.04) / ann_vol, 2) if ann_vol > 0 else None
            pt[f"win_rate_{w_name}"] = round(sum(1 for r in sub_s if r > 0) / len(sub_s) * 100.0, 1)
            pt[f"volatility_{w_name}"] = round(ann_vol * 100.0, 1)

            # Beta vs the benchmark; not recorded when a benchmark session is missing or flat.
            beta = None
            if not any(r is None for r in sub_b):
                mean_b = sum(sub_b) / len(sub_b)
                var_b = sum((r - mean_b) ** 2 for r in sub_b) / len(sub_b)
                if var_b > 0:
                    cov = sum((sub_s[k] - mean_s) * (sub_b[k] - mean_b) for k in range(len(sub_s))) / len(sub_s)
                    beta = round(cov / var_b, 2)
            pt[f"beta_{w_name}"] = beta

        rolling_points.append(pt)

    # Current snapshot metrics; None where a window has no value (the page says "not recorded").
    latest = rolling_points[-1] if rolling_points else {}
    sharpe_map = {}
    win_rate_map = {}
    vol_map = {}
    beta_map = {}
    for w in windows:
        w_name = w["name"]
        sharpe_map[w_name] = latest.get(f"sharpe_{w_name}")
        wr = latest.get(f"win_rate_{w_name}")
        win_rate_map[w_name] = f"{wr}%" if wr is not None else None
        vol = latest.get(f"volatility_{w_name}")
        vol_map[w_name] = f"{vol}%" if vol is not None else None
        beta_map[w_name] = latest.get(f"beta_{w_name}")

    summary_matrix = {
        "sharpe": sharpe_map,
        "win_rate": win_rate_map,
        "volatility": vol_map,
        "beta": beta_map,
    }

    return {
        "run_id": run_id,
        "summary_matrix": summary_matrix,
        "rolling_series": rolling_points,
        "count": len(rolling_points),
        "reason": None,
        "error": None,
    }


__all__ = [
    "compare_runs",
    "get_run_artifact_preview",
    "get_run_asset_allocation_treemap",
    "get_run_attribution",
    "get_run_benchmark_comparison",
    "get_run_chart_series",
    "get_run_closed_trades",
    "get_run_day_snapshots",
    "get_run_drawdown_analytics",
    "get_run_equity_curve",
    "get_run_monthly_returns",
    "get_run_orders",
    "get_run_portfolio_exposure",
    "get_run_rolling_statistics",
    "get_run_trade_analytics",
    "get_ticker_candles",
    "list_run_artifacts",
]
