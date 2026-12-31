"""Stored screen membership and its daily rollup (ADR 0051, 0052, 0053; issue #257).

* :meth:`ScreenStore.register` stores a mask (``sigmarail_spec.lang.screen_mask``) in
  ``screen_registry`` with the saved screen or strategy revision that uses it. A mask with
  no stored session is queued: the next :meth:`ScreenStore.refresh` backfills it over the
  screener's full history.
* A mask's ``first_session``..``last_session`` in the registry is the span whose stored rows
  are valid. Anything that may change rows shrinks it first and only widens it once the rows
  are written, so a run that stops partway leaves the damaged range outside the span and the
  next refresh rebuilds it:

  - :meth:`ScreenStore.invalidate_from` runs in populate before the screener, or a sibling
    table a mask reads (ADR 0071 rule 2), rewrites rows
    from a date (ADR 0051 rule 6): every span ends the session before it.
  - :meth:`ScreenStore.rebuild` recomputes one mask over a date range, one calendar year at a
    time (membership, then the rollups, which read 30 days back and so stay independent per
    year). It shrinks the span before its first delete and advances it after each year.

* :meth:`ScreenStore.refresh` runs after the screener in populate: it drops expired masks
  (ADR 0051 rule 5), backfills queued ones, and rebuilds every other mask from the session
  after its span through the latest session. One mask's failure is logged and reported; the
  other masks still run. A mask that reads a component table without one of those sessions
  waits, its rows and span unchanged, for the next refresh (#1682).
* :func:`bucket_rows` reads a mask's rollup in calendar buckets (ADR 0053).

Masks with history nodes (ADR 0039) are registered but not built: ADR 0114 rule 3 lowers them
over a range for counting, but stored membership still skips them, so no backfill starts, and
:meth:`ScreenStore.refresh` logs each one it skips.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sigmarail_spec.lang import parse_query
from sigmarail_spec.lang.screen_mask import canonical_mask, mask_query, screen_hash, screen_mask

from sigmarail import ch_deletes
from sigmarail.lang.query_range_sql import has_history, query_range_to_sql
from sigmarail.lang.query_sql import query_tables
from sigmarail.screener_sessions import component_tables, unloaded_sessions

logger = logging.getLogger(__name__)

SCREENER = "screener_price_tech_daily"
REGISTRY = "screen_registry"
REFS = "screen_refs"
MEMBERSHIP = "screen_membership"
METRICS = "screen_metrics_daily"
SECTORS = "screen_metrics_sector_daily"
UNREFERENCED_DAYS = 30
# Calendar days read before a range so its first session finds its prior session.
PRIOR_SESSION_DAYS = 30
BUCKETS = ("session", "week", "month", "quarter", "year")
MAX_POINTS = 260
# A sql_hash is computed from the statement of this probe range, so it changes only when
# lowering changes, not with the range itself.
_PROBE = (date(2000, 1, 3), date(2000, 1, 7))


class SessionNotLoaded(RuntimeError):
    """A table the mask reads lacks a session of the range: built now, its members would be wrong."""


@dataclass(frozen=True)
class Registered:
    screen_hash: str
    mask: dict
    sql_hash: str
    first_session: Optional[date]
    last_session: Optional[date]
    saved_refs: Tuple[str, ...]
    run_refs: Tuple[str, ...]
    unreferenced_since: Optional[datetime]


def sql_hash(mask: dict) -> str:
    """sha256 of the mask's range statement text (parameters are placeholders)."""
    query = parse_query(mask_query(mask))
    if has_history(query):
        return ""
    text, _ = query_range_to_sql(query, start=_PROBE[0], end=_PROBE[1])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


_RANGE = "screen_hash = {h:String} AND date BETWEEN {lo:Date} AND {hi:Date}"


def year_chunks(start: date, end: date) -> List[Tuple[date, date]]:
    """``[start, end]`` split at calendar years: one membership partition per insert."""
    out, lo = [], start
    while lo <= end:
        hi = min(end, date(lo.year, 12, 31))
        out.append((lo, hi))
        lo = hi + timedelta(days=1)
    return out


METRICS_SQL = f"""
INSERT INTO {METRICS} (screen_hash, date, members, entries, exits, ew_return, ew_unpriced,
    rs_rating_p10, rs_rating_p25, rs_rating_p50, rs_rating_p75, rs_rating_p90, rs_rating_known,
    classification_pit_members)
WITH
    sessions AS (
        SELECT date, trade_day_num AS n FROM daily_price_sequence FINAL
        WHERE date BETWEEN {{lo:Date}} - {PRIOR_SESSION_DAYS} AND {{hi:Date}}
    ),
    days AS (
        SELECT s.date AS date, p.date AS prior
        FROM sessions AS s LEFT JOIN sessions AS p ON p.n + 1 = s.n
        WHERE s.date BETWEEN {{lo:Date}} AND {{hi:Date}}
    ),
    m AS (
        SELECT date, ticker FROM {MEMBERSHIP}
        WHERE screen_hash = {{h:String}} AND date BETWEEN {{lo:Date}} - {PRIOR_SESSION_DAYS} AND {{hi:Date}}
    ),
    scr AS (
        SELECT date, ticker, closeadj, rs_rating, classification_pit FROM {SCREENER} FINAL
        WHERE date BETWEEN {{lo:Date}} - {PRIOR_SESSION_DAYS} AND {{hi:Date}} AND ticker IN (SELECT ticker FROM m)
    ),
    cur AS (
        SELECT d.date AS date, d.prior AS prior, m.ticker AS ticker FROM days AS d INNER JOIN m ON m.date = d.date
    ),
    was AS (
        SELECT d.date AS date, d.prior AS prior, m.ticker AS ticker FROM days AS d INNER JOIN m ON m.date = d.prior
    ),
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
    left_ AS (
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
SELECT {{h:String}}, d.date,
    toUInt32(ifNull(h.members, 0)), toUInt32(ifNull(h.entries, 0)), toUInt32(ifNull(l.exits, 0)),
    if(isFinite(l.ew), l.ew, NULL), toUInt32(ifNull(l.unpriced, 0)),
    if(h.rs_known > 0, h.rs_q[1], NULL), if(h.rs_known > 0, h.rs_q[2], NULL), if(h.rs_known > 0, h.rs_q[3], NULL),
    if(h.rs_known > 0, h.rs_q[4], NULL), if(h.rs_known > 0, h.rs_q[5], NULL),
    toUInt32(ifNull(h.rs_known, 0)), toUInt32(ifNull(h.pit, 0))
FROM days AS d
LEFT JOIN held AS h ON h.date = d.date
LEFT JOIN left_ AS l ON l.date = d.date
SETTINGS join_use_nulls = 1
"""

SECTORS_SQL = f"""
INSERT INTO {SECTORS} (screen_hash, date, sector, security_type, members, entries, exits)
WITH
    sessions AS (
        SELECT date, trade_day_num AS n FROM daily_price_sequence FINAL
        WHERE date BETWEEN {{lo:Date}} - {PRIOR_SESSION_DAYS} AND {{hi:Date}}
    ),
    days AS (
        SELECT s.date AS date, p.date AS prior
        FROM sessions AS s LEFT JOIN sessions AS p ON p.n + 1 = s.n
        WHERE s.date BETWEEN {{lo:Date}} AND {{hi:Date}}
    ),
    m AS (
        SELECT date, ticker FROM {MEMBERSHIP}
        WHERE screen_hash = {{h:String}} AND date BETWEEN {{lo:Date}} - {PRIOR_SESSION_DAYS} AND {{hi:Date}}
    ),
    scr AS (
        SELECT date, ticker, sector, security_type FROM {SCREENER} FINAL
        WHERE date BETWEEN {{lo:Date}} - {PRIOR_SESSION_DAYS} AND {{hi:Date}} AND ticker IN (SELECT ticker FROM m)
    ),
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
SELECT {{h:String}}, date, sector, security_type,
    toUInt32(sum(member)), toUInt32(sum(entry)), toUInt32(sum(exit_))
FROM flows
GROUP BY date, sector, security_type
SETTINGS join_use_nulls = 0
"""


class ScreenStore:
    """Registry, membership and rollup of stored screens, over one ClickHouse client."""

    def __init__(self, client: Any, *, settings: Optional[Dict[str, Any]] = None):
        self.client = client
        self.settings = settings or {}
        self._stamp: Optional[datetime] = None

    def _query(self, sql: str, params: Optional[Dict[str, Any]] = None) -> List[Sequence[Any]]:
        return self.client.query(sql, parameters=params or {}, settings=self.settings).result_rows

    # --- registry (ADR 0051 rules 3 and 5) ---------------------------------------------------

    def registered(self) -> List[Registered]:
        """Every registered mask, with its span from the registry and its references from
        ``screen_refs`` (ADR 0051 rule 3)."""
        rows = self._query(
            f"SELECT screen_hash, mask, sql_hash, first_session, last_session "
            f"FROM {REGISTRY} FINAL ORDER BY screen_hash"
        )
        refs = {str(h): (tuple(sorted(saved)), tuple(sorted(runs)), int(ended), last_end)
                for h, saved, runs, ended, last_end in self._reference_rows()}
        out = []
        for h, m, s, f, l in rows:
            saved, runs, ended, last_end = refs.get(str(h), ((), (), 0, None))
            since = _naive(last_end) if ended and not saved and not runs else None
            out.append(Registered(str(h), json.loads(m), str(s), _date(f), _date(l), saved, runs, since))
        return out

    def _reference_rows(self) -> List[Sequence[Any]]:
        """Each mask's references, aggregated from ``screen_refs``.

        Until the table is created (an Operator step before the first registration), there are
        no references: no mask counts as unreferenced, so the nightly refresh drops nothing.
        """
        try:
            return self._query(
                f"SELECT screen_hash, groupArrayIf(ref, NOT run AND referenced), groupArrayIf(ref, run), "
                f"countIf(NOT run AND NOT referenced), maxIf(ended_at, NOT run AND NOT referenced) "
                f"FROM {REFS} FINAL GROUP BY screen_hash")
        except Exception as exc:
            if "UNKNOWN_TABLE" not in str(exc):
                raise
            logger.warning("%s does not exist yet; reading every mask as having no references", REFS)
            return []

    def get(self, screen_hash_: str) -> Optional[Registered]:
        return next((r for r in self.registered() if r.screen_hash == screen_hash_), None)

    def span(self, screen_hash_: str) -> Optional[Tuple[Optional[date], Optional[date]]]:
        """One mask's valid span from the registry alone, or None when it is not registered.
        Readers of stored facts need no references."""
        rows = self._query(
            f"SELECT first_session, last_session FROM {REGISTRY} FINAL WHERE screen_hash = {{h:String}}",
            {"h": screen_hash_},
        )
        return (_date(rows[0][0]), _date(rows[0][1])) if rows else None

    def _version(self) -> datetime:
        """A row version that grows with every write, even two in one millisecond."""
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if self._stamp is not None and now <= self._stamp:
            now = self._stamp + timedelta(milliseconds=1)
        self._stamp = now
        return now

    def _write(self, r: Registered, *, grain: str = "ticker") -> None:
        now = self._version()
        # References live in screen_refs; the registry row holds the mask and its span.
        self.client.insert(REGISTRY, [[
            r.screen_hash, canonical_mask(r.mask), r.sql_hash, grain, r.first_session, r.last_session, now,
        ]], column_names=["screen_hash", "mask", "sql_hash", "grain", "first_session", "last_session", "updated_at"])

    def _write_ref(self, screen_hash_: str, ref: str, *, run: bool, ended_at: Optional[datetime] = None) -> None:
        self.client.insert(REFS, [[screen_hash_, ref, run, ended_at is None, ended_at, self._version()]],
                           column_names=["screen_hash", "ref", "run", "referenced", "ended_at", "updated_at"])

    def _span(self, r: Registered, first: Optional[date], last: Optional[date], *, sql: Optional[str] = None) -> Registered:
        """Write ``r`` with the valid span ``first``..``last`` (both None: nothing valid)."""
        if first is None or last is None or last < first:
            first = last = None
        out = Registered(r.screen_hash, r.mask, r.sql_hash if sql is None else sql, first, last,
                         r.saved_refs, r.run_refs, r.unreferenced_since)
        self._write(out)
        return out

    def invalidate_from(self, day: date, table: str = SCREENER) -> List[str]:
        """Rows of ``table`` from ``day`` on are about to change: spans end before it (ADR 0051 rule 6).

        Called before the screener rewrites them, so a populate that stops after the screener
        and before :meth:`refresh` still leaves the next refresh to rebuild from ``day``. A
        rewrite of the spine shrinks every mask; a rewrite of a sibling table, or of a
        component of the spine (#1682), shrinks the masks that read it (ADR 0071 rule 2).
        Returns the masks whose span shrank.
        """
        shrunk = []
        for r in self.registered():
            if r.last_session is not None and r.last_session >= day and (
                    table == SCREENER or table in query_tables(parse_query(mask_query(r.mask)))):
                self._span(r, r.first_session, day - timedelta(days=1))
                shrunk.append(r.screen_hash)
        if shrunk:
            logger.info("Stored screens invalidated from %s by %s: %d mask(s)", day, table, len(shrunk))
        return shrunk

    def register(
        self, query: dict, *, ref: str, run: bool = False, defs: Optional[dict] = None, params: Optional[dict] = None,
    ) -> str:
        """Register the query's mask for ``ref`` (a saved screen, a revision, or a run's revision).

        Writes only a ``screen_refs`` row, and the registry row of a mask seen for the first time
        (with no span: queued for its backfill). It never rewrites a known registry row, whose
        span only populate writes (ADR 0051 rule 3). A reference already registered is no write.
        """
        mask = screen_mask(query, defs=defs, params=params)
        h = screen_hash(mask)
        known = self.get(h)
        if known is None:
            self._write(Registered(h, mask, sql_hash(mask), None, None, (), (), None))
        elif ref in (known.run_refs if run else known.saved_refs):
            return h
        self._write_ref(h, ref, run=run)
        return h

    def unreference(self, screen_hash_: str, ref: str, *, now: Optional[datetime] = None) -> None:
        """A saved screen or current revision stops referencing the mask (a run reference stays)."""
        known = self.get(screen_hash_)
        if known is None or ref not in known.saved_refs:
            return
        self._write_ref(screen_hash_, ref, run=False, ended_at=(now or datetime.now(timezone.utc)).replace(tzinfo=None))

    def expired(self, *, now: Optional[datetime] = None) -> List[str]:
        """Masks no saved screen, current revision or run references for 30 days (ADR 0051 rule 5)."""
        cutoff = (now or datetime.now(timezone.utc)).replace(tzinfo=None) - timedelta(days=UNREFERENCED_DAYS)
        return [r.screen_hash for r in self.registered()
                if not r.saved_refs and not r.run_refs and r.unreferenced_since is not None
                and _naive(r.unreferenced_since) <= cutoff]

    def drop(self, screen_hash_: str) -> None:
        """Remove an expired mask's rows and its registry row."""
        for table in (SECTORS, METRICS, MEMBERSHIP, REFS, REGISTRY):
            ch_deletes.delete_and_wait(
                self.client, lambda sql, p: self._query(sql, p), table,
                "screen_hash = {h:String}", {"h": screen_hash_},
            )
        logger.info("Dropped expired screen %s", screen_hash_)

    # --- membership and rollup (ADR 0051 rule 4, ADR 0052) ------------------------------------

    def rebuild(self, screen_hash_: str, start: date, end: date) -> int:
        """Recompute one mask's membership and rollup on ``[start, end]``; returns member rows written.

        A range that would leave a gap next to the valid span is widened to close it. The span
        is shrunk to end before ``start`` before the first delete and advanced after each year,
        so a stop partway leaves the rest for the next refresh. Raises :class:`SessionNotLoaded`,
        having changed nothing, when a table the mask reads lacks a session of the range.
        """
        known = self.get(screen_hash_)
        if known is None:
            raise KeyError(f"screen {screen_hash_} is not registered")
        query = parse_query(mask_query(known.mask))
        if has_history(query):
            raise NotImplementedError("stored membership skips masks with history nodes (ADR 0114 rule 3)")
        valid_first, valid_last = known.first_session, known.last_session
        if valid_last is not None and start > valid_last + timedelta(days=1):
            logger.info("Screen %s: rebuild widened to start %s, after the valid span", screen_hash_, valid_last + timedelta(days=1))
            start = valid_last + timedelta(days=1)
        if valid_first is not None and end < valid_first - timedelta(days=1):
            logger.info("Screen %s: rebuild widened to end %s, before the valid span", screen_hash_, valid_first - timedelta(days=1))
            end = valid_first - timedelta(days=1)
        self._require_loaded(query, start, end)
        # The rollup of the first session after the range reads the range's last membership.
        rollup_end = end
        if valid_last is not None and end < valid_last:
            rollup_end = self._next_session(end, valid_last) or end
        keep_first = valid_first if valid_first is not None and valid_first < start else None
        current = self._span(known, keep_first, start - timedelta(days=1) if keep_first else None)
        rows = 0
        started = time.monotonic()
        for lo, hi in year_chunks(start, end):
            part = {"h": screen_hash_, "lo": lo, "hi": hi}
            self._delete(MEMBERSHIP, part)
            sql, values = query_range_to_sql(query, start=lo, end=hi)
            self.client.command(
                f"INSERT INTO {MEMBERSHIP} (screen_hash, date, ticker, position) "
                f"SELECT {{screen_hash_param:String}}, date, ticker, position FROM ({sql})",
                parameters={**values, "screen_hash_param": screen_hash_}, settings=self.settings,
            )
            rows += int(self._query(f"SELECT count() FROM {MEMBERSHIP} WHERE {_RANGE}", part)[0][0])
            self._rollup({"h": screen_hash_, "lo": lo, "hi": rollup_end if hi == end else hi})
            current = self._span(current, keep_first or start, hi)
        first = min(d for d in (valid_first, start) if d is not None)
        last = max(d for d in (valid_last, end) if d is not None)
        self._span(current, first, last, sql=sql_hash(known.mask))
        logger.info("Screen %s rebuilt %s..%s: %d member row(s) in %.0f s",
                    screen_hash_, start, end, rows, time.monotonic() - started)
        return rows

    def _require_loaded(self, query: Any, start: date, end: date) -> None:
        if not component_tables(query):
            return
        sessions = [_date(d) for (d,) in self._query(
            f"SELECT DISTINCT date FROM {SCREENER} WHERE date >= {{lo:Date}} AND date <= {{hi:Date}}",
            {"lo": start, "hi": end})]
        for table, day in unloaded_sessions(query, sessions, self._query).values():
            raise SessionNotLoaded(f"{table} has no rows for {day}")

    def _delete(self, table: str, span: Dict[str, Any]) -> None:
        ch_deletes.delete_and_wait(self.client, lambda sql, p: self._query(sql, p), table, _RANGE, span)

    def _rollup(self, span: Dict[str, Any]) -> None:
        """Rewrite the daily and sector rollups on one span (at most a year, ADR 0052)."""
        for table, statement in ((METRICS, METRICS_SQL), (SECTORS, SECTORS_SQL)):
            self._delete(table, span)
            self.client.command(statement, parameters=span, settings=self.settings)

    def _next_session(self, after: date, upto: date) -> Optional[date]:
        (nxt,) = self._query(
            "SELECT min(date) FROM daily_price_sequence FINAL WHERE date > {a:Date} AND date <= {b:Date}",
            {"a": after, "b": upto},
        )[0]
        nxt = _date(nxt)
        return nxt if nxt is not None and nxt > after and nxt <= upto else None

    def screener_span(self) -> Tuple[Optional[date], Optional[date]]:
        lo, hi = self._query(f"SELECT min(date), max(date) FROM {SCREENER}")[0]
        return _date(lo), _date(hi)

    def refresh(self, *, now: Optional[datetime] = None) -> Dict[str, str]:
        """The populate step after the screener (ADR 0051 rules 5 and 6). Returns hash -> outcome.

        Every built mask is rebuilt from the session after its valid span (which
        :meth:`invalidate_from` shrank to before the screener's rewrite) through the latest
        session; a mask whose ``sql_hash`` changed is rebuilt over its whole span; a queued mask
        is backfilled. A mask that fails is reported as ``failed: ...``, one whose tables lack a
        session as ``waits: ...``, and the rest still run.
        """
        outcome: Dict[str, str] = {}
        for h in self.expired(now=now):
            outcome[h] = self._guarded(h, lambda h=h: self.drop(h) or "dropped")
        first, latest = self.screener_span()
        if latest is None:
            return outcome
        for r in self.registered():
            if r.screen_hash not in outcome:
                outcome[r.screen_hash] = self._guarded(r.screen_hash, lambda r=r: self._refresh_one(r, first, latest))
        for h, what in sorted(outcome.items()):
            log = logger.error if what.startswith("failed") else logger.warning if what.startswith("waits") else logger.info
            log("SCREEN %s: %s", h[:12], what)
        return outcome

    def _refresh_one(self, r: Registered, first: Optional[date], latest: date) -> str:
        query = parse_query(mask_query(r.mask))
        if has_history(query):
            logger.warning("Screen %s has history nodes; stored membership skips them (ADR 0114 rule 3)", r.screen_hash)
            return "skipped: history nodes"
        if r.first_session is None or r.last_session is None:
            start = first
        elif sql_hash(r.mask) != r.sql_hash:
            start = r.first_session
        else:
            start = r.last_session + timedelta(days=1)
        if start is None or start > latest:
            return "current"
        self.rebuild(r.screen_hash, start, latest)
        return f"rebuilt {start}..{latest}"

    @staticmethod
    def _guarded(screen_hash_: str, step) -> str:
        try:
            return step()
        except SessionNotLoaded as exc:
            return f"waits: {exc}"
        except Exception as exc:  # one mask must not stop the others or the nightly
            logger.exception("Screen %s failed", screen_hash_)
            return f"failed: {type(exc).__name__}: {exc}"[:300]


# --- bucketed reads (ADR 0053) -----------------------------------------------------------------

_BUCKET_START = {
    "session": "date", "week": "toMonday(date)", "month": "toStartOfMonth(date)",
    "quarter": "toStartOfQuarter(date)", "year": "toStartOfYear(date)",
}
_BUCKET_END = {
    "session": "date", "week": "toMonday(date) + 6", "month": "toLastDayOfMonth(date)",
    "quarter": "addDays(addQuarters(toStartOfQuarter(date), 1), -1)", "year": "addDays(addYears(toStartOfYear(date), 1), -1)",
}
_SESSIONS_PER = {"session": 1, "week": 5, "month": 21, "quarter": 63, "year": 252}


def pick_bucket(sessions: int) -> str:
    """The finest bucket with at most MAX_POINTS points for a range of ``sessions`` sessions."""
    for bucket in BUCKETS:
        if -(-sessions // _SESSIONS_PER[bucket]) <= MAX_POINTS:
            return bucket
    return "year"


def bucket_sql(bucket: str) -> str:
    """One row per bucket of a mask's rollup in ``[lo, hi]`` (ADR 0053 rule 2).

    ``members`` is the mean over the bucket's sessions (with min and max); flows and
    ``ew_unpriced`` are sums; ``ew_return`` compounds the sessions where it is known (a
    session at -100% makes the bucket -100%: ``exp(log1p(-1))`` is 0);
    ``classification_pit_share`` is member-days with the flag over member-days. A session with
    no members counts in ``sessions``. Quantiles over member-days and sector shares are read
    from membership by :func:`bucket_quantiles_sql` and :func:`bucket_sectors_sql`.
    """
    if bucket not in BUCKETS:
        raise ValueError(f"bucket must be one of {BUCKETS}, got {bucket!r}")
    start = _BUCKET_START[bucket].replace("date", "t.date")
    end = _BUCKET_END[bucket].replace("date", "t.date")
    return f"""
SELECT {start} AS bucket_start, any({end}) AS bucket_end, max(t.date) AS last_session,
    count() AS sessions,
    avg(t.members) AS members, min(t.members) AS members_min, max(t.members) AS members_max,
    sum(t.entries) AS entries, sum(t.exits) AS exits, sum(t.ew_unpriced) AS ew_unpriced,
    if(countIf(isNotNull(t.ew_return)) = 0, NULL,
       exp(sumIf(log1p(t.ew_return), isNotNull(t.ew_return))) - 1) AS ew_return,
    countIf(isNotNull(t.ew_return)) AS ew_known_sessions,
    if(sum(t.members) = 0, NULL, sum(t.classification_pit_members) / sum(t.members)) AS classification_pit_share
FROM {METRICS} AS t FINAL
WHERE t.screen_hash = {{h:String}} AND t.date BETWEEN {{lo:Date}} AND {{hi:Date}}
GROUP BY bucket_start
ORDER BY bucket_start
"""


def bucket_sectors_sql(bucket: str) -> str:
    """Sector members and share per bucket (ADR 0053).

    ``members_mean`` is the mean over the bucket's sessions (a session without the sector
    counts as zero); ``share`` is the sector's member-days over all member-days.
    """
    if bucket not in BUCKETS:
        raise ValueError(f"bucket must be one of {BUCKETS}, got {bucket!r}")
    start = _BUCKET_START[bucket]
    return f"""
SELECT {start.replace('date', 's.date')} AS bucket_start, s.sector AS sector, s.security_type AS security_type,
    sum(s.members) / any(t.sessions) AS members_mean,
    if(any(t.total) = 0, NULL, sum(s.members) / any(t.total)) AS share
FROM {SECTORS} AS s FINAL
INNER JOIN (
    SELECT {start} AS b, sum(members) AS total, count() AS sessions FROM {METRICS} FINAL
    WHERE screen_hash = {{h:String}} AND date BETWEEN {{lo:Date}} AND {{hi:Date}} GROUP BY b
) AS t ON t.b = {start.replace('date', 's.date')}
WHERE s.screen_hash = {{h:String}} AND s.date BETWEEN {{lo:Date}} AND {{hi:Date}}
GROUP BY bucket_start, sector, security_type
ORDER BY bucket_start, share DESC
"""


def bucket_quantiles_sql(bucket: str) -> str:
    """Quantiles of every member-day's ``rs_rating`` per bucket, from membership (ADR 0053)."""
    start = _BUCKET_START[bucket].replace("date", "m.date")
    return f"""
SELECT {start} AS bucket_start,
    quantilesExactInclusiveIf(0.1, 0.25, 0.5, 0.75, 0.9)(x.rs_rating, isNotNull(x.rs_rating)) AS rs_rating_q,
    countIf(isNotNull(x.rs_rating)) AS rs_rating_known
FROM {MEMBERSHIP} AS m
LEFT JOIN (SELECT date, ticker, rs_rating FROM {SCREENER} FINAL WHERE date BETWEEN {{lo:Date}} AND {{hi:Date}}) AS x
    ON x.date = m.date AND x.ticker = m.ticker
WHERE m.screen_hash = {{h:String}} AND m.date BETWEEN {{lo:Date}} AND {{hi:Date}}
GROUP BY bucket_start
ORDER BY bucket_start
SETTINGS join_use_nulls = 1
"""


def bucket_rows(client: Any, screen_hash_: str, start: date, end: date, bucket: Optional[str] = None) -> Dict[str, Any]:
    """A mask's rollup over ``[start, end]`` in calendar buckets, with the bucket it used."""
    params = {"h": screen_hash_, "lo": start, "hi": end}
    if bucket is None:
        sessions = int(client.query(
            f"SELECT count() FROM {METRICS} FINAL WHERE screen_hash = {{h:String}} AND date BETWEEN {{lo:Date}} AND {{hi:Date}}",
            parameters=params).result_rows[0][0])
        bucket = pick_bucket(sessions)
    result = client.query(bucket_sql(bucket), parameters=params)
    names = result.column_names
    points = [dict(zip(names, row)) for row in result.result_rows]
    # A partial first or last bucket covers only the range's sessions (ADR 0053 rule 3).
    return {"bucket": bucket, "points": points}


def _date(value: Any) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _naive(value: datetime) -> datetime:
    return value.replace(tzinfo=None) if value.tzinfo else value


def main(argv: Optional[List[str]] = None) -> int:
    """Operator commands: register a query, list masks, rebuild one, or run the refresh."""
    from sigmarail.config import create_shared_parser, process_shared_args
    from sigmarail.database import get_client

    parser = argparse.ArgumentParser(description="Stored screen membership and metrics (ADR 0051-0053).",
                                     parents=[create_shared_parser()])
    sub = parser.add_subparsers(dest="command", required=True)
    reg = sub.add_parser("register", help="Register a version 3 query's mask (queues its backfill)")
    reg.add_argument("--query-file", required=True, help="JSON file with the query (and optional defs/params)")
    reg.add_argument("--ref", required=True, help="The saved screen or strategy revision that uses it")
    reg.add_argument("--run", action="store_true", help="The reference is a revision that has run")
    sub.add_parser("list", help="List registered masks")
    rb = sub.add_parser("rebuild", help="Rebuild one mask over a range (default: its whole span)")
    rb.add_argument("screen_hash")
    rb.add_argument("--start")
    rb.add_argument("--end")
    rf = sub.add_parser("refresh", help="Drop expired masks, backfill queued ones and append new sessions")
    rf.add_argument("--rewritten-from", help="Rebuild every mask from this date (the earliest date the screener rewrote)")
    args = parser.parse_args(argv)
    process_shared_args(args)
    store = ScreenStore(get_client())
    if args.command == "register":
        data = json.loads(open(args.query_file, encoding="utf-8").read())
        query = data.get("query", data)
        print(store.register(query, ref=args.ref, run=args.run, defs=data.get("defs"), params=data.get("params")))
    elif args.command == "list":
        for r in store.registered():
            print(r.screen_hash, r.first_session, r.last_session, ",".join(r.saved_refs), ",".join(r.run_refs))
    elif args.command == "rebuild":
        known = store.get(args.screen_hash)
        first, latest = store.screener_span()
        start = date.fromisoformat(args.start) if args.start else (known.first_session if known and known.first_session else first)
        end = date.fromisoformat(args.end) if args.end else latest
        print(store.rebuild(args.screen_hash, start, end))
    else:
        if args.rewritten_from:
            store.invalidate_from(date.fromisoformat(args.rewritten_from))
        outcome = store.refresh()
        for h, what in outcome.items():
            print(h, what)
        return 1 if any(what.startswith("failed") for what in outcome.values()) else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


# --- the Universe view's read path ---------------------------------------------------------------

UNKNOWN_SECTOR = "Unknown / unclassified"
CONVENTIONS = {
    "members": "mean over the bucket's sessions, with min and max",
    "sector_share": "share = sector member-days / member-days",
    "ew_return": "equal-weight, held from the prior session; compounded over the bucket's sessions",
    "rs_rating_quantiles": "quantiles over all member-days",
}


def _json(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, float) and value != value:  # NaN is unknown
        return None
    return value


def screen_facts(
    document: dict, start: date, end: date, *, bucket: Optional[str] = None, client: Any,
) -> Dict[str, Any]:
    """The stored facts of a strategy document's Universe query over ``[start, end]`` (ADR 0052, 0053).

    The query's mask is rebuilt as the capture reads it (``universe_v3_results.document_query``)
    and looked up by ``screen_hash``. A mask that is not registered or not backfilled yet
    returns ``stored: false``; the caller then computes on demand. The range is clipped to the
    stored sessions, and ``bucket`` defaults to the finest with at most 260 points.
    """
    from sigmarail.universe_v3_results import document_query

    query, params = document_query(document)
    h = screen_hash(screen_mask(query, params=params))
    known = ScreenStore(client).span(h)
    if known is None or known[0] is None or known[1] is None:
        return {"stored": False, "screen_hash": h, "reason": "not registered" if known is None else "backfill pending"}
    first, last = known
    lo, hi = max(start, first), min(end, last)
    out: Dict[str, Any] = {
        "stored": True, "screen_hash": h, "first_session": first.isoformat(),
        "last_session": last.isoformat(), "start_date": lo.isoformat(), "end_date": hi.isoformat(),
        "conventions": CONVENTIONS,
    }
    if lo > hi:
        return {**out, "bucket": bucket, "points": [], "sectors": [], "quantiles": []}
    series = bucket_rows(client, h, lo, hi, bucket)
    chosen = series["bucket"]
    params_ = {"h": h, "lo": lo, "hi": hi}

    def rows(sql: str) -> List[Dict[str, Any]]:
        result = client.query(sql, parameters=params_)
        return [{k: _json(v) for k, v in zip(result.column_names, r)} for r in result.result_rows]

    sectors = rows(bucket_sectors_sql(chosen))
    for row in sectors:
        row["sector_label"] = row["sector"] or UNKNOWN_SECTOR  # ADR 0016 rule 5
    quantiles = []
    for row in rows(bucket_quantiles_sql(chosen)):
        q = row.pop("rs_rating_q") or []
        known_n = row["rs_rating_known"]
        row.update({f"rs_rating_p{p}": (_json(q[i]) if known_n else None)
                    for i, p in enumerate((10, 25, 50, 75, 90)) if i < len(q)})
        quantiles.append(row)
    points = [{k: _json(v) for k, v in p.items()} for p in series["points"]]
    return {**out, "bucket": chosen, "points": points, "sectors": sectors, "quantiles": quantiles}
