"""Five-slot runtime for strategy document version 3 (design section 4.6).

``StrategyRuntime.decide`` is the LEAN harness's ``decide(context)`` hook. Each session
it runs, on data through D-1 under Trade at the open (``before_open``, ADR 0015), or on
data through D itself under Trade at the close (``at_close``, ADR 0096):

1. **Universe** rules on each captured query row: ``include`` / ``exclude``.
2. **Alpha** rules on each member and each holding: ``insight``. An insight is terminal:
   the first matching rule in priority order sets the symbol's insight and names its
   setup (ADR 0040). The record lists later rules whose condition was also true.
3. **Portfolio** rules on each symbol with a live insight or a holding, then the
   allocation step (ADR 0013). Every target and exit is terminal: the first matching rule
   sets the symbol's one target, and the record lists later rules whose condition was also
   true (ADR 0094). ``cand.setup`` is the live insight's setup; an order that
   opens a position gives it that setup, read later as ``pos.entry_setup``.
4. **Risk** rules on each open position: ``exit_fraction``, ``set_stop``, ``cooldown``,
   ``pause_entries``. An ``exit_fraction`` scales the Portfolio target (ADR 0081). Stops a decision sets are
   visible to that decision's Risk rules: when ``set_stop`` changes a position's stop, the
   Risk rules that have not matched yet run again on the new stop, in a further pass of
   the same decision against the same data-date close. So a stop set at the first decision
   after a fill is checked in that decision. Under ``before_open`` that decision reads the
   fill session's close, and a breach exits at the next session (ADR 0015
   ``decision_time``). Under ``at_close`` the fill is at its own decision session's close,
   so the first decision after it is the next session's and reads that session's close;
   with a market-at-close rule a breach exits at that same close (ADR 0096). Each rule
   matches at most once per decision, so each effect applies once.
5. **Execution** rules on each target that differs from holdings: ``order``. A target
   that no Execution rule matches makes the run fail (ADR 0006: not runnable).

Every slot also reads the decision date's market row (``mkt``) and, when the document
declares one, the confirmed ``regime`` state (ADR 0033). While entries are paused
(``acct.paused``), targets that open or add to a position are dropped; exits still run.

Symbols without a close for the data date (ADR 0042): rules see ``sym.price_known``,
``sym.sessions_since_price``, ``acct.stale_positions`` and ``acct.stale_weight`` and decide,
with ADR 0006 defaults. The runtime only refuses what it cannot size: a nonzero weight target
without a price is traced as ``unsized``; exits and share targets are placed, sized in shares.
What LEAN then does with an order (filled, rejected with its reason, canceled) is recorded at
the next decision as ``order_results``.

No match means the ADR 0006 default for that slot. Every rule result, effect, allocation
decision and order is recorded in ``self.records`` (one record per session).

State (ADR 0012) lives in a :class:`StateBook`. LEAN is authoritative for cash, positions
and order status, so each session first reconciles the book with the context; the book
keeps what LEAN does not know (entry session, highest price, stops, cooldowns, exits).

Universe rows come from the run's capture (ADR 0014), not from a live query: the run
package carries the query result for every decision date, plus the query's fields for
every symbol the run could hold, so held symbols that leave the universe still get a row
with ``row.in_universe`` false. So do query rows the Universe rules leave out.
"""

from __future__ import annotations

import bisect
import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import ROUND_FLOOR, Decimal
from typing import Any, Iterable, Mapping, Sequence

from sigmarail_spec.document import MARKET_FIELDS, StrategyDocument, load_document, param_values, reads_market
from sigmarail_spec.lang import Ref, is_unknown
from sigmarail_spec.rules import OnceState, RuleContext, RuleSet, RuleTrace
from sigmarail_spec.rules import effects as fx

from . import universe_step
from .allocation import AllocationConfig, AllocationResult, Desired, allocate, reduced_shares
from .decision import Bar, DecisionContext, Fill, OrderIntent, split_shares, whole_shares
from .state_store import STATE_KIND, STATE_VERSION, ReconciliationError, book_from_json, book_to_json
from .regime import RegimeState
from .run_requests import CaptureFileError
from .session_rows import SessionRows
from .state import ClosedTrade, StateBook


class NotRunnable(RuntimeError):
    """A target matched no Execution rule (ADR 0006), or an effect cannot be executed."""


def _by_date(section: Mapping[str, Any], rows_as: type) -> Mapping[str, Any]:
    """A copy of ``{as_of: rows}``; rows kept on disk stay there (issue #1331)."""
    return section if isinstance(section, SessionRows) else {d: rows_as(rows) for d, rows in section.items()}


def _bar_values(bar: Mapping[str, Any] | None) -> dict[str, float | None] | None:
    """A file's bar with its numbers read; an unknown value, or no bar, stays ``None``."""
    if bar is None:
        return None
    return {name: None if bar[name] is None else float(bar[name])
            for name in ("open", "high", "low", "closeunadj", "volume")}


@dataclass(frozen=True)
class Capture:
    """Universe query results captured for a run (ADR 0014).

    ``members[as_of]`` is the query result for decision data date ``as_of`` (ordered as
    the query returned it). ``others[as_of][symbol]`` is the query's fields for a symbol
    the filter or limit dropped that day.

    It starts with no dates and gains one per session from its capture file (ADR 0099 rule 2,
    :meth:`add_date_file`). Paper keeps every date; a backtest keeps the latest
    (:meth:`forget_dates`, ADR 0159). A date's rows never change. A package from before ADR 0159
    holds a backtest's rows itself, read one date at a time
    (:class:`~sigmarail_lab.v3.session_rows.SessionRows`).
    """

    fields: tuple[str, ...]
    members: Mapping[str, tuple[Mapping[str, Any], ...]]
    others: Mapping[str, Mapping[str, Mapping[str, Any]]] = field(default_factory=dict)
    #: ``market[as_of]`` is the decision date's market row (ADR 0033); ``None`` when the
    #: capture predates market rows.
    market: Mapping[str, Mapping[str, Any]] | None = None
    #: ADR 0046: the fields the run's cost expressions read, and ``cost_rows[as_of][symbol]``.
    cost_fields: tuple[str, ...] = ()
    cost_rows: Mapping[str, Mapping[str, Mapping[str, Any]]] = field(default_factory=dict)
    #: ADR 0047: ``classification[as_of]`` counts the date's rows and those not point-in-time.
    classification: Mapping[str, Mapping[str, int]] = field(default_factory=dict)
    #: ADR 0099 (amended): the hash of the query's compiled statement; each session's file
    #: must carry the same one. Extra keys a file carries (``loaded``) aren't read here.
    query_sql_hash: str | None = None
    #: ADR 0150 rule 3, ADR 0159 rule 1: ``bars[as_of][symbol]`` is the as-traded bar of every
    #: ticker in the date's file, ``None`` for one without a bar that day.
    bars: Mapping[str, Mapping[str, Mapping[str, Any] | None]] = field(default_factory=dict)
    #: ``actions[as_of][symbol]`` is the dividends and splits that take effect at the date's session.
    actions: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    #: ADR 0159 rule 1, a backtest's only: ``next_splits[as_of][symbol]`` is the ratio of a split that
    #: takes effect at the session after the date.
    next_splits: Mapping[str, Mapping[str, float]] = field(default_factory=dict)
    #: ADR 0150 rule 8, a paper deployment's only: ``benchmark[as_of]`` is ``{ticker, closeunadj, actions}``.
    benchmark: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    #: ADR 0159 rule 8, a backtest's only: the tickers it asked for on each date. ``None`` for a
    #: paper deployment and for a package with rows, whose files hold every row they will have.
    answered: Mapping[str, set[str]] | None = None

    @staticmethod
    def _parse(data: Mapping[str, Any]) -> dict[str, Any]:
        # Version 2 differs only in how ``others`` ranks were computed (ADR 0041).
        if data.get("kind") != "sigmarail.universe_capture" or data.get("version") not in (1, 2):
            raise ValueError("capture must be {kind: sigmarail.universe_capture, version: 1 or 2}")
        fields = tuple(data["fields"])
        members, others = _by_date(data["members"], tuple), _by_date(data.get("others", {}), dict)
        for section in (members, others):
            on_disk = isinstance(section, SessionRows)
            for d in section:
                if on_disk and not section.lacks(d, frozenset(fields)):
                    continue  # checked as the file was read: don't read every date again
                rows = section[d]
                for row in rows.values() if isinstance(rows, dict) else rows:
                    missing = set(fields) - set(row)
                    if missing:
                        raise ValueError(f"capture {d}: row lacks fields {sorted(missing)}")
        market = data.get("market")
        return {
            "fields": fields, "members": members, "others": others,
            "market": None if market is None else dict(market),
            "cost_fields": tuple(data.get("cost_fields") or ()),
            "cost_rows": _by_date(data.get("cost_rows") or {}, dict),
            "classification": {d: dict(c) for d, c in (data.get("classification") or {}).items()},
            "query_sql_hash": data.get("query_sql_hash"),
            "bars": {d: {t: _bar_values(bar) for t, bar in bars.items()} for d, bars in (data.get("bars") or {}).items()},
            "actions": _by_date(data.get("actions") or {}, dict),
            "next_splits": _by_date(data.get("next_splits") or {}, dict),
            "benchmark": _by_date(data.get("benchmark") or {}, dict),
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> Capture:
        return cls(**cls._parse(data))

    def add_date_file(self, raw: bytes, *, data_date: date, sha256: str) -> str:
        """Add one data date from its capture file (ADR 0099 rules 2 and 3, ADR 0159).

        ``raw`` is the file's bytes and ``sha256`` its line in ``capture/index.jsonl``. The file
        is one date of the capture format, for this capture's fields. Returns the hash computed
        from the bytes, which the decision records. Raises :class:`CaptureFileError` when the
        hash doesn't match, the date is already here, or the file holds anything else.
        """
        as_of = data_date.isoformat()
        if as_of in self.members:
            raise CaptureFileError(f"capture {as_of} is already part of the run")
        computed, parsed = self._read_file(raw, as_of, f"capture/{as_of}.json", sha256)
        # The frozen fields keep their mappings; a date is added once and never changes.
        self.members[as_of] = parsed["members"][as_of]  # type: ignore[index]
        for name in ("others", "cost_rows", "classification", "bars", "actions", "next_splits", "benchmark"):
            if as_of in parsed[name]:
                getattr(self, name)[as_of] = parsed[name][as_of]
        # A date without a market row reads it as missing; the regime's ``missing`` decides (ADR 0033).
        if self.market is not None and as_of in (parsed["market"] or {}):
            self.market[as_of] = parsed["market"][as_of]  # type: ignore[index]
        return computed

    def _read_file(self, raw: bytes, as_of: str, name: str, sha256: str) -> tuple[str, dict[str, Any]]:
        """The hash and the sections of a file that is what the index says, for this run's query,
        and holds the one date ``as_of``."""
        computed = "sha256:" + hashlib.sha256(raw).hexdigest()
        if computed != sha256:
            raise CaptureFileError(f"{name} hashes to {computed}, but the index says {sha256}")
        try:
            parsed = self._parse(json.loads(raw))
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise CaptureFileError(f"{name} is not a capture: {exc}") from exc
        if parsed["fields"] != self.fields:
            raise CaptureFileError(f"{name} has fields {list(parsed['fields'])}, not the run's {list(self.fields)}")
        if parsed["cost_fields"] != self.cost_fields:
            raise CaptureFileError(f"{name} has cost fields {list(parsed['cost_fields'])}, "
                                   f"not the run's {list(self.cost_fields)}")
        if self.query_sql_hash is not None and parsed["query_sql_hash"] != self.query_sql_hash:
            raise CaptureFileError(f"{name} was queried with {parsed['query_sql_hash']}, "
                                   f"not the run's {self.query_sql_hash}")
        dated = [*parsed["others"], *(parsed["market"] or {}), *parsed["cost_rows"], *parsed["classification"],
                 *parsed["bars"], *parsed["actions"], *parsed["next_splits"], *parsed["benchmark"]]
        if list(parsed["members"]) != [as_of] or any(d != as_of for d in dated):
            raise CaptureFileError(f"{name} must hold the one date {as_of}")
        return computed, parsed

    def add_answer(self, raw: bytes, *, data_date: date, name: str, sha256: str, tickers: Iterable[str]) -> None:
        """Add the rows and prices of ``tickers`` on a date already here, from the file of a
        request's answer (ADR 0159 rule 8). A ticker the date's own file lists keeps what it says."""
        as_of = data_date.isoformat()
        _, parsed = self._read_file(raw, as_of, name, sha256)
        listed = {str(row["ticker"]) for row in self.members[as_of]}
        for section in ("others", "cost_rows", "bars", "actions", "next_splits"):
            kept = getattr(self, section).setdefault(as_of, {})
            kept.update((t, value) for t, value in parsed[section].get(as_of, {}).items() if t not in listed)
        self.answered.setdefault(as_of, set()).update(tickers)  # type: ignore[union-attr]

    def forget_dates(self) -> None:
        """Drop every date. A backtest holds one at a time: its files stay on disk (ADR 0159)."""
        for section in (self.members, self.others, self.cost_rows, self.classification, self.market,
                        self.bars, self.actions, self.next_splits, self.benchmark, self.answered):
            if section is not None:
                section.clear()  # type: ignore[attr-defined]

    def rows(self, as_of: date) -> tuple[Mapping[str, Any], ...] | None:
        rows = self.members.get(as_of.isoformat())
        return None if rows is None else tuple(rows)

    def other(self, as_of: date, symbol: str) -> Mapping[str, Any] | None:
        """The query's fields for a symbol it doesn't list that day; ``None`` without a screener row."""
        row = self.others.get(as_of.isoformat(), {}).get(symbol)
        if row is None:
            self._check_known(as_of.isoformat(), symbol)
        return row

    def _check_known(self, as_of: str, symbol: str) -> None:
        """A missing row is unknown only when the date's files were read for the symbol. A backtest
        that didn't ask for it stops (ADR 0159 rule 8)."""
        if self.answered is None or as_of not in self.members or symbol in self.answered.get(as_of, ()):
            return
        if all(str(row["ticker"]) != symbol for row in self.members[as_of]):
            raise CaptureFileError(f"capture/{as_of}.json does not list {symbol}, and the run did not ask for it")

    def bar(self, as_of: date, symbol: str) -> Bar | None:
        """The symbol's bar in the date's file, as it traded: it already includes every split up
        to that date. ``None`` without one, or without a close: the symbol has no price that day
        (ADR 0042). An unknown open, high or low stays ``None``."""
        row = self.bars.get(as_of.isoformat(), {}).get(symbol)
        if row is None or row["closeunadj"] is None:
            return None
        return Bar(session=as_of, open=row["open"], high=row["high"], low=row["low"],
                   close=row["closeunadj"], volume=row["volume"])

    def splits_after(self, as_of: date) -> Mapping[str, float]:
        """The splits that take effect at the session after the date, of every stock its files name.
        A file without them stops the run: a split the decision missed would be a wrong price."""
        if as_of.isoformat() not in self.next_splits:
            raise CaptureFileError(f"capture/{as_of}.json does not say which splits come next; start the run again")
        return self.next_splits[as_of.isoformat()]

    def tickers(self) -> set[str]:
        """Every ticker captured on any date, in the Universe or dropped from it."""
        if isinstance(self.members, SessionRows):
            members = self.members.tickers
        else:
            members = {str(row["ticker"]) for rows in self.members.values() for row in rows}
        if isinstance(self.others, SessionRows):
            return members | self.others.tickers
        return members | {ticker for rows in self.others.values() for ticker in rows}

    def market_row(self, as_of: date) -> Mapping[str, Any] | None:
        return None if self.market is None else self.market.get(as_of.isoformat())

    def cost_row(self, as_of: str, symbol: str) -> dict[str, Any]:
        """ADR 0046: the cost fields' values for a symbol on a data date (``None`` when unknown)."""
        row = self.cost_rows.get(as_of, {}).get(symbol)
        if row is None:
            if self.cost_fields:
                self._check_known(as_of, symbol)
            row = {}
        return {f: row.get(f) for f in self.cost_fields}


@dataclass
class _Insight:
    direction: str
    period_days: float
    confidence: float | None
    weight: float | None
    expires_after_session: int
    setup: str | None = None


class StrategyRuntime:
    """Run a version 3 document's five slots, one session per ``decide`` call."""

    def __init__(self, document: Mapping[str, Any], params: Mapping[str, Any], capture: Capture,
                 *, initial_cash: float) -> None:
        self.doc: StrategyDocument = load_document(dict(document))
        self.params = param_values(self.doc, dict(params))
        self.capture = capture
        #: On paper, each symbol's split ratio after the data date, which the harness sets before
        #: each decision. ``None`` in a backtest: under before_open every split since the last
        #: decision is, under at_close none.
        self.splits_after_data: Mapping[str, float] | None = None
        #: The run's data dates in order: its trading sessions, for counting sessions (ADR 0096).
        self._data_dates = sorted(capture.members)
        missing = set(self.doc.universe.query.fields) - set(capture.fields)
        if missing:
            raise ValueError(f"capture lacks query fields {sorted(missing)}")
        if reads_market(dict(document)) and capture.market is None:
            raise ValueError("the strategy reads mkt or regime, but the capture has no market rows")
        #: The market signals the strategy names, kept with each session (ADR 0147 rule 14).
        self._market_fields = _market_fields(document)
        self.regime = RegimeState(self.doc.regime) if self.doc.regime is not None else None
        self.book = StateBook(cash=float(initial_cash))
        self.allocation = AllocationConfig.from_json(self.doc.portfolio.allocation.limits_json())
        self.slots = {
            "universe": RuleSet(slot="universe", rules=self.doc.universe.rules),
            "alpha": RuleSet(slot="alpha", rules=self.doc.alpha.rules),
            "portfolio": RuleSet(slot="portfolio", rules=self.doc.portfolio.rules),
            "execution": RuleSet(slot="execution", rules=self.doc.execution.rules),
        }
        risk_rules = getattr(self.doc.risk, "rules", None)
        if risk_rules is not None:
            self.slots["risk"] = RuleSet(slot="risk", rules=risk_rules)
        #: Each Risk pass after the first needs a newly matched rule, so this bounds the passes.
        self._risk_pass_limit = len(risk_rules or ()) + 1
        self.once: dict[str, OnceState] = {slot: OnceState() for slot in self.slots}
        self.insights: dict[str, _Insight] = {}
        self.records: list[dict[str, Any]] = []
        self._seen_orders: set[int] = set()
        #: Fills of a skipped decision, for the next one's closed trades (ADR 0091 rule 3).
        self._held_fills: list[Fill] = []
        self._held_splits: dict[str, list[dict[str, Any]]] = {}  # splits since the decision, restored
        self._closed_trades: list[ClosedTrade] = []
        #: The state paths each rule's condition reads, by (slot, rule id).
        self._reads: dict[tuple[str, str], tuple[tuple[str, str], ...]] = {}
        #: What restored state must belong to: this document with these parameters (#224).
        self._identity = hashlib.sha256(json.dumps(
            {"document": dict(document), "params": dict(self.params)}, sort_keys=True, default=str,
        ).encode("utf-8")).hexdigest()
        #: Set by ``restore``: the next decision first checks the state against the broker.
        self._verify_after_restore = False

    # ----- live state (ADR 0012, #224) --------------------------------------------------

    def snapshot(self, fills_since_decision: Sequence[Fill] = (),
                 splits: Mapping[str, Sequence[Mapping[str, Any]]] | None = None) -> dict[str, Any]:
        """The runtime's state as JSON: what a live deployment persists after each decision and fill.

        ``fills_since_decision`` are the fills LEAN reported since the last decision, which the
        adapter holds until the next one. They are kept with the fills of skipped decisions, so
        a restart before the next decision still counts their closed trades (ADR 0091 rule 3).
        """
        return {
            "kind": STATE_KIND,
            "version": STATE_VERSION,
            "identity": self._identity,
            "book": book_to_json(self.book),
            "once": {slot: sorted([list(k) for k in state.fired], key=lambda k: [str(x) for x in k])
                     for slot, state in sorted(self.once.items())},
            "insights": {s: asdict(i) for s, i in sorted(self.insights.items())},
            "regime": None if self.regime is None else {
                "state": self.regime.state, "consecutive_on": self.regime.consecutive_on,
                "consecutive_off": self.regime.consecutive_off},
            # Not the seen order ids: a new LEAN process numbers its orders from 1 again.
            "fills": [_fill_to_json(f) for f in (*self._held_fills, *fills_since_decision)],
            # Splits LEAN applied since the last decision, which the next one applies to the
            # book: each with its ratio, its session and its place among the ticker's fills (#896).
            **({"splits": {t: [dict(p) for p in s] for t, s in sorted(splits.items())}} if splits else {}),
            # ADR 0099: a paper deployment's data dates, including those it skipped without a
            # capture file, so sessions are still counted across them after a restart.
            "data_dates": list(self._data_dates),
        }

    def restore(self, snapshot: Mapping[str, Any]) -> None:
        """Continue from ``snapshot`` after a restart.

        The next decision checks the restored positions against the broker's before it
        decides (ADR 0012): a fill of a recorded order explains a change, anything else
        raises :class:`ReconciliationError`.
        """
        if snapshot.get("kind") != STATE_KIND or snapshot.get("version") != STATE_VERSION:
            raise ReconciliationError(f"not a version {STATE_VERSION} {STATE_KIND} snapshot")
        if snapshot.get("identity") != self._identity:
            raise ReconciliationError("the stored state belongs to another strategy document or parameters")
        self.book = book_from_json(dict(snapshot["book"]))
        self.once = {slot: OnceState() for slot in self.slots}
        for slot, fired in (snapshot.get("once") or {}).items():
            if slot in self.once:
                self.once[slot] = OnceState(frozenset((k[0], k[1], k[2]) for k in fired))
        self.insights = {s: _Insight(**i) for s, i in (snapshot.get("insights") or {}).items()}
        regime = snapshot.get("regime")
        if self.regime is not None and regime is not None:
            self.regime.state = bool(regime["state"])
            self.regime.consecutive_on = int(regime["consecutive_on"])
            self.regime.consecutive_off = int(regime["consecutive_off"])
        # The fills no decision has counted yet: the next decision counts them first. A state
        # saved before fills were persisted has none, as before.
        self._held_fills = [_fill_from_json(f) for f in snapshot.get("fills") or ()]
        self._held_splits = {t: [dict(p) for p in s] for t, s in (snapshot.get("splits") or {}).items()}
        for as_of in snapshot.get("data_dates") or ():
            self._note_data_date(str(as_of))
        self._seen_orders = set()
        self._verify_after_restore = True

    # ----- the capture files, one data date per session (ADR 0099, ADR 0159) ----------------

    def add_capture_file(self, raw: bytes, *, data_date: date, sha256: str) -> str:
        """Add the data date's capture file; return the hash the decision records (rule 2).

        Raises :class:`CaptureFileError` when the file isn't what the index says (rule 3)."""
        computed = self.capture.add_date_file(raw, data_date=data_date, sha256=sha256)
        self._note_data_date(data_date.isoformat())
        return computed

    def tickers_followed(self) -> tuple[set[str], set[str]]:
        """What the next decision may read a row for though the Universe doesn't list it: the tickers
        held at the last decision or filled since, and those whose signal is still live then."""
        return (set(self.book.positions) | {fill.symbol for fill in self._held_fills},
                {s for s, i in self.insights.items() if i.expires_after_session > self.book.session})

    def note_data_dates(self, data_dates: Iterable[str]) -> None:
        """A backtest's data dates are all known when it starts (ADR 0159)."""
        self._data_dates = sorted({*self._data_dates, *data_dates})

    def note_skipped_data_date(self, data_date: date) -> None:
        """A paper session skipped without its file is still a session (ADR 0096 rule 3)."""
        self._note_data_date(data_date.isoformat())

    def _note_data_date(self, as_of: str) -> None:
        index = bisect.bisect_left(self._data_dates, as_of)
        if index == len(self._data_dates) or self._data_dates[index] != as_of:
            self._data_dates.insert(index, as_of)

    def _check_restored(self, context: DecisionContext) -> None:
        """ADR 0012: the broker is authoritative; the stored state may differ from it only by
        fills of the orders it recorded as pending. Anything else halts the deployment."""
        problems = [problem for symbol in sorted(set(context.positions) | set(self.book.positions))
                    if (problem := self.unexplained_shares(symbol, context.position(symbol).quantity)) is not None]
        if problems:
            raise ReconciliationError(
                "the stored state does not match the broker, so the deployment stops instead of guessing "
                "(ADR 0012); a split or a trade outside the strategy while it was down needs a decision: "
                + "; ".join(problems))

    def unexplained_shares(self, symbol: str, broker: int, fills: Iterable[Fill] = (),
                           splits: Mapping[str, float] | None = None,
                           points: Mapping[str, Sequence[tuple[int, float]]] | None = None) -> str | None:
        """ADR 0012: what's wrong when the broker's ``broker`` shares of ``symbol`` differ from the
        book's after ``fills`` (those since the last decision, in order) and ``splits`` (new
        shares per old, applied by the broker since then, which the book applies at the next
        decision), beyond what the book's pending order or the position's protective stop can
        explain; None when nothing is. ``points``: each split in order, with how many of the
        symbol's fills came before it (all, by default): the shares are rescaled split by split."""
        ratio = float((splits or {}).get(symbol, 1.0))
        stored = self.book.positions[symbol].quantity if symbol in self.book.positions else 0
        own = [int(f.quantity) for f in fills if f.symbol == symbol]
        shares, done = stored, 0
        for before, step in (points or {}).get(symbol) or (((len(own), ratio),) if ratio != 1.0 else ()):
            # Rounded down as the broker holds them (cash in lieu): the same rounding on both
            # sides, so a fraction paid in cash is never a gap a stop sale would have to explain.
            shares = split_shares(shares + sum(own[done:before]), step)
            done = before
        expected = shares + sum(own[done:])
        delta = broker - expected
        if not delta:
            return None
        order = self.book.orders.get(symbol)
        pending = split_shares(order.pending_quantity, ratio) if order is not None else 0
        if pending and delta * pending > 0 and abs(delta) <= abs(pending):
            return None  # the recorded order filled, wholly or partly, while the deployment was down
        held = self.book.positions.get(symbol)
        if held is not None and held.stop is not None and delta < 0 and broker >= 0:
            # The position's resting protective stop sold it, wholly or partly, while the
            # deployment was down (ADR 0028 rule 3); the reconcile records the sale.
            return None
        return (f"{symbol}: the broker holds {broker} shares, the stored state {expected}"
                + (f" with {pending} pending" if pending else " and no pending order"))

    # ----- the hook ---------------------------------------------------------------------

    def __call__(self, context: DecisionContext) -> list[OrderIntent]:
        return self.decide(context)

    def decide(self, context: DecisionContext) -> list[OrderIntent]:
        record: dict[str, Any] = {"session": context.session.isoformat(),
                                  "data_through": context.data_through.isoformat()}
        if self.book.session_date is not None and context.data_through == self.book.session_date:
            # ADR 0015: a decision uses data through the previous completed session; a second
            # decision on the same data date has nothing new to decide.
            record["skipped"] = f"no new data date: data through {context.data_through.isoformat()} was already decided"
            self._held_fills.extend(context.fills)
            self.records.append(record)
            return []
        results = self._reconcile(context)
        if results:
            # What LEAN did with earlier orders: a broker refusal is a fact (ADR 0042 §3).
            record["order_results"] = results
        if self._closed_trades:
            # ADR 0091 rule 3: the trades behind acct.loss_streak and sym.last_trade_return,
            # with why a result is unknown.
            record["closed_trades"] = [t.to_json() for t in self._closed_trades]
        self.book.begin_decision(context.session)
        param_ns = {("param", k): v for k, v in self.params.items()}
        market = self.capture.market_row(context.data_through)
        regime = None
        if self.regime is not None:
            regime = score, on = self.regime.update(market)
            record["regime"] = {"score": score, "on": on, "market_row": market is not None}
        common = universe_step.common_values(self.params, market, regime)
        if self._market_fields:
            # ADR 0147 rule 14: once per session, null where a signal is missing.
            record["market"] = {name: _json_value(common[("mkt", name)]) for name in self._market_fields}
        rows = self.capture.rows(context.data_through)
        if rows is None:
            record["skipped"] = f"no captured universe for {context.data_through.isoformat()}"
            self.records.append(record)
            return []

        # 1. Universe.
        row_values: dict[str, dict[tuple[str, str], Any]] = {}
        members: list[str] = []
        record["universe"] = []
        # The Universe step is shared with the after-rules preview (ADR 0097 rule 1).
        outcomes, self.once["universe"] = universe_step.run_universe(
            self.slots["universe"], self.doc.universe.query.fields, rows, common, self.once["universe"])
        for row, outcome in zip(rows, outcomes, strict=True):
            symbol, values, trace, included = outcome.symbol, outcome.values, outcome.trace, outcome.included
            row_values[symbol] = values
            if included:
                members.append(symbol)
            else:
                # A row the Universe rules leave out is not a member, like one the filter dropped.
                row_values[symbol] = self._row_ns(row, in_universe=False)
            # ADR 0061 rule 1 (amended, #805): row values only for the rows the record keeps,
            # members and rows a rule matched, so the record grows with what it explains.
            kept = included or any(r.status == "matched" for r in trace.rules)
            record["universe"].append(self._trace_json("universe", trace, values, rows=kept, included=included))
        for symbol in self.book.positions:
            if symbol not in row_values:
                other = self.capture.other(context.data_through, symbol)
                row_values[symbol] = self._row_ns(other, in_universe=False)

        max_positions = self.allocation_limit("max_positions", param_ns)
        held = sorted(self.book.positions)

        # 2. Alpha.
        record["alpha"] = []
        for symbol in sorted(set(members) | set(held)):
            values = {**row_values[symbol], **self._state_ns(symbol, max_positions), **common}
            trace = self._run("alpha", symbol, values)
            for e in trace.effects:
                if isinstance(e, fx.Insight):
                    self.insights[symbol] = _Insight(e.direction, e.period_days, e.confidence, e.weight,
                                                     self.book.session + max(int(round(e.period_days)), 1) - 1,
                                                     e.setup)
            alpha_extra = {}
            shadowed = self._shadowed("alpha", trace, values)
            if shadowed:
                alpha_extra["also_true"] = shadowed
            record["alpha"].append(self._trace_json("alpha", trace, values, **alpha_extra))
        live = {s: i for s, i in self.insights.items() if i.expires_after_session >= self.book.session}
        self.insights = live

        # 3. Portfolio rules, then allocation.
        group_facts = self._group_facts(held, row_values)
        record["portfolio"] = []
        desired: dict[str, Desired] = {}
        quantity_targets: dict[str, int] = {}
        # ADR 0042: rules see sym.price_known and decide; the runtime only refuses what it
        # cannot size, and records it.
        unsized: list[dict[str, Any]] = []
        for symbol in sorted(set(live) | set(held)):
            if symbol not in row_values:
                row_values[symbol] = self._row_ns(self.capture.other(context.data_through, symbol), in_universe=False)
            values = {**row_values[symbol], **self._state_ns(symbol, max_positions),
                      **self._cand_ns(live.get(symbol)), **group_facts(symbol), **common}
            trace = self._run("portfolio", symbol, values)
            for e in trace.effects:
                # The first target ends the slot for the symbol (ADR 0094), so there is at most one.
                if isinstance(e, fx.Exit):
                    desired[symbol] = Desired(exit=True)
                elif isinstance(e, fx.TargetWeight):
                    desired[symbol] = Desired(weight=float(e.weight))
                elif isinstance(e, fx.TargetQuantity):
                    # Sized in shares and placed (ADR 0042 §3). Its allocation weight uses the
                    # last known close; with none in the run it takes a slot and adds no weight.
                    # What LEAN then does with the order is recorded at the next decision.
                    quantity_targets[symbol] = int(e.quantity)
                    price = self.book.last_prices.get(symbol)
                    equity = self.book.equity()
                    if price is None:
                        desired[symbol] = Desired(weight=0.0, unweighed=True)
                    else:
                        desired[symbol] = Desired(weight=(e.quantity * price / equity) if equity > 0 else 0.0)
            shadowed = self._shadowed("portfolio", trace, values)
            portfolio_extra = {"also_true": shadowed} if shadowed else {}
            record["portfolio"].append(self._trace_json("portfolio", trace, values, **portfolio_extra))
        holdings = {s: self.book.namespaces(s, max_positions=None)[("pos", "weight")] or 0.0 for s in held}
        if self.book.paused:
            self._drop_entries_desired(desired, quantity_targets, holdings)
        result = allocate(self.allocation, desired=desired, holdings=holdings,
                          rows={s: v for s, v in row_values.items()}, params=param_ns)
        targets = dict(result.targets)
        self._reduce_share_targets(result, desired, quantity_targets)
        record["allocation"] = {"limits": result.limits,
                                # held and requested are set for increases only (ADR 0044), limit
                                # and group when a group limit decided (ADR 0045), requested_quantity
                                # and quantity when a share target was reduced.
                                "decisions": [{k: v for k, v in d.__dict__.items()
                                               if v is not None or k not in _OPTIONAL_DECISION_KEYS}
                                              for d in result.decisions], "targets": targets}
        no_price = {"holdings": self.book.stale_holdings(),
                    "candidates": sorted(s for s in live if s not in self.book.positions
                                         and not self.book.price_known(s))}
        if no_price["holdings"] or no_price["candidates"]:
            record["no_price"] = no_price

        # 4. Risk.
        if "risk" in self.slots:
            record["risk"] = []
            for symbol in held:
                effects, passes = self._run_risk(symbol, {**row_values[symbol], **group_facts(symbol)},
                                                 max_positions, common)
                for e in effects:
                    if isinstance(e, fx.ExitFraction):
                        weight_target = symbol in desired and symbol not in quantity_targets
                        if weight_target and targets.get(symbol) == 0.0:
                            pass  # Portfolio already exits the position in full
                        elif weight_target and self.book.price_known(symbol):
                            # Portfolio set a new target weight: scale it.
                            current = targets.get(symbol, holdings[symbol])
                            targets[symbol] = max(current * (1.0 - float(e.fraction)), 0.0)
                        else:
                            # An exit is sized in shares (ADR 0042 §3): sell floor(shares * fraction)
                            # of the share target, or of the position. A new target weight without a
                            # price can't become shares, so the fraction applies to the position.
                            if weight_target and symbol in targets:
                                unsized.append({"symbol": symbol, "target_weight": targets[symbol],
                                                "reason": "no price for the data date to convert a weight to shares;"
                                                          " exit_fraction sized from the position instead"})
                            shares = quantity_targets.get(symbol, self.book.positions[symbol].quantity)
                            sell = int((Decimal(shares) * Decimal(str(e.fraction))).to_integral_value(ROUND_FLOOR))
                            quantity_targets[symbol] = max(shares - sell, 0)
                            targets.setdefault(symbol, holdings[symbol])
                    # set_stop, cooldown and pause_entries are state: _run_risk applies them
                    # after each pass, so a later pass reads them.
                record["risk"].append(_risk_trace_json([self._trace_json("risk", t, v) for t, v in passes]))
            if self.book.paused:
                # A pause started this decision also stops this decision's entries.
                self._drop_entries_targets(targets, quantity_targets, holdings)

        # 5. Execution.
        intents: list[OrderIntent] = []
        side_changed: list[dict[str, Any]] = []
        record["execution"] = []
        equity = self.book.equity()
        for symbol in sorted(targets):
            if self.book.namespaces(symbol, max_positions=None)[("order", "is_pending")]:
                record["execution"].append({"symbol": symbol, "skipped": "an order is already pending"})
                continue
            position = self.book.positions.get(symbol)
            held_qty = position.quantity if position is not None else 0
            want = quantity_targets.get(symbol)
            if want is None and targets[symbol] == 0:
                want = 0  # a full exit is sized in shares and needs no price
            elif want is None and not self.book.price_known(symbol):
                if held_qty and targets[symbol] == holdings.get(symbol):
                    continue  # an unchanged holding (ADR 0006)
                # ADR 0042: a weight cannot become shares without a close for the data date.
                unsized.append({"symbol": symbol, "target_weight": targets[symbol],
                                "reason": "no price for the data date to convert a weight to shares"})
                record["execution"].append({"symbol": symbol, "unsized": True,
                                            "target_weight": targets[symbol]})
                continue
            elif want is None:
                want = whole_shares(targets[symbol], equity, self._price(symbol))
            delta = want - held_qty
            if delta == 0:
                continue
            # ADR 0040: an entry takes the candidate's setup; other orders carry the position's.
            if position is not None:
                setup = position.entry_setup
            else:
                setup = live[symbol].setup if symbol in live else None
            side = "buy" if delta > 0 else "sell"
            values = {**row_values.get(symbol, self._row_ns(None, in_universe=False)),
                      **self._state_ns(symbol, max_positions), **common,
                      ("order", "side"): side}  # ADR 0050: the side of this target's order
            trace = self._run("execution", symbol, values)
            orders = [e for e in trace.effects if isinstance(e, fx.Order)]
            record["execution"].append(self._trace_json("execution", trace, values, quantity=delta))
            if not orders and trace.matched:
                # ADR 0042: a matched rule whose order price is unknown can't be placed.
                unsized.append({"symbol": symbol, "target_quantity": want,
                                "reason": f"rule {trace.matched[0]} matched, but an order price is unknown"})
                record["execution"][-1]["unsized"] = True
                continue
            if not orders:
                raise NotRunnable(
                    f"{context.session}: no Execution rule matched the {side} order for {symbol} (holding {held_qty} "
                    f"shares, target {want} shares), so the run stopped. Check should have found this before the run. "
                    f"Add an Execution rule with the condition “Order side equals {side}”, save the strategy and run "
                    "it again.")
            # #637: the order used is the first one placed, by the rule that placed it. A
            # higher-priority rule that matched with an unknown price placed nothing (ADR 0042).
            rule_id, first = next((r.rule_id, e) for r in trace.rules for e in r.effects if isinstance(e, fx.Order))
            order = _rescaled(first, self._split_after_data(context, symbol))
            kind = _intent_type(symbol, order, delta, rule_id, context.session, decide=self.doc.schedule.decide)
            price = order.stop if order.stop is not None else order.limit
            if price is not None and symbol not in quantity_targets and targets[symbol] != 0:
                # ADR 0028 rule 2: the quantity is fixed now, sized at the stop or limit price.
                if not price > 0:
                    raise NotRunnable(f"{symbol}: the {order.order_type} order's price {price} is not positive")
                sized = whole_shares(targets[symbol], equity, price) - held_qty
                if sized == 0 or (sized > 0) != (delta > 0):
                    # ADR 0050 rule 3: the order can't be placed as decided; none is placed.
                    side_changed.append({"symbol": symbol, "rule": rule_id, "side": side, "price": price,
                                         "target_weight": targets[symbol], "shares": sized})
                    record["execution"][-1]["side_changed"] = True
                    continue
                delta = sized
                want = held_qty + sized
                record["execution"][-1]["quantity"] = delta
            intents.append(OrderIntent(symbol=symbol, quantity=int(delta), order_type=kind,
                                       tag=f"v3:{rule_id}",
                                       # #762: an order sized in shares has no decided weight.
                                       reason={"target_weight": None if symbol in quantity_targets
                                               else targets[symbol],
                                               "target_quantity": want, "setup": setup},
                                       limit=order.limit, stop=order.stop, attach_stop=order.attach_stop))
            # ADR 0044: a buy records the setup of the insight behind it, an add's included.
            buy_setup = (live[symbol].setup if symbol in live else None) if position is not None else setup
            self.book.order_submitted(symbol, int(delta), entry_setup=buy_setup if delta > 0 else None,
                                      attach_stop=order.attach_stop,
                                      attach_stop_rule=rule_id if order.attach_stop is not None else None)
        if unsized:
            record["unsized"] = unsized
        if side_changed:
            record["side_changed"] = side_changed
        record["orders"] = [i.to_dict() for i in intents]
        if intents:
            # ADR 0147 rule 14: the screen row of each ticker ordered.
            returned = {outcome.symbol for outcome in outcomes}
            record["order_rows"] = _order_rows(intents, {
                s: values for s, values in row_values.items()
                if s in returned or self.capture.other(context.data_through, s) is not None})
        # ADR 0061 rule 1: each open position's stop in force after this decision, and the rule
        # that set it. A buy's attached stop joins when the buy fills.
        record["stops"] = [{"symbol": s, "stop": p.stop, "rule": p.stop_rule}
                           for s, p in sorted(self.book.positions.items())]
        record["state"] = {"cash": self.book.cash, "equity": self.book.equity(),
                           "positions": {s: p.quantity for s, p in self.book.positions.items()},
                           "entry_setups": {s: p.entry_setup for s, p in self.book.positions.items()},
                           "peak_equity": self.book.peak_equity, "drawdown": self.book.drawdown(),
                           "paused_until": None if self.book.paused_until is None else self.book.paused_until.isoformat()}
        self.records.append(record)
        return intents

    # ----- helpers ----------------------------------------------------------------------

    def _reduce_share_targets(self, result: AllocationResult, desired: Mapping[str, Desired],
                              quantity_targets: dict[str, int]) -> None:
        """Lower each share target the allocation reduced, and record both counts on its decision.

        Runs before Risk, so an ``exit_fraction`` takes its fraction of the reduced count. Without
        a price for the data date a share target stays as written (ADR 0042), except on a holding
        already at ``max_weight``, which the allocation holds at its current shares.
        """
        for symbol, authored in quantity_targets.items():
            position = self.book.positions.get(symbol)
            held = position.quantity if position is not None else 0
            if symbol not in result.targets:
                if position is None:
                    continue  # a candidate the allocation left out: nothing is placed
                shares = held  # already at max_weight: the allocation keeps the holding as it is
            elif self.book.price_known(symbol):
                shares = reduced_shares(authored, wanted=desired[symbol].weight, allowed=result.targets[symbol],
                                        equity=self.book.equity(), price=self.book.last_prices[symbol], held=held)
            else:
                continue
            if shares < authored:
                quantity_targets[symbol] = shares
                result.record_quantity(symbol, requested=authored, placed=shares)

    def _drop_entries_desired(self, desired: dict[str, Desired], quantity_targets: dict[str, int],
                              holdings: Mapping[str, float]) -> None:
        """While paused, Portfolio targets may only hold or reduce positions (ADR 0033)."""
        for symbol in list(desired):
            want = desired[symbol]
            if want.exit:
                continue
            held = holdings.get(symbol)
            if held is None:
                del desired[symbol]
                quantity_targets.pop(symbol, None)
            elif (want.weight or 0.0) > held:
                desired[symbol] = Desired(weight=held)
                quantity_targets.pop(symbol, None)

    def _drop_entries_targets(self, targets: dict[str, float], quantity_targets: dict[str, int],
                              holdings: Mapping[str, float]) -> None:
        for symbol in list(targets):
            held_qty = self.book.positions[symbol].quantity if symbol in self.book.positions else 0
            if held_qty == 0:
                del targets[symbol]
                quantity_targets.pop(symbol, None)
                continue
            if targets[symbol] > holdings.get(symbol, 0.0):
                targets[symbol] = holdings.get(symbol, 0.0)
            if quantity_targets.get(symbol, 0) > held_qty:
                quantity_targets[symbol] = held_qty

    def allocation_limit(self, name: str, param_ns: Mapping[tuple[str, str], Any]) -> int:
        from sigmarail_spec.lang import evaluate

        return int(evaluate(getattr(self.allocation, name), dict(param_ns)))

    def _run_risk(self, symbol: str, row: Mapping[tuple[str, str], Any], max_positions: int | None,
                  common: Mapping[tuple[str, str], Any]):
        """Run Risk for one position so that rules see the stops this decision sets.

        Rules stay pure: each pass evaluates rules on the position's current state, and the
        slot applies the effects. When a pass's ``set_stop`` effects change the stop, they are
        applied and the rules that have not matched yet in this decision run again on the new
        stop. State effects (``set_stop``, ``cooldown``, ``pause_entries``) are applied after
        each pass, so a later pass reads them; ``exit_fraction`` effects are returned in order
        for the caller. A rule matches at most once per decision and the once-state carries
        from pass to pass, so each effect applies once and each ``once`` rule fires once. A
        full exit ends the passes.
        """
        rules = list(self.slots["risk"].rules)
        once = self.once["risk"]
        matched: set[str] = set()
        effects: list[Any] = []
        passes: list[tuple[RuleTrace, dict[tuple[str, str], Any]]] = []
        for _ in range(self._risk_pass_limit):
            ruleset = RuleSet(slot="risk", rules=[r for r in rules if r.id not in matched])
            values = {**row, **self._state_ns(symbol, max_positions), **common}
            trace = ruleset.evaluate(symbol, values, once)
            once = trace.once_state
            passes.append((trace, values))
            matched |= {r.rule_id for r in trace.rules if r.status == "matched"}
            effects.extend(trace.effects)
            stops = [float(e.price) for e in trace.effects if isinstance(e, fx.SetStop)]
            changed = bool(stops) and stops[-1] != self.book.positions[symbol].stop
            for result in trace.rules:
                for e in result.effects:
                    if isinstance(e, fx.SetStop):
                        self.book.set_stop(symbol, float(e.price), rule=result.rule_id)
                    elif isinstance(e, fx.Cooldown):
                        self.book.cooldown(symbol, int(e.sessions))
                    elif isinstance(e, fx.PauseEntries):
                        self.book.pause_entries(int(e.days))
            if not changed or trace.stopped_by is not None:
                self.once["risk"] = once
                return effects, passes
        raise NotRunnable(f"{symbol}: Risk stops did not settle after {self._risk_pass_limit} passes")

    def _trace_json(self, slot: str, trace: RuleTrace, values: Mapping[tuple[str, str], Any],
                    *, rows: bool = True, **extra: Any) -> dict[str, Any]:
        """A rule trace as JSON, with the values each evaluated condition read (ADR 0061 rule 1).

        ``read`` maps each state path (``pos``, ``acct``, ``cand``, ``sym``, ``grp``, ``order``)
        and each ``row`` field that a rule's condition references to the value it saw; ``null``
        is unknown. Only the fields a condition names are copied, never the whole row; with
        ``rows`` false (a Universe row the record doesn't keep) none are. Skipped rules
        evaluated nothing and carry none. Market, regime and parameter values are not copied
        here: the session's record holds ``market`` and ``regime`` once, and a backtest's file
        holds ``params`` once (ADR 0147 rule 14).
        """
        out = _trace_json(trace, **extra)
        for rule in out["rules"]:
            if rule["status"] == "skipped":
                continue
            paths = [(ns, name) for ns, name in self._condition_reads(slot, rule["id"]) if rows or ns != "row"]
            if paths:
                rule["read"] = {f"{ns}.{name}": _json_value(values.get((ns, name))) for ns, name in paths}
        return out

    def _condition_reads(self, slot: str, rule_id: str) -> tuple[tuple[str, str], ...]:
        """The state paths and ``row`` fields a rule's condition reads, in first-seen order."""
        key = (slot, rule_id)
        paths = self._reads.get(key)
        if paths is None:
            rule = next(r for r in self.slots[slot].rules if r.id == rule_id)
            paths = self._reads[key] = _state_refs(rule.when, also=("row",))
        return paths

    def _shadowed(self, slot: str, trace: RuleTrace, values: dict[tuple[str, str], Any]) -> list[str]:
        """Rules a terminal effect stopped whose condition was also true (ADR 0040, 0094).

        Only the condition is evaluated, for the record; the rules produce no effects. When
        this list is not empty, the last-match behaviour before ADR 0040 (Alpha) or 0094
        (Portfolio) could have kept a different insight or target, so a re-run can differ here.
        """
        if trace.stopped_by is None:
            return []
        skipped = {r.rule_id for r in trace.rules if r.status == "skipped" and r.skipped_reason
                   and r.skipped_reason.startswith("stopped by")}
        ctx = RuleContext(values, trace.symbol)
        once = trace.once_state
        return [rule.id for rule in self.slots[slot].ordered()
                if rule.id in skipped
                and not (rule.once is not None and once.has_fired(rule.once, rule.id, trace.symbol))
                and rule.when.evaluate(ctx) is True]

    def _run(self, slot: str, symbol: str, values: dict[tuple[str, str], Any]):
        trace = self.slots[slot].evaluate(symbol, values, self.once[slot])
        self.once[slot] = trace.once_state
        return trace

    def _row_ns(self, row: Mapping[str, Any] | None, *, in_universe: bool) -> dict[tuple[str, str], Any]:
        return universe_step.row_values(self.doc.universe.query.fields, row, in_universe=in_universe)

    def _group_facts(self, held: list[str], row_values: Mapping[str, Mapping[tuple[str, str], Any]]):
        """``grp`` values for Portfolio and Risk (ADR 0045), as a function of the symbol.

        For each group limit, ``grp.<by>_positions`` and ``grp.<by>_weight`` are the holdings
        in the symbol's group and their current weights, before this decision's targets.
        Both are unknown when the symbol's ``by`` is unknown.
        """
        bys = [g.by for g in self.allocation.groups]
        if not bys:
            return lambda symbol: {}

        def group(symbol: str, by: str) -> Any:
            value = row_values.get(symbol, {}).get(("row", by))
            return None if value is None or is_unknown(value) else value

        weights = {s: self.book.namespaces(s, max_positions=None)[("pos", "weight")] or 0.0 for s in held}
        totals: dict[tuple[str, Any], tuple[int, float]] = {}
        for symbol in held:
            for by in bys:
                value = group(symbol, by)
                if value is not None:
                    count, weight = totals.get((by, value), (0, 0.0))
                    totals[(by, value)] = (count + 1, weight + weights[symbol])

        def facts(symbol: str) -> dict[tuple[str, str], Any]:
            out: dict[tuple[str, str], Any] = {}
            for by in bys:
                value = group(symbol, by)
                count, weight = (None, None) if value is None else totals.get((by, value), (0, 0.0))
                out[("grp", f"{by}_positions")] = count
                out[("grp", f"{by}_weight")] = weight
            return out

        return facts

    def _state_ns(self, symbol: str, max_positions: int | None) -> dict[tuple[str, str], Any]:
        return self.book.namespaces(symbol, max_positions=max_positions)

    @staticmethod
    def _cand_ns(insight: _Insight | None) -> dict[tuple[str, str], Any]:
        if insight is None:
            return {("cand", f): None for f in ("direction", "period_days", "confidence", "weight", "setup")}
        return {("cand", "direction"): insight.direction, ("cand", "period_days"): insight.period_days,
                ("cand", "confidence"): insight.confidence, ("cand", "weight"): insight.weight,
                ("cand", "setup"): insight.setup}

    @staticmethod
    def _fill_session(symbol: str, delta: int, fills: list[Fill], data_through: date) -> date:
        """The fill session of a net change (ADR 0096 rule 3 amendment): an entry or add is
        dated by its first buy fill, an exit by the sell fill that ended it. A market-on-close
        fill at D's close is in D, an order filled during D+1 in D+1. A change no fill reports
        is dated at the data date."""
        sessions = [f.session for f in fills if f.symbol == symbol and (f.quantity > 0) == (delta > 0)]
        if not sessions:
            return data_through
        return min(min(sessions) if delta > 0 else max(sessions), data_through)

    def _sessions_between(self, earlier: date, data_through: date) -> int:
        """Trading sessions from ``earlier`` to the data date, counted on the run's data dates,
        so a decision skipped in between doesn't shift a fill's session (ADR 0096 rule 3)."""
        dates = self._data_dates
        return max(bisect.bisect_left(dates, data_through.isoformat()) - bisect.bisect_left(dates, earlier.isoformat()), 0)

    def _split_after_data(self, context: DecisionContext, symbol: str) -> float:
        """The split ratio between the data date's prices and the session the orders work in.

        Under before_open a split LEAN applied at this session's open falls after the data date
        D-1, so its prices are divided by the ratio (ADR 0015, 0043). Under at_close the split
        reached this decision before the data date's own bar, which is already in the new
        share terms (ADR 0096 rule 4). On paper a split up to the data date is already in the
        file's close, also when the last decision was before it (ADR 0150 rule 3)."""
        decide = self.doc.schedule.decide
        if decide == "before_open" and self.splits_after_data is not None:
            return float(self.splits_after_data.get(symbol, 1.0))
        if decide == "before_open":
            return float(context.splits.get(symbol, 1.0))
        if decide == "at_close":
            return 1.0
        raise NotRunnable(f"schedule.decide {decide!r} is not run by this runtime (ADR 0096)")

    def _split_in_close(self, context: DecisionContext, symbol: str) -> bool:
        """Whether the data date's close already includes a split the book hasn't applied yet.
        Under at_close every split since the last decision is in it (ADR 0096 rule 4); under
        before_open only paper's file can hold one (ADR 0150 rule 3), never a backtest's bar."""
        return float(context.splits.get(symbol, 1.0)) != self._split_after_data(context, symbol)

    def _price(self, symbol: str) -> float:
        price = self.book.last_prices.get(symbol)
        if price is None:
            raise NotRunnable(f"{symbol}: no raw close for the decision date")
        return price

    def _reconcile(self, context: DecisionContext) -> list[dict[str, Any]]:
        """Align the book with LEAN (authoritative for cash, positions, order status).

        Returns the orders LEAN resolved since the last decision: filled, rejected or canceled.
        """
        results: list[dict[str, Any]] = []
        previous = self.book.session_date
        self.book.begin_session(context.data_through, sessions=1 if previous is None
                                else self._sessions_between(previous, context.data_through))
        for symbol, bar in context.bars.items():
            # A close already in new shares can't mark a position still in old ones: ``split``
            # below marks it once the book has every split, exactly as it is (#1607).
            if not self._split_in_close(context, symbol):
                self.book.mark(symbol, bar.close)
        # ADR 0091 rule 3: closed trades from the fills, before a split rescales the book
        # (the fills since the last decision precede it).
        fills, self._held_fills = [*self._held_fills, *context.fills], []
        closed = []
        for symbol in sorted(set(self.book.positions) | {f.symbol for f in fills}):
            held = self.book.positions.get(symbol)
            self.book.trade_sync(symbol, held.quantity if held is not None else 0)
        # ADR 0015: a split rescales quantity, prices and stops in the book, matching
        # LEAN's quantity change, so it is not mistaken for a trade. Under before_open the D-1
        # bar is still pre-split; the rescaled last price is what sizing uses. Under at_close
        # the data date's bar is already post-split (ADR 0096 rule 4): its close is the mark.
        # It applies at its place among the fills: those after it are in new shares (#896).
        points = {s: list(context.split_points.get(s) or [(len(fills), float(r))]) for s, r in context.splits.items()}
        counted: dict[str, int] = {}

        applied: dict[str, float] = {}  # the ratios applied so far, per symbol

        def split(symbol: str, upto: float) -> None:
            while points.get(symbol) and points[symbol][0][0] <= upto:
                ratio = float(points[symbol].pop(0)[1])
                applied[symbol] = applied.get(symbol, 1.0) * ratio
                # The price after this split, for its cash in lieu: the data date's close is
                # before every split under before_open, after them all under at_close.
                bar = context.bars.get(symbol)
                total = float(context.splits.get(symbol, 1.0))
                price = (None if bar is None else
                         bar.close * total / self._split_after_data(context, symbol) / applied[symbol])
                self.book.split(symbol, ratio, price)
            if not points.get(symbol, True) and symbol in context.bars:
                self.book.mark(symbol, context.bars[symbol].close / self._split_after_data(context, symbol))
                del points[symbol]

        for f in fills:
            split(f.symbol, counted.get(f.symbol, 0))
            counted[f.symbol] = counted.get(f.symbol, 0) + 1
            trade = self.book.trade_fill(f.symbol, int(f.quantity), float(f.price), float(f.fee), f.session)
            if trade is not None:
                closed.append(trade)
        for symbol in list(points):
            split(symbol, float("inf"))
        verify = self._verify_after_restore
        if verify:
            self._check_restored(context)
            self._verify_after_restore = False
        for symbol, order in context.last_orders.items():
            if order.order_id not in self._seen_orders and order.status == "rejected":
                rejected_on = min(order.rejected_on or context.data_through, context.data_through)
                self.book.order_rejected(symbol, sessions_ago=self._sessions_between(rejected_on, context.data_through))
                self._seen_orders.add(order.order_id)
                results.append(_order_result(order))
        for symbol in sorted(set(context.positions) | set(self.book.positions) | {f.symbol for f in fills}):
            lean_qty = context.position(symbol).quantity
            book_qty = self.book.positions[symbol].quantity if symbol in self.book.positions else 0
            delta = lean_qty - book_qty
            if delta:
                if delta > 0 and book_qty == 0:
                    price = context.position(symbol).average_price
                elif delta > 0:
                    pos = context.position(symbol)
                    price = (pos.average_price * lean_qty - self.book.positions[symbol].entry_price * book_qty) / delta
                else:
                    price = self.book.last_prices.get(symbol, 0.0)
                fill_date = self._fill_session(symbol, delta, fills, context.data_through)
                self.book.fill(symbol, delta, price, fill_date=fill_date,
                               sessions_ago=self._sessions_between(fill_date, context.data_through))
                if delta < 0 and lean_qty > 0:
                    self.book.trim(symbol)  # ADR 0092 rule 1: one net sale per decision
                if lean_qty == 0:
                    for slot in self.once:
                        self.once[slot] = self.once[slot].clear_position(symbol)
            unexplained = lean_qty - self.book.symbols[symbol].trade_quantity if symbol in self.book.symbols else lean_qty
            if unexplained:
                # Shares no reported fill explains make the trade's result unknown (ADR 0091
                # rule 3; facts, not defaults): no price stands in for the missing fill.
                trade = self.book.trade_unexplained(symbol, unexplained, context.data_through)
                if trade is not None:
                    closed.append(trade)
            if symbol in self.book.positions and symbol in context.bars:
                self.book.mark(symbol, context.bars[symbol].close / self._split_after_data(context, symbol))
        # After the fills: a day order that expired after a partial fill keeps its fills and
        # reads ``partial`` (ADR 0028 rule 6).
        for symbol, order in context.last_orders.items():
            if order.order_id not in self._seen_orders and order.status == "canceled":
                self.book.order_canceled(symbol)
                self._seen_orders.add(order.order_id)
                results.append(_order_result(order))
        for symbol, order in context.last_orders.items():
            if order.status == "filled" and order.order_id not in self._seen_orders:
                self._seen_orders.add(order.order_id)
                results.append(_order_result(order))
                state = self.book.orders.get(symbol)
                if state is not None:
                    state.pending_quantity = 0
        if verify:
            # A recorded order the broker no longer has open ended while the deployment was
            # down; what it filled is in the positions above, the rest is canceled.
            open_symbols = {o.symbol for o in context.open_orders if o.is_pending}
            for symbol, state in sorted(self.book.orders.items()):
                if state.pending_quantity and symbol not in open_symbols:
                    self.book.order_canceled(symbol)
        self.book.cash = float(context.cash)
        self._closed_trades = self.book.trades_closed(closed)
        return results


#: The order kinds the harness places for each ``schedule.decide`` value, by (order type,
#: session) (ADR 0028 rule 4, ADR 0096 rule 2). A decide value not here places nothing.
_DAY_KINDS = {("market", "open"): "moo", ("limit", "day"): "limit_day", ("stop", "day"): "stop_day",
              ("stop_limit", "day"): "stop_limit_day"}
INTENT_KINDS: dict[str, dict[tuple[str, str], str]] = {
    "before_open": _DAY_KINDS,
    "at_close": {**_DAY_KINDS, ("market", "close"): "moc"},
}


def _intent_type(symbol: str, order: fx.Order, delta: int, rule_id: str = "execution",
                 session: date | None = None, *, decide: str) -> str:
    """The order kind the harness places for an Execution ``order`` effect (ADR 0028, 0096)."""
    kinds = INTENT_KINDS.get(decide)
    if kinds is None:
        raise NotRunnable(f"schedule.decide {decide!r} is not run by this runtime (ADR 0096)")
    kind = kinds.get((order.order_type, order.session))
    if kind is None:
        raise NotRunnable(f"{symbol}: {order.order_type} orders at the {order.session} are not supported under "
                          f"schedule.decide {decide}; ADR 0028 rule 4 and ADR 0096 rule 2 state the fills it runs")
    if kind in ("stop_day", "stop_limit_day") and delta < 0:
        # ADR 0050 rule 4: an error, never a fallback to another order type.
        raise NotRunnable(f"{session}: rule {rule_id} placed a {order.order_type} order for a sell of {symbol}; "
                          "it only buys, so its condition needs order.side = \"buy\" (ADR 0028, 0050)")
    if order.attach_stop is not None and delta < 0:
        raise NotRunnable(f"{symbol}: attach_stop protects an entry; a sell has none (ADR 0028 rule 3)")
    if kind == "stop_limit_day" and order.limit < order.stop:
        raise NotRunnable(f"{symbol}: the stop-limit's limit {order.limit} is below its stop {order.stop}")
    return kind


def _rescaled(order: fx.Order, ratio: float | None) -> fx.Order:
    """An order whose prices come from data before a split LEAN applied at this session's
    open, in the new share terms (ADR 0015, 0043): each price divided by the split ratio."""
    if not ratio or ratio == 1:
        return order
    from dataclasses import replace

    return replace(order, **{name: getattr(order, name) / float(ratio)
                             for name in ("limit", "stop", "attach_stop") if getattr(order, name) is not None})


def _fill_to_json(fill: Fill) -> dict[str, Any]:
    return {"order_id": fill.order_id, "symbol": fill.symbol, "quantity": fill.quantity,
            "price": fill.price, "fee": fill.fee, "session": fill.session.isoformat()}


def _fill_from_json(item: Mapping[str, Any]) -> Fill:
    return Fill(order_id=int(item["order_id"]), symbol=str(item["symbol"]), quantity=int(item["quantity"]),
                price=float(item["price"]), fee=float(item["fee"]), session=date.fromisoformat(item["session"]))


def _order_result(order) -> dict[str, Any]:
    result = {"order_id": order.order_id, "symbol": order.symbol, "quantity": order.quantity,
              "status": order.status}
    if order.message:
        result["message"] = order.message
    return result


#: Decision keys recorded only when set (ADR 0044, 0045, 0013).
_OPTIONAL_DECISION_KEYS = ("held", "requested", "limit", "group", "requested_quantity", "quantity")


#: Namespaces built in-run whose values a rule trace records (ADR 0061 rule 1).
_STATE_NAMESPACES = frozenset({"pos", "acct", "cand", "sym", "grp", "order"})


def _state_refs(expr, *, also: tuple[str, ...] = ()) -> tuple[tuple[str, str], ...]:
    """The state paths ``expr`` references (and those in the ``also`` namespaces), in first-seen order."""
    found: dict[tuple[str, str], None] = {}

    def walk(node) -> None:
        if isinstance(node, Ref):
            if node.ns in _STATE_NAMESPACES or node.ns in also:
                found.setdefault((node.ns, node.field), None)
            return
        for _, child in node.children():
            walk(child)

    walk(expr)
    return tuple(found)


def _market_fields(document: Mapping[str, Any]) -> tuple[str, ...]:
    """The market signals a document names: its ``mkt`` references and its regime block's weights.

    A definition no rule uses may name a signal that doesn't exist. No rule reads it, so it is left out.
    """
    found = set((document.get("regime") or {}).get("weights") or ())

    def walk(node: Any) -> None:
        if isinstance(node, Mapping):
            if node.get("type") == "ref" and node.get("ns") == "mkt":
                found.add(node["field"])
            for child in node.values():
                walk(child)
        elif isinstance(node, (list, tuple)):
            for child in node:
                walk(child)

    walk(document)
    return tuple(sorted(found & {f.name for f in MARKET_FIELDS}))


def _order_rows(intents: Iterable[OrderIntent],
                rows: Mapping[str, Mapping[tuple[str, str], Any]]) -> dict[str, dict[str, Any] | None]:
    """Each ordered ticker's ``row`` fields as its rules read them, once per ticker.

    ``rows`` holds the tickers the capture has a row for; an ordered ticker without one is null.
    """
    return {symbol: {name: _json_value(value) for (_, name), value in rows[symbol].items()} if symbol in rows else None
            for symbol in sorted({i.symbol for i in intents})}


def _json_value(value: Any) -> Any:
    if value is None or is_unknown(value):
        return None
    if isinstance(value, Decimal):
        value = float(value)
    if isinstance(value, float) and not math.isfinite(value):
        return None  # not valid JSON; an unknown to the rule as well
    if isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def _risk_trace_json(passes: list[dict[str, Any]]) -> dict[str, Any]:
    """One Risk record across passes: each rule as it matched, or as it last evaluated, with
    the pass that produced it and the values it read there (ADR 0061 rule 1). A rule skipped
    after an evaluation keeps that evaluation; one never evaluated shows its last skip."""
    rules: dict[str, dict[str, Any]] = {}
    for index, trace in enumerate(passes):
        for rule in trace["rules"]:
            kept = rules.get(rule["id"], {}).get("status")
            if kept == "matched" or (rule["status"] == "skipped" and kept not in (None, "skipped")):
                continue
            rules[rule["id"]] = {**rule, "pass": index + 1}
    record = {"symbol": passes[0]["symbol"], "rules": list(rules.values()),
              "stopped_by": next((t["stopped_by"] for t in reversed(passes) if t["stopped_by"]), None)}
    if len(passes) > 1:
        record["passes"] = len(passes)
    return record


def _trace_json(trace, **extra: Any) -> dict[str, Any]:
    return {
        "symbol": trace.symbol,
        "rules": [
            {"id": r.rule_id, "status": r.status,
             "unknown": [u.path for u in r.unknown], "skipped": r.skipped_reason,
             "effects": [e.__dict__ | {"kind": e.kind} for a in r.actions for e in a.effects],
             # Only when an action was dropped (ADR 0094), so other traces keep their shape.
             **({"dropped": dropped} if (dropped := [{"type": a.type, "reason": a.dropped_reason}
                                                     for a in r.actions if a.dropped_reason]) else {})}
            for r in trace.rules
        ],
        "stopped_by": trace.stopped_by,
        **extra,
    }
