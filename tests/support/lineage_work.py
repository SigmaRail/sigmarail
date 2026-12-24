"""Give a scoped view its tickers the way the populate does (ADR 0127 rule 3).

A per-ticker view reads its tickers from ``lineage_work`` by number. A test that runs one
directly puts its tickers in the table as one chunk and passes the returned parameters.
"""

from __future__ import annotations

from datetime import date
from typing import Dict, Iterable, Optional, Union
from uuid import uuid4

from sigmarail.config import get_schema_files
from sigmarail.sql_script import split_sql_statements

def create_lineage_work(client) -> None:
    """The ``lineage_work`` table and the ``lineage_chunk`` view, in the client's database."""
    schema = next(path for path in get_schema_files() if path.name == "000-schema-lineage_work.sql")
    for statement in split_sql_statements(schema.read_text(encoding="utf-8")):
        client.command(statement)


def work_params(
    client,
    tickers: Iterable[str],
    start: Union[str, date] = "1900-01-01",
    end: Union[str, date] = "2299-12-31",
    *,
    build: Optional[str] = None,
    target: str = "test",
) -> Dict[str, object]:
    """Put ``tickers`` in ``lineage_work`` as one chunk; the view parameters that name it."""
    build = build or f"test-{uuid4().hex}"  # a fresh chunk however long the table has lived
    round_ = 1
    lo, hi = date.fromisoformat(str(start)), date.fromisoformat(str(end))
    rows = [[build, target, round_, 1, t, lo, hi, "test", lo, hi] for t in sorted(set(tickers))]
    if rows:
        client.insert("lineage_work", rows, column_names=[
            "build_id", "target", "round", "chunk_no", "ticker", "period_start", "period_end",
            "cause", "chunk_start", "chunk_end",
        ])
    return {"work_build": build, "work_target": target, "work_round": round_, "work_chunk": 1,
            "work_parts": 1, "work_part": 0}
