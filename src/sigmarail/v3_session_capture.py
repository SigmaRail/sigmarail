"""A paper deployment's per-session capture files (ADR 0099 rules 1-3, as amended; issue #883).

The producer writes one data date's inputs into the deployment's project:

* ``capture/<D>.json``: one date of the ``sigmarail.universe_capture`` version 2 format
  (:func:`sigmarail.v3_capture.capture_date`), with the date's price bars, dividends, splits and
  benchmark (ADR 0150 rules 3 and 8), plus ``loaded``, the daily-load marker's
  fingerprint of each table the date's queries read. The bytes are canonical JSON (sorted keys,
  no whitespace, UTF-8, as ``sigmarail_lab.v3.run_package.canonical_json``), so the sha256 of the
  file equals the run package's ``content_hash`` of its content.
* one line ``{"date": "<D>", "sha256": "sha256:<hex>"}`` appended to ``capture/index.jsonl``,
  which is only ever appended to. The hash is of the file's bytes.

A file is written once and never rewritten. The file is complete before its name exists (it is
written under a temporary name, synced, then hard-linked, which fails if the name exists), and
its index line is appended after it. A stop between the two leaves a file without a line, which
the harness skips (rule 3); the next run for that date appends the line for the file as it is.

A crash while the line is appended can leave a torn last line, one without its newline (#932). It
was never a record: :func:`read_index` skips it with a warning, and the next append cuts it off
first, so that date's file is again a file without a line and the next run finishes it. Every
complete line ends with a newline and is kept. A line that doesn't parse with complete lines after
it is corruption, not a crash, and is refused (:class:`CaptureIndexError`).

**The daily-load marker** (rule 1, as amended). The producer starts for D only when
``build_state`` (ADR 0068) holds a date piece for D of every table that the date's queries read:
``screener_price_tech_daily`` (the Universe and held-rows queries, the classification counts and
the cost rows), each sibling table the Universe query joins (ADR 0071 rule 2; the siblings
populate after the spine, so the spine's piece alone would let a capture read their fields as
unknown), ``daily_prices`` (the price bars) and, for a strategy that reads the market,
``regime_signals_canonical``. ``actions`` isn't checked: a date without a dividend or split has
no piece, which can't be told from one that isn't loaded. One that arrives after the file was
written is found by reading the table again (:func:`find_late_actions`). The
populate driver writes a table's date piece after it has written and fingerprinted that date's
rows, and deletes a per-ticker table's date pieces before it rewrites them, so a missing piece
means the date isn't loaded or is being rebuilt. The marker is read before and after the
queries; if it changed, nothing is written and the run can be repeated.

A rebuild of ``regime_signals_canonical`` keeps D's date piece while it rewrites D's market row
in place. If the strategy reads the market, the piece is there, and D's market row is not (say,
between a delete and its insert), the producer writes nothing: an empty market would be read as
the regime's ``missing`` setting, turning the race into silent behaviour. The next run retries.

**Corrections.** Each file records the marker's ``fp`` for each table it read. If a later
marker for D has a different ``fp``, or no piece, D was loaded again after the file was written:
:func:`find_corrections` (and a repeated :func:`produce_session_capture`) reports it as an alert,
and the file stays.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from sigmarail_spec.document import MARKET_TABLE, load_document, reads_market
from sigmarail_spec.lang import parse_query
from sigmarail_spec.lang.query import dump_query
from sigmarail_spec.lang.screener import SCREENER_TABLE, screener_field_tables

from sigmarail.lang.query_sql import query_tables
from sigmarail.v3_capture import BAR_TABLE, action_rows, capture_date
from sigmarail_lab.v3.durable_files import append_line, sync_folder

logger = logging.getLogger(__name__)

#: The deployment's capture folder, relative to its project.
CAPTURE_DIR = "capture"
#: The append-only list of written dates and their file hashes.
INDEX_NAME = "index.jsonl"
#: The key of the per-table marker fingerprints in a date's file.
LOADED_KEY = "loaded"


class NotLoaded(RuntimeError):
    """The daily-load marker doesn't say every table the date reads is loaded through it."""

    def __init__(self, data_date: str, missing: Iterable[str], reason: str = "no date piece in build_state"):
        self.data_date = data_date
        self.missing = sorted(missing)
        super().__init__(f"{data_date}: {reason}: {', '.join(self.missing)}")


class CaptureIndexError(RuntimeError):
    """The deployment's capture folder doesn't match its index; nothing is written."""


@dataclass(frozen=True)
class Correction:
    """A table whose marker for ``data_date`` differs from the one the file recorded."""

    data_date: str
    table: str
    recorded: str
    current: str | None  # None: the table has no date piece for the date now

    def message(self) -> str:
        now = "no date piece" if self.current is None else f"fp {self.current}"
        return (f"{self.data_date}: {self.table} was loaded again after the capture file was written "
                f"(fp {self.recorded}, now {now}); the file stays")


@dataclass(frozen=True)
class LateAction:
    """A ``dividend`` or ``split`` of the session ``data_date`` that its file doesn't have."""

    data_date: str
    ticker: str
    action: str


@dataclass(frozen=True)
class ProduceResult:
    """``status``: ``written`` (new file and line), ``exists`` (file and line already there),
    ``indexed`` (the file was there without its line, which was appended) or ``corrected`` (the
    file stays and ``corrections`` says which tables were loaded again)."""

    data_date: str
    status: str
    path: Path
    sha256: str
    corrections: tuple[Correction, ...] = field(default_factory=tuple)


# --- the marker ------------------------------------------------------------------------------


def marker_tables(document: Mapping[str, Any], cost_fields: Iterable[str] = ()) -> list[str]:
    """The tables a date's capture reads.

    The screener's spine and the components of it that are read (the Universe and held-rows
    queries, cost rows and classification counts); the price bars' table (ADR 0150 rule 3); each
    sibling table the Universe query joins, or that owns one of ``cost_fields`` (ADR 0071 rule
    2); and the market table when the strategy reads the market (ADR 0033).
    """
    query = parse_query(dump_query(load_document(dict(document)).universe.query))
    owner = screener_field_tables()
    read = query_tables(query) | {owner.get(f, SCREENER_TABLE) for f in cost_fields}
    return sorted({SCREENER_TABLE, BAR_TABLE} | read | ({MARKET_TABLE} if reads_market(dict(document)) else set()))


def loaded_marker(client: Any, tables: Iterable[str], data_date: date | str) -> dict[str, str]:
    """``{table: fp}`` for each of ``tables`` that has a ``build_state`` date piece for the date.

    ``fp`` is the piece's fingerprint as decimal text. A table without a piece is absent.
    """
    wanted = sorted(set(tables))
    day = data_date if isinstance(data_date, date) else date.fromisoformat(str(data_date))
    result = client.query(
        "SELECT `table`, toString(fp) FROM build_state FINAL "
        "WHERE kind = 'date' AND `table` IN {tables:Array(String)} AND period_start = {day:Date}",
        parameters={"tables": wanted, "day": day},
    )
    return {str(t): str(fp) for t, fp in result.result_rows}


def run_marker(client: Any, document: Mapping[str, Any], cost_fields: Iterable[str], end: date | str) -> str:
    """One number for what is loaded, up to ``end``, in the tables a backtest's capture reads.

    The dates before a run's first count too: its averages and ranks read them. A later date
    doesn't, so a new day's load leaves a run that ends before it alone.
    """
    tables = sorted({*marker_tables(document, cost_fields), "actions"})
    day = end if isinstance(end, date) else date.fromisoformat(str(end))
    result = client.query(
        "SELECT toString(sum(cityHash64(`table`, period_start, fp))) FROM build_state FINAL "
        "WHERE kind = 'date' AND `table` IN {tables:Array(String)} AND period_start <= {end:Date}",
        parameters={"tables": tables, "end": day},
    )
    return str(result.result_rows[0][0])


def _corrections(data_date: str, recorded: Mapping[str, str], current: Mapping[str, str]) -> tuple[Correction, ...]:
    return tuple(Correction(data_date, t, str(recorded[t]), current.get(t))
                 for t in sorted(recorded) if current.get(t) != str(recorded[t]))


# --- files -----------------------------------------------------------------------------------


def canonical_bytes(value: Any) -> bytes:
    """Canonical JSON, as the run package hashes it."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def file_hash(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def capture_path(project: Path, data_date: str) -> Path:
    return Path(project) / CAPTURE_DIR / f"{data_date}.json"


def _index_path(project: Path) -> Path:
    return Path(project) / CAPTURE_DIR / INDEX_NAME


def read_index(project: Path) -> list[dict[str, str]]:
    """The index lines in order; ``[]`` when there is no index yet.

    A last line without its newline is a torn append (#932), not a record: it is skipped with
    a warning, and the next append cuts it off. A complete line that isn't ``{date, sha256}`` is
    corruption and raises :class:`CaptureIndexError`.
    """
    path = _index_path(project)
    if not path.exists():
        return []
    *complete, torn = path.read_bytes().split(b"\n")
    if torn.strip():
        logger.warning("%s: skipped a torn last line (a crash mid-append; the next append cuts it): %r",
                       path, torn.decode("utf-8", errors="replace"))
    lines = []
    for number, raw in enumerate(complete, start=1):
        try:
            text = raw.decode("utf-8")
            if not text.strip():
                continue
            line = json.loads(text)
            lines.append({"date": str(line["date"]), "sha256": str(line["sha256"])})
        except (ValueError, KeyError, TypeError) as exc:
            raise CaptureIndexError(f"{path}: line {number} is not {{date, sha256}}") from exc
    return lines


def _indexed(project: Path) -> dict[str, str]:
    """``{date: sha256}``; a date with two lines is an error (rule 3 skips it)."""
    out: dict[str, str] = {}
    for line in read_index(project):
        if line["date"] in out:
            raise CaptureIndexError(f"{line['date']} has more than one line in {CAPTURE_DIR}/{INDEX_NAME}")
        out[line["date"]] = line["sha256"]
    return out


def _read_checked(project: Path, data_date: str, expected: str) -> dict[str, Any]:
    data = capture_path(project, data_date).read_bytes()
    if file_hash(data) != expected:
        raise CaptureIndexError(f"{CAPTURE_DIR}/{data_date}.json does not match its index line")
    return json.loads(data)


def _write_once(path: Path, data: bytes) -> None:
    """Write ``path`` whole, or not at all; never over an existing file."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    try:
        os.link(tmp, path)  # FileExistsError if the name exists: the file is never replaced
    finally:
        tmp.unlink()
    sync_folder(path.parent)


def _index_line(data_date: str, sha256: str) -> bytes:
    return canonical_bytes({"date": data_date, "sha256": sha256})


def _append_index(project: Path, data_date: str, sha256: str) -> None:
    """Append the date's line, on disk before this returns. A torn last line (a crash mid-append,
    #932) is cut off first; complete lines are never touched. One writer per deployment."""
    path = _index_path(project)
    torn = append_line(path, _index_line(data_date, sha256))
    if torn:
        logger.warning("%s: cut a torn last line before appending %s: %r", path, data_date,
                       torn.decode("utf-8", errors="replace"))


# --- a backtest's files (ADR 0159) --------------------------------------------------------------

#: The capture's sections keyed by data date; everything else describes the query.
_DATED = ("members", "others", "market", "cost_rows", "classification", "bars", "actions", "next_splits")


def without_dates(capture: Mapping[str, Any]) -> dict[str, Any]:
    """The capture's fields and statement hash with no dates, as a paper package's initial capture,
    which names no prices."""
    return {name: {} if name in _DATED else value for name, value in capture.items()
            if name not in ("bars", "actions", "next_splits")}


def write_run_files(project: Path, capture: Mapping[str, Any]) -> str:
    """Write a backtest's whole capture as one file per data date and their index; return the
    index's hash.

    The files and the index lines are the ones this module's docstring describes, without the
    benchmark, which a backtest leaves to LEAN, and without ``loaded``. The rows and prices of stocks
    outside the Universe come when the run asks for them (``sigmarail.v3_run_answers``). LEAN
    starts only after this returns, and a run that stops here is run again from the start, so
    nothing is synced to disk one file at a time. One date's rows are in memory at a time.
    """
    (Path(project) / CAPTURE_DIR).mkdir()
    written = hashlib.sha256()
    with _index_path(project).open("xb") as index:
        for data_date in capture["members"]:
            data = canonical_bytes({
                name: ({data_date: value[data_date]} if data_date in value else {}) if name in _DATED else value
                for name, value in capture.items()})
            with capture_path(project, data_date).open("xb") as handle:
                handle.write(data)
            line = _index_line(data_date, file_hash(data)) + b"\n"
            index.write(line)
            written.update(line)
    return "sha256:" + written.hexdigest()


def index_hash(project: Path) -> str:
    """The hash of the index's bytes: every file's date and hash, in order."""
    return file_hash(_index_path(project).read_bytes())


# --- the producer ----------------------------------------------------------------------------


def produce_session_capture(
    project: Path, document: Mapping[str, Any], params: Mapping[str, Any] | None, *,
    data_date: date | str, held: Iterable[str], client: Any, cost_fields: Iterable[str] = (),
    benchmark: str | None = None,
) -> ProduceResult:
    """Write data date D's capture file and its index line in the deployment's ``project``.

    ``params`` are the deployment's parameter values, ``held`` the tickers it holds or has an
    open order in, and ``cost_fields`` the screener fields its expression costs read (ADR 0046).
    ``benchmark`` is the ticker the deployment is compared with; without one the file has no
    benchmark. ``client`` reads ClickHouse; the producer only reads.

    Raises :class:`NotLoaded` when the marker doesn't cover D, or when D's market row is
    missing while it is marked loaded, and :class:`CaptureIndexError` when the folder doesn't
    match its index, when a later date is already written, or when the query's statement
    differs from the one the deployment's earlier files were captured under.
    For a date already written, the file is never rewritten: the result says whether its
    tables were loaded again since (``corrected``).
    """
    day = (data_date if isinstance(data_date, date) else date.fromisoformat(str(data_date))).isoformat()
    project = Path(project)
    folder = project / CAPTURE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    tables = marker_tables(document, cost_fields)

    marker = loaded_marker(client, tables, day)
    if set(marker) != set(tables):
        raise NotLoaded(day, set(tables) - set(marker))

    index = _indexed(project)
    path = capture_path(project, day)
    if path.exists():
        data = path.read_bytes()
        sha = file_hash(data)
        status = "exists"
        if day not in index:
            _append_index(project, day, sha)
            status = "indexed"
        elif index[day] != sha:
            raise CaptureIndexError(f"{CAPTURE_DIR}/{day}.json does not match its index line")
        corrections = _corrections(day, json.loads(data).get(LOADED_KEY) or {}, marker)
        return ProduceResult(day, "corrected" if corrections else status, path, sha, corrections)
    if day in index:
        raise CaptureIndexError(f"{day} has an index line but no file")
    later = sorted(d for d in index if d > day)
    if later:
        raise CaptureIndexError(f"{day} is before dates already written ({later[0]}): files are written in date order")

    earlier_members: set[str] = set()
    sql_hashes: set[str] = set()
    for d in sorted(index):
        earlier = _read_checked(project, d, index[d])
        earlier_members |= {str(row["ticker"]) for rows in earlier["members"].values() for row in rows}
        sql_hashes.add(str(earlier["query_sql_hash"]))

    payload = capture_date(document, params, data_date=day, earlier_members=earlier_members, held=held,
                           client=client, cost_fields=cost_fields, benchmark=benchmark)
    if sql_hashes and sql_hashes != {payload["query_sql_hash"]}:
        raise CaptureIndexError(
            f"{day}: the query compiles to {payload['query_sql_hash']}, but the deployment's files were "
            f"captured under {', '.join(sorted(sql_hashes))}")

    # The date's rows may have been rewritten while the queries ran: then write nothing.
    after = loaded_marker(client, tables, day)
    if after != marker:
        if set(after) != set(tables):
            raise NotLoaded(day, set(tables) - set(after))
        raise NotLoaded(day, [t for t in tables if after.get(t) != marker.get(t)],
                        "loaded again while the capture ran; nothing was written")

    # D is marked loaded, so its market row must be there; without it, write nothing.
    if MARKET_TABLE in tables and day not in (payload.get("market") or {}):
        raise NotLoaded(day, [MARKET_TABLE], "market row missing while marked loaded")

    payload[LOADED_KEY] = {t: marker[t] for t in tables}
    data = canonical_bytes(payload)
    sha = file_hash(data)
    _write_once(path, data)
    _append_index(project, day, sha)
    return ProduceResult(day, "written", path, sha)


def find_corrections(project: Path, client: Any) -> list[Correction]:
    """Every written date whose tables' markers differ now from the ones its file recorded.

    Each is an alert (rule 2): the file stays, and a correction needs a new deployment.
    """
    project = Path(project)
    out: list[Correction] = []
    for day, sha in sorted(_indexed(project).items()):
        recorded = _read_checked(project, day, sha).get(LOADED_KEY) or {}
        out.extend(_corrections(day, recorded, loaded_marker(client, recorded, day)))
    return out


def find_late_actions(project: Path, held: Mapping[str, Iterable[str]], client: Any) -> list[LateAction]:
    """The dividends and splits of written dates that arrived after the date's file (#1581): one per
    date, ticker and action. ``held`` gives the tickers to look at for each date.

    A dividend counts once its amount is known. An amount or ratio that only changed isn't a late one.
    A date is passed over while ``daily_prices`` isn't loaded for it and the date before, since the
    prices decide which session an action belongs to.
    """
    project = Path(project)
    index = _indexed(project)
    out: list[LateAction] = []
    before: str | None = None
    for day, sha in sorted(index.items()):
        tickers, dates, before = sorted(held.get(day) or ()), {day, before or day}, day
        if not tickers or any(BAR_TABLE not in loaded_marker(client, [BAR_TABLE], d) for d in sorted(dates)):
            continue
        written = _read_checked(project, day, sha)["actions"].get(day) or {}
        current = action_rows(day, tickers, client=client)
        for ticker in tickers:
            for action in ("dividend", "split"):
                if _count(current.get(ticker), action) > _count(written.get(ticker), action):
                    out.append(LateAction(day, ticker, action))
    return out


def _count(rows: Iterable[Mapping[str, Any]] | None, action: str) -> int:
    return sum(row["action"] == action and (action == "split" or row["value"] is not None) for row in rows or ())


__all__ = ["CAPTURE_DIR", "INDEX_NAME", "LOADED_KEY", "CaptureIndexError", "Correction", "LateAction", "NotLoaded",
           "ProduceResult", "canonical_bytes", "capture_path", "file_hash", "find_corrections",
           "find_late_actions", "loaded_marker", "marker_tables", "produce_session_capture", "read_index",
           "run_marker"]
