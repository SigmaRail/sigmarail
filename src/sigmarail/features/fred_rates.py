"""Daily FRED rate series (DGS2 by default) for the macro module's ``ext_macro_rates_daily``.

Each run fetches a series' public CSV, restarting a few days before the latest stored date, and
writes every fetched value with a new ``loaded_at``. The table is a ReplacingMergeTree on that
column, so a rerun replaces rows instead of adding them, and a revised value or a re-derived
``available_date`` wins.

``available_date`` is the first weekday after ``date`` on which the series lists a value. A weekday
FRED lists without a value ("" or ".") is a day the bond market published nothing, such as Good
Friday or Veterans Day, so the source's own blank rows give the holiday calendar. For the newest
row the next weekday is not in the file yet; it is taken as the next weekday, and the next nightly
run re-derives it once that day appears.
"""

from __future__ import annotations

import argparse
import csv
import io
import os
import re
import sys
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Mapping, Optional, Sequence

TABLE = "ext_macro_rates_daily"
COLUMNS = ["date", "series_id", "value", "available_date", "loaded_at"]
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"
SERIES_ENV = "SIGMARAIL_FRED_SERIES"
DEFAULT_SERIES = ("DGS2",)
# Restart window before the latest stored date: covers a late revision and re-derives the
# newest rows' available_date once the following days are published.
REFETCH_DAYS = 10
MISSING_VALUES = frozenset({"", "."})
_SERIES_ID = re.compile(r"^[A-Z0-9_]{1,40}$")


@dataclass(frozen=True)
class FredObservations:
    series_id: str
    values: dict[date, float]
    # Dates the file lists with "" or "." instead of a value.
    missing: frozenset[date]


def parse_fred_csv(text: str, series_id: str) -> FredObservations:
    """Parse ``observation_date,<SERIES>`` rows; a value that is neither a number nor missing is an error."""
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    expected = ["observation_date", series_id]
    if header != expected:
        got = ",".join(header) if header else "an empty file"
        raise ValueError(f"expected header {','.join(expected)}; got {got}")
    values: dict[date, float] = {}
    missing: set[date] = set()
    for line_number, row in enumerate(reader, start=2):
        if not row:
            continue
        if len(row) != 2:
            raise ValueError(f"line {line_number}: expected 2 fields, got {len(row)}")
        observed = date.fromisoformat(row[0].strip())
        raw = row[1].strip()
        if raw in MISSING_VALUES:
            missing.add(observed)
            continue
        try:
            values[observed] = float(raw)
        except ValueError:
            raise ValueError(
                f"line {line_number}: {series_id} value {raw!r} on {observed.isoformat()} is not a number"
            ) from None
    return FredObservations(series_id=series_id, values=values, missing=frozenset(missing))


def next_available_date(observed: date, missing: frozenset[date]) -> date:
    """First weekday after ``observed`` that the series does not list as missing."""
    candidate = observed + timedelta(days=1)
    while candidate.weekday() >= 5 or candidate in missing:
        candidate += timedelta(days=1)
    return candidate


def build_rows(observations: FredObservations, loaded_at: datetime) -> list[list[Any]]:
    return [
        [observed, observations.series_id, value, next_available_date(observed, observations.missing), loaded_at]
        for observed, value in sorted(observations.values.items())
    ]


def series_from_environment(environ: Mapping[str, str] = os.environ) -> list[str]:
    """Series ids from ``SIGMARAIL_FRED_SERIES`` (comma-separated), else DGS2."""
    raw = environ.get(SERIES_ENV, "").strip()
    items = [item.strip().upper() for item in raw.split(",") if item.strip()] if raw else list(DEFAULT_SERIES)
    return validate_series(items)


def validate_series(items: Sequence[str]) -> list[str]:
    out: list[str] = []
    for item in items:
        series_id = item.strip().upper()
        if not _SERIES_ID.fullmatch(series_id):
            raise ValueError(f"invalid FRED series id {series_id!r}")
        if series_id not in out:
            out.append(series_id)
    return out


def fred_url(series_id: str, start: Optional[date]) -> str:
    url = FRED_CSV.format(series=series_id)
    return f"{url}&cosd={start.isoformat()}" if start else url


def fetch_csv(url: str) -> str:
    """The one FRED download; ``macro.fetch_fred_series`` uses it too."""
    # urllib's own User-Agent: FRED held a custom one until the read timed out (checked 2026-12-14).
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read().decode("utf-8")


def latest_stored_date(client: Any, series_id: str) -> Optional[date]:
    if not int(client.command(f"EXISTS TABLE {TABLE}")):
        raise RuntimeError(
            f"{TABLE} does not exist in the selected database; "
            "apply the macro module schema first (sigmarail-schema --module macro --apply)"
        )
    rows = client.query(
        f"SELECT maxOrNull(date) FROM {TABLE} WHERE series_id = {{series:String}}",
        parameters={"series": series_id},
    ).result_rows
    return rows[0][0] if rows else None


def load_series(
    client: Any,
    series_id: str,
    *,
    write: bool,
    fetch: Callable[[str], str] = fetch_csv,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Fetch one series from a few days before its latest stored date and (with ``write``) insert it."""
    latest = latest_stored_date(client, series_id)
    start = latest - timedelta(days=REFETCH_DAYS) if latest else None
    observations = parse_fred_csv(fetch(fred_url(series_id, start)), series_id)
    if not observations.values and not observations.missing:
        # The restart window always covers stored days, so an empty answer means FRED did not
        # serve the series: report it rather than load nothing and call the run a success.
        since = f" from {start.isoformat()}" if start else ""
        raise ValueError(f"FRED returned no observations for {series_id}{since}")
    loaded_at = (now or datetime.now(timezone.utc)).replace(microsecond=0)
    rows = build_rows(observations, loaded_at)
    if write and rows:
        client.insert(TABLE, rows, column_names=COLUMNS)
    return {
        "series_id": series_id,
        "start_date": start,
        "rows_fetched": len(observations.values) + len(observations.missing),
        "rows_missing": len(observations.missing),
        "rows_written": len(rows) if write else 0,
        "latest_date": max(observations.values) if observations.values else latest,
    }


def _parser() -> argparse.ArgumentParser:
    from sigmarail.config import create_shared_parser

    parser = argparse.ArgumentParser(
        prog="python -m sigmarail.features.macro rates",
        parents=[create_shared_parser()],
        description=f"Load daily FRED rate series into {TABLE}.",
    )
    parser.add_argument(
        "--series", action="append",
        help=f"FRED series id; repeat for more. Default: ${SERIES_ENV} (comma-separated), else DGS2",
    )
    parser.add_argument(
        "--write", action="store_true",
        help="Insert into the selected ClickHouse database; default only reports what would be written",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    from sigmarail.config import process_shared_args
    from sigmarail.database import get_client

    parser = _parser()
    args = parser.parse_args(argv)
    process_shared_args(args)
    try:
        series = validate_series(args.series) if args.series else series_from_environment()
    except ValueError as exc:
        parser.error(str(exc))
    client = get_client()
    failed = 0
    try:
        for series_id in series:
            try:
                result = load_series(client, series_id, write=args.write)
            except Exception as exc:  # report each series; one failure does not stop the others
                failed += 1
                print(f"series={series_id} error={exc}", file=sys.stderr, flush=True)
                continue
            start = result["start_date"].isoformat() if result["start_date"] else "full"
            latest = result["latest_date"].isoformat() if result["latest_date"] else "none"
            print(
                f"series={series_id} mode={'inserted' if args.write else 'dry-run'} fetched_from={start} "
                f"rows_fetched={result['rows_fetched']} rows_missing={result['rows_missing']} "
                f"rows_written={result['rows_written']} latest_date={latest}",
                flush=True,
            )
    finally:
        client.close()
    return 1 if failed else 0
