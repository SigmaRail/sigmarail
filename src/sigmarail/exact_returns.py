"""Record the checked event list, build ``daily_total_return`` for some tickers, and check it (#1682).

``build`` records the splits, dividends and spinoffs of the given tickers in ``checked_actions``,
then builds their ``daily_total_return`` through the lineage driver. The table's view is
``on_hold``, so the populate leaves it out and this command is the only thing that fills it.
``compare`` reads only: it sets each stored return beside the one from the vendor's ``closeadj``.

An amount as paid is the vendor's amount times every split between the event and the day the
vendor sent it, because the vendor divides past amounts by later splits. A recorded amount stays
when the vendor's new one differs by no more than rounding.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date
from typing import Any, Dict, List, Optional, Sequence

from sigmarail.transform_sql import discover_transform_specs, register_transform_view

TARGET = "daily_total_return"
STEPS = "checked_action_steps"

#: The vendor rounds a dollar amount to five decimals: the most one amount can be off by.
AMOUNT_ROUNDING = 0.5e-5
#: Two split ratios closer than this, relatively, are the same ratio sent again.
RATIO_TOLERANCE = 5e-6
#: A return further than this from the vendor's is listed.
LIST_OVER = 0.001

COLUMNS = ("ticker, date, action, value, status, reason, vendor_value, vendor_sent, split_factor, "
           "previous_value, trade_date, closeunadj")

#: ClickHouse settings of the two INSERTs: a missing row of a LEFT JOIN reads as NULL.
SETTINGS = {"join_use_nulls": 1, "max_memory_usage": 4_000_000_000}

_PRICES = """
px AS (
    SELECT ticker, date, cu, c,
        lagInFrame(toNullable(date)) OVER w AS prev_date,
        lagInFrame(cu) OVER w AS prev_cu,
        lagInFrame(c) OVER w AS prev_c
    FROM (
        SELECT ticker, date, toFloat64(assumeNotNull(closeunadj)) AS cu, toFloat64(assumeNotNull(close)) AS c
        FROM daily_prices FINAL
        WHERE ticker IN {tickers:Array(String)} AND closeunadj > 0 AND close > 0
    )
    WINDOW w AS (PARTITION BY ticker ORDER BY date ROWS BETWEEN 1 PRECEDING AND CURRENT ROW)
),
stored AS (
    SELECT *, 1 AS found FROM checked_actions FINAL WHERE ticker IN {tickers:Array(String)}
)"""

#: Written only when something other than the version changed, so a second run writes nothing.
_CHANGED = """
WHERE isNull(s_found)
   OR NOT (n.value <=> s_value) OR n.status != s_status OR n.reason != s_reason
   OR n.trade_date != s_trade_date OR n.closeunadj != s_closeunadj"""

# The vendor's own split of a day shows in its prices: close is split-adjusted and closeunadj is
# not, so close / closeunadj steps by the ratio. The step is only as good as the prices' rounding
# (three decimals). The two rows come from one delivery when their lastupdated is the same; from
# two, a step can also be an unrepaired restatement, so the traded price has to confirm it.
SPLITS_SQL = f"""
INSERT INTO checked_actions ({COLUMNS})
WITH {_PRICES},
sent AS (
    SELECT ticker, date, max(lastupdated) AS sent_at FROM (
        SELECT ticker, date, lastupdated FROM sep FINAL WHERE ticker IN {{tickers:Array(String)}}
        UNION ALL
        SELECT ticker, date, lastupdated FROM sfp FINAL WHERE ticker IN {{tickers:Array(String)}}
    ) GROUP BY ticker, date
),
moves AS (
    SELECT px.*, (c / cu) / (prev_c / prev_cu) AS step,
        1.2 * 0.0005 * (1 / c + 1 / cu + 1 / prev_c + 1 / prev_cu) + 1e-3 AS tolerance,
        cu / prev_cu AS jump
    FROM px WHERE prev_date IS NOT NULL
),
vendor AS (
    SELECT ticker, date, if(uniqExact(value) = 1 AND min(value) > 0, min(value), NULL) AS ratio,
        toDate(max(lastupdated)) AS sent_day
    FROM actions FINAL
    WHERE action = 'split' AND ticker IN {{tickers:Array(String)}}
    GROUP BY ticker, date
),
first_rows AS (SELECT ticker, min(date) AS first_date FROM px GROUP BY ticker),
placed AS (
    SELECT v.ticker AS ticker, v.date AS date, v.ratio AS ratio, v.sent_day AS sent_day, p.date AS trade_date
    FROM (SELECT vendor.* FROM vendor INNER JOIN first_rows USING (ticker) WHERE vendor.date > first_date) AS v
    ASOF INNER JOIN px AS p ON p.ticker = v.ticker AND p.date >= v.date
),
candidates AS (
    SELECT ticker, date, ratio, sent_day, trade_date, 1 AS is_recorded,
        count() OVER (PARTITION BY ticker, trade_date) AS on_day
    FROM placed
    UNION ALL
    SELECT ticker, date, NULL, NULL, date, 0, 1
    FROM moves
    WHERE abs(step - 1) > tolerance AND (ticker, date) NOT IN (SELECT ticker, trade_date FROM placed)
),
judged AS (
    SELECT x.ticker AS ticker, x.date AS date, x.ratio AS ratio, x.sent_day AS sent_day,
        x.trade_date AS trade_date, m.cu AS closeunadj, m.step AS step,
        a.sent_at = b.sent_at AS one_delivery,
        abs(m.step - 1) <= m.tolerance AS no_step,
        -- The traded price moved by about the ratio: less is left of the move with it than without.
        abs(log(m.jump * ifNull(x.ratio, m.step))) < abs(log(m.jump)) / 2 AS price_confirms,
        multiIf(
            x.is_recorded AND x.on_day > 1, 'recorded',
            isNull(x.ratio) AND x.is_recorded AND no_step, 'the vendor gives no ratio',
            isNull(x.ratio) AND (one_delivery OR price_confirms), 'found in the prices',
            isNull(x.ratio), 'a step between two deliveries that the traded price does not show',
            abs(m.step / x.ratio - 1) <= m.tolerance, 'recorded',
            no_step AND price_confirms, 'recorded, the vendor did not adjust its prices',
            no_step, 'recorded, but no price shows it',
            one_delivery, 'the vendor adjusted its prices by another ratio',
            'recorded, prices from two deliveries') AS reason
    FROM candidates AS x
    INNER JOIN moves AS m ON m.ticker = x.ticker AND m.date = x.trade_date
    LEFT JOIN sent AS a ON a.ticker = m.ticker AND a.date = m.date
    LEFT JOIN sent AS b ON b.ticker = m.ticker AND b.date = m.prev_date
),
fresh AS (
    SELECT j.*, s.found AS s_found, s.value AS s_value, s.status AS s_status, s.reason AS s_reason,
        s.previous_value AS s_previous, s.trade_date AS s_trade_date, s.closeunadj AS s_closeunadj,
        -- Checked once: an applied split stays until the vendor sends another ratio.
        ifNull(s.status = 'applied' AND if(isNull(j.ratio), isNull(s.vendor_value),
            abs(j.ratio / s.vendor_value - 1) <= {RATIO_TOLERANCE}), 0) AS keep,
        multiIf(
            keep, s.value,
            j.reason IN ('found in the prices', 'the vendor adjusted its prices by another ratio'), j.step,
            j.ratio) AS value,
        if(keep, s.reason, j.reason) AS new_reason,
        multiIf(
            keep, 'applied',
            j.reason IN ('recorded, but no price shows it',
                         'a step between two deliveries that the traded price does not show'), 'not_applied',
            isNull(value), 'unknown', 'applied') AS status
    FROM judged AS j
    LEFT JOIN stored AS s ON s.ticker = j.ticker AND s.date = j.date AND s.action = 'split'
)
SELECT ticker, date, 'split', value, status, reason, ratio, sent_day, 1,
    if(keep OR isNull(s_found) OR (value <=> s_value), s_previous, s_value), trade_date, closeunadj
FROM (SELECT * EXCEPT (reason, new_reason), new_reason AS reason FROM fresh) AS n
{_CHANGED}
"""

# arrayProduct of an empty array is 0 in ClickHouse, so a product here starts from 1.
AMOUNTS_SQL = f"""
INSERT INTO checked_actions ({COLUMNS})
WITH {_PRICES},
first_rows AS (SELECT ticker, min(date) AS first_date FROM px GROUP BY ticker),
splits AS (
    SELECT ticker, groupArray((date, assumeNotNull(value))) AS ratios
    FROM stored WHERE action = 'split' AND status = 'applied' GROUP BY ticker
),
vendor AS (
    -- One dividend can be listed under several company names, with one amount.
    SELECT ticker, date, 'dividend' AS action, toDate(max(lastupdated)) AS sent_day,
        multiIf(uniqExact(value) > 1, 'the vendor gives several amounts',
                NOT ifNull(min(value) > 0, 0), 'the vendor gives no amount', 'recorded') AS reason,
        if(reason = 'recorded', min(value), NULL) AS amount
    FROM actions AS a FINAL
    WHERE a.action = 'dividend' AND ticker IN {{tickers:Array(String)}}
    GROUP BY ticker, date
    UNION ALL
    -- `spinoff` holds the shares received and `spinoffdividend` their dollar value, per company.
    SELECT ticker, date, 'spinoff', toDate(max(sent)),
        if(countIf(NOT ifNull(dollars > 0, 0)) > 0, 'the vendor gives no amount', 'recorded') AS reason,
        if(reason = 'recorded', sum(dollars), NULL)
    FROM (
        SELECT ticker, date, contraticker, max(lastupdated) AS sent,
            maxIf(value, action = 'spinoffdividend') AS dollars
        FROM actions FINAL
        WHERE action IN ('spinoff', 'spinoffdividend') AND ticker IN {{tickers:Array(String)}}
        GROUP BY ticker, date, contraticker
    )
    GROUP BY ticker, date
),
placed AS (
    SELECT v.ticker AS ticker, v.date AS date, v.action AS action, v.sent_day AS sent_day,
        v.reason AS reason, v.amount AS amount, p.date AS trade_date, p.cu AS closeunadj
    FROM (SELECT vendor.* FROM vendor INNER JOIN first_rows USING (ticker) WHERE vendor.date > first_date) AS v
    ASOF INNER JOIN px AS p ON p.ticker = v.ticker AND p.date >= v.date
),
fresh AS (
    SELECT p.ticker AS ticker, p.date AS date, p.action AS action, p.sent_day AS sent_day, p.reason AS reason,
        p.amount AS amount, p.trade_date AS trade_date, p.closeunadj AS closeunadj, s.found AS s_found, s.value AS s_value, s.status AS s_status, s.reason AS s_reason,
        s.previous_value AS s_previous, s.trade_date AS s_trade_date, s.closeunadj AS s_closeunadj,
        arrayProduct(arrayPushFront(arrayMap(x -> x.2, arrayFilter(
            x -> x.1 > p.date AND x.1 <= p.sent_day, r.ratios)), 1.)) AS split_factor,
        p.amount * split_factor AS as_paid,
        ifNull(abs(as_paid - s.value) <= {AMOUNT_ROUNDING} * (if(split_factor = 1, 0, split_factor)
            + if(s.split_factor = 1, 0, s.split_factor))
            + s.value * if(split_factor = s.split_factor, 1e-9, {RATIO_TOLERANCE}), 0) AS keep,
        if(keep, s.value, as_paid) AS value,
        if(isNull(value), 'unknown', 'applied') AS status
    FROM placed AS p
    LEFT JOIN splits AS r ON r.ticker = p.ticker
    LEFT JOIN stored AS s ON s.ticker = p.ticker AND s.date = p.date AND s.action = p.action
)
SELECT ticker, date, action, value, status, reason, amount, sent_day, split_factor,
    if(isNull(s_found) OR (value <=> s_value), s_previous, s_value), trade_date, closeunadj
FROM fresh AS n
{_CHANGED}
"""

#: Both returns of a day between the same two rows. The vendor's own prices have three decimals, so
#: `rounding` is how far that alone can put its return off.
COMPARE_SQL = """
WITH v AS (
    SELECT ticker, date, toFloat64(closeadj) AS ca,
        lagInFrame(toFloat64(closeadj)) OVER w AS prev_ca, lagInFrame(toNullable(date)) OVER w AS prev_date
    FROM daily_prices FINAL WHERE ticker IN {tickers:Array(String)}
    WINDOW w AS (PARTITION BY ticker ORDER BY date ROWS BETWEEN 1 PRECEDING AND CURRENT ROW)
),
t AS (
    SELECT ticker, date, total_return, 1 AS found FROM daily_total_return FINAL
    WHERE ticker IN {tickers:Array(String)}
),
e AS (
    SELECT ticker, trade_date AS date,
        arrayStringConcat(arraySort(groupArray(concat(action, ' ', ifNull(toString(value), 'unknown'),
            ' (', reason, ')'))), '; ') AS events
    FROM checked_actions FINAL WHERE ticker IN {tickers:Array(String)} GROUP BY ticker, date
)
SELECT v.ticker AS ticker, v.date AS date, t.total_return AS exact, v.ca / v.prev_ca - 1 AS vendor,
    abs(exact - vendor) AS difference,
    0.0005 * (1 / v.ca + 1 / v.prev_ca) * (1 + vendor) AS rounding,
    ifNull(t.found, 0) AS is_built, ifNull(e.events, '') AS events
FROM v LEFT JOIN t ON t.ticker = v.ticker AND t.date = v.date
LEFT JOIN e ON e.ticker = v.ticker AND e.date = v.date
WHERE v.prev_date IS NOT NULL AND v.ca > 0 AND v.prev_ca > 0
"""


def _summary(result: Any) -> Dict[str, str]:
    return getattr(result, "summary", None) or {}


def record(client, tickers: Sequence[str]) -> int:
    """Record the events of ``tickers`` in ``checked_actions``; the number of rows written.

    Splits first: an amount as paid needs the splits after it.
    """
    written = 0
    for sql in (SPLITS_SQL, AMOUNTS_SQL):
        summary = _summary(client.command(sql, parameters={"tickers": list(tickers)}, settings=SETTINGS))
        written += int(summary.get("written_rows", 0))
    return written


def build(populator, tickers: Sequence[str], start: date, end: date) -> List[Any]:
    """Record the events of ``tickers``, then build their ``daily_total_return`` pieces in the range.

    The populate's own steps for one table, which it would leave out because it is on hold: the
    populate lock, the view from its file, the event list's fingerprints, the lineage driver.
    """
    from sigmarail import fingerprints, lineage

    client = populator.client
    today = getattr(populator, "_lineage_today", None) or date.today()
    with lineage.populate_lock(populator._lineage_lock_path()):
        began = time.monotonic()
        rows = record(client, tickers)
        print(f"checked_actions: {rows:,} rows written in {time.monotonic() - began:.1f} s", flush=True)
        spec = next(s for s in discover_transform_specs(modules=populator.modules) if s.target == TARGET)
        others = [s for s in populator._get_transform_specs(None) if s.target != TARGET]
        register_transform_view(client, spec)
        effective = lineage.effective_today(client, today)
        plans = [p for p in fingerprints.source_plans([*others, spec]) if p.table == STEPS]
        fingerprints.fingerprint_source(client, plans[0], effective, settings=populator._populate_query_settings())
        driver = lineage.Driver(populator, [spec], [*others, spec], effective, today,
                                bodies=populator._view_bodies(), log=lambda line: print(line, flush=True))
        driver.run(manual=(start, end, list(tickers)))
    return driver.results


def compare(client, tickers: Sequence[str], show: int = 200) -> Dict[str, Any]:
    """Set the stored daily returns beside those from the vendor's ``closeadj``.

    ``listed`` holds the differences. ``unknown_days`` holds the days with no return of ours, with
    their events: an event with no known value is not a mismatch.
    """
    params = {"tickers": list(tickers)}
    settings = {"join_use_nulls": 1, "max_memory_usage": 4_000_000_000}
    totals = client.query(
        "SELECT count(), countIf(is_built = 0), countIf(is_built = 1 AND isNull(exact)), "
        "quantileExact(0.5)(difference), max(difference), "
        f"countIf(difference > {LIST_OVER}), countIf(difference > {LIST_OVER} AND difference <= rounding) "
        f"FROM ({COMPARE_SQL})", parameters=params, settings=settings).result_rows[0]
    listed = client.query(
        "SELECT ticker, date, exact, vendor, difference, events "
        f"FROM ({COMPARE_SQL}) WHERE difference > {LIST_OVER} AND difference > rounding "
        "ORDER BY difference DESC, ticker, date "
        f"LIMIT {int(show)}", parameters=params, settings=settings).result_rows
    unknown_days = client.query(
        f"SELECT ticker, date, vendor, events FROM ({COMPARE_SQL}) WHERE is_built = 1 AND isNull(exact) "
        "ORDER BY ticker, date", parameters=params, settings=settings).result_rows
    names = ("days", "not_built", "unknown", "median", "maximum", "over", "over_from_rounding")
    return {**dict(zip(names, totals)), "listed": listed, "unknown_days": unknown_days}


def _tickers(args: argparse.Namespace) -> List[str]:
    names = args.tickers.split(",") if args.tickers else open(args.tickers_file, encoding="utf-8").read().split()
    tickers = sorted({name.strip() for name in names if name.strip()})
    if not tickers:
        raise SystemExit("No tickers given.")
    return tickers


def _peak_memory(client, since: str) -> Optional[int]:
    """The largest memory of one query on the server since ``since``; ``None`` when it keeps no log."""
    client.command("SYSTEM FLUSH LOGS")
    return client.query(
        "SELECT max(memory_usage) FROM system.query_log WHERE type != 'QueryStart' "
        "AND event_time >= toDateTime({since:String}) AND current_database = currentDatabase() "
        f"AND (query LIKE '%{TARGET}%' OR query LIKE '%checked_action%')",
        parameters={"since": since}).result_rows[0][0]


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="sigmarail-exact-returns", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("build", "record events and build daily_total_return (writes)"),
                       ("compare", "compare the returns with the vendor's closeadj (reads only)")):
        command = commands.add_parser(name, help=text)
        which = command.add_mutually_exclusive_group(required=True)
        which.add_argument("--tickers", help="comma-separated tickers")
        which.add_argument("--tickers-file", help="a file of tickers separated by spaces or lines")
        if name == "build":
            command.add_argument("--start-date", type=date.fromisoformat, default=date(1990, 1, 1))
            command.add_argument("--end-date", type=date.fromisoformat, default=date.today())
        else:
            command.add_argument("--show", type=int, default=200, help="the most differences to list")
    args = parser.parse_args(argv)
    tickers = _tickers(args)

    if args.command == "compare":
        from sigmarail.database import get_client

        found = compare(get_client(), tickers, args.show)
        print(f"{found['days']:,} daily returns; {found['not_built']:,} not built, {found['unknown']:,} unknown")
        if found["median"] is not None:
            print(f"difference: median {found['median']:.5%}, maximum {found['maximum']:.5%}; "
                  f"{found['over']:,} over {LIST_OVER:.1%}, {found['over_from_rounding']:,} of them within "
                  "the rounding of the vendor's prices")
        for ticker, day, exact, vendor, difference, events in found["listed"]:
            print(f"{ticker}\t{day}\tours {exact:.5%}\tvendor {vendor:.5%}\t{events}")
        hidden = found["over"] - found["over_from_rounding"] - len(found["listed"])
        if hidden:
            print(f"{hidden:,} more differences not listed; raise --show")
        if found["unknown_days"]:
            print("No return of ours, not a mismatch:")
        for ticker, day, vendor, events in found["unknown_days"]:
            print(f"{ticker}\t{day}\tvendor {vendor:.5%}\t"
                  f"{events or 'no traded price, or a gap of more than 400 days'}")
        return 0

    from sigmarail.populate import DataPopulator

    populator = DataPopulator()
    client = populator.client
    since = str(client.query("SELECT toString(now())").result_rows[0][0])
    began = time.monotonic()
    build(populator, tickers, args.start_date, args.end_date)
    seconds = time.monotonic() - began
    rows = client.query(f"SELECT count() FROM {TARGET} FINAL WHERE ticker IN {{tickers:Array(String)}}",
                        parameters={"tickers": tickers}).result_rows[0][0]
    peak = _peak_memory(client, since)
    print(f"{len(tickers):,} tickers, {rows:,} rows in {seconds:.1f} s; peak memory of one query "
          + (f"{peak / 1e6:,.0f} MB" if peak else "not recorded"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
