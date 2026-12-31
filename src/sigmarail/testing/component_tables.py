"""Fill the divided price tables of the synthetic test database, and their records of loaded days (#1682).

Their transforms are on hold, so ``populate_metrics(["all"])`` leaves them empty, while every
``screener`` query reads them. The database is filled as staging is: ``component_fill`` for
``screener_core_daily`` and ``screener_split_prices_daily``, ``exact_returns`` for ``daily_total_return``.

Staging populates by lineage, which records each table's pieces. The synthetic database is populated
without it, so the two tables whose stocks and days these follow are recorded here first.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

APPROVED = "the synthetic test database"


def _record_sources(populator: Any, first: date, last: date) -> None:
    """Record ``daily_metrics`` and ``daily_prices`` as built, from the rows they hold."""
    from sigmarail import component_fill, lineage

    today = date.today()
    effective = lineage.effective_today(populator.client, today)
    populator.fingerprint_sources(today=effective)
    sources = list(component_fill.specs_of(sorted(set(component_fill.ROW_SOURCES.values()))).values())
    lineage.Driver(populator, sources, populator._get_transform_specs(None), effective, today,
                   bodies=populator._view_bodies(), record_only=True).run(manual=(first, last, None))


def fill_component_tables(start: str, end: str) -> None:
    """Fill the three tables from ``start`` to ``end``; raises when a day can't be recorded as loaded.

    The populate lock is kept in a folder of its own: the ClickHouse image takes ownership of the
    fixture folder on Linux, so the lock's usual place there can't be written.
    """
    from sigmarail.populate import DataPopulator

    with TemporaryDirectory(prefix="sigmarail-component-fill-") as folder:
        lock = Path(folder) / "populate.lock"
        with patch.object(DataPopulator, "_lineage_lock_path", lambda self: lock):
            _fill(start, end)


def _fill(start: str, end: str) -> None:
    from sigmarail import component_fill, exact_returns
    from sigmarail.populate import DataPopulator

    first, last = date.fromisoformat(start), date.fromisoformat(end)
    _record_sources(DataPopulator(), first, last)
    populator = DataPopulator()  # its own build number: a fill refuses a run that has built anything else
    component_fill.run(component_fill._parser().parse_args(
        ["--all", "--start", start, "--end", end, "--record", "--approved", APPROVED]), populator)
    tickers = [row[0] for row in populator.client.query(
        "SELECT DISTINCT ticker FROM admitted_tickers ORDER BY ticker").result_rows]
    exact_returns.build(populator, tickers, first, last, APPROVED)
    component_fill.record_dates(populator, [exact_returns.TARGET], first, last, populator._populate_query_settings())
