"""Reads of ``tickers`` must choose which Sharadar table's rows they want.

Sharadar TICKERS has one row per security per source table (stocks, funds,
fundamentals, insiders, holdings_investor, ...), and ``tickers`` keeps them all,
keyed by (``table``, ``permaticker``) (#71). A read that does not filter on
``table`` gets several rows for one ticker: joins fan out, and investor rows from
``holdings_investor`` appear as securities. Readers that want one row per ticker
filter ``table`` IN ('SEP', 'stocks', 'SFP', 'funds').

The ticker gate, ``admitted_tickers``, is such a read (ADR 0135): its view filters on those four
tables, and most transforms take their tickers from it. Its readers are counted with the reads
of ``tickers`` when checking that this guard still sees the code.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = [
    *sorted((ROOT / "src" / "sigmarail" / "sql").rglob("*.sql")),
    *sorted((ROOT / "src" / "sigmarail").glob("*.py")),
    *sorted((ROOT / "studio" / "screens").glob("*.py")),
]

_READ = re.compile(r"\b(?:FROM|JOIN)\s+`?tickers`?\b(?!_)")
_GATE_READ = re.compile(r"\b(?:FROM|JOIN)\s+`?admitted_tickers`?\b(?!_)")
_FILTER = re.compile(r"`table`\s+IN\s*\(")
#: Characters after the read in which the ``table`` filter must appear.
WINDOW = 200


def _strip_sql_comments(text: str) -> str:
    return re.sub(r"--[^\n]*", lambda m: " " * len(m.group(0)), text)


def _unfiltered_reads() -> list[str]:
    found = []
    for path in SOURCES:
        text = path.read_text()
        if path.suffix == ".sql":
            text = _strip_sql_comments(text)
        for m in _READ.finditer(text):
            if not _FILTER.search(text[m.end(): m.end() + WINDOW]):
                line = text.count("\n", 0, m.start()) + 1
                found.append(f"{path.relative_to(ROOT)}:{line}")
    return found


def test_every_tickers_read_filters_on_table():
    assert _unfiltered_reads() == []


def test_guard_sees_the_reads():
    texts = [p.read_text() for p in SOURCES]
    assert sum(len(_READ.findall(text)) + len(_GATE_READ.findall(text)) for text in texts) >= 20
    gate = (ROOT / "src" / "sigmarail" / "sql" / "schema" / "011-schema-admitted_tickers.sql").read_text()
    assert len(_READ.findall(gate)) == 1  # the gate's own read of ``tickers``, which carries the filter


def test_tickers_is_keyed_by_table_and_permaticker():
    ddl = (ROOT / "src" / "sigmarail" / "sql" / "schema" / "01-schema-data-tables.sql").read_text()
    tickers = ddl[ddl.index("CREATE TABLE IF NOT EXISTS tickers"):]
    tickers = tickers[: tickers.index("SETTINGS index_granularity")]
    assert re.search(r"ORDER BY \(`table`, permaticker\)", tickers)
