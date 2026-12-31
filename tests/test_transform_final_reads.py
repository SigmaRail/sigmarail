"""Transforms must read ReplacingMergeTree tables with FINAL.

Unmerged duplicate rows are common (in production, 40% of recent daily_metrics
rows). Without FINAL, window functions read the same session twice (lagInFrame
returns the duplicate, so a daily return becomes 0), and counts, averages and
joins weight tickers unevenly. A read may skip FINAL only when duplicates cannot
change its result; each such read is listed below with the reason.
"""

from __future__ import annotations

import re
from pathlib import Path

SCHEMA = Path(__file__).resolve().parents[1] / "src" / "sigmarail" / "sql" / "schema"

#: (file, table) -> why duplicates cannot change the result.
REVIEWED_WITHOUT_FINAL = {
    ("011-schema-admitted_tickers.sql", "security_type_map"):
        "max(mapping_version), and whether a version has any row, are unaffected by duplicates",
    ("05-schema-weekly-metrics-derived.sql", "weekly_metrics_derived"): "argMax by (date, lastupdated) selects the latest version",
    ("000-schema-lineage_work.sql", "lineage_work"): "SELECT DISTINCT ticker",
    ("176-schema-screener_price_tech_daily.sql", "ticker_classification_daily"):
        "each ticker's latest snapshot before the chunk is argMax by (date, lastupdated)",
    ("176-schema-screener_price_tech_daily.sql", "security_type_map"):
        "max(mapping_version) is unaffected by duplicates",
    ("214-schema-screener_core_daily.sql", "ticker_classification_daily"):
        "each ticker's latest snapshot before the chunk is argMax by (date, lastupdated)",
    ("214-schema-screener_core_daily.sql", "security_type_map"):
        "max(mapping_version) is unaffected by duplicates",
    ("205-schema-ticker_classification_daily.sql", "daily_metrics"): "max(date) is unaffected by duplicates",
    ("205-schema-ticker_classification_daily.sql", "ticker_classification_daily"):
        "DISTINCT date and the set of seeded tickers are unaffected by duplicates",
    ("81-schema-market_regime_signals_daily.sql", "daily_metrics"): "date spines use GROUP BY date",
    ("81-schema-market_regime_signals_daily.sql", "daily_price_sequence"): "date spine uses GROUP BY date",
    ("92-schema-recalculation-events-view.sql", "sep"): "min(date) GROUP BY ticker",
    ("92-schema-recalculation-events-view.sql", "sfp"): "min(date) GROUP BY ticker",
}

_KEYWORDS = (
    "FINAL|WHERE|ON|GROUP|INNER|LEFT|JOIN|ARRAY|USING|PREWHERE|ORDER|LIMIT|SETTINGS|"
    "UNION|ASOF|FULL|RIGHT|CROSS|HAVING"
)
_READ = re.compile(
    r"\b(?:FROM|JOIN)\s+`?(\w+)`?((?:\s+AS)?\s+(?!(?:" + _KEYWORDS + r")\b)\w+)?(\s+FINAL)?"
)
_TABLE = re.compile(
    r"CREATE TABLE IF NOT EXISTS\s+`?(\w+)`?\s*\(.*?\)\s*ENGINE\s*=\s*(\w+)", re.S
)


def _strip_comments(sql: str) -> str:
    return re.sub(r"--[^\n]*", lambda m: " " * len(m.group(0)), sql)


def _sources() -> dict[str, str]:
    return {p.name: _strip_comments(p.read_text()) for p in sorted(SCHEMA.glob("*.sql"))}


def _replacing_tables(sources: dict[str, str]) -> set[str]:
    return {
        m.group(1)
        for sql in sources.values()
        for m in _TABLE.finditer(sql)
        if m.group(2).startswith("Replacing")
    }


def _reads_without_final(sources: dict[str, str]) -> list[tuple[str, int, str]]:
    replacing = _replacing_tables(sources)
    found = []
    for name, sql in sources.items():
        ctes = set(re.findall(r"\b(\w+)\s+AS\s*\(", sql))
        for m in _READ.finditer(sql):
            table = m.group(1)
            if table in replacing and table not in ctes and not m.group(3):
                found.append((name, sql.count("\n", 0, m.start()) + 1, table))
    return found


def test_scanner_sees_the_replacing_tables():
    tables = _replacing_tables(_sources())
    assert {"daily_metrics", "relative_strength", "screener_price_tech_daily"} <= tables


def test_scanner_flags_a_read_without_final():
    sources = {
        "t.sql": "CREATE TABLE IF NOT EXISTS t (x Int8) ENGINE = ReplacingMergeTree ORDER BY x;\n"
                 "SELECT lagInFrame(x) OVER (ORDER BY x) FROM t AS a\nJOIN t b FINAL ON 1",
    }
    assert _reads_without_final(sources) == [("t.sql", 2, "t")]


def test_transforms_read_replacing_tables_with_final():
    unreviewed = [
        f"{name}:{line}: {table}"
        for name, line, table in _reads_without_final(_sources())
        if (name, table) not in REVIEWED_WITHOUT_FINAL
    ]
    assert not unreviewed, (
        "Read these ReplacingMergeTree tables with FINAL, or add a reviewed reason to "
        "REVIEWED_WITHOUT_FINAL:\n" + "\n".join(unreviewed)
    )


def test_reviewed_exceptions_are_still_present():
    present = {(name, table) for name, _line, table in _reads_without_final(_sources())}
    stale = sorted(set(REVIEWED_WITHOUT_FINAL) - present)
    assert not stale, f"Remove stale entries from REVIEWED_WITHOUT_FINAL: {stale}"
