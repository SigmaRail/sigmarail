"""One stock's summary, filed periods and price bars for one session (ADR 0069).

:func:`stock_summary` finds the ticker's session (its latest ``screener_price_tech_daily`` row on
or before the date asked for), then reads the parts asked for at that exact date, all at once on
one client. ``listing`` is the one part with no date: it is the ticker's row in ``tickers`` today.

* **Stored values, by source name and in the stored unit.** A value is ``None`` when it is stored
  NULL, or when a second stored fact proves it isn't that fact (rules 3 to 5). Any other value is
  returned, zero included.
* **Unknown is not failed.** A part whose read fails is ``None`` and has its exception in
  ``errors``; the caller raises it on that part. A failed date lookup raises.
* A reloaded row can be stored twice until the table merges, so every read uses ``FINAL``, with two
  exceptions. The bars pick each date's newest copy themselves, because ``FINAL`` over a whole
  history needs more memory than the backend allows. The newest loaded date needs neither: a second
  copy has the same date, so it can't change the answer, and without ``FINAL`` ClickHouse answers
  from stored counts and dates instead of reading the table.

Read-only; nothing is stored.
"""

from __future__ import annotations

from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from datetime import date
from typing import Any

PRICES = "screener_price_tech_daily"
QUARTERS = 8
YEARS = 6
#: A ``ps`` stored as 0 is a real ratio only below this; the source rounds to one decimal.
PS_ROUNDS_TO_ZERO_BELOW = 0.05

#: The last ClickHouse ``Date``. The server reads a date outside its range as the nearest end.
_LAST_DATE = date(2149, 6, 6)

_ROW = "FINAL WHERE ticker = {ticker:String} AND date = {session:Date}"


def _after(sessions: int, column: str, count: str = "{count:UInt32}") -> str:
    """``column``, or NULL when the ticker has fewer sessions than the figure's window."""
    return f"if({count} >= {sessions}, {column}, NULL)"


def _trailing(column: str, denominator: str) -> str:
    """A trailing-year ratio, or NULL when there is no trailing year or its denominator is 0.

    Trailing sales of zero, or unknown, beside a quarter with sales show that there is no trailing
    year (ADR 0139 rule 4): a blank trailing row's sales read unknown, no longer 0.
    """
    return (f"if(ifNull((mrt_revenue IS NULL OR mrt_revenue = 0) AND arq_revenue > 0, false) "
            f"OR ifNull({denominator} = 0, false), NULL, {column})")


_HOLDINGS = "ifNull(inst_calendardate > toDate(0), false) AND inst_shrholders > 0"

# Each part's fields, in order, with the SQL that reads them.
_NAMES = {
    **{name: f"nullIf({name}, '')" for name in ("company_name", "exchange", "sector", "industry")},
    "classification_pit": "classification_pit",
}
_LISTING = {
    "isdelisted": "multiIf(isdelisted = 'Y', true, isdelisted = 'N', false, NULL)",
    "companysite": "nullIf(companysite, '')",
    "secfilings": "nullIf(secfilings, '')",
}
_PRICE = {
    "close": "close",
    "sma50d": _after(50, "sma50d"),
    "sma200d": _after(200, "sma200d"),
    "high_52w": _after(252, "high_52w"),
    "low_52w": _after(252, "low_52w"),
    "avg_vol_50d": _after(50, "avg_vol_50d"),
    "atr_14_pct": _after(15, "atr_14_pct"),
    "price_vs_52w_high": _after(252, "price_vs_52w_high"),
}
_STRENGTH = {name: name for name in (
    "perf_5d", "perf_1m", "perf_3m", "perf_6m", "perf_1y", "rs_rating", "industry_group_rank")}
_RATINGS = {name: name for name in (
    "technical_rating", "setup_quality_rating", "growth_rating", "overall_score")}
_VALUATION = {"marketcap": "nullIf(marketcap, 0)", "pe": "nullIf(pe, 0)", "ps": "ps"}
_GROWTH = {name: name for name in (
    "arq_revenue_growth_yoy", "arq_eps_growth_yoy", "ary_revenue_yoy_growth", "ary_eps_growth_yoy")}
# Known only on the newest loaded session; `stock_summary` applies that, from the date lookups.
_RESTATED = {
    "mrt_grossmargin": _trailing("mrt_grossmargin", "mrt_revenue"),
    "mrt_netmargin": _trailing("mrt_netmargin", "mrt_revenue"),
    "mrt_roe": _trailing("mrt_roe", "mrt_equityavg"),
    "mrt_roic": _trailing("mrt_roic", "mrt_invcapavg"),
    "mrq_de": "mrq_de",
}
_OWNERSHIP = {
    "inst_shrholders": f"if({_HOLDINGS}, inst_shrholders, NULL)",
    "inst_shrholders_qoq_pct": (f"if({_HOLDINGS} AND inst_shrholders_qoq_delta != inst_shrholders, "
                                "inst_shrholders_qoq_pct, NULL)"),
    "inst_calendardate": f"if({_HOLDINGS}, inst_calendardate, NULL)",
}
#: Trailing sales in dollars, for the ``ps`` check; never returned. A zero ``mrt_fxusd`` would make
#: them infinite and the check's ratio 0, so it gives NULL.
_SALES_USD = {"sales_usd": "nullIf(mrt_revenue, 0) / nullIf(mrt_fxusd, 0)"}

_YEAR = {
    "reportperiod": "p.reportperiod",
    "datekey": "p.date",
    "revenueusd": "f.revenueusd",
    "epsdil_usd": "if(f.fxusd = 0 OR (f.epsdil = 0 AND f.shareswadil = 0), NULL, f.epsdil / f.fxusd)",
}
_QUARTER = {
    **_YEAR,
    "grossmargin": "if(p.revenue = 0, NULL, p.grossmargin)",
    "netmargin": "if(p.revenue = 0, NULL, p.netmargin)",
}
_BAR = {
    **{name: f"b.{name}" for name in ("date", "open", "high", "low", "close", "volume")},
    "sma50d": _after(50, "b.sma50d", "b.nth"),
    "sma200d": _after(200, "b.sma200d", "b.nth"),
    "ema21d": "b.ema21d",
    "spy_close": "spy.close",
}

_LOADED_SQL = f"SELECT if(count() = 0, NULL, max(date)) FROM {PRICES}"
_SESSION_SQL = f"""
WITH arraySort(groupArrayIf(date, date <= {{as_of:Date}})) AS days
SELECT maxOrNull(date), length(days),
       if(empty(days), NULL, days[-1]),
       if(empty(days), NULL, days[greatest(1, toInt64(length(days)) - {{sessions:UInt32}} + 1)])
FROM {PRICES} FINAL
WHERE ticker = {{ticker:String}}
"""


def _row_sql(table: str, *parts: dict[str, str]) -> str:
    return f"SELECT {', '.join(sql for part in parts for sql in part.values())} FROM {table} {_ROW}"


#: ``tickers`` has a row for each source table that covers the ticker. The stock's own row is the
#: one used, or the fund's when there is none; the others don't all say whether it is delisted.
_LISTING_SQL = f"""
SELECT {', '.join(_LISTING.values())}
FROM tickers FINAL
WHERE ticker = {{ticker:String}} AND `table` IN ('stocks', 'funds')
ORDER BY `table` = 'stocks' DESC, lastupdated DESC
LIMIT 1
"""


def _periods_sql(table: str, dimension: str, fields: dict[str, str], count: int) -> str:
    """The latest ``count`` periods filed before the session, each from its latest such filing.

    ``FINAL`` within each partition halves the read's time. That is enough for ``arq`` and ``ary``,
    whose partition follows from their key. ``sf1``'s doesn't, so its newest copy is picked here.
    """
    return f"""
SELECT {', '.join(fields.values())}
FROM (
    SELECT reportperiod, date, revenue, grossmargin, netmargin
    FROM {table} FINAL
    WHERE ticker = {{ticker:String}} AND date < {{session:Date}}
    ORDER BY reportperiod DESC, date DESC
    LIMIT 1 BY reportperiod
    LIMIT {count}
) AS p
LEFT JOIN (
    SELECT reportperiod, date, revenueusd, epsdil, shareswadil, fxusd
    FROM sf1 FINAL
    WHERE ticker = {{ticker:String}} AND dimension = '{dimension}' AND date < {{session:Date}}
    ORDER BY lastupdated DESC
    LIMIT 1 BY reportperiod, date
) AS f ON f.date = p.date AND f.reportperiod = p.reportperiod
ORDER BY p.reportperiod
SETTINGS join_use_nulls = 1, do_not_merge_across_partitions_select_final = 1
"""


def _newest_prices_sql(fields: str, ticker: str) -> str:
    """One price row for each date, the one ``FINAL`` would return, in far less memory.

    ``FINAL`` keeps the highest ``lastupdated``, the table's version column, and of equal ones the
    last inserted: the later part, then the later row in it. ``LIMIT 1 BY`` keeps that whole row, so
    a value the newest copy has as NULL stays NULL.
    """
    return f"""
    SELECT {fields} FROM {PRICES}
    WHERE ticker = {ticker} AND date BETWEEN {{first:Date}} AND {{session:Date}}
    ORDER BY date, lastupdated DESC, _part_index DESC, _part_offset DESC
    LIMIT 1 BY date
"""


# ``nth`` is the bar's place in the ticker's whole history, not in the bars asked for. It is counted
# outside the newest copies, or a second copy of a date would count as a session.
_BARS_SQL = f"""
SELECT {', '.join(_BAR.values())}
FROM (
    SELECT *, row_number() OVER (ORDER BY date) + {{before:UInt32}} AS nth
    FROM ({_newest_prices_sql('date, open, high, low, close, volume, sma50d, sma200d, ema21d', '{ticker:String}')})
) AS b
LEFT JOIN ({_newest_prices_sql('date, close', "'SPY'")}) AS spy ON spy.date = b.date
WHERE b.open != 0 AND b.high != 0 AND b.low != 0 AND b.close != 0
ORDER BY b.date
SETTINGS join_use_nulls = 1
"""

#: Each read: its SQL and the parts whose fields it returns, in the SQL's order.
_ROW_READS: dict[str, tuple[str, dict[str, dict[str, str]]]] = {
    "price": (_row_sql(PRICES, _NAMES, _PRICE, _STRENGTH),
              {"names": _NAMES, "price": _PRICE, "strength": _STRENGTH}),
    "listing": (_LISTING_SQL, {"listing": _LISTING}),
    "ratings": (_row_sql("screener_ratings_daily", _RATINGS), {"ratings": _RATINGS}),
    "valuation": (_row_sql("daily_valuation", _VALUATION), {"valuation": _VALUATION}),
    "fundamentals": (_row_sql("screener_fundamentals_daily", _GROWTH, _RESTATED, _SALES_USD),
                     {"growth": _GROWTH, "restated": _RESTATED, "sales": _SALES_USD}),
    "ownership": (_row_sql("screener_ownership_daily", _OWNERSHIP), {"ownership": _OWNERSHIP}),
}
_SERIES_READS: dict[str, tuple[str, dict[str, str]]] = {
    "quarters": (_periods_sql("arq", "ARQ", _QUARTER, QUARTERS), _QUARTER),
    "years": (_periods_sql("ary", "ARY", _YEAR, YEARS), _YEAR),
    "bars": (_BARS_SQL, _BAR),
}
#: The reads each part needs. ``valuation`` needs fundamentals for its ``ps`` check.
_PART_READS: dict[str, tuple[str, ...]] = {
    "names": ("price",), "listing": ("listing",), "price": ("price",), "strength": ("price",),
    "ratings": ("ratings",),
    "valuation": ("valuation", "fundamentals"), "growth": ("fundamentals",),
    "restated": ("fundamentals",), "ownership": ("ownership",),
    "quarters": ("quarters",), "years": ("years",), "bars": ("bars",),
}
PARTS = tuple(_PART_READS)
#: Reads with no date in them, so they run whether or not the ticker has a session.
_UNDATED_READS = frozenset({"listing"})


def _read(name: str, client: Any, params: dict[str, Any]) -> dict[str, Any]:
    """One read's parts. A table with no row for it gives a part of unknown values."""
    if name in _SERIES_READS:
        sql, fields = _SERIES_READS[name]
        return {name: [dict(zip(fields, row)) for row in client.query(sql, parameters=params).result_rows]}
    sql, parts = _ROW_READS[name]
    rows = client.query(sql, parameters=params).result_rows
    values = iter(rows[0] if rows else (None,) * sum(map(len, parts.values())))
    return {part: {field: next(values) for field in fields} for part, fields in parts.items()}


def _checked_valuation(valuation: dict[str, Any], sales_usd: float | None) -> dict[str, Any]:
    """``valuation`` with a ``ps`` of 0 kept only when the real ratio rounds to it."""
    marketcap = valuation["marketcap"]
    if valuation["ps"] == 0 and not (
        marketcap is not None and marketcap > 0 and sales_usd is not None
        and 0 <= marketcap * 1_000_000 / sales_usd < PS_ROUNDS_TO_ZERO_BELOW
    ):
        return {**valuation, "ps": None}
    return valuation


def _status(as_of_date: date | None, session: date | None) -> str:
    if as_of_date is None:
        return "no_data" if session is None else "latest_available"
    if session is None:
        return "no_data_on_or_before_as_of"
    return "exact" if session == as_of_date else "prior_available"


def stock_summary(
    ticker: str,
    as_of_date: date | None = None,
    *,
    parts: Iterable[str] = PARTS,
    sessions: int | None = None,
    client: Any = None,
) -> dict[str, Any]:
    """The ``parts`` of ``ticker`` on its latest session on or before ``as_of_date`` (default: newest).

    ``ticker`` is matched as given. ``sessions`` is how many sessions ``bars`` covers, ending at the
    session; ``None`` is the whole history.

    ``client`` is a ClickHouse client with no session id (``autogenerate_session_id=False``), because
    the reads run on it at the same time and ClickHouse refuses simultaneous queries in one session.
    It carries the caller's time and memory limits, and the caller closes it. Left out, one is opened
    and closed here.

    Returns ``ticker``, ``asOfDate`` (the session), ``requestedAsOfDate``, ``latestAvailableDate``
    (the ticker's), ``latestLoadedDate`` (any ticker's), ``availabilityStatus``, ``hasEarlierBars``
    (``None`` unless ``bars`` is asked for), each part asked for, and ``errors``: the exception of
    each part whose read failed. With no session every part but ``listing`` is ``None``.
    """
    wanted = tuple(dict.fromkeys(parts))
    if unknown := [part for part in wanted if part not in _PART_READS]:
        raise ValueError(f"unknown parts: {', '.join(unknown)}")
    if sessions is not None and sessions < 1:
        raise ValueError("sessions must be at least 1")
    if client is None:
        from sigmarail.database import get_client

        opened = closing(get_client(autogenerate_session_id=False))
    else:
        opened = nullcontext(client)

    reads = tuple(dict.fromkeys(read for part in wanted for read in _PART_READS[part]))
    lookup = {"ticker": ticker, "as_of": as_of_date or _LAST_DATE, "sessions": sessions or 0}

    # A thread for each read and one for the newest loaded date, which no read waits for.
    with opened as shared, ThreadPoolExecutor(max_workers=1 + len(reads)) as pool:
        loaded = pool.submit(shared.query, _LOADED_SQL)
        running = {name: pool.submit(_read, name, shared, {"ticker": ticker})
                   for name in reads if name in _UNDATED_READS}
        latest_available, count, session, first = shared.query(_SESSION_SQL, parameters=lookup).result_rows[0]
        if session is not None:
            params = {"ticker": ticker, "session": session, "count": count, "first": first,
                      "before": max(0, count - sessions) if sessions else 0}
            running |= {name: pool.submit(_read, name, shared, params) for name in reads if name not in running}
        latest_loaded = loaded.result().result_rows[0][0]
        answer: dict[str, Any] = {
            "ticker": ticker,
            "asOfDate": session,
            "requestedAsOfDate": as_of_date,
            "latestAvailableDate": latest_available,
            "latestLoadedDate": latest_loaded,
            "availabilityStatus": _status(as_of_date, session),
            "hasEarlierBars": None,
            **dict.fromkeys(wanted),
            "errors": {},
        }
        if session is not None and "bars" in wanted:
            answer["hasEarlierBars"] = sessions is not None and count > sessions
        for part in wanted:
            if not running.keys() >= set(_PART_READS[part]):  # no session to read it for
                continue
            failure = next((error for read in _PART_READS[part]
                            if (error := running[read].exception()) is not None), None)
            if failure is not None:
                answer["errors"][part] = failure
                continue
            value = running[_PART_READS[part][0]].result()[part]
            if part == "valuation":
                value = _checked_valuation(value, running["fundamentals"].result()["sales"]["sales_usd"])
            elif part == "restated" and session != latest_loaded:
                value = dict.fromkeys(value)
            answer[part] = value
        return answer
