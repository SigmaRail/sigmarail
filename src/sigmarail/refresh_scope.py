"""Decide which rows a nightly populate rewrites (ADR 0031, refined by ADR 0032).

Two kinds of change are planned separately:

* **New sessions.** Each price-derived target refreshes every ticker from its
  own latest stored date. The latest date is rewritten too, so a partly written
  last session is completed.
* **Restated history.** A ticker is restated when its SEP/SFP prices differ from
  the values stored in ``daily_metrics``, or SEP/SFP has a row that
  ``daily_metrics`` or ``daily_prices`` lacks on a date the table already covers
  (history moved by a rename, ADR 0024, or a partly written insert), or a
  stored row whose (ticker, date) SEP/SFP no longer has (the old symbol after
  a rename). Such stale rows are replaced, not upserted: each price-derived
  target deletes the ticker's rows from the first stale date before it
  refreshes. Restated tickers are refreshed over
  their full history in per-ticker transforms. Date-scoped transforms refresh
  every ticker from the earliest *action date*, the date from which a restated
  ticker's scale-invariant inputs (returns, ratios, ranks) changed, and so do
  per-ticker transforms that read a date-scoped output (``date_scoped_targets``).
  A per-ticker transform that reads none refreshes the other tickers from its
  latest stored date only (#402).

Detection compares values rather than ``lastupdated``. Sharadar restamps many
rows each night without changing them, and such a restamp refreshes nothing.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set

logger = logging.getLogger(__name__)

# Sharadar price tables that feed every price-derived transform.
PRICE_SOURCES = frozenset({"sep", "sfp"})

# Columns daily_metrics copies from SEP/SFP. Any difference marks a restatement.
SPLIT_ADJUSTED_COLUMNS = ("open", "high", "low", "close", "volume")
PRICE_COLUMNS = SPLIT_ADJUSTED_COLUMNS + ("closeadj",)

GRAINS = ("ticker", "date")

# Relative tolerance for "the stored value equals the source value".
VALUE_TOLERANCE = 1e-9
# Relative shift in the monthly median source/stored closeadj ratio that marks
# an older break. Sharadar rounds closeadj, so single-bar ratios are too noisy
# to compare; a month's median is not. Rows stored below $1 are left out.
RATIO_BREAK_TOLERANCE = 1e-3
RATIO_MIN_PRICE = 1.0
# Ratio breaks this close to the last differing date are the same restatement.
RATIO_BREAK_MARGIN_MONTHS = 2

DEFAULT_BUCKETS = 16
EPOCH = date(1970, 1, 1)

# Targets whose ``date`` is a SEP/SFP session date of the row's ticker: each
# row comes 1:1 from a SEP/SFP row, or from a daily_metrics row (which does).
# Only these are checked for stale rows (ADR 0024: a row whose (ticker,
# date) SEP/SFP no longer has is removed). A target dated by calendar, such
# as weekly_metrics (the week's Monday) or daily_fundamentals, would lose good
# rows to that check, so a target that is not listed is never checked.
SESSION_DATED_TARGETS = frozenset({
    "daily_prices",  # SEP/SFP rows (007-schema-daily_prices.sql)
    "daily_metrics",  # SEP/SFP rows (02-schema-daily_metrics.sql)
    "ema_daily",  # SEP/SFP rows (212-schema-ema_daily.sql)
    "daily_metrics_derived",  # daily_metrics rows (03-schema-daily_metrics_derived.sql)
    "screener_price_tech_daily",  # daily_metrics rows (176-schema-screener_price_tech_daily.sql)
    "broad_market_constituents",  # SEP rows (20-schema-broad_market_constituents.sql)
})


# Date-grain targets that hold the session calendar, not prices: which dates
# are sessions and their sequence numbers (daily_price_sequence is
# ``SELECT DISTINCT date`` over SEP and SFP). A restatement rescales prices,
# so it changes no row here, and a per-ticker transform that reads one for its
# lookback window is not fed date-scoped outputs (ADR 0032 rule 5).
SESSION_SPINE_TARGETS = frozenset({
    "daily_price_sequence",  # (date, trade_day_num) (06-schema-daily_price-sequence.sql)
})


def is_session_dated(target: Optional[str]) -> bool:
    """Whether ``target`` is declared session-dated, so its stale rows may be removed."""
    return bool(target) and target in SESSION_DATED_TARGETS


@dataclass(frozen=True)
class RestatedTicker:
    """A ticker whose stored prices no longer match Sharadar."""

    ticker: str
    first_diff: date
    last_diff: date
    ratio_break: Optional[date] = None
    # True when split-adjusted prices (open, high, low, close, volume) changed,
    # i.e. a split; False when only closeadj changed (a cash dividend).
    split_adjusted_changed: bool = True
    # Earliest SEP/SFP row missing from daily_prices. Absent rows are not a
    # rescaled history: every missing session must be refilled, so date-scoped
    # transforms start from the first one, not the last.
    first_missing: Optional[date] = None

    @property
    def action_date(self) -> date:
        """First date whose scale-invariant inputs changed.

        A split or dividend rescales every earlier row by one factor, so returns
        and ratios change only in windows that reach the last rescaled row. An
        older shift in the source/stored ratio means an earlier restatement was
        never applied; windows that reach it changed too.
        """
        candidates = [self.last_diff]
        if self.ratio_break and self.ratio_break < self.last_diff:
            candidates.append(self.ratio_break)
        if self.first_missing:
            candidates.append(self.first_missing)
        return min(candidates)


# Why a ticker is restated, logged as the plan's size by cause (#402):
# price_diff: a stored price differs from SEP/SFP, or SEP/SFP has a row
#   daily_metrics lacks on a covered date;
# ratio_break: an older shift in the source/stored closeadj ratio (an earlier
#   restatement never applied) moved its action date back;
# first_missing: SEP/SFP rows missing from daily_prices;
# stale: stored rows SEP/SFP no longer has;
# unfinished: carried from a run that stopped before every target it planned
#   was refreshed (#404).
CAUSES = ("price_diff", "ratio_break", "first_missing", "stale", "unfinished")
CAUSE_LABELS = {
    "price_diff": "price diff", "ratio_break": "ratio break",
    "first_missing": "first_missing", "stale": "stale", "unfinished": "unfinished",
}


@dataclass
class RefreshPlan:
    """The restatements found at the start of one populate run."""

    restated: Dict[str, RestatedTicker] = field(default_factory=dict)
    # Restated tickers with SEP/SFP rows that daily_prices lacks.
    missing_price_rows: Set[str] = field(default_factory=set)
    # Tickers with stored rows whose source row is gone (ADR 0024: a rename
    # removed them), and the first such date. Their rows in price-derived
    # targets are replaced from that date, not upserted.
    stale_from: Dict[str, date] = field(default_factory=dict)
    # Why each ticker is in the plan (CAUSES); one ticker can have several.
    causes: Dict[str, Set[str]] = field(default_factory=dict)

    def note(self, cause: str, ticker: str) -> None:
        """Record why ``ticker`` is in the plan."""
        if cause not in CAUSES:
            raise ValueError(f"cause must be one of {CAUSES}, got {cause!r}")
        self.causes.setdefault(cause, set()).add(ticker)

    def by_cause(self) -> str:
        """Plan size by cause, e.g. ``price diff 35, ratio break 2, first_missing 0, stale 1``."""
        return ", ".join(f"{CAUSE_LABELS[c]} {len(self.causes.get(c, ()))}" for c in CAUSES)

    @property
    def tickers(self) -> List[str]:
        return sorted(self.restated)

    @property
    def action_date(self) -> Optional[date]:
        """Earliest action date: date-scoped transforms refresh from here."""
        if not self.restated:
            return None
        return min(r.action_date for r in self.restated.values())

    @property
    def history_start(self) -> Optional[date]:
        """Earliest differing row: per-ticker transforms refresh from here."""
        if not self.restated:
            return None
        return min(r.first_diff for r in self.restated.values())

    def add(self, found: RestatedTicker) -> None:
        """Record a restated ticker, widening an entry already in the plan."""
        known = self.restated.get(found.ticker)
        if known is None:
            self.restated[found.ticker] = found
            return
        breaks = [b for b in (known.ratio_break, found.ratio_break) if b]
        missing = [m for m in (known.first_missing, found.first_missing) if m]
        self.restated[found.ticker] = RestatedTicker(
            ticker=found.ticker,
            first_diff=min(known.first_diff, found.first_diff),
            last_diff=max(known.last_diff, found.last_diff),
            ratio_break=min(breaks) if breaks else None,
            split_adjusted_changed=known.split_adjusted_changed or found.split_adjusted_changed,
            first_missing=min(missing) if missing else None,
        )

    def merge(self, other: "RefreshPlan") -> "RefreshPlan":
        """A new plan holding both plans' tickers, widened where both have one."""
        merged = RefreshPlan()
        for plan in (self, other):
            for found in plan.restated.values():
                merged.add(found)
            merged.missing_price_rows |= plan.missing_price_rows
            for ticker, first in plan.stale_from.items():
                merged.stale_from[ticker] = min(first, merged.stale_from.get(ticker, first))
            for cause, tickers in plan.causes.items():
                merged.causes.setdefault(cause, set()).update(tickers)
        return merged

    def to_json(self) -> Dict[str, Any]:
        def day(d: Optional[date]) -> Optional[str]:
            return d.isoformat() if d else None

        return {
            "restated": [
                {"ticker": r.ticker, "first_diff": day(r.first_diff), "last_diff": day(r.last_diff),
                 "ratio_break": day(r.ratio_break), "split_adjusted_changed": r.split_adjusted_changed,
                 "first_missing": day(r.first_missing)}
                for r in sorted(self.restated.values(), key=lambda r: r.ticker)
            ],
            "missing_price_rows": sorted(self.missing_price_rows),
            "stale_from": {t: d.isoformat() for t, d in sorted(self.stale_from.items())},
            "causes": {c: sorted(t) for c, t in sorted(self.causes.items())},
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "RefreshPlan":
        def day(v: Optional[str]) -> Optional[date]:
            return date.fromisoformat(v) if v else None

        plan = cls()
        for r in data.get("restated", []):
            plan.add(RestatedTicker(
                ticker=r["ticker"], first_diff=day(r["first_diff"]), last_diff=day(r["last_diff"]),
                ratio_break=day(r.get("ratio_break")),
                split_adjusted_changed=bool(r.get("split_adjusted_changed", True)),
                first_missing=day(r.get("first_missing")),
            ))
        plan.missing_price_rows = set(data.get("missing_price_rows", []))
        plan.stale_from = {t: date.fromisoformat(d) for t, d in (data.get("stale_from") or {}).items()}
        plan.causes = {c: set(t) for c, t in (data.get("causes") or {}).items() if c in CAUSES}
        return plan

    def restated_benchmarks(self, benchmarks: Iterable[str]) -> List[str]:
        """Declared benchmarks whose split-adjusted prices were restated."""
        return [
            b for b in benchmarks
            if b in self.restated and self.restated[b].split_adjusted_changed
        ]

    def summary(self, limit: int = 20) -> str:
        if not self.restated:
            return "no restated tickers"
        preview = ", ".join(
            f"{r.ticker}@{r.action_date}"
            for r in sorted(self.restated.values(), key=lambda r: r.action_date)[:limit]
        )
        more = len(self.restated) - limit
        if more > 0:
            preview += f", … (+{more} more)"
        if self.missing_price_rows:
            preview += f"; {len(self.missing_price_rows)} with rows missing from daily_prices"
        if self.stale_from:
            preview += f"; {len(self.stale_from)} with stored rows SEP/SFP no longer has"
        return (
            f"{len(self.restated)} restated ticker(s) ({self.by_cause()}); "
            f"history from {self.history_start}, action date {self.action_date}: {preview}"
        )


# --- an unfinished plan -------------------------------------------------------


@dataclass
class PendingPlan:
    """A plan whose targets have not all been refreshed yet (#404).

    Detection compares SEP/SFP with ``daily_metrics`` and ``daily_prices``
    only. A run that refreshes those and stops before a later target leaves
    the restated tickers out of the next plan, though the later target still
    holds their old rows. So a run records its plan and the targets it still
    has to refresh before it writes anything, removes each target once it
    completes, and the next run adds the recorded plan to what it detects for
    each target still listed.
    """

    plan: RefreshPlan
    targets: Set[str]

    def to_json(self) -> Dict[str, Any]:
        return {"plan": self.plan.to_json(), "targets": sorted(self.targets)}

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "PendingPlan":
        return cls(RefreshPlan.from_json(data.get("plan") or {}), set(data.get("targets") or []))


def carry_unfinished(
    detected: RefreshPlan, pending: Iterable[PendingPlan], target: Optional[str] = None,
) -> RefreshPlan:
    """``detected`` plus the tickers of unfinished plans, marked ``unfinished``.

    With ``target``, only plans that still list it; without, every one (the
    run's summary).
    """
    plan = detected
    for entry in pending:
        if not entry.plan.restated or not entry.targets or (target is not None and target not in entry.targets):
            continue
        carried = RefreshPlan.from_json(entry.plan.to_json())
        for ticker in carried.restated:
            carried.note("unfinished", ticker)
        plan = plan.merge(carried)
    return plan


def finish_target(pending: List[PendingPlan], target: Optional[str]) -> List[PendingPlan]:
    """The unfinished plans left once ``target`` has been refreshed."""
    for entry in pending:
        entry.targets.discard(target)
    return [entry for entry in pending if entry.targets and entry.plan.restated]


# --- transform metadata -------------------------------------------------------


def transform_grain(config: Optional[Mapping[str, Any]]) -> Optional[str]:
    """The declared ``grain`` of a transform view, or None."""
    if not config:
        return None
    grain = config.get("grain")
    if grain is None:
        return None
    grain = str(grain).strip().lower()
    if grain not in GRAINS:
        raise ValueError(f"grain must be one of {GRAINS}, got {grain!r}")
    return grain


def transform_benchmarks(config: Optional[Mapping[str, Any]]) -> List[str]:
    """Tickers whose split-adjusted prices a transform reads for every row.

    A per-ticker transform that divides by SPY's close, or a market table that
    stores SPY's close, changes on every date when SPY's split-adjusted prices
    are restated. A dividend (closeadj only) does not change them.
    """
    if not config:
        return []
    return [str(t) for t in (config.get("benchmarks") or [])]


def is_as_reported(sf1_dimension: Optional[str]) -> bool:
    """Whether an SF1 dimension holds filings as first reported (ARQ, ARY, ART).

    Their ``sf1.date`` is the filing date, and their tables hold one row per
    filing dated by it (ADR 0105 rule 1). The restated dimensions (MRQ, MRY,
    MRT) are dated by ``calendardate``.
    """
    return bool(sf1_dimension) and str(sf1_dimension).upper().startswith("AR")


def transform_lookahead_sessions(config: Optional[Mapping[str, Any]]) -> int:
    """Sessions a transform reads after each output date (forward windows).

    The refresh plan needs a bounded window. A view that declares
    ``"lookahead_sessions": "all"`` (its rows depend on every later source
    row, such as the restated fundamentals tables dated by ``calendardate``) has
    none, and asking for one is an error.
    """
    if not config:
        return 0
    value = config.get("lookahead_sessions")
    if value == ALL:
        raise ValueError("lookahead_sessions is 'all': the transform reads every later row")
    return int(value or 0)


# --- lineage (ADR 0068 rule 4) -------------------------------------------------

#: The keys every transform view's COMMENT declares for the populate's lineage.
LINEAGE_KEYS = ("sources", "grain", "lookback", "lookahead_sessions", "benchmarks", "reads")

#: ``lookback`` / ``lookahead_sessions`` value for "every earlier (later) row".
ALL = "all"

_DAYS = re.compile(r"^(\d+)d$")


@dataclass(frozen=True)
class Lookback:
    """How far before a piece's first date its rows read their sources.

    ``unit`` is ``"all"`` (every earlier row: an unbounded window, an as-of
    join or a value carried forward from the target's own earlier rows, unless the view
    declares ``self_reach``),
    ``"sessions"`` or ``"days"`` (calendar days, as the views' ``INTERVAL``
    filters are written).
    """

    unit: str
    count: int = 0

    @property
    def unbounded(self) -> bool:
        return self.unit == ALL


@dataclass(frozen=True)
class SourceRead:
    """The columns a transform reads from one source, besides its sorting key.

    ``by_date`` marks a per-ticker transform that reads the source across
    tickers on the same dates (a cross-sectional column such as a sector
    percentile): its pieces take the source's date pieces as inputs.
    """

    columns: tuple
    by_date: bool = False


@dataclass(frozen=True)
class TransformLineage:
    """A transform's declared lineage keys (ADR 0068 rule 4).

    ``reads`` names every table the view reads, including its own target
    when the view reads its earlier rows (a carried-forward state, a stored
    cross-sectional column in a scoped run, or today's freshness check).
    The target is not listed in ``sources``, which orders the schedule.
    ``lookahead_sessions`` is None for ``"all"``.

    ``self_reach`` (ADR 0124 rule 3) is 1 when each piece continues from its target's stored
    previous row per ticker (a fold extended from stored state): the target's preceding piece is
    then an input of the piece, so a change carries forward piece by piece and ``lookback``
    covers only the sources. 0 otherwise; the key is optional.
    """

    target: Optional[str]
    sources: tuple
    grain: str
    lookback: Lookback
    lookahead_sessions: Optional[int]
    benchmarks: tuple
    reads: Mapping[str, SourceRead]
    self_reach: int = 0

    @property
    def self_read(self) -> Optional[SourceRead]:
        return self.reads.get(self.target) if self.target else None


def _parse_lookback(value: Any) -> Lookback:
    if value == ALL:
        return Lookback(ALL)
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return Lookback("sessions", value)
    if isinstance(value, str):
        m = _DAYS.match(value.strip())
        if m:
            return Lookback("days", int(m.group(1)))
    raise ValueError(
        f"lookback must be 'all', a number of sessions or '<n>d' calendar days, got {value!r}"
    )


def _parse_lookahead(value: Any) -> Optional[int]:
    if value == ALL:
        return None
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    raise ValueError(f"lookahead_sessions must be 'all' or a number of sessions, got {value!r}")


def _parse_read(source: str, value: Any, grain: str) -> SourceRead:
    by = None
    columns = value
    if isinstance(value, Mapping):
        unknown = set(value) - {"columns", "by"}
        if unknown:
            raise ValueError(f"reads.{source} has unknown keys {sorted(unknown)}")
        columns = value.get("columns")
        by = value.get("by")
        if by not in (None, "date"):
            raise ValueError(f"reads.{source}.by is optional and can only be 'date', got {by!r}")
        if by and grain != "ticker":
            raise ValueError(f"reads.{source} is 'by: date' but the transform's grain is {grain!r}")
    if not isinstance(columns, list) or not all(isinstance(c, str) and c for c in columns):
        raise ValueError(f"reads.{source} must list column names")
    if len(set(columns)) != len(columns):
        raise ValueError(f"reads.{source} lists a column twice")
    return SourceRead(tuple(columns), by_date=by == "date")


def transform_lineage(config: Optional[Mapping[str, Any]], target: Optional[str] = None) -> TransformLineage:
    """Parse and check a view's lineage keys. Raises ValueError naming what is wrong."""
    config = config or {}
    missing = [k for k in LINEAGE_KEYS if k not in config]
    if missing:
        raise ValueError(f"missing lineage keys: {', '.join(missing)}")
    target = target or config.get("target")
    sources = config["sources"]
    if not isinstance(sources, list) or not all(isinstance(s, str) and s for s in sources):
        raise ValueError("sources must list table names")
    if len(set(sources)) != len(sources):
        raise ValueError("sources lists a table twice")
    if target and target in sources:
        raise ValueError(f"sources lists the view's own target {target}; declare its earlier rows in reads only")
    grain = transform_grain(config)
    if grain is None:
        raise ValueError(f"grain must be one of {GRAINS}, got None")
    benchmarks = config["benchmarks"]
    if not isinstance(benchmarks, list) or not all(isinstance(t, str) and t for t in benchmarks):
        raise ValueError("benchmarks must list tickers")
    reads = config["reads"]
    if not isinstance(reads, Mapping):
        raise ValueError("reads must map each source to the columns read from it")
    undeclared = sorted(set(reads) - set(sources) - ({target} if target else set()))
    if undeclared:
        raise ValueError(f"reads names tables that are not sources: {', '.join(undeclared)}")
    unread = [s for s in sources if s not in reads]
    if unread:
        raise ValueError(f"reads omits sources: {', '.join(unread)}")
    self_reach = config.get("self_reach", 0)
    if self_reach not in (0, 1) or isinstance(self_reach, bool):
        raise ValueError(f"self_reach is optional and can only be 0 or 1, got {self_reach!r}")
    if self_reach and grain != "ticker":
        raise ValueError(f"self_reach is 1 but the transform's grain is {grain!r}; it needs 'ticker'")
    if self_reach and not (target and target in reads):
        raise ValueError("self_reach is 1 but reads does not list the columns read from the view's own target")
    return TransformLineage(
        target=target,
        sources=tuple(sources),
        grain=grain,
        lookback=_parse_lookback(config["lookback"]),
        lookahead_sessions=_parse_lookahead(config["lookahead_sessions"]),
        benchmarks=tuple(benchmarks),
        reads={s: _parse_read(s, v, grain) for s, v in reads.items()},
        self_reach=self_reach,
    )


def price_derived_targets(sources_by_target: Mapping[str, Iterable[str]]) -> Set[str]:
    """Targets that read SEP/SFP directly or through other targets."""
    derived: Set[str] = set()
    changed = True
    while changed:
        changed = False
        for target, sources in sources_by_target.items():
            if target in derived:
                continue
            if any(s in PRICE_SOURCES or s in derived for s in sources):
                derived.add(target)
                changed = True
    return derived


def date_scoped_targets(configs: Mapping[str, Optional[Mapping[str, Any]]]) -> Set[str]:
    """Price-derived targets a restatement changes for every ticker from the action date.

    ``configs`` maps each target to its view COMMENT (``sources``, ``grain``).
    A date-grain target is refreshed for every ticker from the earliest action
    date (ADR 0032 rule 3), and a target that reads one, directly or through
    other targets, changes for every ticker from that date too: ADR 0032
    rule 5's reason (``rs_rating`` feeds per-ticker transforms).

    A per-ticker target that reads none of them depends only on each ticker's
    own prices, so only the restated tickers' rows change; the others need
    only their new sessions (#402). The session spine
    (``SESSION_SPINE_TARGETS``) holds no prices and feeds nothing here.
    """
    sources = {t: list((c or {}).get("sources") or []) for t, c in configs.items()}
    derived = price_derived_targets(sources)
    scoped = {
        t for t in derived
        if t not in SESSION_SPINE_TARGETS and transform_grain(configs[t]) != "ticker"
    }
    changed = True
    while changed:
        changed = False
        for target in derived:
            if target not in scoped and any(s in scoped for s in sources[target]):
                scoped.add(target)
                changed = True
    return scoped


# --- detection -----------------------------------------------------------------


def _differs(column: str) -> str:
    s, t = f"s.`{column}`", f"t.`{column}`"
    return (
        f"NOT ifNull(abs({s} - {t}) <= {VALUE_TOLERANCE} * greatest(abs({s}), abs({t})), "
        f"isNull({s}) AND isNull({t}))"
    )


def restatement_query() -> str:
    """Per-ticker restatement summary for one range of tickers [lo, hi).

    An empty ``hi`` means no upper bound.

    Returns (ticker, first_diff, last_diff, ratio_break, split_adjusted_changed)
    for tickers with at least one differing row. ``ratio_break`` is the month before the earliest
    shift in the monthly median closeadj ratio, or 1970-01-01 when none.
    """
    cols = ", ".join(f"p.`{c}`" for c in PRICE_COLUMNS)
    tcols = ", ".join(f"`{c}`" for c in PRICE_COLUMNS)
    differs = " OR ".join(_differs(c) for c in PRICE_COLUMNS)
    differs_split = " OR ".join(_differs(c) for c in SPLIT_ADJUSTED_COLUMNS)
    # Contiguous ticker ranges use the (ticker, date) primary key, so each
    # range reads only its own rows.
    in_range = "ticker >= {lo:String} AND ({hi:String} = '' OR ticker < {hi:String})"
    in_range_p = in_range.replace("ticker", "p.ticker")
    return f"""
WITH
src AS (
    SELECT p.ticker AS ticker, p.date AS date, {cols}
    FROM sep AS p FINAL
    INNER JOIN tickers AS tk FINAL ON tk.ticker = p.ticker AND tk.`table` IN ('SEP', 'stocks')
    WHERE {in_range_p}
    UNION ALL
    SELECT p.ticker AS ticker, p.date AS date, {cols}
    FROM sfp AS p FINAL
    INNER JOIN tickers AS tk FINAL ON tk.ticker = p.ticker AND tk.`table` IN ('SFP', 'funds')
    WHERE {in_range_p}
),
tgt AS (
    SELECT ticker, date, {tcols}
    FROM daily_metrics FINAL
    WHERE {in_range}
),
pairs AS (
    SELECT
        t.ticker AS ticker,
        t.date AS date,
        ({differs}) AS differs,
        ({differs_split}) AS differs_split,
        if(t.closeadj >= {RATIO_MIN_PRICE} AND s.closeadj > 0, s.closeadj / t.closeadj, NULL) AS ratio
    FROM tgt AS t
    INNER JOIN src AS s ON s.ticker = t.ticker AND s.date = t.date
    UNION ALL
    -- Source rows with no stored row, on dates the target already covers:
    -- history moved to this ticker by a rename (ADR 0024) or backfilled.
    -- Later dates are new sessions, not restatements.
    SELECT
        s.ticker AS ticker,
        s.date AS date,
        true AS differs,
        true AS differs_split,
        CAST(NULL AS Nullable(Float64)) AS ratio
    FROM src AS s
    LEFT ANTI JOIN tgt AS t ON s.ticker = t.ticker AND s.date = t.date
    WHERE s.date <= (SELECT max(date) FROM daily_metrics)
),
monthly AS (
    SELECT
        ticker,
        toStartOfMonth(date) AS month,
        countIf(differs) AS n_diff,
        countIf(differs_split) AS n_split,
        minIf(date, differs) AS first_diff,
        maxIf(date, differs) AS last_diff,
        medianIf(ratio, ratio IS NOT NULL) AS r
    FROM pairs
    GROUP BY ticker, month
),
changed AS (
    SELECT ticker FROM monthly GROUP BY ticker HAVING sum(n_diff) > 0
),
seq AS (
    SELECT
        ticker,
        month,
        n_diff,
        n_split,
        first_diff,
        last_diff,
        r,
        lagInFrame(r, 1, nan) OVER w AS prev_r,
        lagInFrame(month, 1) OVER w AS prev_month,
        maxIf(last_diff, n_diff > 0) OVER (PARTITION BY ticker) AS ticker_last_diff
    FROM monthly
    WHERE ticker IN (SELECT ticker FROM changed)
    WINDOW w AS (PARTITION BY ticker ORDER BY month ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
)
SELECT
    ticker,
    minIf(first_diff, n_diff > 0) AS first_diff,
    maxIf(last_diff, n_diff > 0) AS last_diff,
    minIf(
        prev_month,
        r > 0 AND prev_r > 0
        AND abs(r / prev_r - 1) > {RATIO_BREAK_TOLERANCE}
        AND month < addMonths(toStartOfMonth(ticker_last_diff), -{RATIO_BREAK_MARGIN_MONTHS})
    ) AS ratio_break,
    sum(n_split) > 0 AS split_adjusted_changed
FROM seq
GROUP BY ticker
ORDER BY ticker
"""


def _as_date(value: Any) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, date):
        d = value
    else:
        d = date.fromisoformat(str(value)[:10])
    return None if d <= EPOCH else d


def ticker_ranges(tickers: Iterable[str], buckets: int) -> List[tuple]:
    """Split sorted tickers into ``buckets`` contiguous [lo, hi) ranges.

    The first range starts at '' and the last has no upper bound (hi = ''),
    so tickers missing from the list still fall in some range.
    """
    names = sorted(set(tickers))
    if not names or buckets <= 1:
        return [("", "")]
    step = max(1, -(-len(names) // buckets))
    bounds = names[step::step]
    lows = [""] + bounds
    highs = bounds + [""]
    return list(zip(lows, highs))


def price_coverage_query() -> str:
    """Per-ticker SEP/SFP rows missing from ``daily_prices``, for one range [lo, hi).

    Returns (ticker, first_missing, last_missing). Only dates the price spine
    already covers count: later dates are new sessions. Value comparison cannot
    see a partly written insert, so keys are compared over full history.
    The spine holds every SEP and SFP row whether or not TICKERS lists the
    ticker (ADR 0024 rule 2), so every source key is expected; a key in both
    tables is one spine row.
    """
    in_range = "ticker >= {lo:String} AND ({hi:String} = '' OR ticker < {hi:String})"
    return f"""
WITH
src AS (
    SELECT ticker, date FROM sep WHERE {in_range}
    UNION ALL
    SELECT ticker, date FROM sfp WHERE {in_range}
)
SELECT s.ticker AS ticker, min(s.date) AS first_missing, max(s.date) AS last_missing
FROM src AS s
LEFT ANTI JOIN (SELECT ticker, date FROM daily_prices WHERE {in_range}) AS t
    ON s.ticker = t.ticker AND s.date = t.date
WHERE s.date <= (SELECT max(date) FROM daily_prices)
GROUP BY s.ticker
ORDER BY s.ticker
"""


def stale_rows_query() -> str:
    """Per-ticker stored rows whose source row is gone, for one range [lo, hi).

    A row in ``daily_metrics`` or ``daily_prices`` is stale when neither SEP
    nor SFP has that (ticker, date) any more: a rename moved the old
    symbol's history (ADR 0024) and its old rows were removed. TICKERS
    labels play no part, so a ticker that only lost its TICKERS row is not
    stale. Returns (ticker, first_stale, last_stale).
    """
    in_range = "ticker >= {lo:String} AND ({hi:String} = '' OR ticker < {hi:String})"
    return f"""
WITH
src AS (
    SELECT ticker, date FROM sep WHERE {in_range}
    UNION ALL
    SELECT ticker, date FROM sfp WHERE {in_range}
),
stored AS (
    SELECT ticker, date FROM daily_metrics WHERE {in_range}
    UNION ALL
    SELECT ticker, date FROM daily_prices WHERE {in_range}
)
SELECT t.ticker AS ticker, min(t.date) AS first_stale, max(t.date) AS last_stale
FROM stored AS t
LEFT ANTI JOIN src AS s ON s.ticker = t.ticker AND s.date = t.date
GROUP BY t.ticker
ORDER BY t.ticker
"""


def target_stale_query(target: str) -> str:
    """Per-ticker rows of one target that SEP/SFP no longer has, for one range [lo, hi).

    The same test as ``stale_rows_query``, run against each price-derived
    target, so whatever a stopped run left behind in any target is found
    again. Returns (ticker, first_stale, stale_rows).
    """
    in_range = "ticker >= {lo:String} AND ({hi:String} = '' OR ticker < {hi:String})"
    return f"""
WITH src AS (
    SELECT ticker, date FROM sep WHERE {in_range}
    UNION ALL
    SELECT ticker, date FROM sfp WHERE {in_range}
)
SELECT t.ticker AS ticker, min(t.date) AS first_stale, count() AS stale_rows
FROM (SELECT DISTINCT ticker, date FROM {target} WHERE {in_range}) AS t
LEFT ANTI JOIN src AS s ON s.ticker = t.ticker AND s.date = t.date
GROUP BY t.ticker
ORDER BY t.ticker
"""


def target_stale_dates_query(target: str) -> str:
    """Every stored date of the given tickers in one target, flagged stale or not.

    Returns (ticker, date, stale) for ``{tickers:Array(String)}``; a caller
    passes a few tickers at a time, so the array stays small.
    """
    return f"""
WITH src AS (
    SELECT ticker, date FROM sep WHERE has({{tickers:Array(String)}}, ticker)
    UNION ALL
    SELECT ticker, date FROM sfp WHERE has({{tickers:Array(String)}}, ticker)
)
SELECT t.ticker AS ticker, t.date AS date, s.ticker = '' AS stale
FROM (SELECT DISTINCT ticker, date FROM {target} WHERE has({{tickers:Array(String)}}, ticker)) AS t
LEFT JOIN (SELECT DISTINCT ticker, date FROM src) AS s ON s.ticker = t.ticker AND s.date = t.date
ORDER BY t.ticker, t.date
-- An unmatched row's s.ticker must be '' (the type's default), not NULL.
SETTINGS join_use_nulls = 0
"""


def find_target_stale(
    client, target: str, *, buckets: int = DEFAULT_BUCKETS, settings: Optional[Dict] = None,
) -> Dict[str, tuple]:
    """Tickers with rows in ``target`` that SEP/SFP no longer has: ticker -> (first_stale, stale_rows)."""
    sql = target_stale_query(target)
    found: Dict[str, tuple] = {}
    for lo, hi in _price_ticker_ranges(client, buckets, settings):
        for ticker, first, rows in client.query(sql, parameters={"lo": lo, "hi": hi}, settings=settings or {}).result_rows:
            first = _as_date(first)
            if first is not None:
                found[str(ticker)] = (first, int(rows))
    return found


def _price_ticker_ranges(client, buckets: int, settings: Optional[Dict]) -> List[tuple]:
    names = [
        r[0] for r in client.query(
            "SELECT DISTINCT ticker FROM tickers FINAL "
            "WHERE `table` IN ('SEP', 'stocks', 'SFP', 'funds') ORDER BY ticker",
            settings=settings or {},
        ).result_rows
    ]
    return ticker_ranges(names, buckets)


def detect_restatements(client, *, buckets: int = DEFAULT_BUCKETS, settings: Optional[Dict] = None) -> RefreshPlan:
    """Compare SEP/SFP with daily_metrics and daily_prices; return the restated tickers.

    Every query runs per ticker range, over full history. A query that fails
    raises: a check that could not run must not read as "nothing to refresh".
    """
    sql = restatement_query()
    coverage_sql = price_coverage_query()
    stale_sql = stale_rows_query()
    plan = RefreshPlan()
    for lo, hi in _price_ticker_ranges(client, buckets, settings):
        parameters = {"lo": lo, "hi": hi}
        result = client.query(sql, parameters=parameters, settings=settings or {})
        for ticker, first_diff, last_diff, ratio_break, split_changed in result.result_rows:
            first, last = _as_date(first_diff), _as_date(last_diff)
            if first is None or last is None:
                continue
            plan.add(RestatedTicker(
                ticker=ticker,
                first_diff=first,
                last_diff=last,
                ratio_break=_as_date(ratio_break),
                split_adjusted_changed=bool(split_changed),
            ))
            plan.note("price_diff", ticker)
            if _as_date(ratio_break) is not None and _as_date(ratio_break) < last:
                plan.note("ratio_break", ticker)
        result = client.query(coverage_sql, parameters=parameters, settings=settings or {})
        for ticker, first_missing, last_missing in result.result_rows:
            first, last = _as_date(first_missing), _as_date(last_missing)
            if first is None or last is None:
                continue
            # daily_metrics does not read the spine, so a row missing only
            # from daily_prices changes no stored benchmark price.
            plan.add(RestatedTicker(
                ticker=ticker, first_diff=first, last_diff=last,
                split_adjusted_changed=False, first_missing=first,
            ))
            plan.missing_price_rows.add(ticker)
            plan.note("first_missing", ticker)
        result = client.query(stale_sql, parameters=parameters, settings=settings or {})
        for ticker, first_stale, last_stale in result.result_rows:
            first, last = _as_date(first_stale), _as_date(last_stale)
            if first is None or last is None:
                continue
            # Rows on one side only: every window that reached them changed,
            # so date-scoped transforms start from the first, like a gap.
            plan.add(RestatedTicker(
                ticker=ticker, first_diff=first, last_diff=last,
                split_adjusted_changed=False, first_missing=first,
            ))
            plan.stale_from[ticker] = min(first, plan.stale_from.get(ticker, first))
            plan.note("stale", ticker)
    return plan


def latest_target_date(client, target: str) -> Optional[date]:
    """Latest stored date in a target, or None when it is empty."""
    result = client.query(f"SELECT max(date) FROM {target}")
    if not result.result_rows:
        return None
    return _as_date(result.result_rows[0][0])
