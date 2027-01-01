"""Record the checked event list, build ``daily_total_return`` for some tickers, and check it (#1682).

``build`` records the splits, dividends and spinoffs of the given tickers in ``checked_actions``,
then replaces their ``daily_total_return`` rows. The table's view is
``on_hold``, so the populate leaves it out and this command is the only thing that fills it.
``compare`` reads only: it sets each stored return beside the one from the vendor's ``closeadj``.

An amount as paid is the vendor's amount times every split between the event and the day the
vendor sent it, because the vendor divides past amounts by later splits. A recorded amount stays
when the vendor's new one differs by no more than rounding, and when the vendor sends none.

An event the vendor no longer lists stays in ``checked_actions`` as ``withdrawn``, and a second row
for one split as ``superseded``. Neither is applied. The nightly load never asks again for past events,
so ``build`` lists the applied ones that no adjusted price shows: only a full ACTIONS load settles them.
An event whose row is gone from ``actions`` after such a load is withdrawn when the prices don't show it either.

Both tables are keyed by ``permaticker``, which ``admitted_tickers`` alone gives, and hold the current
ticker on every row. A renamed stock's recorded events are found by it and take the new ticker, with
the amounts they have.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from datetime import date
from typing import Any, Dict, List, Optional, Sequence

from sigmarail import component_fill, lineage
from sigmarail.build_id import build_id_text
from sigmarail.fingerprints import table_shape
from sigmarail.transform_sql import register_transform_view

TARGET = "daily_total_return"
MAX_MEMORY_GB = 4.0

#: The vendor rounds a dollar amount to five decimals: the most one amount can be off by.
AMOUNT_ROUNDING = 0.5e-5
#: Two split ratios closer than this, relatively, are the same ratio sent again.
RATIO_TOLERANCE = 5e-6
#: The vendor can divide past amounts by a split up to this many days before or after its date.
SPLIT_LAG_DAYS = 7
#: A dividend listed again with the same amount this many days away, or fewer, can be the same one moved.
MOVED_DAYS = 10
#: A step in the adjusted prices smaller than this, either way, is no larger than a day's movement, so
#: the traded price can't tell whether it is a split.
DECIDABLE_STEP = 1.25
#: A return further than this from the vendor's is listed.
LIST_OVER = 0.001

#: Building more stocks than this, counting those already built, needs the owner's reason (--approved).
UNAPPROVED_TICKERS = component_fill.MAX_TYPED

COLUMNS = ("permaticker, ticker, date, action, value, status, reason, vendor_value, vendor_sent, split_factor, "
           "previous_value, trade_date, closeunadj")

#: ClickHouse settings of the recorder and the comparison: a missing row of a LEFT JOIN reads as NULL.
#: Aggregating in key order matters for memory: reading with FINAL, ClickHouse otherwise keeps one hash
#: table per monthly partition, 2.3 GiB for 25 stocks' first dates against 0.4.
SETTINGS = {"join_use_nulls": 1, "max_memory_usage": int(MAX_MEMORY_GB * 1e9), "optimize_aggregation_in_order": 1}

_STOCKS = """
stocks AS (
    SELECT permaticker, ticker FROM admitted_tickers WHERE ticker IN {tickers:Array(String)}
)"""

# Runs first: from here on every recorded event of a stock has its current ticker.
RENAME_SQL = f"""
INSERT INTO checked_actions ({COLUMNS})
WITH {_STOCKS}
SELECT c.permaticker, i.ticker, c.date, c.action, c.value, c.status, c.reason, c.vendor_value, c.vendor_sent,
    c.split_factor, c.previous_value, c.trade_date, c.closeunadj
FROM (SELECT * FROM checked_actions FINAL WHERE permaticker IN (SELECT permaticker FROM stocks)) AS c
INNER JOIN stocks AS i ON i.permaticker = c.permaticker
WHERE c.ticker != i.ticker
"""

_PRICES = f"""{_STOCKS},
px AS (
    SELECT ticker, date, cu, c, ca,
        lagInFrame(toNullable(date)) OVER w AS prev_date,
        lagInFrame(cu) OVER w AS prev_cu,
        lagInFrame(c) OVER w AS prev_c,
        lagInFrame(ca) OVER w AS prev_ca
    FROM (
        SELECT ticker, date, toFloat64(assumeNotNull(closeunadj)) AS cu, toFloat64(assumeNotNull(close)) AS c,
            toFloat64(closeadj) AS ca
        FROM daily_prices FINAL
        WHERE ticker IN {{tickers:Array(String)}} AND closeunadj > 0 AND close > 0
    )
    WINDOW w AS (PARTITION BY ticker ORDER BY date ROWS BETWEEN 1 PRECEDING AND CURRENT ROW)
),
stored AS (
    SELECT *, 1 AS found FROM checked_actions FINAL WHERE permaticker IN (SELECT permaticker FROM stocks)
),
-- The loader only adds rows to `actions`, so an event the vendor took back is still there. `listed`
-- leaves such a row out when the stored data proves it: a later delivery covers its date and has other
-- rows of its ticker; or has none, and the vendor's adjusted prices don't show the event; or a later
-- delivery lists the same dividend on a nearby date, and the adjusted prices show only that one. A
-- delivery covers the dates between its first and last rows; one of a single day covers nothing.
deliveries AS (
    SELECT lastupdated AS sent_at, min(date) AS from_date, max(date) AS to_date
    FROM actions FINAL GROUP BY sent_at HAVING from_date < to_date
),
sent_rows AS (
    SELECT ticker, date, toString(action) AS event, value, contraticker, lastupdated
    FROM actions FINAL
    WHERE ticker IN {{tickers:Array(String)}} AND action IN ('split', 'dividend', 'spinoff', 'spinoffdividend')
),
-- The recorded events that `actions` has no row for any more, as after a full load without them.
missing AS (
    SELECT ticker, date, toString(action) AS event, vendor_value AS value,
        toDateTime(vendor_sent, 'America/New_York') + 86399 AS lastupdated  -- the end of that day: only a later day's delivery counts
    FROM stored
    WHERE isNotNull(vendor_sent) AND status NOT IN ('withdrawn', 'superseded')
        AND (ticker, date, toString(action)) NOT IN (
            SELECT ticker, date, if(event = 'spinoffdividend', 'spinoff', event) FROM sent_rows)
),
covers AS (
    SELECT r.ticker AS ticker, r.date AS date, r.lastupdated AS lastupdated,
        max((r.ticker, d.sent_at) IN (
            SELECT ticker, lastupdated FROM actions FINAL WHERE ticker IN {{tickers:Array(String)}})) AS has_ticker
    FROM (SELECT ticker, date, lastupdated FROM sent_rows
        UNION DISTINCT SELECT ticker, date, lastupdated FROM missing) AS r CROSS JOIN deliveries AS d
    WHERE d.sent_at > r.lastupdated AND r.date BETWEEN d.from_date AND d.to_date
    GROUP BY ticker, date, lastupdated
),
-- closeadj / close steps on the day of a dividend or spinoff, close / closeunadj on that of a split. An event is
-- absent when they don't step and one of its size would be well over the prices' rounding.
seen AS (
    SELECT e.ticker AS ticker, e.date AS date, e.event AS event, e.amount AS amount, e.sent_at AS sent_at,
        p.date AS trade_date,
        0.0006 * (1 / p.c + 1 / p.prev_c
            + if(e.event = 'split', 1 / p.cu + 1 / p.prev_cu, 1 / p.ca + 1 / p.prev_ca)) + 1e-5 AS slack,
        abs(if(e.event = 'split', (p.c / p.cu) / (p.prev_c / p.prev_cu),
            (p.ca / p.c) / (p.prev_ca / p.prev_c)) - 1) AS shift,
        if(e.event = 'split', abs(e.amount - 1), least(e.amount, e.amount * p.c / p.cu) / p.prev_c) AS size,
        ifNull(shift > slack, 0) AS is_shown,
        ifNull(shift <= slack AND size > 2 * slack, 0) AS is_absent
    FROM (
        -- `spinoff` holds a share ratio, `spinoffdividend` the dollars.
        SELECT ticker, date, if(s.event = 'spinoffdividend', 'spinoff', s.event) AS event, min(value) AS amount,
            max(lastupdated) AS sent_at
        FROM sent_rows AS s WHERE s.event != 'spinoff' GROUP BY ticker, date, event
        UNION ALL
        SELECT ticker, date, event, value, lastupdated FROM missing
    ) AS e
    ASOF INNER JOIN px AS p ON p.ticker = e.ticker AND p.date >= e.date
    WHERE p.prev_date IS NOT NULL
),
-- The same amount on two nearby dates, from two deliveries: `date` is the one sent first.
pairs AS (
    SELECT o.ticker AS ticker, o.date AS date, n.date AS other_date, o.is_absent AND n.is_shown AS is_moved,
        NOT (o.is_shown AND n.is_shown) AS is_unproved
    FROM (SELECT * FROM seen WHERE event = 'dividend' AND amount > 0) AS o
    INNER JOIN (SELECT * FROM seen WHERE event = 'dividend' AND amount > 0) AS n ON n.ticker = o.ticker
    WHERE n.sent_at > o.sent_at AND n.date != o.date AND abs(n.date - o.date) <= {MOVED_DAYS}
        AND abs(n.amount - o.amount) <= {2 * AMOUNT_ROUNDING}
),
listed AS (
    SELECT r.ticker AS ticker, r.date AS date, r.event AS action, r.value AS value,
        r.contraticker AS contraticker, r.lastupdated AS lastupdated
    FROM sent_rows AS r LEFT JOIN covers AS c ON c.ticker = r.ticker AND c.date = r.date AND c.lastupdated = r.lastupdated
    WHERE NOT ifNull(c.has_ticker = 1, 0)
        AND NOT (isNotNull(c.has_ticker) AND (r.ticker, r.date, if(r.event = 'spinoffdividend', 'spinoff', r.event))
            IN (SELECT ticker, date, event FROM seen WHERE is_absent))
        AND NOT (r.event = 'dividend' AND (r.ticker, r.date) IN (SELECT ticker, date FROM pairs WHERE is_moved))
),
-- A missing event the vendor took back: a later delivery covers its date, or lists it on a nearby one, and
-- the adjusted prices don't show it.
dropped AS (
    SELECT ticker, date, event FROM missing
    WHERE ((ticker, date, lastupdated) IN (SELECT ticker, date, lastupdated FROM covers)
            AND (ticker, date, event) IN (SELECT ticker, date, event FROM seen WHERE is_absent))
        OR (event = 'dividend' AND (ticker, date) IN (SELECT ticker, date FROM pairs WHERE is_moved))
),
first_rows AS (SELECT ticker, min(date) AS first_date FROM px GROUP BY ticker)"""

# The vendor's own split of a day shows in its prices: close is split-adjusted and closeunadj is
# not, so close / closeunadj steps by the ratio. The step is only as good as the prices' rounding
# (three decimals).
_SPLIT_DAYS = """
steps AS (
    SELECT px.*, (c / cu) / (prev_c / prev_cu) AS step,
        1.2 * 0.0005 * (1 / c + 1 / cu + 1 / prev_c + 1 / prev_cu) + 1e-3 AS tolerance,
        abs(step - 1) > tolerance AS is_step,
        cu / prev_cu AS jump
    FROM px WHERE prev_date IS NOT NULL
),
vendor AS (
    SELECT ticker, date, if(uniqExact(value) = 1 AND min(value) > 0, min(value), NULL) AS ratio,
        isNull(ratio) AND count(value) > 0 AS is_unclear,  -- several ratios, or one that can't be
        toDate(max(lastupdated)) AS sent_day
    FROM listed WHERE action = 'split'
    GROUP BY ticker, date
),
placed AS (
    SELECT v.ticker AS ticker, v.date AS date, v.ratio AS ratio, v.is_unclear AS is_unclear, v.sent_day AS sent_day, p.date AS trade_date
    FROM (SELECT vendor.* FROM vendor INNER JOIN first_rows USING (ticker) WHERE vendor.date > first_date) AS v
    ASOF INNER JOIN px AS p ON p.ticker = v.ticker AND p.date >= v.date
)"""

# Runs before the next two: a retired split must not count in an amount as paid.
RETIRE_SQL = f"""
INSERT INTO checked_actions ({COLUMNS})
WITH {_PRICES},
{_SPLIT_DAYS},
judged AS (
    SELECT s.*,
        s.action = 'split' AND (s.ticker, s.trade_date) IN (SELECT ticker, trade_date FROM placed) AS is_replaced,
        s.action = 'split' AND (s.ticker, s.date) IN (SELECT ticker, date FROM steps WHERE is_step) AS is_in_prices,
        (s.ticker, s.date) IN (SELECT ticker, date FROM steps) AS has_prices,
        (s.ticker, s.date, toString(s.action)) IN (
            SELECT ticker, date, if(event = 'spinoffdividend', 'spinoff', event) FROM sent_rows
            UNION ALL SELECT ticker, date, event FROM dropped) AS is_dropped
    FROM stored AS s
    WHERE s.status NOT IN ('withdrawn', 'superseded')
        AND (s.ticker, s.date, toString(s.action)) NOT IN (
            SELECT ticker, date, if(action = 'spinoffdividend', 'spinoff', action) FROM listed)
)
SELECT permaticker, ticker, date, action, value, if(is_replaced, 'superseded', 'withdrawn'),
    multiIf(is_replaced, 'the vendor lists the split of this trading day under another date',
            isNull(vendor_sent), 'the prices no longer show it', 'the vendor no longer lists it'),
    vendor_value, vendor_sent, split_factor, previous_value, trade_date, closeunadj
FROM judged
WHERE is_replaced OR (NOT is_in_prices AND if(isNull(vendor_sent), has_prices, is_dropped))
"""

#: Written only when something other than the version changed, so a second run writes nothing.
_CHANGED = """
WHERE isNull(s_found)
   OR NOT (n.value <=> s_value) OR n.status != s_status OR n.reason != s_reason
   OR n.trade_date != s_trade_date OR n.closeunadj != s_closeunadj"""

# A step the vendor does not list is a split when the traded price moved by it too, and none when the next
# day undoes it, when its two days came in different deliveries, or when it makes the day's move more
# than twice the traded one. Where the traded price can't decide, as for every step no larger than an
# ordinary day's movement, the event is unknown.
SPLITS_SQL = f"""
INSERT INTO checked_actions ({COLUMNS})
WITH {_PRICES},
{_SPLIT_DAYS},
sent AS (
    SELECT ticker, date, max(lastupdated) AS sent_at FROM (
        SELECT ticker, date, lastupdated FROM sep FINAL WHERE ticker IN {{tickers:Array(String)}}
        UNION ALL
        SELECT ticker, date, lastupdated FROM sfp FINAL WHERE ticker IN {{tickers:Array(String)}}
    ) GROUP BY ticker, date
),
moves AS (
    SELECT *,
        -- The traded price moved by about the step: less is left of the move with it than without.
        max(is_step AND abs(log(jump * step)) < abs(log(jump)) / 2) OVER w AS is_traded_near,
        is_step AND (abs(step * lagInFrame(if(is_step, step, 1.)) OVER w - 1) <= tolerance
            OR abs(step * leadInFrame(if(is_step, step, 1.)) OVER w - 1) <= tolerance) AS is_undone
    FROM steps
    WINDOW w AS (PARTITION BY ticker ORDER BY date ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING)
),
candidates AS (
    SELECT p.ticker AS ticker, p.date AS date, ifNull(p.ratio, if(p.is_unclear, NULL, s.value)) AS ratio, p.ratio AS vendor_ratio,
        p.is_unclear AS is_unclear,
        p.sent_day AS sent_day, p.trade_date AS trade_date, 1 AS is_recorded,
        count() OVER (PARTITION BY p.ticker, p.trade_date) AS on_day
    FROM placed AS p
    -- Listed again without a ratio, a split keeps the one it had.
    LEFT JOIN stored AS s ON s.ticker = p.ticker AND s.date = p.date AND s.action = 'split'
    UNION ALL
    SELECT ticker, date, NULL, NULL, 0, NULL, date, 0, 1
    FROM moves
    WHERE is_step AND (ticker, date) NOT IN (SELECT ticker, trade_date FROM placed)
),
judged AS (
    SELECT x.ticker AS ticker, x.date AS date, x.ratio AS ratio, x.vendor_ratio AS vendor_ratio,
        x.is_unclear AS is_unclear, x.sent_day AS sent_day,
        x.trade_date AS trade_date, x.is_recorded AS is_recorded, m.tolerance AS tolerance, m.cu AS closeunadj, m.step AS step,
        a.sent_at = b.sent_at AS one_delivery,
        NOT m.is_step AS no_step,
        abs(log(m.step)) <= log({DECIDABLE_STEP}) AS is_small,
        abs(log(m.jump * ifNull(x.ratio, m.step))) < abs(log(m.jump)) / 2 AS price_confirms,
        NOT one_delivery OR abs(log(m.jump)) < abs(log(m.jump * m.step)) / 2 AS price_contradicts,
        multiIf(
            x.is_recorded AND x.on_day > 1, 'recorded',
            isNull(x.ratio) AND x.is_unclear AND no_step, 'the vendor gives several ratios, or none above 0',
            isNull(x.ratio) AND x.is_recorded AND no_step, 'the vendor gives no ratio',
            isNull(x.ratio) AND m.is_undone AND m.is_traded_near,
                'a step in the adjusted prices that the next day undoes and the traded price shows',
            isNull(x.ratio) AND m.is_undone, 'a step in the adjusted prices that the next day undoes',
            isNull(x.ratio) AND is_small AND NOT (x.is_recorded AND price_confirms),
                'a step in the adjusted prices no larger than a day can move the price',
            isNull(x.ratio) AND price_confirms, 'found in the prices',
            isNull(x.ratio) AND price_contradicts, 'a step in the adjusted prices that the traded price does not show',
            isNull(x.ratio), 'a step in the adjusted prices that the traded price neither shows nor rules out',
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
        -- Checked once: an applied split stays until the vendor sends another ratio, or for one the
        -- vendor gives no ratio for, until the prices show another.
        ifNull(s.status = 'applied' AND multiIf(
            isNotNull(j.vendor_ratio), abs(j.vendor_ratio / s.vendor_value - 1) <= {RATIO_TOLERANCE},
            j.is_recorded AND NOT j.is_unclear, isNotNull(s.value),
            j.reason = 'found in the prices' AND abs(j.step / s.value - 1) <= j.tolerance), 0) AS keep,
        multiIf(
            keep, s.value,
            j.reason IN ('found in the prices', 'the vendor adjusted its prices by another ratio'), j.step,
            j.ratio) AS value,
        if(keep, s.reason, j.reason) AS new_reason,
        multiIf(
            keep, 'applied',
            j.reason IN ('recorded, but no price shows it',
                         'a step in the adjusted prices that the next day undoes',
                         'a step in the adjusted prices that the traded price does not show'), 'not_applied',
            isNull(value), 'unknown', 'applied') AS status
    FROM judged AS j
    LEFT JOIN stored AS s ON s.ticker = j.ticker AND s.date = j.date AND s.action = 'split'
)
SELECT i.permaticker, n.ticker, n.date, 'split', value, status, reason, vendor_ratio, sent_day, 1,
    if(keep OR isNull(s_found) OR (value <=> s_value), s_previous, s_value), trade_date, closeunadj
FROM (SELECT * EXCEPT (reason, new_reason), new_reason AS reason FROM fresh) AS n
INNER JOIN stocks AS i ON i.ticker = n.ticker
{_CHANGED}
"""

# arrayProduct of an empty array is 0 in ClickHouse, so a product here starts from 1.
AMOUNTS_SQL = f"""
INSERT INTO checked_actions ({COLUMNS})
WITH {_PRICES},
splits AS (
    SELECT ticker, groupArray((date, ratio)) AS ratios
    FROM (
        SELECT ticker, date, assumeNotNull(value) AS ratio FROM stored WHERE action = 'split' AND status = 'applied'
        UNION ALL
        -- Listed, but its price day is not loaded yet: past amounts can be divided by it already.
        SELECT l.ticker, l.date, assumeNotNull(min(l.value))
        FROM listed AS l INNER JOIN (SELECT ticker, max(date) AS last_date FROM px GROUP BY ticker) AS p ON p.ticker = l.ticker
        WHERE l.action = 'split' AND l.date > p.last_date
        GROUP BY l.ticker, l.date
        HAVING uniqExact(l.value) = 1 AND min(l.value) > 0
    )
    GROUP BY ticker
),
vendor AS (
    -- One dividend can be listed under several company names, with one amount.
    SELECT ticker, date, 'dividend' AS action, toDate(max(lastupdated)) AS sent_day,
        multiIf(uniqExact(value) > 1, 'the vendor gives several amounts',
                NOT ifNull(min(value) > 0, 0), 'the vendor gives no amount', 'recorded') AS reason,
        if(reason = 'recorded', min(value), NULL) AS amount
    FROM listed AS a
    WHERE a.action = 'dividend'
    GROUP BY ticker, date
    UNION ALL
    -- `spinoff` holds the shares received and `spinoffdividend` their dollar value, per company.
    SELECT ticker, date, 'spinoff', toDate(max(sent)),
        if(countIf(NOT ifNull(dollars > 0, 0)) > 0, 'the vendor gives no amount', 'recorded') AS reason,
        if(reason = 'recorded', sum(dollars), NULL)
    FROM (
        SELECT ticker, date, contraticker, max(lastupdated) AS sent,
            maxIf(value, action = 'spinoffdividend') AS dollars
        FROM listed
        WHERE action IN ('spinoff', 'spinoffdividend')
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
    SELECT p.ticker AS ticker, p.date AS date, p.action AS action, p.sent_day AS sent_day,
        p.amount AS amount, p.trade_date AS trade_date, p.closeunadj AS closeunadj, s.found AS s_found,
        s.value AS s_value, s.status AS s_status, s.reason AS s_reason, s.previous_value AS s_previous,
        s.trade_date AS s_trade_date, s.closeunadj AS s_closeunadj,
        -- The splits up to the day the amount was sent; then up to a week later and a week earlier.
        arrayMap(lag -> arrayProduct(arrayPushFront(arrayMap(x -> x.2, arrayFilter(
            x -> x.1 > p.date AND x.1 <= p.sent_day + lag, r.ratios)), 1.)),
            [0, {SPLIT_LAG_DAYS}, -{SPLIT_LAG_DAYS}]) AS factors,
        -- The recorded amount again, but for rounding; 0 when by none of them. The other two count
        -- only against an amount sent before that week, which no split of the week can have divided.
        arrayFirst((f, n) -> ifNull((n = 1 OR s.vendor_sent < p.sent_day - {SPLIT_LAG_DAYS})
            AND abs(p.amount * f - s.value) <= {AMOUNT_ROUNDING} * (if(f = 1, 0, f)
                + if(s.split_factor = 1, 0, s.split_factor))
                + s.value * if(f = s.split_factor, 1e-9, {RATIO_TOLERANCE}), 0),
            factors, arrayEnumerate(factors)) AS same_factor,
        if(same_factor > 0, same_factor, factors[1]) AS split_factor,
        same_factor > 0 OR (isNull(p.amount) AND isNotNull(s.value)) AS keep,
        if(keep, s.value, p.amount * split_factor) AS value,
        if(keep, 'recorded', p.reason) AS reason,
        if(isNull(value), 'unknown', 'applied') AS status
    FROM placed AS p
    LEFT JOIN splits AS r ON r.ticker = p.ticker
    LEFT JOIN stored AS s ON s.ticker = p.ticker AND s.date = p.date AND s.action = p.action
)
SELECT i.permaticker, n.ticker, n.date, n.action, value, status, reason, amount, sent_day, split_factor,
    if(isNull(s_found) OR (value <=> s_value), s_previous, s_value), trade_date, closeunadj
FROM fresh AS n
INNER JOIN stocks AS i ON i.ticker = n.ticker
{_CHANGED}
"""

#: The applied events the vendor may have taken back without the stored data proving it: no adjusted price
#: shows them, or `actions` has no row for one and the prices don't show it for certain, or a dividend of the same amount is listed on a nearby date and not both show.
UNPROVED_SQL = f"""
WITH {_PRICES}
SELECT s.ticker, s.date, toString(s.action), s.value
FROM stored AS s
WHERE s.status = 'applied' AND (
    (s.ticker, s.date, toString(s.action)) IN (SELECT ticker, date, event FROM seen WHERE is_absent)
    OR ((s.ticker, s.date, toString(s.action)) IN (SELECT ticker, date, event FROM missing)
        AND (s.ticker, s.date, toString(s.action)) NOT IN (SELECT ticker, date, event FROM seen WHERE is_shown))
    OR (s.action = 'dividend' AND (s.ticker, s.date) IN (SELECT ticker, date FROM pairs WHERE is_unproved)))
ORDER BY s.ticker, s.date, s.action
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


def require_identities(client, tickers: Sequence[str]) -> None:
    """Stop unless ``admitted_tickers`` gives each ticker one ``permaticker`` that no other ticker has.

    Otherwise two stocks' rows would have the same ``(permaticker, date)`` or ``(ticker, date)``."""
    params = {"tickers": list(tickers)}
    rows = client.query(
        "SELECT ticker, permaticker FROM admitted_tickers WHERE ticker IN {tickers:Array(String)} OR permaticker IN "
        "(SELECT permaticker FROM admitted_tickers WHERE ticker IN {tickers:Array(String)}) ORDER BY ticker, permaticker",
        parameters=params).result_rows
    held = Counter(ticker for ticker, _ in rows)
    ids = Counter(permaticker for _, permaticker in rows)
    wrong = [f"{ticker} is not in admitted_tickers" for ticker in tickers if ticker not in held]
    wrong += [f"{ticker} has permaticker {permaticker or '(none)'}" for ticker, permaticker in rows
              if not permaticker or held[ticker] > 1 or ids[permaticker] > 1]
    if wrong:
        raise SystemExit("Nothing was written: each ticker needs one permaticker of its own in admitted_tickers. "
                         + "; ".join(wrong))


def record(client, tickers: Sequence[str]) -> int:
    """Record the events of ``tickers`` in ``checked_actions``; the number of rows written.

    Splits before amounts: an amount as paid needs the splits after it. At most
    ``component_fill.BATCH_TICKERS`` stocks go in one statement, which bounds its memory.
    """
    written = 0
    size = component_fill.BATCH_TICKERS
    for first in range(0, len(tickers), size):
        for sql in (RENAME_SQL, RETIRE_SQL, SPLITS_SQL, AMOUNTS_SQL):
            done = client.command(sql, parameters={"tickers": list(tickers[first:first + size])}, settings=SETTINGS)
            written += int(done.summary["written_rows"])
    return written


def unproved(client, tickers: Sequence[str]) -> List[Sequence[Any]]:
    """The applied events of ``tickers`` that the vendor may have taken back (``UNPROVED_SQL``)."""
    found: List[Sequence[Any]] = []
    size = component_fill.BATCH_TICKERS
    for first in range(0, len(tickers), size):
        found += client.query(UNPROVED_SQL, parameters={"tickers": list(tickers[first:first + size])},
                              settings=SETTINGS).result_rows
    return found


def _require_approval(client, tickers: Sequence[str], approved: Optional[str]) -> None:
    """Refuse to take the table past ``UNAPPROVED_TICKERS`` stocks, in one run or several, without a reason."""
    if (approved or "").strip():
        return
    stocks = client.query(
        f"SELECT uniqExact(permaticker) FROM (SELECT DISTINCT permaticker FROM {TARGET} "
        "UNION ALL SELECT permaticker FROM admitted_tickers WHERE ticker IN {tickers:Array(String)})",
        parameters={"tickers": list(tickers)}).result_rows[0][0]
    if stocks > UNAPPROVED_TICKERS:
        raise SystemExit(f"{TARGET} would hold {stocks:,} stocks with those already built; more than "
                         f"{UNAPPROVED_TICKERS:,} needs the owner's yes: give the reason with --approved.")


def build(populator, tickers: Sequence[str], start: date, end: date, approved: Optional[str] = None) -> Dict[str, int]:
    """Record the events of ``tickers``, then replace their ``daily_total_return`` rows in the range.

    The rows are written as the screener's component tables are (:mod:`sigmarail.component_fill`):
    batches of at most 250 stocks and one year, by inserts only. It records no pieces in ``build_state``,
    so the first populate after the table comes off hold builds it again. A day recorded as loaded gets
    its date piece again from the new rows; ``component_fill --record-dates`` records a day first.
    """
    client = component_fill.Meter(populator.client)
    settings = {**populator._populate_query_settings(), **component_fill.memory_settings(MAX_MEMORY_GB)}
    build_id = populator.build_id
    run = build_id_text(build_id)
    with lineage.populate_lock(populator._lineage_lock_path()):
        require_identities(populator.client, tickers)
        _require_approval(populator.client, tickers, approved)
        began = time.monotonic()
        events = record(client, tickers)
        memory = [used for _, used in client.commands]
        print(f"checked_actions: {events:,} rows written in {time.monotonic() - began:.1f} s, "
              f"{max(memory) / 1e6:,.0f} MB", flush=True)
        doubtful = unproved(populator.client, tickers)
        if doubtful:
            print(f"{len(doubtful):,} applied events that the vendor's adjusted prices don't show; "
                  "they may have been withdrawn:")
        for ticker, day, action, value in doubtful:
            print(f"{ticker}\t{day}\t{action} {value:g}", flush=True)
        spec = component_fill.specs_of([TARGET])[TARGET]
        register_transform_view(populator.client, spec)
        pieces = component_fill.pieces_sql(TARGET, component_fill.typed_sql(tickers), start, end, ("daily_prices",),
                                           key=table_shape(populator.client, TARGET)[0])
        component_fill.plan(populator.client, run, TARGET, pieces, settings)
        rows = markers = 0
        parts = 1
        before = component_fill.recorded_days(populator.client, TARGET)
        for batch in component_fill.batches(populator.client, run, TARGET, done=False):
            done = component_fill.fill_batch(populator.client, spec, batch, build_id, settings, parts)
            parts = done.parts
            rows, markers = rows + done.rows, markers + done.markers
            memory.append(done.memory)
            print(f"  {batch.start} to {batch.end}, {batch.tickers} stocks: {done.rows:,} rows, "
                  f"{done.markers:,} markers, {done.seconds:.1f} s, {done.memory / 1e6:,.0f} MB", flush=True)
        component_fill.renew_days(populator, TARGET, before, settings)
    return {"events": events, "rows": rows, "markers": markers, "memory": max(memory)}


def compare(client, tickers: Sequence[str], show: int = 200) -> Dict[str, Any]:
    """Set the stored daily returns beside those from the vendor's ``closeadj``.

    ``listed`` holds the differences. ``unknown_days`` holds the days with no return of ours, with
    their events: an event with no known value is not a mismatch.
    """
    params = {"tickers": list(tickers)}
    settings = SETTINGS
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
    if len(tickers) > component_fill.MAX_TYPED:
        raise SystemExit(f"At most {component_fill.MAX_TYPED} tickers a run.")
    return tickers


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
            command.add_argument("--approved", metavar="REASON", help="the owner's reason; needed when the table "
                                 f"would hold more than {UNAPPROVED_TICKERS:,} stocks")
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

    began = time.monotonic()
    done = build(DataPopulator(), tickers, args.start_date, args.end_date, args.approved)
    seconds = time.monotonic() - began
    rate = f", {seconds / done['rows'] * 1e6:.1f} s a million rows" if done["rows"] else ""
    print(f"{len(tickers):,} tickers: {done['rows']:,} rows, {done['markers']:,} markers, {seconds:.1f} s{rate}; "
          f"peak memory of one query {done['memory'] / 1e6:,.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
