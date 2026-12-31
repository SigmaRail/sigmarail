"""The packaged schema files as they were before ``sigmarail.key_copy`` wrote the new key (#1682).

A finished copy of a table commits its schema file with ``permaticker`` for ``ticker`` in the key. The copy's
tests start from the old key, so they read the files through ``old_key_schema``, whichever tables are committed already.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from sigmarail import key_copy

SCHEMA = Path(__file__).resolve().parents[2] / "src" / "sigmarail" / "sql" / "schema"
FILES = {table: next(SCHEMA.glob(f"*-schema-{table}.sql")) for table in key_copy.TABLES}


def old_key_text(text: str) -> str:
    """``text`` with ``ticker`` in the key; a file that still has it is returned as it is."""
    if "\nORDER BY (permaticker, date" not in text:
        return text

    def config(match: re.Match) -> str:
        found = json.loads(match[1])
        found["sources"].remove("admitted_tickers")
        del found["reads"]["admitted_tickers"]
        return f"COMMENT '{json.dumps(found, separators=(',', ':'))}'"

    for pattern, replacement in (
        (r"(?m)^    `permaticker` String COMMENT .*\n", ""),
        (r"(?m)^    `ticker` (.*) COMMENT '.*',$", r"    `ticker` \1 COMMENT 'Stock ticker symbol',"),
        (r"(?m)^ORDER BY \(permaticker, date", "ORDER BY (ticker, date"),
        (r"(?m)^    `permaticker`,\n", ""),
        (r"(?m)^COMMENT '(\{.*\})'$", config),
        (r"(?m)^    t\.permaticker AS permaticker,\n", ""),
        (r"(?m)^INNER JOIN admitted_tickers AS t ON .*\n", ""),
    ):
        text, count = re.subn(pattern, replacement, text)
        assert count == 1, pattern
    # Only the forecast view joins a second table by date, so only there does the new key alias the date.
    return re.sub(r"(?m)^    f\.date AS date,$", "    f.date,", text)


def keyed_text(table: str, key: str) -> str:
    """The table's schema file keyed by ``key`` and the date, whichever key the committed file has."""
    old = old_key_text(FILES[table].read_text(encoding="utf-8"))
    return {"ticker": old, "permaticker": key_copy.rekeyed(old)}[key]


def old_key_schema(folder: Path) -> Path:
    """A copy of the schema folder in which the five tables have the old key."""
    shutil.copytree(SCHEMA, folder)
    for file in FILES.values():
        (folder / file.name).write_text(old_key_text(file.read_text()))
    return folder
