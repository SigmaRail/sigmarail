"""Rotation of the market's sectors, industries or stocks over many weeks (ADR 0164).

:func:`market_rotation` reads stored rows only, from ``market_group_daily`` and ``market_stock_daily``. The
session is the latest stored one on or before the date asked for. The sessions shown are every fifth one of the
trading calendar back from it, stored or not, so a gap in the stored rows never makes two weeks look adjacent.
Each row's two lists line up with ``sessions``. A figure that is stored unknown, or a session on which the
group or stock has no row, is ``None``.

The rows are the groups with at least five members, or the broad-market stocks, of that session. A stock also
carries its figures of that session, with its leader state worked out as ``market_leaders_daily`` counts it.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from .condition_counts import calendar_sessions

LEVELS = ("sector", "industry", "stock")
MAX_WEEKS = 28
SESSIONS_IN_A_WEEK = 5
#: A group with fewer members is left out: one stock's move would be most of its figure.
MIN_MEMBERS = 5
LEADER_RS_RATING = 90
LEADER_DOLLAR_VOLUME = 100_000_000


def leader_state(
    rs_rating: float | None,
    average_dollar_volume_20d: float | None,
    above_sma50d: bool | None,
    ema21d_distance_atr: float | None,
) -> str | None:
    """Where a leading stock stands; ``None`` for one that does not lead or whose place is unknown."""
    if rs_rating is None or average_dollar_volume_20d is None or above_sma50d is None:
        return None
    if rs_rating < LEADER_RS_RATING or average_dollar_volume_20d < LEADER_DOLLAR_VOLUME:
        return None
    if not above_sma50d:
        return "below_sma50d"
    if ema21d_distance_atr is None:
        return None
    if ema21d_distance_atr > 3:
        return "extended"
    return "trending" if ema21d_distance_atr > 1 else "near_ema21d"


_GROUPS = """
SELECT g.group_name AS id, CAST(NULL, 'Nullable(String)') AS ticker, g.group_name AS name,
       if({level:String} = 'sector', g.group_name, p.sector) AS sector,
       if({level:String} = 'industry', g.group_name, NULL) AS industry,
       g.member_count AS member_count
FROM market_group_daily AS g FINAL
LEFT JOIN (
    SELECT industry, if(uniqExact(sector) = 1, any(sector), NULL) AS sector
    FROM market_stock_daily FINAL
    WHERE date = {as_of:Date} AND industry IS NOT NULL
    GROUP BY industry
) AS p ON p.industry = g.group_name
WHERE g.level = {level:String} AND g.date = {as_of:Date} AND g.member_count >= {min_members:UInt32}
ORDER BY id
"""
_STOCKS = """
SELECT s.permaticker AS id, s.ticker AS ticker, if(ifNull(c.company_name, '') = '', s.ticker, c.company_name) AS name,
       s.sector AS sector, s.industry AS industry, CAST(NULL, 'Nullable(UInt32)') AS member_count,
       s.rs_rating AS rs_rating, s.average_dollar_volume_20d AS average_dollar_volume_20d,
       s.ema21d_distance_atr AS ema21d_distance_atr, s.above_sma50d AS above_sma50d, r.total_return AS total_return
FROM market_stock_daily AS s FINAL
LEFT JOIN (
    SELECT permaticker, company_name FROM screener_core_daily FINAL WHERE date = {as_of:Date}
) AS c ON c.permaticker = s.permaticker
LEFT JOIN (
    SELECT permaticker, total_return FROM daily_total_return FINAL WHERE date = {as_of:Date}
) AS r ON r.permaticker = s.permaticker
WHERE s.date = {as_of:Date}
ORDER BY ticker, id
"""


def _every_fifth_session(client: Any, as_of: date, weeks: int) -> list[date]:
    """``as_of`` and every fifth trading session before it, ``weeks`` in all, oldest first."""
    back = (weeks - 1) * SESSIONS_IN_A_WEEK
    # Twice as many days as sessions, and ten more, is always enough: weekends and holidays are under a third.
    earlier = calendar_sessions(as_of - timedelta(days=2 * back + 10), as_of - timedelta(days=1), client=client)
    return [*earlier, as_of][::-1][: back + 1 : SESSIONS_IN_A_WEEK][::-1]


def market_rotation(client: Any, *, as_of_date: date, level: str, weeks: int = MAX_WEEKS) -> dict[str, Any]:
    """The rotation figures of every group or stock of ``level``, on every fifth session back from the latest."""
    if level not in LEVELS:
        raise ValueError(f"unknown level {level!r}")
    if not 1 <= weeks <= MAX_WEEKS:
        raise ValueError(f"weeks must be from 1 to {MAX_WEEKS}")
    table, key, only = (
        ("market_stock_daily", "permaticker", "1")
        if level == "stock"
        else ("market_group_daily", "group_name", "level = {level:String}")
    )
    found = client.query(
        f"SELECT date FROM {table} FINAL WHERE {only} AND date <= {{as_of:Date32}} "
        "ORDER BY date DESC LIMIT 1",
        parameters={"as_of": as_of_date, "level": level},
    ).result_rows
    sessions = _every_fifth_session(client, found[0][0], weeks) if found else []
    answer: dict[str, Any] = {
        "as_of": sessions[-1].isoformat() if sessions else None,
        "level": level,
        "sessions": [session.isoformat() for session in sessions],
        "rows": [],
    }
    if not sessions:
        return answer

    rows = client.query(
        _STOCKS if level == "stock" else _GROUPS,
        parameters={"as_of": sessions[-1], "level": level, "min_members": MIN_MEMBERS},
        settings={"join_use_nulls": 1},
    )
    for values in rows.result_rows:
        row = dict(zip(rows.column_names, values))
        if level == "stock":
            row["leader_state"] = leader_state(
                row["rs_rating"], row["average_dollar_volume_20d"], row["above_sma50d"], row["ema21d_distance_atr"])
        answer["rows"].append({**row, "strength": [None] * len(sessions), "change": [None] * len(sessions)})

    by_id = {row["id"]: row for row in answer["rows"]}
    place = {session: index for index, session in enumerate(sessions)}
    figures = client.query(
        f"SELECT {key}, date, rotation_strength, rotation_change FROM {table} FINAL "
        f"WHERE {only} AND date IN {{sessions:Array(Date)}}",
        parameters={"level": level, "sessions": sessions},
    ).result_rows
    for name, session, strength, change in figures:
        if row := by_id.get(name):
            row["strength"][place[session]] = strength
            row["change"][place[session]] = change
    return answer
