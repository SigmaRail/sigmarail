"""A screen's daily components, computed on demand from its range membership (ADR 0052 rule 1).

One statement: the screen's membership over the range (``query_range_to_sql``, ADR 0051
rule 4), read from a few calendar days before the range so its first session has a prior
session, joined to the screener rows of the same date (``FINAL``). Nothing is stored.

Per session D in the range (prior session = the previous ``daily_price_sequence`` session):

=============================  ===========================================================
``members``                    members on D
``entries``, ``exits``         members on D not members on the prior session; the reverse
``ew_return``                  mean of ``closeadj(D) / closeadj(prior) - 1`` over the prior
                               session's members priced on both sessions; unknown if none
``ew_unpriced``                prior-session members that mean leaves out
``rs_rating_p10`` .. ``p90``   exact inclusive quantiles of members' ``rs_rating``
``rs_rating_known``            members with a known ``rs_rating``
``classification_pit_members`` members whose row has ``classification_pit`` true (ADR 0047)
=============================  ===========================================================

:func:`sector_components_sql` gives members, entries and exits by the rows' point-in-time
``sector`` and ``security_type`` (ADR 0052 rule 2); exits use the prior session's row.
``ew_return`` is an evaluation convention, equal weight held from the prior session
(ADR 0052 rule 3), not a strategy rule.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sigmarail_spec.lang import Query

from .lang.query_range_sql import query_range_to_sql

SCREENER = "screener_price_tech_daily"
# Calendar days of membership read before the range, so its first session finds its prior
# session (the longest US market closure since 1997 is four sessions).
PRIOR_DAYS = 14

_PREAMBLE = f"""
WITH
    m AS (SELECT date, ticker FROM ({{membership}})),
    sessions AS (
        SELECT date, trade_day_num AS n FROM daily_price_sequence FINAL
        WHERE date BETWEEN {{{{range_start:Date}}}} AND {{{{range_end:Date}}}}
    ),
    days AS (
        SELECT s.date AS date, p.date AS prior
        FROM sessions AS s LEFT JOIN sessions AS p ON p.n + 1 = s.n
        WHERE s.date BETWEEN {{{{components_start:Date}}}} AND {{{{range_end:Date}}}}
    ),
    scr AS (
        SELECT date, ticker, closeadj, rs_rating, classification_pit, sector, security_type FROM {SCREENER} FINAL
        WHERE date BETWEEN {{{{range_start:Date}}}} AND {{{{range_end:Date}}}} AND ticker IN (SELECT ticker FROM m)
    )"""


def _bind(query: Query, start: date, end: date, params: dict[str, Any] | None) -> tuple[str, dict[str, Any]]:
    membership, values = query_range_to_sql(query, start=start - timedelta(days=PRIOR_DAYS), end=end, params=params)
    return membership, {**values, "components_start": start.isoformat()}


def components_sql(
    query: Query, *, start: date, end: date, params: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """SQL returning one row of ADR 0052 components per session in ``[start, end]``."""
    membership, values = _bind(query, start, end, params)
    sql = _PREAMBLE.format(membership=membership) + """,
    cur AS (SELECT d.date AS date, d.prior AS prior, m.ticker AS ticker FROM days AS d INNER JOIN m ON m.date = d.date),
    was AS (SELECT d.date AS date, d.prior AS prior, m.ticker AS ticker FROM days AS d INNER JOIN m ON m.date = d.prior),
    held AS (
        SELECT c.date AS date, count() AS members,
            countIf(isNull(pm.ticker)) AS entries,
            countIf(isNotNull(x.rs_rating)) AS rs_known,
            quantilesExactInclusiveIf(0.1, 0.25, 0.5, 0.75, 0.9)(x.rs_rating, isNotNull(x.rs_rating)) AS rs_q,
            countIf(x.classification_pit) AS pit
        FROM cur AS c
        LEFT JOIN m AS pm ON pm.date = c.prior AND pm.ticker = c.ticker
        LEFT JOIN scr AS x ON x.date = c.date AND x.ticker = c.ticker
        GROUP BY c.date
    ),
    gone AS (
        SELECT w.date AS date,
            countIf(isNull(cm.ticker)) AS exits,
            avgIf(a.closeadj / b.closeadj - 1, isNotNull(a.closeadj) AND isNotNull(b.closeadj) AND b.closeadj > 0) AS ew,
            countIf(NOT (isNotNull(a.closeadj) AND isNotNull(b.closeadj) AND b.closeadj > 0)) AS unpriced
        FROM was AS w
        LEFT JOIN m AS cm ON cm.date = w.date AND cm.ticker = w.ticker
        LEFT JOIN scr AS a ON a.date = w.date AND a.ticker = w.ticker
        LEFT JOIN scr AS b ON b.date = w.prior AND b.ticker = w.ticker
        GROUP BY w.date
    )
SELECT d.date AS date,
    toUInt32(ifNull(h.members, 0)) AS members, toUInt32(ifNull(h.entries, 0)) AS entries,
    toUInt32(ifNull(g.exits, 0)) AS exits,
    if(isFinite(g.ew), g.ew, NULL) AS ew_return, toUInt32(ifNull(g.unpriced, 0)) AS ew_unpriced,
    if(h.rs_known > 0, h.rs_q[1], NULL) AS rs_rating_p10, if(h.rs_known > 0, h.rs_q[2], NULL) AS rs_rating_p25,
    if(h.rs_known > 0, h.rs_q[3], NULL) AS rs_rating_p50, if(h.rs_known > 0, h.rs_q[4], NULL) AS rs_rating_p75,
    if(h.rs_known > 0, h.rs_q[5], NULL) AS rs_rating_p90,
    toUInt32(ifNull(h.rs_known, 0)) AS rs_rating_known, toUInt32(ifNull(h.pit, 0)) AS classification_pit_members
FROM days AS d
LEFT JOIN held AS h ON h.date = d.date
LEFT JOIN gone AS g ON g.date = d.date
ORDER BY date
SETTINGS join_use_nulls = 1
"""
    return sql, values


def sector_components_sql(
    query: Query, *, start: date, end: date, params: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """SQL returning members, entries and exits per session, sector and security type (ADR 0052 rule 2)."""
    membership, values = _bind(query, start, end, params)
    sql = _PREAMBLE.format(membership=membership) + """,
    flows AS (
        SELECT d.date AS date, x.sector AS sector, x.security_type AS security_type,
            1 AS member, if(pm.ticker = '', 1, 0) AS entry, 0 AS exit_
        FROM days AS d
        INNER JOIN m ON m.date = d.date
        LEFT JOIN m AS pm ON pm.date = d.prior AND pm.ticker = m.ticker
        LEFT JOIN scr AS x ON x.date = d.date AND x.ticker = m.ticker
        UNION ALL
        SELECT d.date AS date, y.sector AS sector, y.security_type AS security_type, 0, 0, 1
        FROM days AS d
        INNER JOIN m AS w ON w.date = d.prior
        LEFT JOIN m AS cm ON cm.date = d.date AND cm.ticker = w.ticker
        LEFT JOIN scr AS y ON y.date = d.prior AND y.ticker = w.ticker
        WHERE cm.ticker = ''
    )
SELECT date, sector, security_type,
    toUInt32(sum(member)) AS members, toUInt32(sum(entry)) AS entries, toUInt32(sum(exit_)) AS exits
FROM flows
GROUP BY date, sector, security_type
ORDER BY date, sector, security_type
SETTINGS join_use_nulls = 0
"""
    return sql, values


__all__ = ["PRIOR_DAYS", "components_sql", "sector_components_sql"]
