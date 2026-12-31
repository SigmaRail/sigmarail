"""Copy the screener's joined tables to the key ``(permaticker, date)`` without calculating them again (#1682).

``screener_ownership_daily``, ``screener_ratings_daily``, ``screener_stage_weekly_daily`` and
``screener_fundamentals_daily`` are keyed ``(ticker, date)``. A copy is a new table with the same rows,
each with the ``permaticker`` that ``admitted_tickers`` gives its ticker. For each table:

1. The stored rows are copied as they are, also where a piece (one date) is stale. A stale piece stays stale
   for the same reason, so the next populate calculates it. Only pieces calculated by another version of the
   view's code refuse the copy.
2. The rows are copied month by month into ``<table>_rebuild``. A month is compared first and copied only if
   it differs, then compared again, so a stopped copy goes on where it stopped. The comparison is the number
   of rows and a hash of every column but ``lastupdated`` and ``build_id``.
3. The two tables are exchanged, as ``--rebuild`` does (#1309); the old rows stay in
   ``<table>_before_key_copy``. No table is dropped or replaced: a name that is taken refuses the copy
   before anything is written, and a ``<table>_before_rebuild`` of an earlier rebuild stays as it is.
4. The view that writes the new key is registered. Each piece the old table's state has is recorded in
   ``build_state`` with the fingerprint of its stored rows and the inputs recorded before, so a changed input
   still differs; a piece without state gets none. The copy fails unless exactly the pieces that were stale
   before are stale after it, for the same reasons.

Until step 4 is done the old table's state is kept under ``<table>_before_key_copy``, and a run stopped after
the exchange records from it. A table whose kept state is gone is finished.

Rows of a ticker that is no longer admitted are not copied; they are counted and named.

``screener_forecast_models_daily`` is calculated from ``screener_fundamentals_daily``. After that copy its dates
are stale, and a populate would calculate them without the tickers left out, so their rows would go with no
copy kept. So the copy is refused while the forecast table has rows of tickers that are not admitted.
``--delete-forecast-rows``, a step before the copy with a reason of its own, keeps them in
``screener_forecast_models_daily_left_out_by_key_copy`` and deletes them. The copy is also refused while the
forecast table has a stale piece: once the fundamentals are copied, the same run records every forecast piece
as current from its stored rows, because each is calculated from the one row of its ticker and date in each source.

No stored screen is refreshed: the copied rows have the same values.

The tables are copied one at a time, in any order. A table's schema file declares the old key until its copy is
finished. ``--write-schema --table <table>`` then writes the new declaration into it, from the same text the copy
uses, so the recorded code fingerprint is the file's. The generated files are made again and committed with it
before the next copy. From the first copy until the populate runs code with those files, no populate and no schema
load may run from other code: the old views don't write ``permaticker``.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import re
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from . import fingerprints, lineage, ticker_gate
from .component_fill import MAX_MEMORY_GB, FillError, Meter, memory_settings
from .config import create_shared_parser, process_shared_args
from .fingerprints import quote_identifier, quote_string
from .sql_script import split_sql_statements
from .stock_key import STOCK_KEY, RepeatedRowError, refuse_repeated_rows
from .transform_sql import TransformSpec, discover_transform_specs, parse_transform, register_transform_view

#: The smallest first: its time says what the others will take.
TABLES = ("screener_ownership_daily", "screener_ratings_daily", "screener_stage_weekly_daily",
          "screener_fundamentals_daily")
OLD_KEY = ["ticker", "date"]
NEW_KEY = [STOCK_KEY, "date"]
#: Not compared: when a row was written, and by which run.
UNCOMPARED = {"lastupdated", "build_id"}
#: What a view that takes its IDs from the ticker gate declares: the gate itself, whose IDs a run records
#: by date (ADR 0135 rule 11), and not ``tickers``, where any change would make every date stale.
GATE_READS = {ticker_gate.GATE_VIEW: [STOCK_KEY, "ticker"]}
#: The table that keeps the old rows. Not ``_before_rebuild``, which each rebuild drops and replaces.
KEPT_SUFFIX = "_before_key_copy"
FUNDAMENTALS = "screener_fundamentals_daily"
#: The one table calculated from a copied one, and the table that keeps the rows deleted from it.
FORECAST = "screener_forecast_models_daily"
FORECAST_KEPT = f"{FORECAST}_left_out_by_key_copy"
#: Why the next populate calculates a piece: its dates and the cause.
Stale = Set[Tuple[date, date, str]]
UPDATES_STOPPED = ("Once a table is copied, updates must stay stopped until the running code has the new schema "
                   "files: code with the old files fails when it loads the schema.")
ALL_PIECES = "period_end >= toDate('1900-01-01')"
STATE_COLUMNS = "kind, ticker, period_start, period_end, fp, fp_cols, code_fp, input_fp, build_id, built_at"

Log = Callable[[str], None]


class KeyCopyError(FillError):
    """The copy cannot run or finish; the text says why."""


# --- the new declaration ----------------------------------------------------------------------


def _once(pattern: str, replacement: Callable[[re.Match], str], text: str, what: str) -> str:
    text, count = re.subn(pattern, replacement, text)
    if count != 1:
        raise KeyCopyError(f"expected {what} once in the schema file, found it {count} times")
    return text


def rekeyed(text: str) -> str:
    """A schema file's text with its table keyed ``(permaticker, date)`` and its view writing that key."""
    def config(match: re.Match) -> str:
        found = json.loads(match[1])
        found["sources"] += [s for s in GATE_READS if s not in found["sources"]]
        found["reads"].update(GATE_READS)
        return f"COMMENT '{json.dumps(found, separators=(',', ':'))}'"

    text = _once(r"(?m)^    `ticker` String COMMENT '[^']*',$", lambda m: (
        f"    `{STOCK_KEY}` String COMMENT 'The vendor''s identifier for the security (tickers.permaticker). "
        "It stays the same when the ticker changes.',\n"
        "    `ticker` String COMMENT 'The security''s current ticker, on every date',"), text, "the ticker column")
    text = _once(r"(?m)^ORDER BY \(ticker, date\)$", lambda m: f"ORDER BY ({STOCK_KEY}, date)", text, "the sort key")
    text = _once(r"(?m)^    `ticker`,$", lambda m: f"    `{STOCK_KEY}`,\n{m[0]}", text, "the view's ticker")
    text = _once(r"(?m)^COMMENT '(\{.*\})'$", config, text, "the view's settings")
    source = re.search(r"(?m)^    (\w+)\.ticker(?: AS ticker)?,$", text)
    if source is None:
        raise KeyCopyError("the view does not select a ticker")
    text = _once(r"(?m)^    \w+\.ticker(?: AS ticker)?,$", lambda m: (
        f"    t.{STOCK_KEY} AS {STOCK_KEY},\n    {source[1]}.ticker AS ticker,"), text, "the selected ticker")
    return _once(rf"(?m)^WHERE {source[1]}\.date BETWEEN ", lambda m: (
        f"INNER JOIN admitted_tickers AS t ON {source[1]}.ticker = t.ticker\n{m[0]}"), text, "the view's dates")


@dataclasses.dataclass(frozen=True)
class Declared:
    """One table's schema file as it is, and with the new key. They are the same once ``written``."""

    table: str
    path: Path
    present: TransformSpec
    text: str
    create_table: str
    view: TransformSpec
    written: bool


def declared(table: str) -> Declared:
    present = next(s for s in discover_transform_specs() if s.target == table)
    path = Path(present.path)
    text = path.read_text(encoding="utf-8")
    written = re.search(rf"(?m)^ORDER BY \({STOCK_KEY}, date\)$", text) is not None
    text = text if written else rekeyed(text)
    statements = split_sql_statements(text)
    create = next(s for s in statements if re.search(rf"(?m)^CREATE TABLE IF NOT EXISTS {table}$", s))
    view = next(s for s in statements if re.search(r"(?m)^CREATE VIEW ", s))
    return Declared(table, path, present, text, create, parse_transform(view, path=path), written)


# --- the rows -----------------------------------------------------------------------------------


def _months(client: Any, *tables: str) -> List[str]:
    """The monthly partitions that hold rows of any of ``tables``, oldest first."""
    names = ", ".join(quote_string(t) for t in tables)
    return [row[0] for row in client.query(
        "SELECT DISTINCT partition_id FROM system.parts WHERE database = currentDatabase() "
        f"AND table IN ({names}) AND active ORDER BY partition_id").result_rows]


def _month(table: str, month: str) -> str:
    return f"SELECT * FROM {quote_identifier(table)} FINAL WHERE _partition_id = {quote_string(month)}"


@dataclasses.dataclass
class Rows:
    """The old and the new rows of a table, compared and copied a month at a time."""

    client: Any
    old: str
    new: str
    settings: Dict[str, Any]

    def __post_init__(self) -> None:
        self.columns = [c for c in fingerprints.table_columns(self.client, self.new) if c.name not in UNCOMPARED]
        old = {c.name for c in fingerprints.table_columns(self.client, self.old)}
        new = {c.name for c in self.columns}
        if differ := sorted(old - UNCOMPARED ^ (new - {STOCK_KEY})):
            raise KeyCopyError(f"{self.old} and {self.new} have different columns: {', '.join(differ)}")
        self.hash = fingerprints.row_hash_sql([c for c in self.columns if c.name in NEW_KEY],
                                              [c for c in self.columns if c.name not in NEW_KEY])

    def _old_rows(self, month: str) -> str:
        return (f"SELECT o.*, t.{STOCK_KEY} AS {STOCK_KEY} FROM ({_month(self.old, month)}) AS o "
                "INNER JOIN admitted_tickers AS t ON o.ticker = t.ticker")

    def _total(self, rows: str) -> Tuple[int, int]:
        return tuple(self.client.query(f"SELECT count(), sum({self.hash}) FROM ({rows})",
                                       settings=self.settings).result_rows[0])

    def same(self, month: str) -> Tuple[bool, int, int]:
        """Whether the month's rows are equal, and how many each table has."""
        old, new = self._total(self._old_rows(month)), self._total(_month(self.new, month))
        return old == new, old[0], new[0]

    def copy(self, month: str, build_id: int) -> None:
        if self.client.query(f"SELECT count() FROM {quote_identifier(self.new)} "
                             f"WHERE _partition_id = {quote_string(month)}").result_rows[0][0]:
            self.client.command(f"ALTER TABLE {quote_identifier(self.new)} DROP PARTITION ID {quote_string(month)}")
        names = ", ".join(quote_identifier(c.name) for c in self.columns)
        self.client.command(
            f"INSERT INTO {quote_identifier(self.new)} ({names}, lastupdated, build_id) "
            f"SELECT {names}, lastupdated, toUInt64({build_id}) FROM ({self._old_rows(month)})",
            settings=self.settings)


def copy_rows(rows: Rows, build_id: int, log: Log) -> int:
    """Copy each month that differs and compare it again; returns the table's rows."""
    started, total, copied = time.monotonic(), 0, 0
    for month in _months(rows.client, rows.old, rows.new):
        same, old, new = rows.same(month)
        if not same:
            rows.copy(month, build_id)
            copied += 1
            same, old, new = rows.same(month)
            if not same:
                raise KeyCopyError(f"{rows.old}: month {month} still differs after its copy: {old:,} rows in the "
                                   f"old table, {new:,} in the new one. Nothing was exchanged")
        total += old
    peak = max((memory for _, memory in rows.client.commands), default=0)
    log(f"{rows.old}: {total:,} rows equal in both; {copied} months copied in {time.monotonic() - started:,.0f} s, "
        f"at most {peak / 1e9:.2f} GB")
    return total


NOT_ADMITTED = "ticker NOT IN (SELECT ticker FROM admitted_tickers)"


def _by_ticker(client: Any, table: str, where: str, settings: Dict[str, Any]) -> Tuple[int, str]:
    """How many of ``table``'s rows match ``where``, and each ticker with its number of rows."""
    key = ", ".join(k for k in fingerprints.table_shape(client, table)[0] if k != "ticker")
    rows = client.query(
        f"SELECT ticker, uniqExact({key}) AS n FROM {quote_identifier(table)} WHERE {where} "
        "GROUP BY ticker ORDER BY n DESC, ticker", settings=settings).result_rows
    return sum(n for _, n in rows), ", ".join(f"{ticker} ({n:,})" for ticker, n in rows)


def report_left_out(client: Any, table: str, settings: Dict[str, Any], log: Log) -> None:
    rows, named = _by_ticker(client, table, NOT_ADMITTED, settings)
    if rows:
        log(f"{table}: {rows:,} rows not copied, because their ticker is not admitted: {named}")


# --- the old rows -------------------------------------------------------------------------------


def kept_name(table: str) -> str:
    """The table that holds ``table``'s old rows after its copy."""
    return f"{table}{KEPT_SUFFIX}"


def name_taken(client: Any, table: str) -> bool:
    """Whether the old rows still need their name and another table has it."""
    from .populate import DataPopulator

    if not fingerprints.table_exists(client, kept_name(table)):
        return False
    holders = [t for t in (table, f"{table}{DataPopulator.REBUILD_SUFFIX}") if fingerprints.table_exists(client, t)]
    return any(fingerprints.table_shape(client, t)[0] == OLD_KEY for t in holders)


def refuse_taken_names(client: Any, tables: Sequence[str]) -> None:
    if taken := [kept_name(t) for t in tables if name_taken(client, t)]:
        raise KeyCopyError(f"{', '.join(taken)} already exists, and the copy keeps the old rows under that name. "
                           "Nothing was written. Rename the existing table, then run the copy again")


# --- the forecast rows of the tickers left out ---------------------------------------------------


def plan_forecast_rows(client: Any, settings: Dict[str, Any], log: Log) -> None:
    if not fingerprints.table_exists(client, FORECAST) or fingerprints.table_shape(client, FUNDAMENTALS)[0] != OLD_KEY:
        return
    count, named = _by_ticker(client, FORECAST, NOT_ADMITTED, settings)
    if count:
        log(f"{FORECAST}: {count:,} rows of tickers that are not admitted: {named}. {FUNDAMENTALS} is not copied "
            f"until they are deleted. That is a separate step, --delete-forecast-rows with its own --approved REASON, "
            f"and it keeps them in {FORECAST_KEPT} first")


def delete_forecast_rows(client: Any, settings: Dict[str, Any], log: Log) -> None:
    """Keep the forecast rows of tickers that are not admitted in a table of their own, then delete them.

    Rows are deleted only while the kept table has every one, so a stopped run can be run again."""
    count, named = _by_ticker(client, FORECAST, NOT_ADMITTED, settings)
    if not count:
        log(f"{FORECAST}: no rows to delete")
        return
    if not fingerprints.table_exists(client, FORECAST_KEPT):
        client.command(f"CREATE TABLE {FORECAST_KEPT} AS {FORECAST}")
    left_out = f"SELECT * FROM {FORECAST} FINAL WHERE {NOT_ADMITTED}"
    if not client.query(f"SELECT count() FROM {FORECAST_KEPT}").result_rows[0][0]:
        client.command(f"INSERT INTO {FORECAST_KEPT} {left_out}", settings=settings)
    missing = client.query(f"SELECT count() FROM ({left_out} EXCEPT SELECT * FROM {FORECAST_KEPT})",
                           settings=settings).result_rows[0][0]
    if missing:
        raise KeyCopyError(f"{FORECAST_KEPT} already exists and does not have {missing:,} of the {count:,} rows to "
                           "delete, so nothing was deleted. Rename that table, then run this step again")
    log(f"{FORECAST}: deleting {count:,} rows, kept in {FORECAST_KEPT}: {named}")
    client.command(f"DELETE FROM {FORECAST} WHERE {NOT_ADMITTED}",
                   settings={**settings, "lightweight_deletes_sync": 2})
    if left := _by_ticker(client, FORECAST, NOT_ADMITTED, settings)[0]:
        raise KeyCopyError(f"{FORECAST}: {left:,} rows are still there after the delete. Run this step again")


# --- the state ----------------------------------------------------------------------------------


def _has_state(client: Any, table: str) -> bool:
    return bool(client.query(
        f"SELECT count() FROM build_state WHERE `table` = {quote_string(table)}").result_rows[0][0])


def refusal(client: Any, table: str, stale: Dict[str, int]) -> Optional[str]:
    """Why the state of ``table`` can't be carried to its copy, or None."""
    if not _has_state(client, table):
        return f"build_state has nothing for {table}, so the copy has no state to keep"
    if stale.get("code"):
        return (f"{stale['code']:,} pieces of {table} were calculated by another version of its view "
                f"({lineage.summarise(stale)}), and the copy can't keep that reason")
    return None


def _copy_state(client: Any, source: str, target: str) -> None:
    client.command(f"DELETE FROM build_state WHERE `table` = {quote_string(target)}")
    client.command(f"INSERT INTO build_state (`table`, {STATE_COLUMNS}) SELECT {quote_string(target)}, {STATE_COLUMNS} "
                   f"FROM build_state FINAL WHERE `table` = {quote_string(source)}")


class Copier:
    """Copies tables under one populate lock, with the schedule as it will be once they are copied."""

    def __init__(self, pop: Any, settings: Dict[str, Any], log: Log):
        self.pop, self.settings, self.log = pop, settings, log
        self.client = pop._retrying_client()
        if not fingerprints.table_exists(self.client, "build_state"):
            raise KeyCopyError("build_state does not exist: load the schema first")
        self.today = getattr(pop, "_lineage_today", None) or date.today()
        self.effective = lineage.effective_today(self.client, self.today)
        self.bodies = pop._view_bodies()
        new = {table: declared(table).view for table in TABLES}
        self.specs = [new.get(s.target, s) for s in pop._get_transform_specs(None)]

    def fingerprint_sources(self) -> None:
        """The sources' state, with the columns the new views read, and the ticker gate."""
        scheduled = self.pop._get_transform_specs
        self.pop._get_transform_specs = lambda *args, **kwargs: self.specs
        try:
            self.pop.fingerprint_sources(today=self.effective, write_gate=True)
        finally:
            self.pop._get_transform_specs = scheduled

    def driver(self, spec: TransformSpec) -> lineage.Driver:
        return lineage.Driver(self.pop, [spec], self.specs, self.effective, self.today,
                              bodies={**self.bodies, spec.view_name: spec.body}, log=self.log, record_only=True)

    def stale(self, spec: TransformSpec) -> Dict[str, int]:
        driver = self.driver(spec)
        (node,) = driver.nodes
        return lineage.stale_counts(self.client, node, driver._inputs(node), driver.settings)

    def refuse_stale(self, spec: TransformSpec, after: str) -> None:
        if stale := self.stale(spec):
            raise KeyCopyError(f"{spec.target}: build_state shows rows that are not current "
                               f"({lineage.summarise(stale)}), so a copy can't be recorded as current. {after}")

    def refuse_state(self, spec: TransformSpec, after: str) -> None:
        if why := refusal(self.client, spec.target, self.stale(spec)):
            raise KeyCopyError(f"{why}. {after}")

    def stale_pieces(self, spec: TransformSpec) -> Stale:
        """Each piece the next populate would calculate or delete, with the cause."""
        driver = self.driver(spec)
        (node,) = driver.nodes
        rows = lineage.query_staleness(self.client, node, driver._inputs(node), driver.settings)
        return {(start, end, cause) for _, start, end, cause, _ in rows}

    def _recorded_as_before(self, file: Declared, before: str) -> bool:
        """Whether the state of the copy says what the kept state says: only then is it finished."""
        if self.pop._table_uuid(self.client, before) is None:
            return False
        return self.stale_pieces(file.view) == self.stale_pieces(dataclasses.replace(file.present, target=before))

    def table(self, name: str) -> None:
        new = f"{name}{self.pop.REBUILD_SUFFIX}"
        before = kept_name(name)
        file = declared(name)
        refuse_repeated_rows(self.client, name, NEW_KEY, self.settings)
        key = fingerprints.table_shape(self.client, name)[0]
        if key not in (OLD_KEY, NEW_KEY):
            raise KeyCopyError(f"{name} has the key ({', '.join(key)}), not ({', '.join(OLD_KEY)})")
        if key == NEW_KEY and _has_state(self.client, name) and (
                not _has_state(self.client, before) or self._recorded_as_before(file, before)):
            self._finish(file, before, "already copied and recorded")
            return
        if file.written:
            raise KeyCopyError(f"{file.path.name} already declares the new key, but the copy of {name} is not "
                               "finished. Nothing was changed. Run the copy from code whose file still declares the "
                               "old key, and write the new one afterwards")
        if key == OLD_KEY:
            self._copy(file, new, before)
        elif not _has_state(self.client, before):
            raise KeyCopyError(f"{name} already has the new key, but not all of its state, and the old table's state "
                               "is gone. The next populate calculates what is missing")
        else:
            self._check_swapped(file, new, before)
        self._record(file, before)

    def _copy(self, file: Declared, new: str, before: str) -> None:
        """Fill ``<table>_rebuild``, compare it and exchange the two tables."""
        from .populate import _rename_created_table

        name = file.table
        if not _has_state(self.client, name) and _has_state(self.client, before):
            _copy_state(self.client, before, name)  # a run stopped between clearing the state and the exchange
        self.refuse_state(file.present, f"{name} was not copied. Run a populate of this table first")
        if name == FUNDAMENTALS and (forecast := self._forecast_spec()):
            self.refuse_stale(forecast, f"{name} was not copied. Run a populate of {FORECAST} first")
            if rows := _by_ticker(self.client, FORECAST, NOT_ADMITTED, self.settings)[0]:
                raise KeyCopyError(
                    f"{FORECAST} has {rows:,} rows of tickers that are not admitted, and the first populate after "
                    f"the copy would delete them without keeping them. {name} was not copied. Run "
                    "--delete-forecast-rows with its own --approved REASON first")
        if self.pop._table_uuid(self.client, new) is None:
            self.client.command(_rename_created_table(file.create_table, name, new))
        elif fingerprints.table_shape(self.client, new)[0] != NEW_KEY:
            raise KeyCopyError(f"{new} exists and is not a copy with the new key. It may hold the only copy of rows "
                               "from an earlier rebuild: check it, and drop it if it is not needed")
        old_uuid, new_uuid = (self.pop._table_uuid(self.client, t) for t in (name, new))
        self._use_build_of(new)
        report_left_out(self.client, name, self.settings, self.log)
        rows = Rows(Meter(self.client), name, new, self.settings)
        if not copy_rows(rows, self.pop.build_id, self.log):
            raise KeyCopyError(f"{name} has no rows to copy")
        self._hook("key_copy_swap")
        _copy_state(self.client, name, before)
        if not self.pop._swap_in(self.client, name, old_uuid, new_uuid, self.log, again="Run the copy again."):
            raise KeyCopyError(f"{name}: not exchanged")
        self._hook("key_copy_swapped")
        self._keep_old_rows(name, new, before)

    def _keep_old_rows(self, name: str, new: str, before: str) -> None:
        """Name the old rows. Nothing is dropped first: the rename fails if the name is taken."""
        self.client.command(f"RENAME TABLE {quote_identifier(new)} TO {quote_identifier(before)}")
        self.log(f"{name}: exchanged; the old rows are in {before}")

    def _check_swapped(self, file: Declared, new: str, before: str) -> None:
        """After a run stopped between the exchange and the record: the old rows and state still say the same."""
        name = file.table
        if self.pop._table_uuid(self.client, new) is not None:
            if fingerprints.table_shape(self.client, new)[0] != OLD_KEY:
                raise KeyCopyError(f"{new} exists and does not hold the old rows of {name}. Check it first")
            self._keep_old_rows(name, new, before)
        if self.pop._table_uuid(self.client, before) is None:
            raise KeyCopyError(f"{name}: the old rows are gone, so the copy can't be checked")
        self.refuse_state(dataclasses.replace(file.present, target=before),
                          f"{name} already has the new key, and the next populate calculates it again")
        rows = Rows(self.client, before, name, self.settings)
        for month in _months(self.client, before, name):
            if not rows.same(month)[0]:
                raise KeyCopyError(f"{name}: month {month} has changed since the copy, so it can't be recorded. "
                                   "The next populate calculates it again")
        self._use_build_of(name)

    def _use_build_of(self, table: str) -> None:
        """Every row of a piece carries the run recorded for it, so a resumed copy keeps the first run's number."""
        builds = [r[0] for r in self.client.query(
            f"SELECT DISTINCT build_id FROM {quote_identifier(table)}", settings=self.settings).result_rows]
        if len(builds) > 1:
            raise KeyCopyError(f"{table} holds rows of {len(builds)} runs, so it is not one copy. Check it first")
        self.pop.build_id = builds[0] if builds else self.pop.build_id

    def _record(self, file: Declared, before: str) -> None:
        """Register the new view and record from the stored rows what the kept state says (ADR 0068 rule 7)."""
        name, old = file.table, dataclasses.replace(file.present, target=before)
        register_transform_view(self.client, file.view)
        self.client.command(f"DELETE FROM build_state WHERE `table` = {quote_string(name)}")
        self._carry_state(file.view, old)
        self._hook("key_copy_recorded")
        if not self._recorded_as_before(file, before):
            was, now = (lineage.summarise(self.stale(spec)) for spec in (old, file.view))
            self.client.command(f"DELETE FROM build_state WHERE `table` = {quote_string(name)}")
            raise KeyCopyError(f"{name}: copied and exchanged, but the next populate would not calculate the same "
                               f"pieces as before the copy (before: {was}; after: {now}). Its new state was removed. "
                               "Run the copy again before any populate, which would calculate the whole table")
        self._finish(file, before, "copied and recorded")

    def _finish(self, file: Declared, before: str, done: str) -> None:
        self.client.command(f"DELETE FROM build_state WHERE `table` = {quote_string(before)}")
        stale = self.stale(file.view)
        left = f"still has to calculate {lineage.summarise(stale)}" if stale else "finds nothing to calculate"
        self.log(f"{file.table}: {done}; the next populate {left}")

    def _carry_state(self, new: TransformSpec, old: TransformSpec) -> None:
        """Record each piece that ``old``, the table before its copy, has state for.

        The rows' fingerprints are read from the copy, and the code is the new view's. The inputs are those
        recorded before, not today's: where a source has changed since, the piece stays stale. Only an input
        that the old view didn't have, the ticker gate, is recorded as it is now."""
        driver = self.driver(new)
        (node,), (old_node,) = driver.nodes, self.driver(old).nodes
        inputs = driver._inputs(node)
        added = {i.source for i in inputs} - {i.source for i in driver._inputs(old_node)}
        state = (f"FROM build_state FINAL WHERE `table` = {quote_string(old.target)} "
                 f"AND kind = {quote_string(node.kind)}")
        recorded = {tuple(row[:3]): row[3] for row in self.client.query(
            f"SELECT ticker, period_start, period_end, input_fp {state}", settings=self.settings).result_rows}
        now = {tuple(row[:3]): row[4] for row in lineage.query_staleness(
            self.client, node, inputs, driver.settings, all_rows=True,
            pieces=f"SELECT ticker, period_start, period_end {state}")}
        stored: Dict[Any, tuple] = {}
        for year in sorted({start.year for _, start, _ in recorded}):
            stored.update(driver._fingerprint(node, lineage.chunk_rows(
                node, lineage.Chunk(date(year, 1, 1), date(year, 12, 31)))))
        empty = driver._empty_fp()
        no_rows = (empty, {fingerprints.column_set_key(columns): empty for columns in node.column_sets})
        rows = []
        for piece, inputs_read in sorted(recorded.items()):
            carried = {**inputs_read, **{source: now[piece][source] for source in added}}
            rows.append([node.target, node.kind, *piece, *stored.get(piece, no_rows), node.code_fp, carried,
                         driver.build_text if piece in stored else ""])
        self.client.insert("build_state", rows, column_names=lineage.STATE_COLUMNS)

    def _record_pieces(self, spec: TransformSpec) -> None:
        driver = self.driver(spec)
        (node,) = driver.nodes
        first, last = self.client.query(
            "SELECT min(period_start), max(period_end) FROM "
            f"({lineage.manual_pieces_sql(node, driver._inputs(node), ALL_PIECES)})").result_rows[0]
        driver.run(manual=(first, last, None))

    def _forecast_spec(self) -> Optional[TransformSpec]:
        return next((s for s in self.specs if s.target == FORECAST), None)

    def delete_forecast(self) -> None:
        """Before the fundamentals copy: keep, then delete, the forecast rows of the tickers it will leave out.

        ``build_state`` is left as it is, so a populate in between finds nothing to calculate. If a date is
        calculated again for another reason its rows return, and the copy refuses again."""
        if (spec := self._forecast_spec()) is None:
            raise KeyCopyError(f"{FORECAST} is not in the schedule, so nothing was deleted")
        if fingerprints.table_shape(self.client, FUNDAMENTALS)[0] != OLD_KEY:
            raise KeyCopyError(f"{FUNDAMENTALS} is already copied, and this step comes before its copy. "
                               "Nothing was deleted")
        for checked in (declared(FUNDAMENTALS).present, spec):
            self.refuse_stale(checked, "Nothing was deleted. Run a populate of both tables first")
        delete_forecast_rows(self.client, self.settings, self.log)

    def record_forecast(self) -> None:
        """After the fundamentals copy: record the forecast table's pieces from its stored rows.

        A run stopped anywhere is finished by the next, or by a populate, which then calculates the same rows.
        Allowed for this table only: its view reads one row per ticker and date from each source. A view that
        compares stocks or looks back must be calculated."""
        spec, before = self._forecast_spec(), kept_name(FUNDAMENTALS)
        if spec is None:
            return
        if self.stale(spec):
            if not fingerprints.table_exists(self.client, before):
                raise KeyCopyError(f"{before} is gone, so {FORECAST} can't be checked and was not recorded")
            left_out = (f"ticker IN (SELECT ticker FROM {before}) "
                        f"AND ticker NOT IN (SELECT ticker FROM {FUNDAMENTALS})")
            if rows := _by_ticker(self.client, FORECAST, left_out, self.settings)[0]:
                raise KeyCopyError(f"{FORECAST} has {rows:,} rows of tickers that {FUNDAMENTALS} no longer has, so it "
                                   "was not recorded. Keep a copy of them before the next populate, which deletes them")
            self._refuse_other_changes(spec, before)
            self._record_pieces(spec)
            if stale := self.stale(spec):
                raise KeyCopyError(f"{FORECAST}: recorded, but the next populate would still calculate "
                                   f"{lineage.summarise(stale)}")
        self._keep_builds_of_rows()  # also after a run that stopped before this line
        self.log(f"{FORECAST}: recorded; the next populate finds nothing to calculate")

    def _refuse_other_changes(self, spec: TransformSpec, before: str) -> None:
        """The forecast rows may be recorded only if the copy is all that happened to their sources."""
        after = f"{FORECAST} was not changed: the next populate calculates it"
        driver = self.driver(spec)
        (node,) = driver.nodes
        others = [i for i in driver._inputs(node) if i.source != FUNDAMENTALS]
        causes = self.client.query(
            f"SELECT cause, count() FROM ({lineage.staleness_sql(node, others, orphans=False)}) "
            "GROUP BY cause ORDER BY cause", settings=driver.settings).result_rows
        if causes:
            named = ", ".join(f"{cause} {n:,}" for cause, n in causes)
            raise KeyCopyError(f"{FORECAST}: more than {FUNDAMENTALS} has changed ({named}). {after}")
        rows = Rows(self.client, before, FUNDAMENTALS, self.settings)
        for month in _months(self.client, before, FUNDAMENTALS):
            if not rows.same(month)[0]:
                raise KeyCopyError(f"{FUNDAMENTALS}: month {month} has changed since the copy. {after}")

    def _keep_builds_of_rows(self) -> None:
        """Record each forecast piece under the run that wrote its rows, not this one: the audit compares them."""
        self.client.command(
            f"INSERT INTO build_state (`table`, {STATE_COLUMNS.removesuffix(', built_at')}) "
            f"SELECT {quote_string(FORECAST)}, s.kind, s.ticker, s.period_start, s.period_end, s.fp, s.fp_cols, "
            "s.code_fp, s.input_fp, r.build FROM (SELECT * FROM build_state FINAL "
            f"WHERE `table` = {quote_string(FORECAST)}) AS s "
            f"INNER JOIN (SELECT date, toString(any(build_id)) AS build FROM {FORECAST} FINAL "
            "GROUP BY date HAVING uniqExact(build_id) = 1) AS r ON s.period_start = r.date "
            "WHERE s.build_id != r.build", settings=self.settings)

    def _hook(self, step: str) -> None:
        if hook := getattr(self.pop, "_lineage_hook", None):
            hook(step, None, None)


# --- the command --------------------------------------------------------------------------------


def plan_stale(copier: Copier, name: str, log: Log) -> None:
    """How many pieces the copy leaves stale and why, from ``build_state`` as the last update left it."""
    if fingerprints.table_shape(copier.client, name)[0] != OLD_KEY:
        return
    stale = copier.stale(declared(name).present)
    if why := refusal(copier.client, name, stale):
        log(f"{name}: the copy would refuse, because {why}")
    elif stale:
        log(f"{name}: {lineage.summarise(stale)}. The copy leaves these pieces out of date, and the next populate "
            "calculates them. A source that changed after the last update can add to them")
    else:
        log(f"{name}: no piece is out of date in build_state")


def plan(pop: Any, tables: Sequence[str], settings: Dict[str, Any], log: Log) -> None:
    """What a copy would read and leave out; writes nothing."""
    client, copier = pop.client, Copier(pop, settings, log)
    log(UPDATES_STOPPED)
    for name in tables:
        size, count = client.query(
            "SELECT sum(bytes_on_disk), sum(rows) FROM system.parts WHERE database = currentDatabase() "
            f"AND table = {quote_string(name)} AND active").result_rows[0]
        key = ", ".join(fingerprints.table_shape(client, name)[0])
        log(f"{name}: key ({key}), {count:,} rows in {len(_months(client, name))} months, {size / 1e9:.2f} GB")
        kept = kept_name(name)
        if name_taken(client, name):
            log(f"{name}: the copy would refuse, because {kept}, the name for the old rows, already exists")
        else:
            log(f"{name}: the old rows are kept as {kept}")
        report_left_out(client, name, settings, log)
        plan_stale(copier, name, log)
        if name == FUNDAMENTALS:
            plan_forecast_rows(client, settings, log)


def write_schema(tables: Sequence[str], log: Log) -> None:
    for name in tables:
        file = declared(name)
        if file.written:
            log(f"{file.path.name}: {name} already declares the new key; not changed")
            continue
        file.path.write_text(file.text, encoding="utf-8")
        log(f"{file.path.name}: {name} keyed ({', '.join(NEW_KEY)})")


def run(args: argparse.Namespace, pop: Any) -> None:
    def log(line: str) -> None:
        print(line, flush=True)

    tables = [t for t in TABLES if not args.table or t in args.table]
    settings = {**pop._populate_query_settings(), **memory_settings(args.max_memory_gb)}
    if args.plan:
        plan(pop, tables, settings, log)
        return
    if args.delete_forecast_rows:
        copier = Copier(pop, settings, log)
        copier.fingerprint_sources()
        copier.delete_forecast()
        return
    refuse_taken_names(pop.client, tables)
    log(UPDATES_STOPPED)
    copier = Copier(pop, settings, log)
    copier.fingerprint_sources()
    for name in tables:
        copier.table(name)
        if name == FUNDAMENTALS:
            copier.record_forecast()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(parents=[create_shared_parser()], description=__doc__.split("\n", 1)[0])
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--plan", action="store_true",
                      help="Print each table's size and what stays out of date, and write nothing.")
    what.add_argument("--approved", metavar="REASON",
                      help="Copy, exchange and record. Give the owner's reason. Run it again to finish a stopped copy.")
    what.add_argument("--write-schema", action="store_true",
                      help="Write the new key into the schema file of each --table, in this checkout, once its copy "
                           "is finished. The database is not touched.")
    parser.add_argument("--table", action="append", choices=TABLES, help="Only this table; repeat for more. "
                        "--write-schema needs it.")
    parser.add_argument("--delete-forecast-rows", action="store_true",
                        help=f"With --approved, before {FUNDAMENTALS} is copied: copy nothing, and delete from "
                             f"{FORECAST} the rows of the tickers that are not admitted. "
                             "They are kept in another table first.")
    parser.add_argument("--max-memory-gb", type=float, default=MAX_MEMORY_GB,
                        help=f"The most memory a statement may use (default {MAX_MEMORY_GB:g}).")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    from .populate import EXIT_LOCK_HELD, DataPopulator

    args = _parser().parse_args(argv)
    if args.delete_forecast_rows and (args.approved is None or args.table):
        print("--delete-forecast-rows needs --approved with the owner's reason, and takes no --table", file=sys.stderr)
        return 2
    if args.write_schema:
        if not args.table:
            print("--write-schema needs --table: write only the file of a table whose copy is finished",
                  file=sys.stderr)
            return 2
        write_schema([t for t in TABLES if t in args.table], print)
        return 0
    if args.approved is not None and not args.approved.strip():
        print("--approved needs the owner's reason", file=sys.stderr)
        return 2
    process_shared_args(args)
    pop = DataPopulator()
    try:
        if args.plan:
            run(args, pop)
            return 0
        with lineage.populate_lock(pop._lineage_lock_path()):
            run(args, pop)
    except lineage.PopulateLockHeld as error:
        print(error, file=sys.stderr)
        return EXIT_LOCK_HELD
    except (FillError, RepeatedRowError) as error:
        print(error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
