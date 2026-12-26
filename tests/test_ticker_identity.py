"""Which security held each ticker, and which one each stored row belongs to (ADR 0142), on made-up rows.

Every query runs on a real ClickHouse: the ``clickhouse`` binary's own database in a temporary
folder, and once more on a private server, as the daily job would reach it. Nothing is mocked; the
small client below only carries the command's queries to the binary.
"""

from __future__ import annotations

import json
import subprocess
import time
import uuid
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import pytest

from sigmarail import fundamentals_renames as fr, load, ticker_identity as ti
from sigmarail.sql_script import split_sql_statements
from tests.support.clickhouse_server import own_database, private_server
from tests.support.fundamentals_local import needs_local
from tests.support.ticker_gate import raw_table_ddl

pytestmark = needs_local

TODAY = date(2026, 12, 1)
OPERATIONS = Path(__file__).resolve().parents[1] / "src" / "sigmarail" / "sql" / "operations"
#: A time of day no vendor stamp has: the vendor's are at midnight.
LOADED = "2020-01-01 10:00:00"

# table, permaticker, ticker, isdelisted, firstpricedate, lastpricedate, firstquarter
LISTED = [
    ("SEP", "100", "NEWA", "N", "2010-01-04", "2026-11-30", "2010-03-31"),   # was OLDA until 2015
    ("SEP", "200", "CCC", "N", "2008-01-02", "2026-11-30", "2008-03-31"),    # was AAA, then BBB
    ("SEP", "300", "XYZ1", "Y", "2001-01-02", "2005-12-30", "2001-03-31"),   # held XYZ; numbered when delisted
    ("SEP", "301", "XYZ", "N", "2020-06-01", "2026-11-30", "2020-06-30"),    # another company took XYZ
    ("SFP", "400", "FND", "N", "2015-01-02", "2026-11-30", ""),              # a fund
    ("SEP", "500", "DUP1", "Y", "2000-01-03", "2010-06-30", "2000-03-31"),   # still priced as DUP when ...
    ("SEP", "501", "DUP", "N", "2008-01-02", "2026-11-30", "2008-03-31"),    # ... this one's prices start
    ("SEP", "600", "RCH", "N", "2015-01-12", "2026-11-30", "2015-03-31"),    # has rows before its first price
    ("SEP", "601", "RCG", "N", "2015-01-12", "2026-11-30", "2015-03-31"),    # rows ten and eleven days apart
    ("SEP", "700", "DISN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),   # was DISO, then DIS until 2012
    ("SEP", "701", "DIS", "N", "2013-01-02", "2026-11-30", "2013-03-31"),    # took DIS afterwards
    # ACTIONS has EOLD renamed to EUP in 2009, when 510 held EUP and 511 was six years from its first price.
    ("SEP", "510", "EUP1", "Y", "2000-01-03", "2010-06-30", "2000-03-31"),
    ("SEP", "511", "EUP", "N", "2015-01-02", "2026-11-30", "2015-03-31"),
    # Two delisted companies held TRI before the one that holds it today.
    ("SEP", "520", "TRI1", "Y", "2000-01-03", "2005-12-30", "2000-03-31"),
    ("SEP", "521", "TRI2", "Y", "2000-01-03", "2006-06-30", "2000-03-31"),
    ("SEP", "522", "TRI", "N", "2015-01-02", "2026-11-30", "2015-03-31"),
    ("SEP", "800", "NOFP", "N", "", "", ""),                                 # nothing dates its start
    ("SEP", "810", "PNEW", "N", "2010-01-04", "2026-11-30", "2010-03-31"),   # was POLD: the price check refuses it
    ("SEP", "820", "FNEW", "N", "2010-01-04", "2026-11-30", "2010-03-31"),   # was FOLD: the other check refuses it
    ("SEP", "900", "TWO", "N", "1999-01-04", "2026-11-30", "1999-03-31"),    # two names were renamed to TWO
]
#: More delisted companies numbered from one name than the report works with.
CROWD = ti.MOST_HOLDERS + 6
LISTED += [("SEP", str(9000 + i), f"CRW{i}", "Y", "2001-01-02", "2002-12-31", "2001-03-31") for i in range(1, CROWD + 1)]
# date, new ticker, old ticker. ZNEW is on no list: somebody held ZOLD, and nobody can say who.
RENAMED = [
    ("2015-06-01", "NEWA", "OLDA"), ("2012-03-01", "BBB", "AAA"), ("2014-05-01", "CCC", "BBB"),
    ("2011-01-03", "ZNEW", "ZOLD"), ("2005-03-01", "DIS", "DISO"), ("2012-01-03", "DISN", "DIS"),
    ("2009-06-01", "DUP", "DOLD"), ("2009-06-01", "EUP", "EOLD"),
    ("2015-06-01", "PNEW", "POLD"), ("2015-06-01", "FNEW", "FOLD"),
    ("2010-03-01", "TWO", "TWA"), ("2015-06-01", "TWO", "TWB"), ("2016-02-01", "TRI", "TOLD"),
]
# ticker, date, lastupdated
SEP = [
    ("NEWA", "2010-01-04", LOADED),            # its first price day
    ("NEWA", "2015-06-02", LOADED),
    ("OLDA", "2014-01-02", LOADED),
    ("OLDA", "2015-09-01", LOADED),            # 92 days after the name was given up
    ("OLDA", "2015-09-02", LOADED),            # 93 days
    ("OLDA", "2016-01-04", LOADED),
    ("AAA", "2010-01-04", LOADED), ("BBB", "2013-01-02", LOADED), ("CCC", "2015-01-02", LOADED),
    ("XYZ", "2003-01-02", LOADED),             # the delisted company's
    ("XYZ", "2005-12-30", LOADED),             # its last price day
    ("XYZ", "2012-01-03", LOADED),             # between the two companies: outside every life
    ("XYZ", "2021-01-04", LOADED),             # the new company's
    ("XYZ1", "2004-01-02", LOADED),
    ("NOPE", "2019-01-02", LOADED), ("NOPE", "2019-01-03", LOADED), ("NOPE", "2019-02-01", LOADED),
    ("DUP", "2009-01-02", "2012-05-01 00:00:00"),   # a vendor stamp from after 501 took the name
    ("DUP", "2009-01-05", LOADED),                  # a backup row whose rename is not logged
    ("DUP", "2009-01-06", LOADED),                  # a logged rename moved it here
    ("DUP", "2009-01-07", "2007-06-01 00:00:00"),   # a vendor stamp, but an older one
    ("DUP", "2009-01-08", "2009-06-01 00:00:00"),   # a vendor stamp of the day 501 took the name
    ("DUP", "2009-01-09", LOADED),                  # a reviewed list moved it here
    ("DUP", "2009-01-12", LOADED),                  # a backup row of a replaced row, not a moved one
    ("DUP", "2009-01-13", LOADED),                  # the same key was moved in sfp, not here
    ("DUP", "2009-01-14", LOADED),                  # a logged move on a day no rename gave anyone the name
    ("DUP", "2021-01-04", LOADED),
    ("ZOLD", "2010-01-04", LOADED),
    ("UNKNOWN:SEP:WBD:2026-10-07", "2026-10-07", LOADED), ("UNKNOWN:SEP:WBD:2026-10-07", "2026-10-08", LOADED),
    ("RCH", "2015-01-12", LOADED), ("RCH", "2015-01-05", LOADED), ("RCH", "2014-12-30", LOADED),
    ("RCH", "2014-12-01", LOADED),             # 29 days before the next row
    ("RCG", "2015-01-12", LOADED),
    ("RCG", "2015-01-02", LOADED),             # ten days before its first price
    ("RCG", "2014-12-22", LOADED),             # eleven days before that
    ("EUP", "2005-01-03", LOADED),             # a logged move by the rename nobody can be given
    ("EUP", "2012-06-01", LOADED),             # after 510's last price, before 511's first
    ("TRI", "2004-01-05", "2016-03-01 00:00:00"),   # stamped after 522 took TRI, which 522 could not own
    ("TRI", "2004-01-06", LOADED),                  # a logged move by 522's rename, which 522 could not own
    ("NOFP", "1999-01-04", LOADED),
    # Both before PNEW's first price, so the price check refuses the rename. The second is within ten days of it.
    ("POLD", "2009-06-01", LOADED), ("POLD", "2009-12-28", LOADED),
    ("TWO", "2008-01-02", LOADED),             # a logged move by the first of two renames to TWO
    ("CRW", "2002-01-02", LOADED),
]
SFP = [("FND", "2015-01-02", LOADED), ("FND", "2014-06-02", LOADED)]
# ticker, date, lastupdated, revenue
SF1 = [
    ("DIS", "2012-02-01", "2014-01-01 00:00:00", 0),   # the stamp says 701, the backup says 700
    ("DIS", "2012-03-01", LOADED, 0),
    ("DIS", "2012-03-02", "2014-01-01 00:00:00", 0),
    ("DIS", "2014-01-02", LOADED, 0),                  # 700 gave the name up more than 92 days before
    ("NEWA", "2009-06-30", LOADED, 0),                 # within two years before its first price
    ("NEWA", "2007-12-31", LOADED, 0),                 # earlier than that
    ("NEWA", "2014-03-31", LOADED, 7), ("OLDA", "2014-03-31", LOADED, 7),   # one filing under both names
    ("FNEW", "2014-03-31", LOADED, 200), ("FOLD", "2014-03-31", LOADED, 100),   # the two disagree
    ("EUP", "2013-03-01", "2013-03-02 00:00:00", 0),   # stamped before 511's first price
]
# XYZ: nobody's, because sep has a price of 2012-01-03 no known security explains; then 301's alone.
SF2 = [("XYZ", "2012-01-03"), ("XYZ", "2019-01-02"), ("XYZ", "2020-09-01"), ("XYZ", "2020-09-02"), ("FOLD", "2014-02-03"),
       ("DIS", "2012-02-01"), ("DIS", "2012-04-04")]
DAILY = [("FOLD", "2014-02-03"), ("NOFP", "1999-01-04")]
METRICS = [("FOLD", "2014-02-03"), ("RCG", "2015-01-02"), ("RCG", "2014-12-22")]
# ticker, date, investorid. A fund's rows start at its first price, with no two years before it.
SF3 = [("FND", "2014-06-02", "I1"), ("FND", "2015-03-31", "I1"), ("FND", "2015-03-31", "I2"), ("FOLD", "2014-03-31", "I1")]
SF3A = [("FOLD", "2014-03-31"), ("NEWA", "2009-06-30")]
EVENTS = [("FOLD", "2014-02-03"), ("XYZ", "2020-09-02"), ("DIS", "2012-04-04")]
ALL = ("sep", "sfp", "sf1", "daily", "metrics", "sf2", "sf3", "sf3a", "events")


def _values(rows):
    return ", ".join("(" + ", ".join(f"'{v}'" for v in row) + ")" for row in rows)


def _renames_insert(renames) -> str:
    """The two ACTIONS rows of each rename: date, the ticker both are filed under, old name and,
    where it is not that ticker, the name taken."""
    return "INSERT INTO actions (date, ticker, contraticker, action) VALUES " + ", ".join(
        f"('{day}', '{filed}', '{old}', 'tickerchangefrom'), ('{day}', '{filed}', '{(*took, filed)[0]}', 'tickerchangeto')"
        for day, filed, old, *took in renames)


def setup_statements() -> list[str]:
    statements = [raw_table_ddl(t) for t in ("tickers", "actions", *ALL)]
    for name in ("price_renames.sql", "fundamentals_renames.sql"):
        statements += [s + ";\n" for s in split_sql_statements((OPERATIONS / name).read_text())]
    statements += [fr.backup_ddl(t) + ";\n" for t in fr.COVERED_TABLES]
    statements += [
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate, firstquarter) "
        f"VALUES {_values(LISTED)};\n",
        _renames_insert(RENAMED) + ";\n",
        f"INSERT INTO sep (ticker, date, lastupdated) VALUES {_values(SEP)};\n",
        # The same key again, in a part of its own: one row, not two.
        f"INSERT INTO sep (ticker, date, lastupdated) VALUES ('NEWA', '2010-01-04', '{LOADED}');\n",
        f"INSERT INTO sfp (ticker, date, lastupdated) VALUES {_values(SFP)};\n",
        "INSERT INTO sf1 (ticker, date, dimension, reportperiod, calendardate, lastupdated, revenue) VALUES "
        + ", ".join(f"('{t}', '{d}', 'ARQ', '{d}', '{d}', '{u}', {r})" for t, d, u, r in SF1) + ";\n",
        "INSERT INTO sf2 (ticker, date, ownername, formtype, rownum) VALUES "
        + ", ".join(f"('{t}', '{d}', 'A HOLDER', '4', 1)" for t, d in SF2) + ";\n",
        f"INSERT INTO daily (ticker, date) VALUES {_values(DAILY)};\n",
        f"INSERT INTO metrics (ticker, date) VALUES {_values(METRICS)};\n",
        "INSERT INTO sf3 (ticker, date, investorid, securitytype) VALUES "
        + ", ".join(f"('{t}', '{d}', '{i}', 'SHR')" for t, d, i in SF3) + ";\n",
        f"INSERT INTO sf3a (ticker, date) VALUES {_values(SF3A)};\n",
        f"INSERT INTO events (ticker, date) VALUES {_values(EVENTS)};\n",
        "INSERT INTO price_history_backup (source_table, ticker, date, new_ticker, rename_date, reason) VALUES "
        "('sep', 'DOLD', '2009-01-06', 'DUP', '2009-06-01', 'moved'), "
        # Nothing logs a rename of DELS, though its date is the day 501 took DUP.
        "('sep', 'DELS', '2009-01-05', 'DUP', '2009-06-01', 'moved'), "
        "('sep', 'UNKNOWN:SEP:DUP:2009-01-09', '2009-01-09', 'DUP', '2026-11-02', 'reassigned'), "
        "('sep', 'DOLD', '2009-01-12', 'DUP', '2009-06-01', 'superseded'), "
        "('sfp', 'DOLD', '2009-01-13', 'DUP', '2009-06-01', 'moved'), "
        "('sep', 'DOTH', '2009-01-14', 'DUP', '2009-08-03', 'moved'), "
        "('sep', 'EOLD', '2005-01-03', 'EUP', '2009-06-01', 'moved'), "
        "('sep', 'TWA', '2008-01-02', 'TWO', '2010-03-01', 'moved'), "
        "('sep', 'TOLD', '2004-01-06', 'TRI', '2016-02-01', 'moved');\n",
        "INSERT INTO price_rename_log (source_table, rename_date, old_ticker, new_ticker) VALUES "
        "('sep', '2009-06-01', 'DOLD', 'DUP'), ('sep', '2009-08-03', 'DOTH', 'DUP'), "
        "('sep', '2009-06-01', 'EOLD', 'EUP'), ('sep', '2010-03-01', 'TWA', 'TWO'), "
        "('sep', '2016-02-01', 'TOLD', 'TRI');\n",
        "INSERT INTO sf1_rename_backup (ticker, date, dimension, reportperiod, calendardate, new_ticker, rename_date, reason) "
        "VALUES ('DISO', '2012-02-01', 'ARQ', '2012-02-01', '2012-02-01', 'DIS', '2005-03-01', 'moved');\n",
        "INSERT INTO fundamentals_rename_log (source_table, rename_date, old_ticker, new_ticker) VALUES "
        "('sf1', '2005-03-01', 'DISO', 'DIS');\n",
    ]
    return statements


class _Result:
    def __init__(self, names, rows):
        self.column_names, self.result_rows, self.summary = tuple(names), rows, {}


def _literal(value, inside: bool = False) -> str:
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_literal(v, True) for v in value) + "]"
    return "'" + value + "'" if inside and isinstance(value, str) else str(value)


class LocalClient:
    """The ``clickhouse`` binary's own database in one folder, with a database client's calls."""

    def __init__(self, folder: Path):
        self.folder, self.settings = folder, {}

    def _run(self, sql: str) -> str:
        done = subprocess.run(
            ["clickhouse", "local", "--path", str(self.folder), "--multiquery"], input=sql,
            capture_output=True, text=True, timeout=180,
        )
        if done.returncode != 0:
            raise RuntimeError(done.stderr[:1500] + " ... " + done.stderr[-800:])
        return done.stdout

    def _set(self, settings, parameters) -> str:
        lines = [f"SET {k} = {v!r};\n" for k, v in {**self.settings, **(settings or {})}.items()]
        for name, value in (parameters or {}).items():
            escaped = _literal(value).replace("\\", "\\\\").replace("'", "\\'")
            lines.append(f"SET param_{name} = '{escaped}';\n")
        return "".join(lines)

    def set_client_setting(self, name, value):
        self.settings[name] = value

    def command(self, sql, parameters=None, settings=None):
        self._run(self._set(settings, parameters) + sql.rstrip().rstrip(";") + ";")

    def script(self, statements):
        """Many statements in one run of the binary, which costs more to start than most of them to do."""
        self._run(self._set(None, None) + "".join(s.rstrip().rstrip(";") + ";\n" for s in statements))

    def query(self, sql, parameters=None, settings=None):
        out = json.loads(self._run(
            self._set(settings, parameters) + "SET output_format_json_quote_64bit_integers = 0;\n"
            + sql.rstrip().rstrip(";") + " FORMAT JSONCompact;"
        ))
        return _Result([m["name"] for m in out["meta"]], [tuple(row) for row in out["data"]])


@pytest.fixture(scope="module")
def local(tmp_path_factory):
    client = LocalClient(tmp_path_factory.mktemp("local"))
    client.script(setup_statements())
    return client


@pytest.fixture(scope="module")
def port(tmp_path_factory):
    """One server for the module. It answers a report's queries sooner than ``clickhouse local``."""
    with private_server(tmp_path_factory.mktemp("clickhouse")) as port:
        yield port


@contextmanager
def _world(port, statements):
    with own_database(port, f"t_{uuid.uuid4().hex}") as client:
        for statement in statements:
            client.command(statement)
        yield client


@pytest.fixture(scope="module")
def server(port):
    with _world(port, setup_statements()) as client:
        yield client


def _rows(client, sql, carried=()):
    parameters = {"today": TODAY.isoformat(), **ti.carried_parameters(carried)}
    return [tuple(None if v is None else str(v) for v in row) for row in client.query(sql, parameters=parameters).result_rows]


def test_identity_gives_each_name_its_holders_and_dates(local):
    """A plain rename, a chain, a reused ticker, a numbered key, a fund and holders nobody can name."""
    assert [row for row in _rows(local, ti.identity_sql()) if not row[1].startswith("CRW")] == [
        ("200", "AAA", None, "2012-03-01", "rename"),
        ("200", "BBB", "2012-03-01", "2014-05-01", "rename"),
        ("200", "CCC", "2014-05-01", None, "rename+tickers"),
        ("700", "DIS", "2005-03-01", "2012-01-03", "rename"),
        ("701", "DIS", None, None, "tickers"),
        ("700", "DISN", "2012-01-03", None, "rename+tickers"),
        ("700", "DISO", None, "2005-03-01", "rename"),
        ("501", "DOLD", None, "2009-06-01", "rename"),
        # The numbered key: DUP1 held the bare name through its last price.
        ("500", "DUP", None, "2010-07-01", "numbered_key"),
        ("501", "DUP", "2009-06-01", None, "rename+tickers"),
        ("500", "DUP1", None, None, "tickers"),
        # EOLD became EUP in 2009. 511, which holds EUP today, starts in 2013 at the earliest, so
        # the rename is not its own; nothing says it was 510's either. Its holder is not named.
        ("", "EOLD", None, "2009-06-01", "rename"),
        ("510", "EUP", None, "2010-07-01", "numbered_key"),
        ("", "EUP", "2009-06-01", None, "rename"),
        ("511", "EUP", None, None, "tickers"),
        ("510", "EUP1", None, None, "tickers"),
        ("400", "FND", None, None, "tickers"),
        ("820", "FNEW", "2015-06-01", None, "rename+tickers"),
        ("820", "FOLD", None, "2015-06-01", "rename"),
        ("100", "NEWA", "2015-06-01", None, "rename+tickers"),
        ("800", "NOFP", None, None, "tickers"),
        ("100", "OLDA", None, "2015-06-01", "rename"),
        ("810", "PNEW", "2015-06-01", None, "rename+tickers"),
        ("810", "POLD", None, "2015-06-01", "rename"),
        ("601", "RCG", None, None, "tickers"),
        ("600", "RCH", None, None, "tickers"),
        ("522", "TOLD", None, "2016-02-01", "rename"),
        ("520", "TRI", None, "2005-12-31", "numbered_key"),
        ("521", "TRI", None, "2006-07-01", "numbered_key"),
        ("522", "TRI", "2016-02-01", None, "rename+tickers"),
        ("520", "TRI1", None, None, "tickers"),
        ("521", "TRI2", None, None, "tickers"),
        # Two names became TWO. The later rename is 900's; whose the earlier one was, nobody can say.
        ("", "TWA", None, "2010-03-01", "rename"),
        ("900", "TWB", None, "2015-06-01", "rename"),
        ("", "TWO", "2010-03-01", None, "rename"),
        ("900", "TWO", "2015-06-01", None, "rename+tickers"),
        ("300", "XYZ", None, "2005-12-31", "numbered_key"),
        ("301", "XYZ", None, None, "tickers"),
        ("300", "XYZ1", None, None, "tickers"),
        # ZNEW is on no list, so the holder is not named: unknown, never a guess.
        ("", "ZNEW", "2011-01-03", None, "rename"),
        ("", "ZOLD", None, "2011-01-03", "rename"),
    ]


def test_a_rename_recorded_before_todays_holder_started_is_not_given_to_it(local):
    """The vendor recorded a delisted company's rename under the bare name another company holds today."""
    assert _rows(local, ti.set_aside_sql()) == [("2009-06-01", "EOLD", "EUP", "511", "EUP")]


def test_a_ticker_two_securities_held_on_one_day_is_reported(local):
    """500 was priced as DUP to 2010-06-30 and a rename gave 501 the name in 2009; 520 and 521 were both TRI.

    XYZ, DIS and EUP changed hands with no day shared. CRW has more holders than are paired: it is listed instead.
    """
    assert _rows(local, ti.conflicts_sql()) == [
        ("DUP", "500", "501", "overlap", "2009-06-01", "2010-06-30", "numbered_key", "rename+tickers"),
        ("TRI", "520", "521", "overlap", "2000-01-03", "2005-12-30", "numbered_key", "numbered_key"),
    ]
    assert _rows(local, ti.crowded_sql()) == [("CRW", str(CROWD))]
    # NOFP: no rename and no first price says when it took the name.
    assert _rows(local, ti.unchecked_sql()) == [("1",)]


@lru_cache(maxsize=None)
def _reading(client, pieces):
    """What the report works out before it reads a table, and the days on which prices prove an owner."""
    client = ti.read_only(client)
    present = ti._present(client, sorted({n for t in ti.TABLES for n in (t.name, t.backup, t.log)}))
    prices = [name for name in ti.PRICE_TABLES if name in present]
    carried = [(row[0], row[3]) for row in _rows(client, ti.carried_on_sql(prices))] if prices else []
    reading = ti.Reading(client, TODAY, pieces, ti.MEMORY_LIMIT, prices, frozenset(present), carried)
    by_name, by_security = ti.told_names(reading)
    reading = replace(reading, by_name=by_name, by_security=by_security)
    if any(t.name in present and not t.prices for t in ti.TABLES):
        reading = ti.with_terms(reading, ti.failing_terms(reading, ti.unexplained_names(reading)))
    return reading, ti.price_spans(reading)


def _piece(client, name, refused=(), pieces=1, piece=0, memory=ti.MEMORY_LIMIT, examples=50):
    """One piece of one table. ``refused`` is each security and old name a refused rename keeps apart."""
    reading, spans = _reading(client, pieces)
    table = next(t for t in ti.TABLES if t.name == name)
    parameters = {
        "today": TODAY.isoformat(), "pieces": pieces, "piece": piece, "examples": examples,
        "refused_p": [p for p, _ in refused], "refused_s": [s for _, s in refused],
        **reading.by_name[piece], **({} if table.prices else spans[piece]),
    }
    return ti.read_piece(reading.client, table, reading.backup(table), parameters, memory, reading.prices, reading.carried)


def _example(ticker, rows, first, last, owner=(), could=()):
    return {"ticker": ticker, "rows": rows, "first_date": first, "last_date": last,
            "owner": list(owner), "could_own": list(could)}


def _counts(table):
    """The outcomes that have rows, as (rows, tickers)."""
    return {o: (got["rows"], got["tickers"]) for o, got in table["outcomes"].items() if got["rows"]}


SEP_COUNTS = {
    "one_owner": (18, 11), "one_owner_life_unknown": (1, 1), "proven_backup": (2, 1), "proven_stamp": (1, 1),
    "two_could_own": (10, 4), "no_owner": (4, 4), "no_current_holder": (7, 4), "not_worked_out": (1, 1),
    "placeholder": (2, 1),
}
# Runs of rows needing a placeholder name, by the gap that ends one. NOPE 2, 1, 1 (its third row is
# 29 days after its second); OLDA 2, 2, 1 (124 days apart); EUP 2, 2, 2; DUP 3 (owned rows
# part them); RCH, RCG, XYZ, ZOLD, POLD, TRI and TWO one each.
SEP_RUNS = {"10": 16, "100": 15, "400": 14}
# FOLD and FNEW report one quarter with different revenue: decided on sf1, and refused for every table.
REFUSED_FOLD = {
    "rename_date": "2015-06-01", "permaticker": "820", "old_ticker": "FOLD", "new_ticker": "FNEW",
    "check": "values_disagree", "decided_on": "sf1", "shared": 1, "differing": 1, "unexplained_rows": 0,
    "joins_none": ["FOLD"],
}


# XYZ was 300's until its last price, and no rename says so. Nobody explains the sf2 row of 2012.
REFUSED_XYZ = {
    "rename_date": "2005-12-31", "permaticker": "300", "old_ticker": "XYZ", "new_ticker": "XYZ1",
    "check": "old_rows_unexplained", "decided_on": ti.DECIDED_ON[("fundamentals", "old_rows_unexplained")],
    "shared": 0, "differing": 0, "unexplained_rows": 1, "joins_none": ["XYZ"],
}


@pytest.fixture(scope="module", params=["local", "server"])
def found(request):
    client = ti.read_only(request.getfixturevalue(request.param))
    return ti.report(client, TODAY, ALL, pieces=2, examples=5)


def test_price_rows_are_counted_by_what_is_known_of_their_owner(found):
    sep = found["tables"]["sep"]
    # 47 rows were inserted: NEWA's first row twice, which is one row.
    assert (sep["rows"], sep["stored_rows"], sep["rows_match"], sep["tickers"]) == (46, 46, True, 19)
    assert sep["backup_read"] == "price_history_backup"
    assert _counts(sep) == SEP_COUNTS
    outcomes = sep["outcomes"]
    # The row after one company's last price and before the next one's first; rows too far before a first price.
    assert outcomes["no_owner"]["examples"] == [
        _example("EUP", 1, "2012-06-01", "2012-06-01", could=["unidentified"]),
        _example("RCG", 1, "2014-12-22", "2014-12-22"),
        _example("RCH", 1, "2014-12-01", "2014-12-01"),
        _example("XYZ", 1, "2012-01-03", "2012-01-03"),
    ]
    # TICKERS lists nobody under these: the unknown ticker, two old names their company gave up, and the old name
    # of a company nobody can name.
    assert outcomes["no_current_holder"]["examples"] == [
        _example("NOPE", 3, "2019-01-02", "2019-02-01"),
        _example("OLDA", 2, "2015-09-02", "2016-01-04"),
        _example("POLD", 1, "2009-06-01", "2009-06-01"),
        _example("ZOLD", 1, "2010-01-04", "2010-01-04", could=["unidentified"]),
    ]
    assert outcomes["proven_stamp"]["examples"] == [_example("DUP", 1, "2009-01-02", "2009-01-02", ["501"], ["500", "501"])]
    # The logged rename that gave 501 the name, and the reviewed list.
    assert outcomes["proven_backup"]["examples"] == [_example("DUP", 2, "2009-01-06", "2009-01-09", ["501"], ["500", "501"])]
    # Proves nothing: an unlogged move, an older stamp, a stamp of the very day, a replaced row's
    # backup, another table's backup, and a logged move on a day no rename gave anyone the name.
    # EUP and TWO: the logged move was by a rename whose company nobody can name. TRI: the stamp
    # is from after 522 took the name and the logged move was by 522's rename, and 522 could not
    # own a 2004 row: a proof only chooses among those who could.
    assert outcomes["two_could_own"]["examples"] == [
        _example("DUP", 6, "2009-01-05", "2009-01-14", could=["500", "501"]),
        _example("TRI", 2, "2004-01-05", "2004-01-06", could=["520", "521"]),
        _example("EUP", 1, "2005-01-03", "2005-01-03", could=["unidentified", "510"]),
        _example("TWO", 1, "2008-01-02", "2008-01-02", could=["unidentified", "900"]),
    ]
    assert outcomes["placeholder"]["examples"] == [
        _example("UNKNOWN:SEP:WBD:2026-10-07", 2, "2026-10-07", "2026-10-08"),
    ]
    # RCH's and RCG's rows within ten days before the first price are their own; XYZ's are two
    # companies'; OLDA's are 100's to the 92nd day after it gave the name up.
    assert outcomes["one_owner"]["examples"] == [
        _example("RCH", 3, "2014-12-30", "2015-01-12", ["600"], ["600"]),
        _example("XYZ", 3, "2003-01-02", "2021-01-04", ["300", "301"], ["300", "301"]),
        _example("NEWA", 2, "2010-01-04", "2015-06-02", ["100"], ["100"]),
        _example("OLDA", 2, "2014-01-02", "2015-09-01", ["100"], ["100"]),
        _example("RCG", 2, "2015-01-02", "2015-01-12", ["601"], ["601"]),
    ]
    assert outcomes["one_owner_life_unknown"]["examples"] == [_example("NOFP", 1, "1999-01-04", "1999-01-04", ["800"], ["800"])]
    assert outcomes["not_worked_out"]["examples"][0]["ticker"] == "CRW"
    assert sep["stored_placeholders"] == 1
    assert sep["unmatched_runs"] == SEP_RUNS
    assert (sep["in_start_margin"], sep["backed_up"], sep["not_resent"]) == (0, 0, 0)


def test_rows_under_a_refused_renames_old_name_are_counted_apart(found):
    """Rule 6. FOLD's one quarter differs from FNEW's: more than half. No old price disagrees with a later one."""
    refused = found["refused_renames"]
    assert refused["sep"] == refused["sfp"] == {"ran": True, "all": []}
    for name in ("sf1", "daily", "metrics", "sf2", "sf3", "sf3a", "events"):
        assert refused[name] == {"ran": True, "all": [REFUSED_XYZ, REFUSED_FOLD]}
        table = found["tables"][name]
        assert table["refused_renames"] == 2
        assert table["outcomes"]["refused_rename"]["rows"] == 1
        assert table["outcomes"]["refused_rename"]["examples"][0]["ticker"] == "FOLD"


def test_a_fund_owns_rows_from_its_first_price(found):
    sfp = found["tables"]["sfp"]
    assert _counts(sfp) == {"one_owner": (1, 1), "no_owner": (1, 1)}
    assert sfp["outcomes"]["one_owner"]["examples"] == [_example("FND", 1, "2015-01-02", "2015-01-02", ["400"], ["400"])]
    assert sfp["outcomes"]["no_owner"]["examples"] == [_example("FND", 1, "2014-06-02", "2014-06-02")]
    # In the holdings table too: a fund has no two years before its first price.
    sf3 = found["tables"]["sf3"]
    assert (sf3["rows"], sf3["tickers"], sf3["in_start_margin"]) == (4, 2, 0)
    assert _counts(sf3) == {"one_owner": (2, 1), "refused_rename": (1, 1), "no_owner": (1, 1)}
    # Two investors' rows of one day are two rows.
    assert sf3["outcomes"]["one_owner"]["examples"] == [_example("FND", 2, "2015-03-31", "2015-03-31", ["400"], ["400"])]
    assert sf3["outcomes"]["no_owner"]["examples"] == [_example("FND", 1, "2014-06-02", "2014-06-02")]


def test_fundamentals_rows_use_the_two_year_start_and_both_proofs(found):
    sf1 = found["tables"]["sf1"]
    assert (sf1["rows"], sf1["tickers"], sf1["backup_read"], sf1["stamped"]) == (11, 6, "sf1_rename_backup", True)
    assert _counts(sf1) == {
        "one_owner": (4, 4), "start_unproven": (2, 2), "refused_rename": (1, 1), "two_could_own": (2, 2),
        "proofs_disagree": (1, 1), "no_owner": (1, 1),
    }
    outcomes = sf1["outcomes"]
    assert outcomes["proofs_disagree"]["examples"] == [_example("DIS", 1, "2012-02-01", "2012-02-01", could=["700", "701"])]
    # Before their owner's first price or quarter (701: 2013-01-02, 100: 2010-01-04). DIS's stamp says 701, but 700 gave
    # the name up 59 days before. NEWA's row of 2007-12-31 is nobody's, so 100's early one is unproven too.
    assert outcomes["start_unproven"]["examples"] == [
        _example("DIS", 1, "2012-03-02", "2012-03-02", could=["700", "701"]),
        _example("NEWA", 1, "2009-06-30", "2009-06-30", could=["100"]),
    ]
    assert outcomes["one_owner"]["examples"] == [
        _example("DIS", 1, "2014-01-02", "2014-01-02", ["701"], ["701"]),
        _example("FNEW", 1, "2014-03-31", "2014-03-31", ["820"], ["820"]),
        _example("NEWA", 1, "2014-03-31", "2014-03-31", ["100"], ["100"]),
        _example("OLDA", 1, "2014-03-31", "2014-03-31", ["100"], ["100"]),
    ]
    # EUP: 511's stamp is from before its first price, so it proves nothing, and the 2009 rename
    # is not 511's: the row is not given to today's holder. It is not 510's either: sep's price of
    # 2012-06-01, which no known security explains, ended 510's life under the name.
    assert outcomes["two_could_own"]["examples"] == [
        _example("DIS", 1, "2012-03-01", "2012-03-01", could=["700", "701"]),
        _example("EUP", 1, "2013-03-01", "2013-03-01", could=["unidentified", "511"]),
    ]
    assert outcomes["no_owner"]["examples"] == [_example("NEWA", 1, "2007-12-31", "2007-12-31")]
    # DIS's rows of 2012-02-01, 03-01 and 03-02; NEWA's two, 547 days apart; EUP's and FOLD's one each.
    assert sf1["unmatched_runs"] == {"10": 6, "100": 5, "400": 5}
    assert sf1["in_start_margin"] == 0
    # OLDA's 2014-03-31 filing is 100's, and so is the row of the same key under NEWA, so OLDA's goes to the backup.
    assert (sf1["backed_up"], sf1["tickers_backed_up"]) == (1, 1)
    sf3a = found["tables"]["sf3a"]
    # sf3a has no row of NEWA that nobody could own. The one in sf1 counts here too.
    assert _counts(sf3a) == {"start_unproven": (1, 1), "refused_rename": (1, 1)}
    assert (sf3a["in_start_margin"], sf3a["backed_up"]) == (0, 0)


def test_valuation_tables_follow_prices(found):
    """daily and metrics: a life is first price to last, reaching back over rows ten days apart at most."""
    daily, metrics = found["tables"]["daily"], found["tables"]["metrics"]
    assert _counts(daily) == {"one_owner_life_unknown": (1, 1), "refused_rename": (1, 1)}
    assert _counts(metrics) == {"one_owner": (1, 1), "refused_rename": (1, 1), "no_owner": (1, 1)}
    assert metrics["outcomes"]["one_owner"]["examples"] == [_example("RCG", 1, "2015-01-02", "2015-01-02", ["601"], ["601"])]
    assert metrics["outcomes"]["no_owner"]["examples"] == [_example("RCG", 1, "2014-12-22", "2014-12-22")]
    assert (metrics["unmatched_runs"], metrics["in_start_margin"]) == ({"10": 2, "100": 2, "400": 2}, 0)


def test_a_table_with_no_stamp_and_no_backup_row_leaves_two_possible_owners_unmatched(found):
    """DIS: 701 may have rows from 2011, and 700's reach 92 days past the day it gave the name up (2012-04-04).

    XYZ's price of 2012-01-03 ends 300's life before that day, so its rows are 301's or nobody's.
    """
    sf2 = found["tables"]["sf2"]
    assert (sf2["rows"], sf2["backup_read"], sf2["stamped"]) == (7, "sf2_rename_backup", False)
    assert _counts(sf2) == {
        "one_owner": (2, 1), "start_unproven": (1, 1), "refused_rename": (1, 1), "two_could_own": (2, 1), "no_owner": (1, 1),
    }
    assert sf2["outcomes"]["one_owner"]["examples"] == [_example("XYZ", 2, "2020-09-01", "2020-09-02", ["301"], ["301"])]
    assert sf2["outcomes"]["start_unproven"]["examples"] == [_example("XYZ", 1, "2019-01-02", "2019-01-02", could=["301"])]
    assert sf2["outcomes"]["no_owner"]["examples"] == [_example("XYZ", 1, "2012-01-03", "2012-01-03")]
    assert sf2["outcomes"]["two_could_own"]["examples"] == [_example("DIS", 2, "2012-02-01", "2012-04-04", could=["700", "701"])]
    # DIS's two are 63 days apart. XYZ's two, seven years apart, and FOLD's refused row are a run each.
    assert sf2["unmatched_runs"] == {"10": 5, "100": 4, "400": 4}
    events = found["tables"]["events"]
    assert _counts(events) == {"one_owner": (1, 1), "refused_rename": (1, 1), "two_could_own": (1, 1)}
    assert events["outcomes"]["one_owner"]["examples"] == [_example("XYZ", 1, "2020-09-02", "2020-09-02", ["301"], ["301"])]


def test_the_report_says_what_it_read_and_what_it_leaves_out(found):
    assert found["complete"] is True
    assert [e["ticker"] for e in found["held_by_two"]["all"]] == ["DUP", "TRI"]
    assert found["held_by_two"]["count"] == 2
    assert found["held_by_two"]["names_not_paired"] == [{"ticker": "CRW", "spans": CROWD}]
    assert found["held_by_two"]["spans_not_checked"] == 1
    assert found["renames_not_given_to_todays_holder"] == {"count": 1, "all": [{
        "rename_date": "2009-06-01", "old_ticker": "EOLD", "new_ticker": "EUP", "not_given_to": "511", "todays_name": "EUP",
    }]}
    # numbered_key: the 70 CRW companies, XYZ, DUP, EUP and TRI twice. rename: ten old names of
    # eight known companies, and six spans of holders nobody can name (ZOLD, ZNEW, EOLD, EUP, TWA, TWO).
    assert found["identity"] == [
        {"evidence": "numbered_key", "spans": CROWD + 5, "securities": CROWD + 5, "unidentified_holders": 0},
        {"evidence": "rename", "spans": 16, "securities": 8, "unidentified_holders": 6},
        {"evidence": "rename+tickers", "spans": 8, "securities": 8, "unidentified_holders": 0},
        {"evidence": "tickers", "spans": CROWD + 12, "securities": CROWD + 12, "unidentified_holders": 0},
    ]
    assert {name: table["not_applied"] for name, table in found["tables"].items()} == {name: [] for name in ALL}
    # One example of each in the text; the JSON has them all.
    text = ti.as_text(found, examples=1)
    assert text.startswith("Which security each stored row belongs to, as of 2026-12-01. Nothing was changed.")
    assert "Tickers two securities held on one day: 2 (none expected)." in text
    assert "DUP: 500 and 501, 2009-06-01 to 2010-06-30 (overlap)" in text
    assert "TRI: 520" not in text
    assert f"Not checked, because the name has more than {ti.MOST_HOLDERS} holders: 1 names (CRW)." in text
    assert "  2009-06-01 EOLD to EUP: not 511's" in text
    assert "            4 rows,       4 tickers: no known security could own them\n" in text
    assert (
        "            7 rows,       4 tickers: no known security could own them, and TICKERS lists none under the name "
        "(no current holder)\n"
    ) in text
    assert "      EUP: 1 rows, 2012-06-01 to 2012-06-01; could own: unidentified" in text
    assert "  Renames refused: 2." in text
    assert "  Owned rows only the two-year start covers: 0." in text
    assert (
        "  Rows that go to the backup because their security has the key under a later name: 1, under 1 old names.\n"
    ) in text
    # The refused renames with the test each failed: one list for the prices, one for the other tables.
    assert (
        "\nRenames refused for sep, sfp: 0.\n"
        "\nRenames refused for sf1, daily, metrics, sf2, sf3, sf3a, events: 2.\n"
        f"  2005-12-31 XYZ to XYZ1 (300): old_rows_unexplained, 1 rows, decided on {REFUSED_XYZ['decided_on']}\n"
        "  2015-06-01 FOLD to FNEW (820): values_disagree on 1 of 1, decided on sf1\n"
    ) in text
    assert "rename checks were not run" not in text and "identity_spans" not in text
    assert "Not in these counts:" not in text
    assert "INCOMPLETE" not in text and "FAILED" not in text


@pytest.mark.parametrize("pieces", [1, 7])
def test_pieces_add_up_to_the_same_counts(server, pieces):
    """Each ticker is in exactly one piece, whatever their number."""
    found = ti.report(ti.read_only(server), TODAY, ("sep",), pieces=pieces, examples=5)["tables"]["sep"]
    assert _counts(found) == SEP_COUNTS
    assert found["unmatched_runs"] == SEP_RUNS


def test_without_the_rename_checks_the_report_says_which_count_is_too_high(server):
    found = ti.report(ti.read_only(server), TODAY, ("sf1",), pieces=1, rename_checks=False)
    sf1 = found["tables"]["sf1"]
    # FOLD's row is counted with 820's own.
    assert _counts(sf1) == {
        "one_owner": (6, 5), "start_unproven": (1, 1), "two_could_own": (2, 2), "proofs_disagree": (1, 1), "no_owner": (1, 1),
    }
    assert (sf1["refused_renames"], found["refused_renames"]) == (None, {})
    assert sf1["not_applied"][0] == {
        "rule": "Rule 6: rows under the old name of a refused rename get a placeholder name.",
        "effect": (
            "Not applied, because the rename check was not run: refused_rename is too low, and the other outcomes "
            "(the proven ones included) too high, by the same rows."
        ),
    }
    # DIS's row is dated within 92 days after 700 left, which its date shows. NEWA's needs the names' other rows read.
    assert sf1["not_applied"][1] == {
        "rule": "Rule 4: a row only the two-year start covers also needs ADR 0132 rule 2's ownership terms.",
        "effect": (
            "Applied only to rows dated within 92 days after another holder gave the name up, because they were not read: "
            "one_owner and the proven outcomes are too high, and start_unproven too low, by at most the 1 rows counted as "
            "only the two-year start covering them."
        ),
    }
    assert len(sf1["not_applied"]) == 2
    # Leaving the checks out is the person's choice: said first, and the report is still complete.
    assert (found["complete"], found["incomplete"], found["rename_checks_run"]) == (True, [], False)
    assert ti.as_text(found).startswith(
        "The rename checks were not run (--skip-rename-checks): rows under the old name of a refused rename "
        "are counted under the other outcomes, including the proven ones.\n\nWhich security each stored row"
    )


def test_leaving_the_rename_checks_out_is_not_a_failure(local, monkeypatch, capsys):
    monkeypatch.setattr("sigmarail.database.get_client", lambda: LocalClient(local.folder))
    monkeypatch.setattr("sigmarail.config.process_shared_args", lambda args: None)
    assert ti.main(["--tables", "sep", "--pieces", "1", "--today", "2026-12-01", "--skip-rename-checks"]) == 0
    assert "\nThe rename checks were not run (--skip-rename-checks)" in capsys.readouterr().out


def test_every_refusal_is_applied_or_the_report_says_none_was(port, monkeypatch):
    """1,100 renames whose one shared day has two prices. A query may be told of 9,000 names, and then of 1,000."""
    with _world(port, [raw_table_ddl(t) for t in ("tickers", "actions", "sep", "sfp")] + [
        s + ";\n" for s in split_sql_statements((OPERATIONS / "price_renames.sql").read_text())
    ] + [
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate, firstquarter) "
        "SELECT 'SEP', toString(1000 + number), concat('NEW', toString(number)), 'N', '2010-01-04', '2026-11-30', '2010-03-31' "
        "FROM numbers(1100)",
        "INSERT INTO actions (date, ticker, contraticker, action) "
        "SELECT '2015-06-01', concat('NEW', toString(number)), concat(a.1, toString(number)), a.2 FROM numbers(1100) "
        "ARRAY JOIN [('OLD', 'tickerchangefrom'), ('NEW', 'tickerchangeto')] AS a",
        "INSERT INTO sep (ticker, date, closeunadj) "
        "SELECT concat(a.1, toString(number)), '2014-01-02', a.2 FROM numbers(1100) ARRAY JOIN [('OLD', 10), ('NEW', 20)] AS a",
    ]) as client:
        found = ti.report(ti.read_only(client), TODAY, ("sep",), pieces=8)
        monkeypatch.setattr(ti, "MOST_TOLD", 1_000)
        capped = ti.report(ti.read_only(client), TODAY, ("sep",), pieces=8)
    assert (found["complete"], found["incomplete"]) == (True, [])
    assert found["tables"]["sep"]["refused_renames"] == 1100
    assert _counts(found["tables"]["sep"]) == {"refused_rename": (1100, 1100), "one_owner": (1100, 1100)}
    assert capped["incomplete"] == [
        "The rename check for sep failed (RuntimeError: 1,100 names join nothing, more than the 1,000 one query is told "
        "of). Rows under the old name of a refused rename are counted under the other outcomes, including the proven ones."
    ]
    assert _counts(capped["tables"]["sep"]) == {"one_owner": (2200, 2200)}


def test_the_text_lists_refused_renames_to_a_cap_and_says_how_many_more(proven, monkeypatch):
    monkeypatch.setattr(ti, "REFUSED_SHOWN", 7)
    text = ti.as_text(proven)
    assert (
        "\nRenames refused for sep, sfp: 12.\n"
        "  1999-07-01 HLX to HLX1 (40): values_disagree on 1 of 1, decided on sep and sfp\n"
        "  2012-03-01 EO to EM (77): no_factor, decided on sep, sfp and actions\n"
        "  2013-01-01 XYZ to XYZ1 (73): values_disagree on 2 of 2, decided on sep and sfp\n"
        "  2014-05-01 CO to CN (72): no_factor, decided on sep, sfp and actions\n"
        "  2014-05-01 MO to MN (107): no_factor, decided on sep, sfp and actions\n"
        "  2014-05-01 PO to PN (65): splits_disagree, decided on sep, sfp and actions\n"
        "  2014-05-01 RO to RN (60): values_disagree on 2 of 3, decided on sep and sfp; nor does RP join\n"
        "  and 5 more, in the JSON (refused_renames).\n"
    ) in text
    assert "SO to SN" not in text


def test_the_names_and_holders_are_listed_in_full_or_cut_where_the_text_says(server, monkeypatch):
    found = ti.report(ti.read_only(server), TODAY, ("sfp",), pieces=1, spans=True)
    spans = CROWD + 5 + 16 + 8 + CROWD + 12
    assert (found["identity_spans"]["count"], found["identity_spans"]["listed"]) == (spans, spans)
    assert found["identity_spans"]["all"][:2] == [
        {"permaticker": "200", "ticker": "AAA", "held_from": None, "held_to": "2012-03-01", "evidence": "rename"},
        {"permaticker": "200", "ticker": "BBB", "held_from": "2012-03-01", "held_to": "2014-05-01", "evidence": "rename"},
    ]
    assert f"\nThe JSON lists {spans} of the {spans} names and holders (identity_spans).\n" in ti.as_text(found)
    monkeypatch.setattr(ti, "MOST_SPANS", 2)
    cut = ti.report(ti.read_only(server), TODAY, ("sfp",), pieces=1, spans=True)
    assert [e["ticker"] for e in cut["identity_spans"]["all"]] == ["AAA", "BBB"]
    assert (
        f"\nThe JSON lists 2 of the {spans} names and holders (identity_spans). The list is cut there: "
        f"it is in ticker order and {spans - 2} rows are left out.\n"
    ) in ti.as_text(cut)


def test_the_sessions_own_join_setting_does_not_change_the_counts(tmp_path_factory, local):
    """With ``join_use_nulls`` on, a row with no backup would read NULL, not '', and every outcome would shift."""
    client = LocalClient(local.folder)
    client.set_client_setting("join_use_nulls", 1)
    found = ti.report(ti.read_only(client), TODAY, ("sep",), pieces=1)["tables"]["sep"]
    assert _counts(found) == SEP_COUNTS


def test_a_piece_is_read_within_the_memory_it_is_given(local):
    with pytest.raises(RuntimeError, match="MEMORY_LIMIT_EXCEEDED"):
        _piece(local, "sep", memory=1)
    assert _piece(local, "sep")["rows"] == 46


def test_every_stored_ticker_is_in_one_piece_whatever_the_ranges(local):
    """Names no list has fall outside every bound: UNKNOWN:... sorts among them, and a piece's end is not in it."""
    sql = f"SELECT ticker FROM sep FINAL WHERE {ti._in_piece('ticker')}"
    stored = sorted(row[0] for row in _rows(local, "SELECT ticker FROM sep FINAL"))
    pieces = [{"piece_from": "", "piece_to": "DUP"}, {"piece_from": "DUP", "piece_to": "DUP"}, {"piece_from": "DUP", "piece_to": ""}]
    read = [
        [row[0] for row in local.query(sql, parameters={"pieces": 3, "piece": at, **ends}).result_rows]
        for at, ends in enumerate(pieces)
    ]
    assert sorted(set(read[0])) == ["AAA", "BBB", "CCC", "CRW"]
    assert read[1] == []
    assert min(read[2]) == "DUP"
    assert sorted(read[0] + read[2]) == stored


def test_more_pieces_than_names_still_reads_each_row_once(edge):
    reading, _ = _reading(edge, 200)
    assert len(reading.by_name) == 200
    sql = f"SELECT count() FROM sep FINAL WHERE {ti._in_piece('ticker')}"
    rows = [
        edge.query(sql, parameters={"pieces": 200, "piece": at, **{k: told[k] for k in ("piece_from", "piece_to")}}).result_rows[0][0]
        for at, told in enumerate(reading.by_name)
    ]
    assert str(sum(rows)) == _rows(edge, "SELECT count() FROM sep FINAL")[0][0]


class _WritesMeanwhile:
    """A client through which another session stores a row just before the table's own count is read."""

    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer

    def set_client_setting(self, name, value):
        self.reader.set_client_setting(name, value)

    def query(self, sql, parameters=None, settings=None):
        if sql == "SELECT count() AS n FROM sfp FINAL":
            self.writer.command("INSERT INTO sfp (ticker, date) VALUES ('LATE', '2026-11-30')")
        return self.reader.query(sql, parameters=parameters, settings=settings)


def test_a_table_whose_pieces_do_not_add_up_to_its_rows_fails_the_report(tmp_path):
    world = LocalClient(tmp_path)
    world.script(setup_statements())
    found = ti.report(ti.read_only(_WritesMeanwhile(LocalClient(tmp_path), world)), TODAY, ("sep", "sfp"), pieces=1)
    assert found["complete"] is False
    sep, sfp = found["tables"]["sep"], found["tables"]["sfp"]
    assert (sep["rows"], sep["stored_rows"], sep["rows_match"]) == (46, 46, True)
    assert (sfp["rows"], sfp["stored_rows"], sfp["rows_match"]) == (2, 3, False)
    text = ti.as_text(found)
    assert text.startswith(
        "INCOMPLETE: do not approve from these counts.\n  - sfp: the pieces do not add up to the table's rows.\n\nWhich"
    )
    assert "  FAILED: the pieces counted 2 rows and the table holds 3." in text


@pytest.fixture()
def broken(port):
    """sep and sfp as they are, and an sf2 that lacks the columns of its key."""
    with _world(port, [raw_table_ddl(t) for t in ("tickers", "actions", "sep", "sfp")] + [
        "CREATE TABLE sf2 (ticker String, date Date) ENGINE = ReplacingMergeTree ORDER BY (ticker, date)",
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate, firstquarter) "
        "VALUES ('SEP', '100', 'NEWA', 'N', '2010-01-04', '2026-11-30', '2010-03-31')",
        f"INSERT INTO sep (ticker, date, lastupdated) VALUES ('NEWA', '2010-01-04', '{LOADED}')",
    ]) as client:
        yield client


def test_a_table_that_fails_leaves_the_others_in_a_report_marked_incomplete(broken, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("sigmarail.database.get_client", lambda: broken)
    monkeypatch.setattr("sigmarail.config.process_shared_args", lambda args: None)
    kept = tmp_path / "report.json"
    assert ti.main(["--tables", "sep", "sf2", "sfp", "--pieces", "1", "--today", "2026-12-01", "--json", str(kept)]) == 1
    found = json.loads(kept.read_text())
    assert found["complete"] is False
    assert _counts(found["tables"]["sep"]) == {"one_owner": (1, 1)}
    assert _counts(found["tables"]["sfp"]) == {}
    assert list(found["tables"]["sf2"]) == ["failed"]
    assert "ownername" in found["tables"]["sf2"]["failed"]
    out = capsys.readouterr().out
    # Progress as it goes, then the report.
    assert "sep: piece 1 of 1" in out and "sep: 1 rows in" in out and "sf2: FAILED" in out and "sfp: 0 rows in" in out
    assert "\nINCOMPLETE: do not approve from these counts.\n  - The ownership terms could not be read (" in out
    assert (
        "). Rows that fail them are counted under the other outcomes, including the proven ones.\n"
        "  - The rename check for sf2 failed (LookupError: the rows no known security could own could not be read). Rows "
        "under the old name of a refused rename are counted under the other outcomes, including the proven ones.\n"
        "  - sf2 failed: nothing is counted for it.\n\nWhich"
    ) in out
    assert "sf2: FAILED, nothing is counted for it." in out


def test_a_fundamentals_check_that_fails_leaves_the_report_incomplete(broken):
    """A rename with a row under its old name makes the check read sf2, which lacks its key here."""
    broken.command(_renames_insert([("2015-06-01", "NEWA", "OLDA")]))
    broken.command("INSERT INTO sf2 (ticker, date) VALUES ('OLDA', '2014-02-03')")
    found = ti.report(ti.read_only(broken), TODAY, ("sep", "sf2"), pieces=1)
    check = found["refused_renames"]["sf2"]
    assert (check["ran"], check["all"]) == (False, [])
    assert found["refused_renames"]["sep"]["ran"] is True
    assert found["complete"] is False
    assert found["incomplete"][1] == (
        f"The rename check for sf2 failed ({check['why']}). Rows under the old name of a refused rename are counted "
        "under the other outcomes, including the proven ones."
    )
    assert "\nRenames refused for sf2: unknown, the check failed.\n" in ti.as_text(found)


class Drops(LocalClient):
    """The first query to compare the prices of two names loses its connection, and so does the first to compare filings."""

    dropped = ()

    def query(self, sql, *args, **kwargs):
        for compared in ("no_factor", "revenue"):
            if compared in sql and compared not in self.dropped:
                self.dropped += (compared,)
                raise ConnectionError("the server went away")
        return super().query(sql, *args, **kwargs)


def test_rename_checks_that_lose_the_connection_leave_the_report_incomplete(local, monkeypatch, capsys):
    monkeypatch.setattr("sigmarail.database.get_client", lambda: Drops(local.folder))
    monkeypatch.setattr("sigmarail.config.process_shared_args", lambda args: None)
    assert ti.main(["--tables", "sep", "sf1", "--pieces", "1", "--today", "2026-12-01"]) == 1
    out = capsys.readouterr().out
    lost = (
        "failed (ConnectionError: the server went away). Rows under the old name of a refused rename are counted "
        "under the other outcomes, including the proven ones.\n"
    )
    assert (
        "INCOMPLETE: do not approve from these counts.\n"
        f"  - The rename check for sep {lost}  - The rename check for sf1 {lost}\n"
    ) in out
    assert "Traceback" not in out and "\nsep: 46 rows" in out and "\nsf1: 11 rows" in out


def test_identity_queries_that_fail_end_with_a_clear_line_and_a_report_marked_incomplete(tmp_path, monkeypatch, capsys):
    """No tickers table: nothing says who held a name, so nothing is counted, and nothing is raised."""
    folder = tmp_path / "db"
    folder.mkdir()
    client = LocalClient(folder)
    client.command(raw_table_ddl("sep"))
    monkeypatch.setattr("sigmarail.database.get_client", lambda: client)
    monkeypatch.setattr("sigmarail.config.process_shared_args", lambda args: None)
    kept = tmp_path / "report.json"
    assert ti.main(["--tables", "sep", "--pieces", "1", "--today", "2026-12-01", "--json", str(kept)]) == 1
    found = json.loads(kept.read_text())
    assert found["complete"] is False and "tables" not in found
    assert found["incomplete"][0].startswith(
        "The queries for the names and the securities that held them failed, so nothing is counted. RuntimeError: "
    )
    out = capsys.readouterr().out
    assert "identity: FAILED, RuntimeError" in out
    assert "\nINCOMPLETE: do not approve from these counts.\n  - The queries for the names" in out
    assert "Traceback" not in out and "sep:" not in out


# A second world for the rules the first one's rows do not separate.
# 1000 gave BACK up in 2012 and holds it again today. 1100 was HA, then HB. 1200 has rows on and before
# its first price day. 1300 was KA, then KB. 1400 took QA after the delisted 1401. 1500 was VA.
# 1800 was WB until 2012. 1600 was RA. 1701 and 1702 both left MV, and no rename says when either took it.
EDGE_LISTED = [
    ("SEP", "1000", "BACK", "N", "2008-01-02", "2026-11-30", "2008-03-31"),
    ("SEP", "1100", "HC", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "1200", "MRG", "N", "2010-01-04", "2026-11-30", "2010-03-31"),
    ("SEP", "1300", "KC", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "1400", "QB", "N", "2004-01-02", "2026-11-30", "2004-03-31"),
    ("SEP", "1401", "QA1", "Y", "2000-01-03", "2003-12-30", "2000-03-31"),
    ("SEP", "1500", "VB", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "1600", "RB", "N", "2010-06-01", "2026-11-30", "2010-06-30"),
    ("SEP", "1701", "MZ", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "1702", "MW", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "1800", "WA", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
]
EDGE_RENAMED = [
    ("2012-03-01", "BMID", "BACK"), ("2014-05-01", "BACK", "BMID"),
    ("2012-03-01", "HB", "HA"), ("2014-05-01", "HC", "HB"),
    ("2012-03-01", "KB", "KA"), ("2014-05-01", "KC", "KB"),
    ("2005-03-01", "QB", "QA"), ("2012-03-01", "VB", "VA"), ("2012-03-01", "RB", "RA"),
    ("2012-03-01", "MZ", "MV"), ("2013-03-01", "MW", "MV"), ("2012-03-01", "WA", "WB"),
]
EDGE_SEP = [
    ("BACK", "2011-01-03"), ("BMID", "2013-01-02"), ("BACK", "2016-01-04"),
    ("QA", "2003-06-30"), ("QB", "2003-06-30"),   # 1401's row, and one of the same day under 1400's later name
    ("WA", "2013-01-02"), ("WB", "2013-01-02"),   # the WB row is dated over 92 days after 1800 gave WB up
    ("MV", "2010-06-01"),                         # a backup row says it was moved on the day both may have taken MV
]
# ticker, date, dimension, period, revenue
EDGE_SF1 = [
    ("HA", "2012-02-15", "ARQ", "2011-12-31", 5), ("HB", "2012-04-15", "ARQ", "2011-12-31", 5),   # the two agree
    ("HB", "2014-02-15", "ARQ", "2013-12-31", 9), ("HC", "2014-06-15", "ARQ", "2013-12-31", 8),   # the two disagree
    ("MRG", "2010-01-04", "ARQ", "2010-01-04", 0),    # on its first price day
    ("MRG", "2009-12-31", "ARQ", "2009-12-31", 0),    # before it: only the two-year start covers it
    ("KA", "2012-04-30", "ARQ", "2012-03-31", 3), ("KB", "2012-04-30", "ARQ", "2012-03-31", 3),   # one key, none under KC
    ("VA", "2012-04-30", "ARQ", "2012-03-31", 3), ("VB", "2012-04-30", "ART", "2012-03-31", 3),   # another dimension
    ("RA", "2010-03-31", "ARQ", "2010-03-31", 0),     # before 1600's first price
]


@pytest.fixture(scope="module")
def edge(port):
    """There is no sfp, so the price rename check cannot run here."""
    statements = [raw_table_ddl(t) for t in ("tickers", "actions", "sep", *(t.name for t in fr.COVERED_TABLES))]
    for name in ("price_renames.sql", "fundamentals_renames.sql"):
        statements += [s + ";\n" for s in split_sql_statements((OPERATIONS / name).read_text())]
    statements += [fr.backup_ddl(t) + ";\n" for t in fr.COVERED_TABLES]
    statements += [
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate, firstquarter) "
        f"VALUES {_values(EDGE_LISTED)}",
        _renames_insert(EDGE_RENAMED),
        "INSERT INTO sep (ticker, date, lastupdated) VALUES " + ", ".join(f"('{t}', '{d}', '{LOADED}')" for t, d in EDGE_SEP),
        "INSERT INTO sf1 (ticker, date, dimension, reportperiod, calendardate, lastupdated, revenue) VALUES "
        + ", ".join(f"('{t}', '{d}', '{m}', '{q}', '{q}', '{LOADED}', {r})" for t, d, m, q, r in EDGE_SF1),
        "INSERT INTO daily (ticker, date) VALUES ('RA', '2011-12-30')",
        "INSERT INTO price_history_backup (source_table, ticker, date, new_ticker, rename_date, reason) VALUES "
        "('sep', 'MX', '2010-06-01', 'MV', '1970-01-01', 'moved')",
        "INSERT INTO price_rename_log (source_table, rename_date, old_ticker, new_ticker) VALUES ('sep', '1970-01-01', 'MX', 'MV')",
        # RA to RB is logged as applied for daily, and for no other table.
        "INSERT INTO fundamentals_rename_log (source_table, rename_date, old_ticker, new_ticker) VALUES "
        "('daily', '2012-03-01', 'RA', 'RB')",
    ]
    with _world(port, statements) as client:
        yield client


def _piece_examples(piece, outcome):
    return [(e["ticker"], e["rows"], e["owner"]) for e in piece[f"examples_{outcome}"]]


def test_a_security_back_under_the_name_today_keeps_those_rows_when_a_rename_is_refused(edge):
    """1000 was BACK, then BMID, and is BACK again. Refusing BMID keeps only BMID's row apart: BACK is no old name."""
    renames = _reading(edge, 1)[0].ask(ti.old_names_sql())
    disagrees = {"permaticker": "1000", "ticker": "BMID", "shared": 1, "differing": 1}
    assert [r["joins_none"] for r in ti.refusals("prices", renames, [disagrees], {})] == [["BMID"]]
    piece = _piece(edge, "sep", [("1000", "BMID")])
    assert _piece_examples(piece, "refused_rename") == [("BMID", 1, ["1000"])]
    assert _piece_examples(piece, "one_owner") == [("BACK", 2, ["1000"]), ("QA", 1, ["1401"]), ("WA", 1, ["1800"])]


def test_a_refused_renames_old_name_row_that_is_another_securitys_goes_to_it(edge):
    """1400 left QA on 2005-03-01. Refused or not, QA's 2003 row is 1401's: 1400's first price is in 2004."""
    piece = _piece(edge, "sep", [("1400", "QA")])
    assert ("QA", 1, ["1401"]) in _piece_examples(piece, "one_owner")
    assert piece["rows_refused_rename"] == 0


def test_a_logged_move_two_holders_could_have_made_proves_neither(edge):
    """The backup row was moved on the day both 1701 and 1702 are taken to have had MV from: it names neither.

    A rename gives a name to one security, so two can only share the day they took a name where
    that day is the unknown start.
    """
    piece = _piece(edge, "sep")
    assert piece["rows_proven_backup"] == 0
    assert [(e["ticker"], e["could_own"]) for e in piece["examples_two_could_own"]] == [("MV", ["1701", "1702"])]


@pytest.mark.parametrize("pieces", [1, 2])
def test_only_a_row_of_the_same_key_and_the_same_security_sends_an_old_name_to_the_backup(edge, pieces):
    """KA and KB share a key: KA's row goes to the backup, though of two pieces KA is read in the first and KB in the second.

    VA and VB differ in dimension. QA's price is 1401's, and QB's of that day is under a later name of 1400, which also
    held QA. WB's price is dated more than 92 days after 1800 gave WB up, so it is not WA's.
    """
    tables = ti.report(ti.read_only(edge), TODAY, ("sep", "sf1"), pieces=pieces, examples=20)["tables"]
    assert (tables["sf1"]["backed_up"], tables["sf1"]["tickers_backed_up"]) == (1, 1)
    assert (tables["sep"]["backed_up"], tables["sep"]["tickers_backed_up"]) == (0, 0)
    assert [(e["ticker"], e["first_date"]) for e in tables["sep"]["outcomes"]["no_owner"]["examples"]] == [("QB", "2003-06-30")]
    assert [(e["ticker"], e["first_date"]) for e in tables["sep"]["outcomes"]["no_current_holder"]["examples"]] == [
        ("WB", "2013-01-02"),
    ]


def test_the_two_year_start_counts_owned_rows_before_the_first_price_day_only(edge):
    """MRG's row before 2010-01-04 and RA's before 2010-06-01 count; MRG's row on the day does not."""
    assert _piece(edge, "sf1")["in_start_margin"] == 2
    # RA's row under a refused rename gets a placeholder name: nobody owns it, so it is not counted.
    refused = _piece(edge, "sf1", [("1600", "RA")])
    assert _piece_examples(refused, "refused_rename") == [("RA", 1, ["1600"])]
    assert refused["in_start_margin"] == 1


@pytest.mark.parametrize("pieces", [1, 2])
def test_a_refusal_keeps_the_names_before_it_apart_too_whatever_the_pieces(edge, pieces):
    """HB and HC disagree on the one quarter they share, so HB's rows join nothing, nor HA's before them.

    RA to RB and KB to KC share no period, which refuses nothing.
    """
    found = ti.report(ti.read_only(edge), TODAY, ("sep", "sf1", "daily"), pieces=pieces, examples=20)
    assert (found["complete"], found["incomplete"]) == (True, [])
    assert found["refused_renames"]["sep"]["all"] == []
    assert _refused(found, "sf1") == _refused(found, "daily") == [("HB", "values_disagree", 1, 1, ["HA", "HB"])]
    sf1 = found["tables"]["sf1"]
    assert _counts(sf1) == {"one_owner": (8, 7), "refused_rename": (3, 2)}
    assert [(e["ticker"], e["rows"]) for e in sf1["outcomes"]["refused_rename"]["examples"]] == [("HB", 2), ("HA", 1)]
    assert _counts(found["tables"]["daily"]) == {"one_owner": (1, 1)}


def test_the_report_says_which_counts_a_missing_price_table_changes(edge):
    """There is no sfp here."""
    sf1 = ti.report(ti.read_only(edge), TODAY, ("sf1",), pieces=1)["tables"]["sf1"]
    assert sf1["not_applied"] == [
        {
            "rule": "Rule 4: a delisted security's life ends with the prices that carry on after its last price in TICKERS.",
            "effect": (
                "Not applied to prices in sfp, which this database lacks: no_owner and no_current_holder may be too high, "
                "and one_owner and two_could_own too low; the report can't say by how many rows."
            ),
        },
        {
            "rule": "Rule 4: a security's prices prove its fundamentals rows of the ten days around them.",
            "effect": (
                "Not applied to prices in sfp, which this database lacks: a row they would prove or stop from being "
                "proven is counted by the other price table alone."
            ),
        },
        {
            "rule": (
                "Rule 4: a delisted security's later rows stop being its own where prices no known security explains "
                "appear under the name."
            ),
            "effect": (
                "Not applied to prices in sfp, which this database lacks: one_owner and two_could_own may be too high, "
                "and no_owner and no_current_holder too low; the report can't say by how many rows."
            ),
        },
    ]


class _RoomFor:
    """A client whose server has memory for a query that names at most ``most`` renames: a real limit, refused by ClickHouse."""

    def __init__(self, client, most):
        self.client, self.most, self.named = client, most, []

    def set_client_setting(self, name, value):
        self.client.set_client_setting(name, value)

    def query(self, sql, parameters=None, settings=None):
        named = len((parameters or {}).get("fact_o", ()))
        self.named.append(named)
        if named > self.most:
            settings = {**(settings or {}), "max_memory_usage": 1}
        return self.client.query(sql, parameters=parameters, settings=settings)


def test_a_count_of_unexplained_rows_split_to_fit_in_memory_finds_the_same(prove):
    client = _RoomFor(prove, 1)
    found = ti.report(ti.read_only(client), TODAY, ("sf1",), pieces=1)
    assert found["incomplete"] == []
    assert _refused(found, "sf1") == [
        *BARE_REFUSED, ("FO", "values_disagree", 1, 1, ["FO"]), ("UO", "old_rows_unexplained", 0, 0, ["UO"]),
    ]
    assert max(client.named) > 1 and 1 in client.named


# A third world: renames filed under a later ticker than the one they gave. ACTIONS files a company's
# renames under its latest ticker, and the ``tickerchangeto`` row says which name was taken that day.
FILED_LISTED = [
    ("SEP", "10", "SP", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "20", "C1", "Y", "1996-01-02", "1998-11-11", "1996-03-31"),
    ("SEP", "21", "C", "N", "1996-01-02", "2026-11-30", "1996-03-31"),
    ("SEP", "30", "PT", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "31", "YY", "N", "2005-01-03", "2026-11-30", "2005-03-31"),
    ("SEP", "40", "HQ1", "Y", "1999-01-04", "2006-06-30", "1999-03-31"),
    ("SEP", "41", "HQ", "N", "2010-01-04", "2026-11-30", "2010-03-31"),
    ("SEP", "50", "MN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "60", "DN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "70", "SB", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "71", "SA", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "80", "SK", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "81", "PA", "N", "2018-01-02", "2026-11-30", "2018-03-31"),
    ("SEP", "90", "EN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "91", "EN1", "Y", "2000-01-03", "2005-12-30", "2000-03-31"),
]
# date, the ticker both rows are filed under, old name, name taken
FILED_RENAMED = [
    ("2013-05-17", "SP", "MH", "MF"), ("2016-04-28", "SP", "MF", "SP"),
    # 21 took CI on the day 20 gave C up, then C.
    ("1998-11-12", "C1", "C", "C1"), ("1998-11-12", "C", "TV", "CI"), ("1998-12-04", "C", "CI", "C"),
    # 30 gave PT up, 31 held it for three years, and 30 took it back.
    ("2010-01-04", "PT", "PT", "PN"), ("2015-01-02", "PT", "PN", "PT"),
    ("2011-01-03", "YY", "ZZ", "PT"), ("2014-01-03", "YY", "PT", "YY"),
    # The delisted 40 took HQ, the bare name of its key. 41 holds HQ today.
    ("2001-03-01", "HQ1", "QO", "QP"), ("2004-03-01", "HQ1", "QP", "HQ"),
    # Two companies change names on one day.
    ("2012-06-01", "SB", "SA", "SB"), ("2012-06-01", "SA", "SB", "SA"),
    # The first three stayed filed under PK when 80 became SK. PA is 81's today.
    ("2019-12-06", "PK", "CB", "VC"), ("2022-02-17", "PK", "VC", "PA"), ("2025-08-07", "PK", "PA", "PK"),
    ("2026-10-06", "SK", "PK", "SK"),
    ("2023-12-15", "PA", "VI", "BN"), ("2026-08-07", "PA", "BN", "PA"),
    ("2010-03-01", "EN", "EP", "EM"), ("2013-03-01", "EN", "EM", "EN"),
    ("2004-03-01", "NK1", "NO", "NK"),
    # Not yet a rename: the day after TODAY.
    ("2026-12-02", "FU", "SP", "FU"),
]
FILED_SF1 = [
    ("MH", "2012-02-01"), ("MF", "2015-02-02"), ("SP", "2014-06-30"),
    ("CI", "1998-11-20"), ("C", "1999-02-12"), ("C", "1999-02-15"),
    ("EN", "2009-02-02"), ("EN", "2009-05-01"),
]


@pytest.fixture(scope="module")
def filed(port):
    statements = [raw_table_ddl(t) for t in ("tickers", "actions", "sf1")]
    statements += [s + ";\n" for s in split_sql_statements((OPERATIONS / "fundamentals_renames.sql").read_text())]
    statements += [fr.backup_ddl(t) + ";\n" for t in fr.COVERED_TABLES if t.name == "sf1"]
    statements += [
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate, firstquarter) "
        f"VALUES {_values(FILED_LISTED)}",
        _renames_insert(FILED_RENAMED),
        # MO to MN has no row that says what was taken, and DO's date and ticker have two that differ.
        "INSERT INTO actions (date, ticker, contraticker, action) VALUES "
        "('2012-03-01', 'MN', 'MO', 'tickerchangefrom'), ('2012-03-01', 'DN', 'DO', 'tickerchangefrom'), "
        "('2012-03-01', 'DN', 'DN', 'tickerchangeto'), ('2012-03-01', 'DN', 'DX', 'tickerchangeto')",
        "INSERT INTO sf1 (ticker, date, dimension, reportperiod, calendardate, lastupdated) VALUES "
        + ", ".join(f"('{t}', '{d}', 'ARQ', '{d}', '{d}', '{LOADED}')" for t, d in FILED_SF1),
        "INSERT INTO sf1_rename_backup (ticker, date, dimension, reportperiod, calendardate, new_ticker, rename_date, reason) "
        "VALUES ('EP', '2009-02-02', 'ARQ', '2009-02-02', '2009-02-02', 'EN', '2010-03-01', 'moved')",
        "INSERT INTO fundamentals_rename_log (source_table, rename_date, old_ticker, new_ticker) VALUES "
        "('sf1', '2010-03-01', 'EP', 'EN')",
    ]
    with _world(port, statements) as client:
        yield client


@pytest.mark.parametrize("permatickers, expected", [
    pytest.param(["10"], [
        ("10", "MF", "2013-05-17", "2016-04-28", "rename"), ("10", "MH", None, "2013-05-17", "rename"),
        ("10", "SP", "2016-04-28", None, "rename+tickers"),
    ], id="a name between the first and the latest"),
    pytest.param(["20", "21"], [
        ("20", "C", None, "1998-11-12", "numbered_key+rename"), ("21", "C", "1998-12-04", None, "rename+tickers"),
        ("20", "C1", "1998-11-12", None, "rename+tickers"), ("21", "CI", "1998-11-12", "1998-12-04", "rename"),
        ("21", "TV", None, "1998-11-12", "rename"),
    ], id="a name taken weeks after another company gave it up"),
    pytest.param(["30", "31"], [
        ("30", "PN", "2010-01-04", "2015-01-02", "rename"), ("30", "PT", None, "2010-01-04", "rename"),
        ("31", "PT", "2011-01-03", "2014-01-03", "rename"), ("30", "PT", "2015-01-02", None, "rename+tickers"),
        ("31", "YY", "2014-01-03", None, "rename+tickers"), ("31", "ZZ", None, "2011-01-03", "rename"),
    ], id="a name taken back after another company held it"),
    pytest.param(["40", "41"], [
        ("40", "HQ", None, "2006-07-01", "numbered_key"), ("41", "HQ", None, None, "tickers"),
        ("40", "HQ1", "2004-03-01", None, "rename+tickers"), ("40", "QO", None, "2001-03-01", "rename"),
        ("40", "QP", "2001-03-01", "2004-03-01", "rename"),
    ], id="the bare name of a delisted company's numbered key"),
    pytest.param(["70", "71"], [
        ("70", "SA", None, "2012-06-01", "rename"), ("71", "SA", "2012-06-01", None, "rename+tickers"),
        ("71", "SB", None, "2012-06-01", "rename"), ("70", "SB", "2012-06-01", None, "rename+tickers"),
    ], id="two companies swap names on one day"),
    pytest.param(["80", "81"], [
        ("81", "BN", "2023-12-15", "2026-08-07", "rename"), ("80", "CB", None, "2019-12-06", "rename"),
        ("80", "PA", "2022-02-17", "2025-08-07", "rename"), ("81", "PA", "2026-08-07", None, "rename+tickers"),
        ("80", "PK", "2025-08-07", "2026-10-06", "rename"), ("80", "SK", "2026-10-06", None, "rename+tickers"),
        ("80", "VC", "2019-12-06", "2022-02-17", "rename"), ("81", "VI", None, "2023-12-15", "rename"),
    ], id="renames left filed under a ticker the company has since given up"),
    # What the rename to MN or DN gave is not known: somebody held MO and DO, and may have taken MN, DN or DX.
    pytest.param(["50", "60", ""], [
        ("", "DN", "2012-03-01", None, "rename"), ("60", "DN", None, None, "tickers"),
        ("", "DO", None, "2012-03-01", "rename"), ("", "DX", "2012-03-01", None, "rename"),
        ("", "MN", "2012-03-01", None, "rename"), ("50", "MN", None, None, "tickers"),
        ("", "MO", None, "2012-03-01", "rename"),
        # NK1 is on no list: its company held NK too.
        ("", "NK", "2004-03-01", None, "rename"), ("", "NK1", "2004-03-01", None, "rename"),
        ("", "NO", None, "2004-03-01", "rename"),
    ], id="no name taken, or two, or a company on no list"),
])
def test_a_rename_gives_the_name_taken_that_day_not_the_ticker_it_is_filed_under(filed, permatickers, expected):
    assert [row for row in _rows(filed, ti.identity_sql()) if row[0] in permatickers] == expected


def test_rows_under_a_middle_name_and_todays_have_the_one_owner(filed):
    """C to 1999-02-12, 92 days after 20 gave it up, may be 20's or 21's. EN before 2013 may be 90's or 91's:
    only the logged move, by a rename that gave 90 another name than EN, proves one of the two rows."""
    piece = _piece(filed, "sf1")
    assert sorted(_piece_examples(piece, "one_owner")) == [
        ("C", 1, ["21"]), ("CI", 1, ["21"]), ("MF", 1, ["10"]), ("MH", 1, ["10"]), ("SP", 1, ["10"]),
    ]
    assert _piece_examples(piece, "proven_backup") == [("EN", 1, ["90"])]
    assert [(e["ticker"], e["rows"], e["could_own"]) for e in piece["examples_two_could_own"]] == [
        ("C", 1, ["20", "21"]), ("EN", 1, ["90", "91"]),
    ]
    assert piece["rows"] == 8


# A fourth world: how a delisted security's life ends. Each name was a delisted company's, whose key is
# the name with a 1 added, and is a listed company's today unless said.
# table, permaticker, ticker, isdelisted, firstpricedate, lastpricedate, firstquarter, lastquarter
ENDED_LISTED = [
    # No last price. NL's last quarter is before NL changed hands, TK's is after, NQ has none.
    ("SEP", "1", "NL1", "Y", "2000-01-03", "", "2000-03-31", "2005-06-30"),
    ("SEP", "2", "NL", "N", "2010-01-04", "2026-11-30", "2010-03-31", "2026-09-30"),
    ("SEP", "3", "TK1", "Y", "2000-01-03", "", "2000-03-31", "2012-06-30"),
    ("SEP", "4", "TK", "N", "2010-01-04", "2026-11-30", "2010-03-31", "2026-09-30"),
    ("SEP", "5", "NQ1", "Y", "2000-01-03", "", "2000-03-31", ""),
    ("SEP", "6", "NQ", "N", "2010-01-04", "2026-11-30", "2010-03-31", "2026-09-30"),
    # Last prices known. EX, PS, PF and PU have later prices; PF's are in sfp and PU's under a placeholder.
    ("SEP", "7", "EX1", "Y", "2000-01-03", "2005-12-30", "2000-03-31", "2005-09-30"),
    ("SEP", "8", "EX", "N", "2010-01-04", "2026-11-30", "2010-03-31", "2026-09-30"),
    ("SEP", "9", "PS1", "Y", "2000-01-03", "2005-12-30", "2000-03-31", "2005-09-30"),
    ("SEP", "10", "PF1", "Y", "2000-01-03", "2005-12-30", "2000-03-31", "2005-09-30"),
    ("SEP", "11", "PU1", "Y", "2000-01-03", "2005-12-30", "2000-03-31", "2005-09-30"),
]
ENDED_SEP = [
    ("NL", "2007-01-03"), ("NL", "2010-01-03"), ("NL", "2010-01-04"),
    ("TK", "2009-01-05"), ("TK", "2013-01-02"), ("NQ", "2009-01-05"), ("NQ", "2013-01-02"),
    ("EX", "2005-12-30"), ("EX", "2010-01-04"), ("EX", "2012-01-03"),
    ("PS", "2005-12-30"), ("PS", "2008-06-02"), ("PS", "2008-06-03"), ("UNKNOWN:SEP:PU:2008-06-02", "2008-06-02"),
]
ENDED_SFP = [("PF", "2008-06-02")]
# Prices after a last price in TICKERS of 2005-12-30, and whether they carry on (rule 4, Life).
CARRY_LISTED = [
    ("SEP", str(p), ticker, "Y", "2000-01-03", "2005-12-30", "2000-03-31", "2005-09-30") for p, ticker in (
        (20, "CO1"), (21, "CF"), (22, "GV1"), (23, "EA"), (24, "GY"), (25, "PH"), (26, "GA"), (27, "TB"),
        (28, "ND"), (29, "BL"), (30, "NX1"), (32, "UH1"), (33, "PA"),
        (34, "TA1"), (36, "SJ"), (37, "SP"), (38, "TL"), (39, "TF"), (40, "QN"),
    )
] + [
    ("SEP", "31", "NX", "N", "2006-01-13", "2026-11-30", "2006-03-31", "2026-09-30"),
    ("SEP", "35", "TA", "N", "2007-06-01", "2026-11-30", "2007-06-30", "2026-09-30"),
]
# 22 gave GV up on its last price day. 27 gave TB up and took it back. Nobody can say who took UH in 2006.
# 38 and 39 took TL and TF back only after their last price. 40 first took QN
# then, and never gave it up. 35 took TA on 2006-01-05, long before its first price.
CARRY_RENAMED = [
    ("2005-12-30", "GV1", "GV"), ("2003-03-03", "TM", "TB"), ("2004-05-03", "TB", "TM"), ("2006-01-10", "UH", "UOLD"),
    ("2006-01-05", "TA", "TOLD"), ("2003-03-03", "TLM", "TL"), ("2006-01-04", "TL", "TLM"),
    ("2003-03-03", "TFM", "TF"), ("2006-01-03", "TF", "TFM"),
    ("2006-01-04", "QN", "QO"),
]
# ticker, date, close, closeunadj
CARRY_SEP = [
    # Four, nine and ten days apart, then eleven.
    ("CO", "2005-12-30", 5, 5), ("CO", "2006-01-03", 4, 4), ("CO", "2006-01-12", 4, 4), ("CO", "2006-01-22", 4, 4),
    ("CO", "2006-02-02", 4, 4),
    ("GV", "2005-12-30", 5, 5), ("GV", "2006-01-03", 5, 5),
    ("EA", "2005-12-30", 209.7, 209.7), ("EA", "2006-01-03", 2.9, 2.9),
    # A split: close moves twelve times and closeunadj exactly ten.
    ("GY", "2005-12-30", 1, 10), ("GY", "2006-01-03", 12, 1),
    ("PH", "2005-12-30", 5, 5), ("PH", "2006-01-03", 5, 5), ("PH", "2006-01-05", 5, 5),
    ("UNKNOWN:SEP:PH:2006-01-04", "2006-01-04", 5, 5),
    # The placeholder's row comes after the run.
    ("PA", "2005-12-30", 5, 5), ("PA", "2006-01-03", 5, 5), ("UNKNOWN:SEP:PA:2006-01-04", "2006-01-04", 5, 5),
    ("GA", "2005-12-30", 5, 5), ("GA", "2006-01-10", 5, 5),
    ("TB", "2005-12-30", 5, 5), ("TB", "2006-01-03", 5, 5),
    ("ND", "2005-12-29", 5, 5), ("ND", "2006-01-03", 5, 5),
    ("BL", "2005-12-30", 0, 0), ("BL", "2006-01-03", 5, 5),
    # 31's first price is ten days after the last of these.
    ("NX", "2005-12-30", 5, 5), ("NX", "2006-01-03", 5, 5),
    ("UH", "2005-12-30", 5, 5), ("UH", "2006-01-03", 5, 5),
    ("TA", "2005-12-30", 5, 5), ("TA", "2006-01-04", 5, 5), ("TA", "2006-01-05", 5, 5), ("TA", "2006-01-12", 5, 5),
    ("TL", "2005-12-30", 5, 5), ("TL", "2006-01-03", 5, 5), ("TL", "2006-01-04", 5, 5),
    ("TF", "2005-12-30", 5, 5), ("TF", "2006-01-03", 5, 5),
    ("QN", "2005-12-30", 5, 5), ("QN", "2006-01-03", 5, 5),
    # Each of these two would carry on by one table alone.
    ("SJ", "2005-12-30", 200, 200), ("SJ", "2006-01-03", 3, 3),
    ("SP", "2005-12-30", 5, 5), ("SP", "2006-01-03", 5, 5), ("SP", "2006-01-05", 5, 5),
]
CARRY_SFP = [
    ("CF", "2005-12-30", 5, 5), ("CF", "2006-01-03", 5, 5), ("SJ", "2005-12-30", 5, 5), ("SJ", "2006-01-04", 5, 5),
    ("UNKNOWN:SFP:SP:2006-01-04", "2006-01-04", 5, 5),
]
CARRY_DAILY = [("CO", "2006-01-22"), ("CO", "2006-01-23"), ("CF", "2006-01-03"), ("EA", "2006-01-03")]
ENDED_SF1 = [
    ("CO", "2006-02-01"), ("CO", "2006-02-02"), ("CF", "2006-04-05"), ("CF", "2007-06-29"), ("EA", "2006-01-02"), ("EA", "2006-01-03"),
    ("NL", "2007-01-03"), ("NL", "2010-04-06"), ("NL", "2010-04-07"),
    ("TK", "2013-01-02"), ("NQ", "2013-01-02"),
    ("EX", "2009-01-05"), ("EX", "2010-04-06"), ("EX", "2010-04-07"),
    *((name, day) for name in ("PS", "PF", "PU") for day in ("2008-06-01", "2008-06-02")),
]


def ended_statements() -> list[str]:
    statements = [raw_table_ddl(t) for t in ("tickers", "actions", "sep", "sfp", "sf1", "daily")]
    statements += [
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate, firstquarter, "
        f"lastquarter) VALUES {_values(ENDED_LISTED + CARRY_LISTED)}",
        _renames_insert(CARRY_RENAMED),
        f"INSERT INTO sep (ticker, date, close, closeunadj) VALUES {_values(CARRY_SEP)}",
        f"INSERT INTO sfp (ticker, date, close, closeunadj) VALUES {_values(CARRY_SFP)}",
        f"INSERT INTO daily (ticker, date) VALUES {_values(CARRY_DAILY)}",
        f"INSERT INTO sep (ticker, date) VALUES {_values(ENDED_SEP)}",
        f"INSERT INTO sfp (ticker, date) VALUES {_values(ENDED_SFP)}",
        "INSERT INTO sf1 (ticker, date, dimension, reportperiod, calendardate) VALUES "
        + ", ".join(f"('{t}', '{d}', 'ARQ', '{d}', '{d}')" for t, d in ENDED_SF1),
    ]
    return statements


@pytest.fixture(scope="module")
def ended(port):
    with _world(port, ended_statements()) as client:
        yield client


@pytest.fixture(scope="module")
def carried(ended):
    """The carry-ons of this world: (security, name, last price in TICKERS, last day, prices)."""
    return _rows(ti.read_only(ended), ti.carried_on_sql(ti.PRICE_TABLES))


@pytest.fixture(scope="module")
def ended_could(ended):
    """For each name and table, its rows as (outcome, first day, last day, who could own them), by day."""
    found = {}
    for table in ("sep", "sfp", "sf1", "daily"):
        piece = _piece(ended, table)
        for outcome in ti.OUTCOMES:
            for e in piece[f"examples_{outcome}"]:
                found.setdefault((e["ticker"], table), []).append((outcome, e["first_date"], e["last_date"], e["could_own"]))
    return {name: sorted(rows, key=lambda row: row[1]) for name, rows in found.items()}

def test_rows_long_after_a_delisted_owners_last_price_are_counted(ended, carried):
    """The three rows of 2008-06-01 (9, 10 and 11), CF's of 2007 (21), and NL's of 2007 (1, which has no last price).

    CF's prices carry on to 2006-01-03, so its row 92 days after that day isn't counted, though it would be from
    TICKERS' last price. 8 owns EX's of 2010-04-07 and 2 NL's: both are listed.
    """
    assert _piece(ended, "sf1")["after_last_price"] == 5
    # Prices end with a delisted security's life, so none is counted there, nor in the tables that follow prices.
    assert [_piece(ended, name)["after_last_price"] for name in ("sep", "sfp", "daily")] == [0, 0, 0]
    found = ti.report(ti.read_only(ended), TODAY, ("sf1", "sep"), pieces=2, rename_checks=False)
    assert (found["tables"]["sf1"]["after_last_price"], found["tables"]["sep"]["after_last_price"]) == (5, 0)
    assert [line for line in ti.as_text(found, 0).splitlines() if "delisted owner's last price" in line] == [
        "  Owned rows more than 92 days after a delisted owner's last price, or with no last price: 5. A later holder that "
        "TICKERS and ACTIONS don't name can't be seen there."
    ]


SCHEMA = Path(ti.__file__).parent / "sql" / "schema" / "012-schema-ticker_identity.sql"


@pytest.fixture
def stored(port):
    """The world above with an empty ``ticker_identity``, for one test to write in."""
    with _world(port, [*ended_statements(), SCHEMA.read_text()]) as client:
        yield client


def _stored(client, *tickers):
    """The stored rows, or these names': (permaticker, ticker, held_from, held_to, evidence, window_fetched)."""
    rows = client.query(
        "SELECT permaticker, ticker, held_from, held_to, evidence, window_fetched FROM ticker_identity "
        "ORDER BY ticker, permaticker, held_to"
    ).result_rows
    rows = [tuple(None if v is None else str(v) for v in row) for row in rows]
    return [row for row in rows if row[1] in tickers] if tickers else rows


def test_the_table_has_each_name_to_the_last_day_it_was_held(stored):
    built = ti.build_table(stored, TODAY, {})
    assert built == {"rows": 59, "securities": 32, "windows_fetched": 0, "carried_on": 7, "not_kept": {}}
    assert _stored(stored, "EX", "EX1", "CO", "GV", "GV1", "NL", "QN", "QO", "TB", "TM", "TFM", "UH") == [
        # The end of the carry-on, not TICKERS' last price.
        ("20", "CO", None, "2006-01-22", "numbered_key", None),
        ("7", "EX", None, "2005-12-30", "numbered_key", None),
        ("8", "EX", None, None, "tickers", None),
        ("7", "EX1", None, "2005-12-30", "tickers", None),
        # The day before the rename, and by the key its last price.
        ("22", "GV", None, "2005-12-29", "rename", None),
        ("22", "GV", None, "2005-12-30", "numbered_key", None),
        ("22", "GV1", "2005-12-30", "2005-12-30", "rename+tickers", None),
        # TICKERS has no last price for 1.
        ("1", "NL", None, None, "numbered_key", None),
        ("2", "NL", None, None, "tickers", None),
        # 40 took QN the day after its prices ended: its last day there is not known.
        ("40", "QN", "2006-01-04", None, "rename+tickers", None),
        ("40", "QO", None, "2006-01-03", "rename", None),
        # Held twice.
        ("27", "TB", None, "2003-03-02", "rename", None),
        ("27", "TB", "2004-05-03", "2006-01-03", "rename+tickers", None),
        # Given up on 2006-01-03, the last day of its prices.
        ("39", "TFM", "2003-03-03", "2006-01-02", "rename", None),
        ("27", "TM", "2003-03-03", "2004-05-02", "rename", None),
        # ACTIONS shows a holder that no list identifies.
        ("", "UH", "2006-01-10", None, "rename", None),
        ("32", "UH", None, "2005-12-30", "numbered_key", None),
    ]


def test_spans_of_one_holding_are_one_row(stored):
    """HE was 50's by a rename until it was delisted, and by its numbered key: one holding, on both."""
    stored.command(
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate) "
        "VALUES ('SEP', '50', 'HE1', 'Y', '2000-01-03', '2008-06-30')"
    )
    stored.command(_renames_insert([("2004-02-02", "HE", "HD"), ("2008-07-15", "HE1", "HE")]))
    ti.build_table(stored, TODAY, {})
    assert _stored(stored, "HD", "HE", "HE1") == [
        ("50", "HD", None, "2004-02-01", "rename", None),
        ("50", "HE", "2004-02-02", "2008-06-30", "numbered_key+rename", None),
        # Its key dates from after its last price.
        ("50", "HE1", "2008-07-15", None, "rename+tickers", None),
    ]


def test_a_stored_placeholder_has_a_row_with_its_dates(stored):
    name = "UNKNOWN:SFP:SP:2006-01-04"
    stored.command(f"INSERT INTO sfp (ticker, date) VALUES ('{name}', '2006-01-09')")
    ti.build_table(stored, TODAY, {})
    assert _stored(stored, name, "UNKNOWN:SEP:PU:2008-06-02") == [
        ("UNKNOWN:SEP:PU:2008-06-02", "UNKNOWN:SEP:PU:2008-06-02", "2008-06-02", "2008-06-02", "unidentified", None),
        (name, name, "2006-01-04", "2006-01-09", "unidentified", None),
    ]


def _contents(client):
    """Every table of the database but ``ticker_identity``, with its rows and what they add up to."""
    names = [row[0] for row in client.query("SELECT name FROM system.tables WHERE database = currentDatabase()").result_rows]
    return {
        name: client.query(f"SELECT count(), sum(cityHash64(*)) FROM {name}").result_rows[0]
        for name in names if name != "ticker_identity"
    }


def test_a_second_build_changes_nothing_and_neither_writes_another_table(stored):
    before = _contents(stored)
    ti.build_table(stored, TODAY, {"TA": "2026-11-30"})
    first = _stored(stored)
    assert [row[:2] for row in first if row[5]] == [("35", "TA")]
    ti.build_table(stored, TODAY, {})
    assert _stored(stored) == first
    assert _contents(stored) == before
    comment = "SELECT comment FROM system.tables WHERE database = currentDatabase() AND name = 'ticker_identity'"
    assert stored.query(comment).result_rows == [(
        "Which security held each ticker, and when: one row per permaticker, ticker and span (ADR 0142 rule 2). "
        "It says who held a name, not who owns a stored row: a reader also applies rule 4 (Life, from the first price "
        "in TICKERS) and counts each security once.",
    )]


def test_a_fetched_day_stays_with_the_security_it_was_fetched_for(stored):
    """35 held TA when it was fetched. 60 takes the name later, and has the next fetch."""
    ti.build_table(stored, TODAY, {"TA": "2026-11-10"})
    stored.command("ALTER TABLE tickers DELETE WHERE ticker = 'TA' SETTINGS mutations_sync = 1")
    stored.command(
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate) VALUES "
        "('SEP', '35', 'TAN', 'N', '2007-06-01', '2026-11-30'), ('SEP', '60', 'TA', 'N', '2015-01-02', '2026-11-30')"
    )
    stored.command(_renames_insert([("2026-11-16", "TAN", "TA"), ("2026-11-20", "TA", "TAO")]))
    ti.build_table(stored, TODAY, {})
    expected = [
        ("34", "TA", None, "2005-12-30", "numbered_key", None),
        ("35", "TA", "2006-01-05", "2026-11-15", "rename", "2026-11-10"),
        ("60", "TA", "2026-11-20", None, "rename+tickers", None),
    ]
    assert _stored(stored, "TA") == expected
    ti.build_table(stored, TODAY, {"TA": "2026-11-21"})
    assert _stored(stored, "TA") == [*expected[:2], (*expected[2][:5], "2026-11-21")]
    # Fetched again: the last day.
    ti.build_table(stored, TODAY, {"TA": "2026-11-25"})
    assert _stored(stored, "TA") == [*expected[:2], (*expected[2][:5], "2026-11-25")]


def test_a_fetched_day_stays_when_nothing_dates_the_next_holder(stored):
    """No rename says when 60 took TA, so by the dates alone it could have held it on the day of the fetch."""
    ti.build_table(stored, TODAY, {"TA": "2026-11-10"})
    stored.command("ALTER TABLE tickers DELETE WHERE ticker = 'TA' SETTINGS mutations_sync = 1")
    stored.command(
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate) VALUES "
        "('SEP', '35', 'TAN', 'N', '2007-06-01', '2026-11-30'), ('SEP', '60', 'TA', 'N', '2015-01-02', '2026-11-30')"
    )
    stored.command(_renames_insert([("2026-11-16", "TAN", "TA")]))
    ti.build_table(stored, TODAY, {})
    assert _stored(stored, "TA") == [
        ("34", "TA", None, "2005-12-30", "numbered_key", None),
        ("35", "TA", "2006-01-05", "2026-11-15", "rename", "2026-11-10"),
        ("60", "TA", None, None, "tickers", None),
    ]


def _windows(client, ticker):
    """The holders of a name with the day each has: (permaticker, held_from, window_fetched)."""
    return [(p, first, day) for p, _, first, _, _, day in _stored(client, ticker)]


def test_a_fetch_no_rename_dates_goes_to_the_security_on_the_ticker_list_only(stored):
    """Nothing dates either holder of NL: 2 is listed under it, and a delisted one held it by its numbered key."""
    ti.build_table(stored, TODAY, {"NL": "2026-11-10"})
    assert _windows(stored, "NL") == [("1", None, None), ("2", None, "2026-11-10")]
    # The order of the numbers doesn't matter.
    stored.command("ALTER TABLE tickers DELETE WHERE permaticker = '1' SETTINGS mutations_sync = 1")
    stored.command(
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate) VALUES ('SEP', '9', 'NL1', 'Y', '2000-01-03')"
    )
    stored.command("TRUNCATE TABLE ticker_identity")
    ti.build_table(stored, TODAY, {"NL": "2026-11-10"})
    assert _windows(stored, "NL") == [("2", None, "2026-11-10"), ("9", None, None)]


def test_a_stored_day_stays_even_where_another_security_fits_it_better(stored):
    ti.build_table(stored, TODAY, {})
    stored.command(
        "ALTER TABLE ticker_identity UPDATE window_fetched = '2026-11-10' WHERE permaticker = '1' AND ticker = 'NL' "
        "SETTINGS mutations_sync = 1"
    )
    ti.build_table(stored, TODAY, {})
    assert _windows(stored, "NL") == [("1", None, "2026-11-10"), ("2", None, None)]


def test_a_fetch_goes_to_the_security_on_the_ticker_list_even_if_its_prices_ended_before_it(stored):
    """2 was delisted just after its rename. No last day is known for 1 under the name, so by the dates it would fit better."""
    stored.command("ALTER TABLE tickers DELETE WHERE permaticker = '2' SETTINGS mutations_sync = 1")
    stored.command(
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate) VALUES "
        "('SEP', '2', 'NL', 'Y', '2010-01-04', '2026-11-05')"
    )
    ti.build_table(stored, TODAY, {"NL": "2026-11-10"})
    assert _windows(stored, "NL") == [("1", None, None), ("2", None, "2026-11-10")]


def test_a_stored_day_is_not_passed_to_another_security(stored):
    """The ticker list no longer names 2 under NL, so its day goes to nobody, not to 1."""
    ti.build_table(stored, TODAY, {"NL": "2026-11-10"})
    stored.command("ALTER TABLE tickers DELETE WHERE permaticker = '2' SETTINGS mutations_sync = 1")
    ti.build_table(stored, TODAY, {})
    assert _windows(stored, "NL") == [("1", None, None)]


def test_a_fetch_goes_to_the_holder_of_that_day_not_to_a_later_starting_one_whose_time_was_over(stored):
    """35 gave TA up on 2026-11-16. No rename dates 60's start, so by the starts alone 35 would have the fetch."""
    stored.command("ALTER TABLE tickers DELETE WHERE ticker = 'TA' SETTINGS mutations_sync = 1")
    stored.command(
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate) VALUES "
        "('SEP', '35', 'TAN', 'N', '2007-06-01', '2026-11-30'), ('SEP', '60', 'TA', 'N', '2015-01-02', '2026-11-30')"
    )
    stored.command(_renames_insert([("2026-11-16", "TAN", "TA")]))
    ti.build_table(stored, TODAY, {"TA": "2026-11-20"})
    assert _windows(stored, "TA") == [("34", None, None), ("35", "2006-01-05", None), ("60", None, "2026-11-20")]


def test_a_fetched_day_passes_to_the_security_the_ticker_list_names_later(stored):
    """No list knows who took UH in 2006 when it is fetched. Then TICKERS lists it as 77's."""
    ti.build_table(stored, TODAY, {"UH": "2026-11-10"})
    assert _windows(stored, "UH") == [("", "2006-01-10", "2026-11-10"), ("32", None, None)]
    stored.command(
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate) VALUES "
        "('SEP', '77', 'UH', 'N', '2006-01-10', '2026-11-30')"
    )
    for _ in range(2):
        assert ti.build_table(stored, TODAY, {})["not_kept"] == {}
        assert _windows(stored, "UH") == [("32", None, None), ("77", "2006-01-10", "2026-11-10")]


def test_a_fetch_whose_name_has_no_row_is_handed_back(stored):
    """ZZZ was never held, and TA's rows go when neither list names it any more."""
    assert ti.build_table(stored, TODAY, {"TA": "2026-11-10", "ZZZ": "2026-11-11"})["not_kept"] == {"ZZZ": "2026-11-11"}
    stored.command("ALTER TABLE tickers DELETE WHERE ticker IN ('TA', 'TA1') SETTINGS mutations_sync = 1")
    stored.command("ALTER TABLE actions DELETE WHERE ticker = 'TA' SETTINGS mutations_sync = 1")
    assert ti.build_table(stored, TODAY, {"ZZZ": "2026-11-11"})["not_kept"] == {"TA": "2026-11-10", "ZZZ": "2026-11-11"}


@pytest.mark.parametrize("broken, why", [
    ("SELECT * FROM ({sql}) WHERE permaticker != '2'", "32 securities on the ticker list, 1 of them without a row, and 0 rows"),
    ("SELECT * FROM ({sql}) AS a ARRAY JOIN [1, 2] AS n", "0 of them without a row, and 59 rows repeat"),
    ("SELECT * FROM ({sql}) WHERE throwIf(ticker = 'EX')", "throwIf"),
])
def test_a_build_that_fails_leaves_the_rows_before_it(stored, monkeypatch, broken, why):
    ti.build_table(stored, TODAY, {"TA": "2026-11-10"})
    before = _stored(stored)
    table_sql = ti.table_sql
    columns = "permaticker, ticker, held_from, held_to, evidence, window_fetched"
    monkeypatch.setattr(ti, "table_sql", lambda prices: broken.replace("*", columns).format(sql=table_sql(prices)))
    with pytest.raises(Exception, match=why):
        ti.build_table(stored, TODAY, {"TA": "2026-11-21"})
    assert _stored(stored) == before
    # The next one starts over.
    monkeypatch.undo()
    ti.build_table(stored, TODAY, {})
    assert _stored(stored) == before


class _Settings:
    """The client, noting the statement and settings of every call."""

    def __init__(self, client):
        self.client, self.calls = client, []

    def __getattr__(self, name):
        def call(sql, *args, settings=None, **kwargs):
            self.calls.append((sql, settings or {}))
            return getattr(self.client, name)(sql, *args, settings=settings, **kwargs)
        return call


def test_the_server_stops_a_slow_query_of_the_build_and_the_load_goes_on(stored, monkeypatch, tmp_path, capsys):
    ti.build_table(stored, TODAY, {"TA": "2026-11-10"})
    before = _stored(stored)
    table_sql = ti.table_sql
    columns = "permaticker, ticker, held_from, held_to, evidence, window_fetched"
    # Minutes of work, were it left to finish.
    slow = "(SELECT sum(cityHash64(number)) FROM numbers(1000000000000)) != 1"
    monkeypatch.setattr(ti, "table_sql", lambda prices: f"SELECT {columns} FROM ({table_sql(prices)}) WHERE {slow}")
    monkeypatch.setattr(ti, "BUILD_QUERY_SECONDS", 2)
    monkeypatch.setattr(ti, "build_in_own_process", lambda mode, today, fetched: ti.build_table(stored, today, fetched))
    begun = time.monotonic()
    assert load.build_ticker_identity(SimpleNamespace(data_dir=tmp_path), TODAY) is False
    assert time.monotonic() - begun < 30
    printed = capsys.readouterr().out
    assert printed.startswith("TICKER IDENTITY FAILED: ") and "TIMEOUT_EXCEEDED" in printed
    assert _stored(stored) == before


def test_every_call_of_the_build_has_the_time_limit(stored):
    client = _Settings(stored)
    ti.build_table(client, TODAY, {})
    assert [sql.split()[0] for sql, _ in client.calls] == [
        "SELECT", "WITH", "DROP", "CREATE", "INSERT", "SELECT", "SELECT", "SELECT", "EXCHANGE", "DROP",
    ]
    assert {(s.get("max_execution_time"), s.get("timeout_overflow_mode")) for _, s in client.calls} == {(240, "throw")}


def test_the_build_runs_in_a_process_of_its_own(stored, port, monkeypatch, tmp_path):
    database = stored.query("SELECT currentDatabase()").result_rows[0][0]
    # Test mode looks up no stored credential, and refuses the production database.
    (tmp_path / "config-test.yaml").write_text(json.dumps({"database": {
        "host": "127.0.0.1", "http_port": port, "port": 9001, "user": "default", "password": "", "database": database,
    }}))
    monkeypatch.setenv("SIGMARAIL_HOME", str(tmp_path))
    # Only this process has the patch, so a build made here would fail.
    monkeypatch.setattr(ti, "table_sql", None)
    built = ti.build_in_own_process("test", TODAY, {"TA": "2026-11-10", "ZZZ": "2026-11-11"})
    assert built == {"rows": 59, "securities": 32, "windows_fetched": 1, "carried_on": 7, "not_kept": {"ZZZ": "2026-11-11"}}
    assert _windows(stored, "TA") == [("34", None, None), ("35", "2006-01-05", "2026-11-10")]
    # Its failure comes back too.
    stored.command("DROP TABLE ticker_identity SYNC")
    with pytest.raises(RuntimeError, match="ticker_identity does not exist: apply the schema first"):
        ti.build_in_own_process("test", TODAY, {})


def test_an_empty_ticker_list_does_not_empty_the_table(stored):
    ti.build_table(stored, TODAY, {})
    before = _stored(stored)
    stored.command("TRUNCATE TABLE tickers")
    with pytest.raises(RuntimeError, match="was not replaced: 0 securities on the ticker list"):
        ti.build_table(stored, TODAY, {})
    assert _stored(stored) == before


def test_the_build_does_not_create_the_table(port):
    with _world(port, ended_statements()) as client:
        with pytest.raises(RuntimeError, match="ticker_identity does not exist: apply the schema first"):
            ti.build_table(client, TODAY, {})
        assert not [name for name in _contents(client) if name.startswith("ticker_identity")]


def test_a_delisted_security_with_no_last_price_ends_when_another_takes_its_name(ended_could):
    """1's last quarter is 2005-06-30 and 2 took NL on 2010-01-04.

    1's prices end the day before, and its filings 92 days after (2010-04-06). NL's prices before that
    day don't end its life: they may be its own. 2's filings can start two years before its first price.
    """
    assert ended_could["NL", "sep"] == [
        ("one_owner", "2007-01-03", "2010-01-04", ["1", "2"]),
    ]
    assert ended_could["NL", "sf1"] == [
        ("one_owner", "2007-01-03", "2010-04-07", ["1", "2"]), ("two_could_own", "2010-04-06", "2010-04-06", ["1", "2"]),
    ]


@pytest.mark.parametrize("name, both", [
    pytest.param("TK", ["3", "4"], id="the name was taken before its last quarter"),
    pytest.param("NQ", ["5", "6"], id="TICKERS has no last quarter"),
])
def test_a_delisted_security_whose_end_is_unknown_could_own_every_later_row(ended_could, name, both):
    assert ended_could[name, "sep"] == [
        ("one_owner", "2009-01-05", "2009-01-05", both[:1]), ("two_could_own", "2013-01-02", "2013-01-02", both),
    ]
    assert ended_could[name, "sf1"] == [("two_could_own", "2013-01-02", "2013-01-02", both)]


@pytest.mark.parametrize("name, owner", [
    pytest.param("PS", "9", id="in sep"),
    pytest.param("PF", "10", id="in sfp"),
    pytest.param("PU", "11", id="moved to a placeholder"),
])
def test_a_delisted_securitys_filings_stop_being_its_own_at_prices_nobody_known_explains(ended_could, name, owner):
    """It was last priced on 2005-12-30, and prices no known security could own start on 2008-06-02."""
    assert ended_could[name, "sf1"] == [
        ("one_owner", "2008-06-01", "2008-06-01", [owner]), ("no_owner", "2008-06-02", "2008-06-02", []),
    ]


def test_prices_a_known_security_explains_leave_the_92_days(ended_could):
    """8's prices start the day it took EX (2010-01-04), so 7's filings under EX last to 2010-04-06."""
    assert ended_could["EX", "sf1"] == [
        ("two_could_own", "2009-01-05", "2010-04-06", ["7", "8"]), ("one_owner", "2010-04-07", "2010-04-07", ["8"]),
    ]


def test_prices_that_carry_straight_on_are_the_delisted_securitys_own(carried):
    """Each name left out breaks the rule in one way.

    GV: its security gave the name up. EA: 209.70 to 2.90. PH: a placeholder's row is among them. GA: eleven days
    after the last price. ND: no price on the last day. BL: that price is 0. NX: another security's first price
    is ten days after. UH: an unidentified holder could own them. TA: another security took the name among them,
    though its own first price is later. SJ: sfp carries on but sep goes from 200 to 3. SP: the run is in sep and a
    placeholder's row among its days is in sfp. TL: its security took the name back the day after the first of them.
    TF's took it back on that first day, so it stays, and so does QN, a new name its security never gave up.
    """
    assert carried == [
        ("21", "CF", "2005-12-30", "2006-01-03", "1"),
        ("20", "CO", "2005-12-30", "2006-01-22", "3"),
        ("24", "GY", "2005-12-30", "2006-01-03", "1"),
        ("33", "PA", "2005-12-30", "2006-01-03", "1"),
        ("40", "QN", "2005-12-30", "2006-01-03", "1"),
        ("27", "TB", "2005-12-30", "2006-01-03", "1"),
        ("39", "TF", "2005-12-30", "2006-01-03", "1"),
    ]


def test_a_carry_on_ends_the_life_in_every_table(ended_could):
    """20's life ends on 2006-01-22 in sep, where its run ends, and in daily. 21's run is in sfp and counts in daily too."""
    assert ended_could["CO", "sep"] == [
        ("one_owner", "2005-12-30", "2006-01-22", ["20"]), ("no_owner", "2006-02-02", "2006-02-02", []),
    ]
    assert ended_could["CO", "daily"] == [
        ("one_owner", "2006-01-22", "2006-01-22", ["20"]), ("no_owner", "2006-01-23", "2006-01-23", []),
    ]
    assert ended_could["CF", "sfp"] == [("one_owner", "2005-12-30", "2006-01-03", ["21"])]
    assert ended_could["CF", "daily"] == [("one_owner", "2006-01-03", "2006-01-03", ["21"])]
    assert ended_could["EA", "daily"] == [("no_owner", "2006-01-03", "2006-01-03", [])]


def test_a_name_another_security_took_among_the_later_prices_is_not_carried_on(ended_could):
    """34 was last priced on 2005-12-30. 35 took TA on 2006-01-05 and is first priced on 2007-06-01."""
    assert ended_could["TA", "sep"] == [
        ("one_owner", "2005-12-30", "2005-12-30", ["34"]), ("no_owner", "2006-01-04", "2006-01-12", []),
    ]


def test_a_carry_on_gives_the_filings_back(ended_could):
    """21's prices explain themselves, so its later filing stays its own. 20's stop at the price after its run, 23's at its first later price."""
    assert ended_could["CF", "sf1"] == [("one_owner", "2006-04-05", "2007-06-29", ["21"])]
    assert ended_could["CO", "sf1"] == [
        ("one_owner", "2006-02-01", "2006-02-01", ["20"]), ("no_owner", "2006-02-02", "2006-02-02", []),
    ]
    assert ended_could["EA", "sf1"] == [
        ("one_owner", "2006-01-02", "2006-01-02", ["23"]), ("no_owner", "2006-01-03", "2006-01-03", []),
    ]


def test_the_report_works_the_carry_ons_out_and_applies_them(ended):
    """The JSON lists them, a numbered key's bare name is held through the run, and the text marks rule 5's gaps."""
    found = ti.report(ti.read_only(ended), TODAY, ("daily", "sf1"), pieces=1, examples=1, rename_checks=False, spans=True)
    carry = found["carry_ons"]
    assert (carry["count"], carry["prices"]) == (7, 9)
    assert carry["all"][1] == {
        "permaticker": "20", "ticker": "CO", "last_price": "2005-12-30", "carried_to": "2006-01-22", "prices": "3",
    }
    held = {(e["permaticker"], e["ticker"]): e["held_to"] for e in found["identity_spans"]["all"]}
    assert (held["20", "CO"], held["7", "EX"]) == ("2006-01-23", "2005-12-31")
    assert _counts(found["tables"]["daily"]) == {"one_owner": (2, 2), "no_owner": (2, 2)}
    text = ti.as_text(found, examples=1)
    assert (
        "\nDelisted securities whose prices carry on after their last price in TICKERS: 7, with 9 prices. "
        "Each one's life ends with them.\n  CF (21): 2005-12-30 to 2006-01-03, 1 prices\n\n"
    ) in text
    assert "2 if a gap over 10 days (rule 5) ends a run, 2 if a gap over 100 days ends a run" in text
    assert "if a gap over 10 days ends a run" in text and "if a gap over 100 days (rule 5) ends a run" in text


# A world for the two proofs that read other rows (rule 4) and for refusals by a security's own rows (rule 6).
# 10 took B on 2025-05-09, after 11 was delisted and numbered B1. 20 took HZN after 21. 30 took ECHO after 31.
# 41 took HLX in 2006, after 40. 50 gave BACK up in 2012 and took it back in 2014.
# 80 took WN in 2014; 81 held it from 2010-06-01 to 2012-03-01, and nobody did before. 90 took NF in 2014, after 91, whose
# first price nobody knows. XN was 82's from 2010-06-01, 83's from 2011-06-01 and is 84's since 2014; nobody knows 83's first price.
# 67 was KO, then KM, which 69 has had since 2016. An unknown company had SOLO before 71, which is SOLO2 since 2014.
PROVE_LISTED = [
    ("SEP", "10", "B", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "11", "B1", "Y", "2000-01-03", "2025-01-24", "2000-03-31"),
    ("SEP", "20", "HZN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "21", "HZN1", "Y", "2015-07-01", "2023-02-08", "2015-09-30"),
    ("SEP", "30", "ECHO", "N", "2008-01-02", "2026-11-30", "2008-03-31"),
    ("SEP", "31", "ECHO1", "Y", "2009-10-02", "2021-11-23", "2009-12-31"),
    ("SEP", "40", "HLX1", "Y", "1990-01-02", "1999-06-30", "1990-03-31"),
    ("SEP", "41", "HLX", "N", "1997-07-01", "2026-11-30", "1997-09-30"),
    ("SEP", "50", "BACK", "N", "2008-01-02", "2026-11-30", "2008-03-31"),
    ("SEP", "60", "RN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "61", "HN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "62", "SN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "63", "FN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "64", "UN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "65", "PN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "66", "QN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "80", "WN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "81", "WX", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "90", "NF", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "91", "NF1", "Y", "", "2012-12-31", "2000-03-31"),
    ("SEP", "82", "XT", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "83", "XO", "Y", "", "2013-12-31", "2009-12-31"),
    ("SEP", "84", "XN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "67", "KN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "68", "JN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "69", "KM", "N", "2016-01-04", "2026-11-30", "2016-03-31"),
    ("SEP", "71", "SOLO2", "N", "2012-05-01", "2026-11-30", "2012-06-30"),
    ("SEP", "72", "CN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "78", "LN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "76", "DN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "77", "EN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "73", "XYZ1", "Y", "2000-01-03", "2012-12-31", "2000-03-31"),
    ("SEP", "74", "XYZ", "N", "2014-01-02", "2026-11-30", "2014-03-31"),
    ("SEP", "75", "VU1", "Y", "2000-01-03", "2010-06-30", "2000-03-31"),
    # For the splits of a chain, and those dated while another security held the name.
    ("SEP", "101", "AN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "102", "GN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "103", "TN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "104", "TX", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "105", "YN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "106", "YX", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "107", "MN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "117", "LSN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "118", "LSO", "N", "2016-01-04", "2026-11-30", "2016-03-31"),
    ("SEP", "119", "WYN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "120", "WYX", "N", "", "2026-11-30", "2000-03-31"),   # nobody knows its first price
    ("SEP", "121", "WZN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "122", "WZX", "N", "", "2026-11-30", "2000-03-31"),   # nor when it took WZN
    ("SEP", "109", "ZN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    ("SEP", "110", "ZX", "N", "2000-01-03", "2026-11-30", "2000-03-31"),
    # Numbered keys whose bare names no rename took. TICKERS has no last price for 115.
    ("SEP", "111", "OO1", "Y", "2000-01-03", "2012-12-31", "2000-03-31"),
    ("SEP", "112", "OO", "N", "2016-01-04", "2026-11-30", "2016-03-31"),
    ("SEP", "113", "AA1", "Y", "2000-01-03", "2012-12-31", "2000-03-31"),
    ("SEP", "114", "GG1", "Y", "2000-01-03", "2012-12-31", "2000-03-31"),
    ("SEP", "115", "II1", "Y", "2000-01-03", "", "2000-03-31"),
    ("SEP", "116", "SS1", "Y", "2000-01-03", "2012-12-31", "2000-03-31"),
    ("SEP", "70", "SOLE", "N", "2012-06-04", "2026-11-30", "2012-06-30"),
]
PROVE_RENAMED = [
    ("2025-05-09", "B", "GOLD"), ("2025-05-09", "HZN", "BKH"), ("2025-05-09", "ECHO", "SATS"), ("2006-03-06", "HLX", "CDIS"),
    ("2012-03-01", "BMID", "BACK"), ("2014-05-01", "BACK", "BMID"),
    ("2012-03-01", "RO", "RP"), ("2014-05-01", "RN", "RO"), ("2014-05-01", "HN", "HO"), ("2014-05-01", "SN", "SO"),
    ("2014-05-01", "FN", "FO"), ("2014-05-01", "UN", "UO"),
    ("2014-05-01", "PN", "PO"), ("2014-05-01", "QN", "QO"),
    ("2010-06-01", "WN", "WP"), ("2012-03-01", "WX", "WN"), ("2014-05-01", "WN", "WO"), ("2014-05-01", "NF", "NG"),
    ("2010-06-01", "XN", "XP"), ("2011-03-01", "XT", "XN"), ("2011-06-01", "XN", "XQ"), ("2012-06-01", "XO", "XN"),
    ("2014-05-01", "XN", "XR"),
    ("2012-03-01", "KM", "KO"), ("2014-05-01", "KN", "KM"), ("2014-05-01", "JN", "JO"),
    ("2014-05-01", "CN", "CO"), ("2014-05-01", "DN", "DO"), ("2014-05-01", "LN", "LO"), ("2012-03-01", "EM", "EO"), ("2014-05-01", "EN", "EM"),
    ("2008-03-03", "VU1", "VT", "VU"),   # the only rename of 73, 75 and 40, whose names are now numbered keys
    ("2012-03-01", "AM", "AO"), ("2014-05-01", "AN", "AM"), ("2012-03-01", "GM", "GO"), ("2014-05-01", "GN", "GM"),
    ("2014-03-03", "TX", "TN"), ("2014-05-01", "TN", "TO"), ("2014-03-03", "YX", "YN"), ("2014-05-01", "YN", "YO"),
    ("2011-03-01", "WYN", "WYP"), ("2014-03-03", "WYX", "WYN"), ("2014-05-01", "WYN", "WYO"),
    ("2014-03-03", "WZX", "WZN"), ("2014-05-01", "WZN", "WZO"),
    ("2014-05-01", "MN", "MO"), ("2014-05-01", "LSN", "LSO"), ("2013-09-02", "ZX", "ZO"), ("2014-05-01", "ZN", "ZO"),
    ("2014-03-03", "GONE4", "SS"),   # a company no list knows had SS until then
    ("2012-03-01", "GONE2", "SOLO"), ("2014-05-01", "SOLO2", "SOLO"),
    ("2012-03-01", "GONE", "SOLE"),   # a company no list knows, before 70, which never had another name
]
# The bare names of numbered keys refused in the fundamentals tables, by the day after the last price: 115 has none.
BARE_REFUSED = [(name, "old_rows_unexplained", 0, 0, [name]) for name in ("II", "GG", "SS")]
STAMP = "2025-06-02 00:00:00"
# ticker, date, closeunadj, lastupdated
PROVE_SEP = [
    ("B", "2017-06-01", 12, LOADED), ("B1", "2017-06-01", 60, LOADED),      # 11 has its own row: the B row is 10's
    ("B", "2017-09-01", 60.05, LOADED), ("B1", "2017-09-01", 60, LOADED),   # over a cent apart, but not over 0.1%
    ("B", "2018-03-01", 12, LOADED), ("B1", "2018-03-01", 60, LOADED),
    ("B", "2018-03-12", 12, LOADED), ("B1", "2018-03-12", 0, LOADED),       # a blank price proves nothing
    ("B", "2018-07-02", 0, LOADED), ("B1", "2018-07-02", 60, LOADED),       # on either side
    ("HZN", "2016-05-10", 15, LOADED), ("BKH", "2016-05-10", 50, LOADED),   # 20 has its own row: the HZN row is 21's
    ("HZN", "2025-05-08", 55, LOADED), ("BKH", "2025-05-08", 55, LOADED),   # after 21's life: one price of 20's, twice
    ("ECHO", "2015-01-05", 20, STAMP),                                      # only the stamp says 30
    ("ECHO", "2016-01-05", 20, STAMP), ("SATS", "2016-01-05", 40, LOADED),  # the stamp says 30, 30's own row says 31
    ("ECHO", "2008-06-02", 20, LOADED),                                     # before 31's first price
    ("ECHO", "2018-07-02", 20, LOADED), ("ECHO1", "2018-07-02", 60, LOADED),
    ("ECHO", "2021-12-01", 20, LOADED),                                     # after 31's last
    ("WN", "2009-03-01", 12, LOADED), ("WX", "2009-03-01", 60, LOADED),     # 81 has its own row: the WN row is 80's
    ("WN", "2009-03-12", 12, LOADED), ("WX", "2009-03-12", 0, LOADED),      # nobody is proven to own this one
    ("WN", "2009-06-01", 12, LOADED), ("WX", "2009-06-01", 60, LOADED),
    ("WN", "2011-01-03", 12, LOADED), ("WX", "2011-01-03", 60, LOADED),     # 80's too, though 81 held the name that day
    ("WN", "2012-04-02", 12, LOADED), ("WX", "2012-04-02", 60, LOADED),     # 81 gave the name up a month before
    ("WN", "2009-09-01", 12, LOADED), ("WX", "2009-09-01", 60, LOADED), ("WP", "2009-09-01", 12, LOADED),   # one of 81's agrees
    ("WX", "2009-09-02", 60, LOADED), ("WP", "2009-09-02", 60, LOADED),
    ("WN", "2009-10-01", 12, LOADED), ("WX", "2009-10-01", 60, LOADED), ("WP", "2009-10-01", 0, LOADED),    # one of 81's is blank
    ("WX", "2009-10-02", 60, LOADED), ("WP", "2009-10-02", 60, LOADED),
    ("WN", "2010-01-04", 12, LOADED), ("WX", "2010-01-04", 60, LOADED), ("WO", "2010-01-04", 40, LOADED),   # both are elsewhere
    ("XN", "2007-06-01", 12, LOADED), ("XT", "2007-06-01", 60, LOADED), ("XO", "2007-06-01", 40, LOADED),   # 84's
    ("SOLO", "2012-05-10", 3, LOADED), ("SOLO2", "2012-05-10", 60, LOADED),   # 71 is elsewhere, the unknown company may not be
    ("NF", "2009-06-01", 12, LOADED), ("NF1", "2009-06-01", 60, LOADED),
    ("NF", "2013-01-02", 12, LOADED),                                       # after 91's last price
    ("HLX", "1998-06-01", 5, LOADED),
    ("HLX", "1995-06-01", 5, LOADED), ("HLX1", "1995-06-01", 60, LOADED),   # 40's, before 41 was listed
    ("XYZ", "2009-06-01", 12, LOADED), ("XYZ", "2009-06-02", 12, LOADED), ("XYZ", "2009-06-03", 12, LOADED),
    ("XYZ1", "2009-06-01", 60, LOADED), ("XYZ1", "2009-06-02", 60, LOADED),
    ("RP", "2011-01-03", 7, LOADED),
    ("RO", "2013-01-02", 1, LOADED), ("RO", "2013-01-03", 2, LOADED), ("RO", "2013-01-04", 3, LOADED),
    ("RN", "2013-01-02", 9, LOADED), ("RN", "2013-01-03", 9, LOADED), ("RN", "2013-01-04", 3, LOADED),
    ("HO", "2013-01-02", 1, LOADED), ("HO", "2013-01-03", 2, LOADED),
    ("HN", "2013-01-02", 9, LOADED), ("HN", "2013-01-03", 2, LOADED),
    ("SO", "2013-01-02", 1, "2013-01-03 00:00:00"),
    # Stored before a 2 for 1 split. QN's closes are half of QO's, as it says; PN's are a quarter of PO's.
    ("PO", "2013-01-02", 9, "2013-01-03 00:00:00"), ("PO", "2013-01-03", 9, "2013-01-04 00:00:00"),
    ("PN", "2013-01-03", 9, LOADED),
    ("QO", "2013-01-02", 9, "2013-01-03 00:00:00"), ("QO", "2013-01-03", 9, "2013-01-04 00:00:00"),
    ("QN", "2013-01-03", 9, LOADED),
    # KN's closes are half of KO's, as KM's split of 2013 gives. JN's are thirty times JO's: 1 for 30, listed with two ratios.
    ("KO", "2011-01-03", 9, "2011-01-04 00:00:00"), ("KO", "2011-01-04", 9, "2011-01-05 00:00:00"),
    ("KN", "2011-01-04", 9, LOADED),
    ("JO", "2013-01-02", 9, "2013-01-03 00:00:00"), ("JO", "2013-01-03", 9, "2013-01-04 00:00:00"),
    ("JN", "2013-01-03", 9, LOADED),
    # The split of CO and of DO is listed with two ratios, EO's under EM with none. Only DN has a row to give the factor.
    ("CO", "2013-01-02", 9, "2013-01-03 00:00:00"), ("EO", "2011-01-03", 9, "2011-01-04 00:00:00"),
    ("LO", "2013-01-02", 9, "2013-01-03 00:00:00"),    # no date is under both, but its two listings are one split
    ("DO", "2013-01-02", 9, "2013-01-03 00:00:00"), ("DO", "2013-01-03", 9, "2013-01-04 00:00:00"),
    ("DN", "2013-01-03", 9, LOADED),
    # The split of AO, AM and AN is listed under AN only; that of GO, GM and GN under GO only. Both give 2 for 1.
    ("AO", "2011-01-03", 9, "2011-01-04 00:00:00"), ("AO", "2011-01-04", 9, "2011-01-05 00:00:00"), ("AM", "2011-01-04", 9, LOADED),
    ("GM", "2013-01-02", 9, "2013-01-03 00:00:00"), ("GM", "2013-01-03", 9, "2013-01-04 00:00:00"), ("GN", "2013-01-03", 9, LOADED),
    # TN and YN were 104's and 106's on the day of the split, and ZO was 109's and 110's. TN's close is a quarter of TO's.
    ("TO", "2013-01-02", 9, "2013-01-03 00:00:00"), ("TO", "2013-01-03", 9, "2013-01-04 00:00:00"), ("TN", "2013-01-03", 9, STAMP),
    ("YO", "2013-01-02", 9, "2013-01-03 00:00:00"), ("MO", "2013-01-02", 9, "2013-01-03 00:00:00"), ("LSO", "2013-01-02", 9, "2013-01-03 00:00:00"),
    # As YO, but TICKERS has no first price for the other holder: ACTIONS dates 120 taking WYN, and nothing dates 122 taking WZN.
    ("WYO", "2013-01-02", 9, "2013-01-03 00:00:00"), ("WZO", "2013-01-02", 9, "2013-01-03 00:00:00"),
    ("ZO", "2013-01-02", 9, "2013-01-03 00:00:00"), ("ZX", "2013-01-02", 60, LOADED),
    # OO1's last price is 2012-12-31, and OO's prices carry on, ten days apart, to 2013-07-29.
    *[("OO", str(date(2012, 12, 31) + timedelta(days=10 * n)), 9, "2012-12-31 00:00:00") for n in range(22)],
    ("AA", "2013-03-01", 9, LOADED), ("GG", "2013-03-01", 9, LOADED),       # nobody known explains these prices
    ("SOLE", "2012-06-04", 3, LOADED),                                      # after the unknown company's 92 days
]
# ticker, date, revenue. A filing's period is its date here.
PROVE_SF1 = [
    ("BKH", "2016-05-10", 7), ("HZN", "2016-05-10", 99),   # 21's prices are under HZN, which isn't its ticker today
    ("BKH", "2025-04-30", 8), ("HZN", "2025-04-30", 8),    # 20's own filing, under both names
    ("ECHO", "2008-06-02", 5), ("ECHO", "2015-01-05", 5), ("ECHO", "2018-07-02", 5), ("ECHO", "2021-12-01", 5),
    ("NF", "2009-06-01", 5), ("NF", "2013-01-02", 5), ("HLX", "1998-06-01", 5),
    ("VT", "2007-03-30", 5), ("VU", "2009-03-30", 5), ("VU", "2016-01-04", 5),   # the last is years after 75's last price
    ("OO", "2013-06-14", 5),                               # inside the carry-on
    ("AA", "2013-04-02", 5), ("GG", "2013-04-03", 5),      # 92 and 93 days after the last price, and after the unexplained one
    ("II", "1995-03-31", 5), ("II", "2016-01-04", 5),      # before 115 could file, and any time after
    ("SS", "1995-03-31", 5),                               # only the unknown company could own it
    ("FO", "2013-03-29", 5), ("FN", "2013-03-29", 6),
    ("UO", "2013-03-29", 5), ("UO", "2016-01-04", 5),      # the second is after 64 gave UO up, and nobody took it
]
# 80 has a price of WN's within ten days of the first three; a price nobody is proven to own is within ten of 2009-03-02.
PROVE_EVENTS = [("WN", "2009-06-01"), ("WN", "2009-06-11"), ("WN", "2009-03-01"), ("WN", "2009-06-12"), ("WN", "2009-03-02"),
                ("WN", "2011-01-03"), ("WN", "2012-04-02"), ("XN", "2007-06-01"), ("B", "2017-06-01"),
                ("SOLE", "2012-05-24"), ("SOLE", "2012-05-28")]
# ticker, date, investorid
PROVE_SF3 = [
    ("BMID", "2013-12-31", "I1"), ("BMID", "2013-12-31", "I2"), ("BACK", "2013-12-31", "I2"),   # I1 was not sent again
    ("BMID", "2012-03-31", "I1"), ("BACK", "2012-03-31", "I2"),    # before what the vendor sent again
    ("BMID", "2014-03-31", "I1"), ("BACK", "2014-03-31", "I2"),    # the BACK row was moved there, not sent
    ("BMID", "2013-09-30", "I1"),                                  # the vendor sent nothing for this quarter
]


@pytest.fixture(scope="module")
def prove(port):
    names = ("tickers", "actions", *ALL)
    statements = [raw_table_ddl(t) for t in names]
    for name in ("price_renames.sql", "fundamentals_renames.sql"):
        statements += [s + ";\n" for s in split_sql_statements((OPERATIONS / name).read_text())]
    statements += [fr.backup_ddl(t) + ";\n" for t in fr.COVERED_TABLES if t.name in names]
    statements += [
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate, firstquarter) "
        f"VALUES {_values(PROVE_LISTED)}",
        _renames_insert(PROVE_RENAMED),
        # PO's split is under both its names, QO's under the new one only, and KO's under KM only. KM's of 2017 is 69's.
        "INSERT INTO actions (date, action, ticker, value) VALUES ('2013-06-03', 'split', 'SO', 0), "
        "('2013-06-03', 'split', 'PO', 2), ('2013-06-03', 'split', 'PN', 2), ('2013-06-03', 'split', 'QN', 2), "
        "('2013-06-03', 'split', 'KM', 2), ('2017-06-01', 'split', 'KM', 3), "
        "('2013-06-03', 'split', 'JO', 0.0333), ('2013-06-03', 'split', 'JN', 0.033333), "
        "('2013-06-03', 'split', 'CO', 2), ('2013-06-03', 'split', 'CN', 3), ('2013-06-03', 'split', 'DO', 2), "
        "('2013-06-03', 'split', 'LO', 0.0333), ('2013-06-03', 'split', 'LN', 0.033333), "
        "('2013-06-03', 'split', 'DN', 3), ('2013-06-03', 'split', 'AN', 2), ('2013-06-03', 'split', 'GO', 2), "
        "('2013-06-03', 'split', 'TO', 2), ('2013-06-03', 'split', 'TN', 2), ('2013-06-03', 'split', 'YN', 2), "
        "('2013-06-03', 'split', 'WYN', 2), ('2013-06-03', 'split', 'WZN', 2), "
        "('2013-06-03', 'split', 'MO', 2), ('2013-06-03', 'split', 'LSO', 2), ('2013-06-03', 'split', 'MN', 0), ('2013-06-03', 'split', 'ZO', 2), "
        "('2017-06-01', 'split', 'OO', 3), ('2013-06-03', 'split', 'EM', 0)",
        "INSERT INTO sep (ticker, date, closeunadj, close, closeadj, lastupdated) VALUES "
        + ", ".join(
            f"('{t}', '{d}', {p}, {close}, {close}, '{u}')"
            for t, d, p, u in PROVE_SEP for close in [{"PN": 2.25, "QN": 4.5, "KN": 4.5, "JN": 270, "DN": 2.25, "AM": 4.5, "GN": 4.5, "TN": 2.25}.get(t, p)]),
        "INSERT INTO sf1 (ticker, date, dimension, reportperiod, calendardate, lastupdated, revenue) VALUES "
        + ", ".join(f"('{t}', '{d}', 'ARQ', '{d}', '{d}', '{LOADED}', {r})" for t, d, r in PROVE_SF1),
        "INSERT INTO daily (ticker, date, marketcap, lastupdated) VALUES "
        f"('AA', '2013-04-02', 5, '{LOADED}'), ('GG', '2013-04-03', 5, '{LOADED}'), "
        f"('B', '2017-06-01', 5000, '{LOADED}'), ('B1', '2017-06-01', 900, '{LOADED}'), "
        "('BACK', '2013-06-03', 0, '2014-06-02 00:00:00'), ('BACK', '2012-03-30', 0, '2012-04-02 00:00:00')",
        f"INSERT INTO events (ticker, date) VALUES {_values(PROVE_EVENTS)}",
        "INSERT INTO sf3 (ticker, date, investorid, securitytype) VALUES "
        + ", ".join(f"('{t}', '{d}', '{i}', 'SHR')" for t, d, i in PROVE_SF3),
        "INSERT INTO sf3_rename_backup (ticker, date, investorid, securitytype, new_ticker, rename_date, reason) "
        "VALUES ('BMID', '2014-03-31', 'I2', 'SHR', 'BACK', '2014-05-01', 'moved')",
        "INSERT INTO fundamentals_rename_log (source_table, rename_date, old_ticker, new_ticker) VALUES "
        "('sf3', '2014-05-01', 'BMID', 'BACK')",
    ]
    with _world(port, statements) as client:
        yield client


@pytest.fixture(scope="module", params=[1, 3])
def proven(request, prove):
    """The report in one piece, and in three, where a name's rows and its other owner's are read apart."""
    report = ti.report(ti.read_only(prove), TODAY, pieces=request.param, examples=50)
    assert report["incomplete"] == []
    return report


def _of(report, table, ticker):
    """What the report says of one ticker's rows: outcome, rows, first day, last day and owners."""
    return sorted(
        (outcome, e["rows"], e["first_date"], e["last_date"], e["owner"])
        for outcome, got in report["tables"][table]["outcomes"].items() for e in got["examples"] if e["ticker"] == ticker
    )


def _refused(report, table):
    return [(r["old_ticker"], r["check"], r["shared"], r["differing"], r["joins_none"]) for r in report["refused_renames"][table]["all"]]


def test_a_row_is_proven_where_every_other_owner_has_its_own_row_at_another_price(proven):
    """B is 10's on the two days 11 has its own price under B1. A blank or 0 on either side, or a price within 0.1%, proves nothing."""
    assert _of(proven, "sep", "B") == [
        ("proven_elsewhere", 2, "2017-06-01", "2018-03-01", ["10"]),
        ("two_could_own", 3, "2017-09-01", "2018-07-02", []),
    ]
    assert _of(proven, "daily", "B") == [("proven_elsewhere", 1, "2017-06-01", "2017-06-01", ["10"])]


def test_an_owner_is_elsewhere_only_if_none_of_its_rows_agrees(proven):
    """On 2009-09-01 81 has WX at 60 and WP at 12, the price of the WN row, and on 2009-10-01 a blank one.
    On 2010-01-04 both owners have other prices.
    """
    found = _of(proven, "sep", "WN")
    assert ("two_could_own", 3, "2009-03-12", "2009-10-01", []) in found
    assert ("proofs_disagree", 1, "2010-01-04", "2010-01-04", []) in found


def test_an_unknown_owner_is_never_ruled_out(proven):
    assert _of(proven, "sep", "SOLO") == [("two_could_own", 1, "2012-05-10", "2012-05-10", [])]
    assert _of(proven, "sep", "SOLO2") == [("one_owner", 1, "2012-05-10", "2012-05-10", ["71"])]


def test_prices_prove_the_fundamentals_rows_of_the_ten_days_around_them(proven):
    """2009-06-12 is eleven days from the one price, and 2009-03-02 ten days before a price nobody is proven to own.

    80 took WN after all these prices, but nobody held it on most of their days, so they prove. 81 held it on 2011-01-03,
    and no longer on 2012-04-02.
    """
    assert _of(proven, "sep", "WN") == [
        ("proofs_disagree", 1, "2010-01-04", "2010-01-04", []), ("proven_elsewhere", 4, "2009-03-01", "2012-04-02", ["80"]),
        ("two_could_own", 3, "2009-03-12", "2009-10-01", []),
    ]
    assert _of(proven, "events", "WN") == [
        ("proven_prices", 4, "2009-03-01", "2012-04-02", ["80"]), ("two_could_own", 3, "2009-03-02", "2011-01-03", []),
    ]


def test_prices_from_before_their_owner_took_the_name_prove_nothing_while_another_held_it(proven):
    """B's price of 2017 is 10's, but 11 held B that day. ECHO's of 2018 is 30's, but 31 held ECHO until 2021-11-23."""
    assert _of(proven, "events", "B") == [("two_could_own", 1, "2017-06-01", "2017-06-01", [])]
    assert ("proven_elsewhere", 1, "2018-07-02", "2018-07-02", ["30"]) in _of(proven, "sep", "ECHO")
    assert ("one_owner", 2, "2008-06-02", "2021-12-01", ["30"]) in _of(proven, "sep", "ECHO")
    # The filings of 2008 (before 31's first price), 2015 and 2018 stay unproven.
    assert _of(proven, "sf1", "ECHO") == [
        ("proven_prices", 1, "2021-12-01", "2021-12-01", ["30"]), ("two_could_own", 3, "2008-06-02", "2018-07-02", []),
    ]


def test_prices_prove_nothing_beside_a_possible_owner_with_no_known_first_price(proven):
    """Both of NF's prices are 90's. 91 could own the filings beside them, and may not have been listed yet."""
    assert _of(proven, "sep", "NF") == [
        ("one_owner", 1, "2013-01-02", "2013-01-02", ["90"]), ("proven_elsewhere", 1, "2009-06-01", "2009-06-01", ["90"]),
    ]
    assert _of(proven, "sf1", "NF") == [("two_could_own", 2, "2009-06-01", "2013-01-02", [])]


def test_an_owner_with_no_known_first_price_held_the_name_from_the_start(proven):
    """XN's price of 2007 is 84's. ACTIONS says 83 took XN in 2011, but nobody knows when it began, so it may have had it before.

    83 could not own the filing itself, over two years before its first quarter: only 82 and 84 could.
    """
    assert _of(proven, "sep", "XN") == [("proven_elsewhere", 1, "2007-06-01", "2007-06-01", ["84"])]
    assert _of(proven, "events", "XN") == [("two_could_own", 1, "2007-06-01", "2007-06-01", [])]


def test_prices_prove_nothing_beside_an_unknown_company(proven):
    assert _of(proven, "events", "SOLE") == [("two_could_own", 2, "2012-05-24", "2012-05-28", [])]


def test_prices_under_a_name_that_is_not_their_owners_ticker_today_prove_nothing(proven):
    """HZN's price of 2016 is 21's, whose ticker today is HZN1, so it doesn't prove the filing beside it."""
    assert ("proven_elsewhere", 1, "2016-05-10", "2016-05-10", ["21"]) in _of(proven, "sep", "HZN")
    assert ("two_could_own", 1, "2016-05-10", "2016-05-10", []) in _of(proven, "sf1", "HZN")


def test_prices_proven_only_by_the_stamp_prove_no_fundamentals_rows(proven):
    assert ("proven_stamp", 1, "2015-01-05", "2015-01-05", ["30"]) in _of(proven, "sep", "ECHO")
    assert ("two_could_own", 3, "2008-06-02", "2018-07-02", []) in _of(proven, "sf1", "ECHO")


def test_two_proofs_that_disagree_leave_the_row_unproven(proven):
    """The stamp says 30 for ECHO's price of 2016. 30's own price under SATS that day says 31."""
    assert ("proofs_disagree", 1, "2016-01-05", "2016-01-05", []) in _of(proven, "sep", "ECHO")


def test_a_row_with_no_other_row_to_tell_its_owners_apart_stays_unproven(proven):
    assert ("two_could_own", 1, "1998-06-01", "1998-06-01", []) in _of(proven, "sep", "HLX")
    assert _of(proven, "sf1", "HLX") == [("two_could_own", 1, "1998-06-01", "1998-06-01", [])]


def test_a_rename_joins_though_an_earlier_company_used_the_new_name(proven):
    """BKH to HZN is refused nowhere: 21's HZN rows at other values are not compared. One price and one filing were 20's under both names."""
    assert _of(proven, "sep", "BKH") == [("one_owner", 2, "2016-05-10", "2025-05-08", ["20"])]
    assert _of(proven, "sf1", "BKH") == [("one_owner", 2, "2016-05-10", "2025-04-30", ["20"])]
    # sep: BKH's, one of the two under each of HO, QO, KO, JO, DO, AO and GM, and the four under WP. The names of refused renames join nothing, so they back nothing up.
    assert (proven["tables"]["sep"]["backed_up"], proven["tables"]["sep"]["tickers_backed_up"]) == (13, 9)
    assert (proven["tables"]["sf1"]["backed_up"], proven["tables"]["sf1"]["tickers_backed_up"]) == (1, 1)


def test_a_rename_is_refused_where_more_than_half_of_one_securitys_shared_days_disagree(proven):
    """RO disagrees on two of three days; HO on one of two, which is not more than half. SO's split has no ratio.

    No date is under both names of CO, nor of EO, and their split has no usable ratio: it is listed at 2 and at 3, or under EM with none.
    PO's close is four times PN's, and its one split, listed under both names, gives two; QO's is twice QN's, as QN's split gives.
    """
    assert _refused(proven, "sep") == _refused(proven, "sfp") == [
        ("HLX", "values_disagree", 1, 1, ["HLX"]), ("EO", "no_factor", 0, 0, ["EO"]),
        ("XYZ", "values_disagree", 2, 2, ["XYZ"]), ("CO", "no_factor", 0, 0, ["CO"]),
        ("MO", "no_factor", 0, 0, ["MO"]),
        ("PO", "splits_disagree", 1, 0, ["PO"]), ("RO", "values_disagree", 3, 2, ["RO", "RP"]),
        ("SO", "no_factor", 0, 0, ["SO"]), ("TO", "splits_disagree", 1, 0, ["TO"]),
        ("WYO", "no_factor", 0, 0, ["WYO"]), ("YO", "no_factor", 0, 0, ["YO"]), ("ZO", "no_factor", 0, 0, ["ZO"]),
    ]
    decided = {r["old_ticker"]: r["decided_on"] for r in proven["refused_renames"]["sep"]["all"]}
    assert (decided["PO"], decided["RO"]) == ("sep, sfp and actions", "sep and sfp")
    assert _of(proven, "sep", "PO") == [("refused_rename", 2, "2013-01-02", "2013-01-03", ["65"])]
    assert _of(proven, "sep", "QO") == [("one_owner", 2, "2013-01-02", "2013-01-03", ["66"])]
    # KO's split is under KM, the name between; JO's is listed with 0.0333 and 0.033333.
    assert _of(proven, "sep", "KO") == [("one_owner", 2, "2011-01-03", "2011-01-04", ["67"])]
    assert _of(proven, "sep", "JO") == [("one_owner", 2, "2013-01-02", "2013-01-03", ["68"])]
    # DN's close is a quarter of DO's. The split, listed at 2 and at 3, contradicts nothing.
    assert _of(proven, "sep", "DO") == [("one_owner", 2, "2013-01-02", "2013-01-03", ["76"])]
    # LO shares no date with LN. Its split is listed with two ratios within 1%, which is one split with a ratio.
    assert _of(proven, "sep", "LO") == [("one_owner", 1, "2013-01-02", "2013-01-02", ["78"])]
    assert _of(proven, "sep", "RO") == [("refused_rename", 3, "2013-01-02", "2013-01-04", ["60"])]
    # The name before a refused one in the chain joins nothing either.
    assert _of(proven, "sep", "RP") == [("refused_rename", 1, "2011-01-03", "2011-01-03", ["60"])]
    assert _of(proven, "sep", "HO") == [("one_owner", 2, "2013-01-02", "2013-01-03", ["61"])]


def test_a_split_counts_whichever_name_of_the_chain_lists_it(proven):
    """AO shares a day with AM, given up in 2012 and 2014, and their split is listed under AN. GM's is under GO, the name before."""
    refused = {r["old_ticker"] for r in proven["refused_renames"]["sep"]["all"]}
    assert refused.isdisjoint({"AO", "AM", "GM"})
    assert _of(proven, "sep", "AO") == [("one_owner", 2, "2011-01-03", "2011-01-04", ["101"])]
    assert _of(proven, "sep", "GM") == [("one_owner", 2, "2013-01-02", "2013-01-03", ["102"])]


def test_a_split_dated_while_another_security_held_the_name_needs_a_second_listing(proven):
    """TN's split counts, because TO, 103's name then, lists it too: it gives 2 where the closes give 4.

    YN's is under YN alone, which was 106's that day. ZO was 109's, but 110's too, and no other name of 109's
    lists the split. A split at 2 under MO and with no ratio under MN has none. OO's of 2017 is 112's: 111's life was over.
    LSO's counts: 118 took that name only in 2016.
    WYN was 120's that day by its renames alone, as TICKERS has no first price for it. WZN's counts: nothing says 122 held it yet.
    """
    checks = {r["old_ticker"]: r["check"] for r in proven["refused_renames"]["sep"]["all"]}
    assert [checks.get(name) for name in ("TO", "YO", "ZO", "MO", "OO", "LSO", "WYO", "WZO")] == [
        "splits_disagree", "no_factor", "no_factor", "no_factor", None, None, "no_factor", None,
    ]
    assert _of(proven, "sep", "OO") == [("one_owner", 22, "2012-12-31", "2013-07-29", ["111"])]


def test_the_bare_name_of_a_numbered_key_is_tested_as_an_old_name(proven):
    """No rename names XYZ or HLX. 73's prices under XYZ are 12 where XYZ1's are 60, and 40's under HLX are 5 where HLX1's are 60."""
    refused = {r["old_ticker"]: r for r in proven["refused_renames"]["sep"]["all"]}
    assert [(refused[t]["permaticker"], refused[t]["new_ticker"], refused[t]["rename_date"]) for t in ("XYZ", "HLX")] == [
        ("73", "XYZ1", "2013-01-01"), ("40", "HLX1", "1999-07-01"),   # the day after the last price
    ]
    assert _of(proven, "sep", "XYZ") == [("refused_rename", 3, "2009-06-01", "2009-06-03", ["73"])]
    assert _of(proven, "sep", "HLX") == [
        ("refused_rename", 1, "1995-06-01", "1995-06-01", ["40"]), ("two_could_own", 1, "1998-06-01", "1998-06-01", []),
    ]
    assert _of(proven, "sep", "XYZ1") == [("one_owner", 2, "2009-06-01", "2009-06-02", ["73"])]


def test_the_other_tables_refuse_by_filings_and_by_rows_nobody_known_explains(proven):
    """UO has one filing of 64's, and one dated after 64 gave the name up. Having no shared period refuses nothing.

    75 was VT, then VU, now the numbered key VU1. Its filing under VU five years after its last price is its own by
    rule 4, so it refuses nothing.
    """
    for table in ("sf1", "sf3", "daily", "events"):
        assert _refused(proven, table) == [
            *BARE_REFUSED, ("FO", "values_disagree", 1, 1, ["FO"]), ("UO", "old_rows_unexplained", 0, 0, ["UO"]),
        ]
    assert _of(proven, "sf1", "FO") == [("refused_rename", 1, "2013-03-29", "2013-03-29", ["63"])]
    assert _of(proven, "sf1", "UO") == [
        ("no_current_holder", 1, "2016-01-04", "2016-01-04", []), ("refused_rename", 1, "2013-03-29", "2013-03-29", ["64"]),
    ]
    assert _of(proven, "sf1", "VT") == [("one_owner", 1, "2007-03-30", "2007-03-30", ["75"])]
    assert _of(proven, "sf1", "VU") == [
        ("one_owner", 2, "2009-03-30", "2016-01-04", ["75"]),
    ]


def test_a_bare_name_is_refused_only_for_rows_no_known_security_could_own(proven):
    """GG has a filing and a valuation 93 days after GG1's last price, which nobody could own; AA's are a day earlier.

    115 has no last price: only the filing from before it could file counts. OO1's life ends with OO's prices on
    2013-07-29, so the filing of 2013-06-14 is its own.
    """
    refused = {r["old_ticker"]: r for r in proven["refused_renames"]["sf1"]["all"]}
    assert [(t, refused[t]["rename_date"], refused[t]["unexplained_rows"]) for t in ("GG", "II", "SS")] == [
        ("GG", "2013-01-01", 2), ("II", None, 1), ("SS", "2013-01-01", 1),
    ]
    assert [t for t in ("AA", "OO", "VU", "XYZ", "HLX") if t in refused] == []
    assert _of(proven, "sf1", "OO") == [("one_owner", 1, "2013-06-14", "2013-06-14", ["111"])]
    assert _of(proven, "sf1", "AA") == [("no_owner", 1, "2013-04-02", "2013-04-02", [])]


def test_a_bare_name_with_too_many_holders_is_not_worked_out(prove, monkeypatch):
    """SS has two holders, 116 and the unknown company; GG has one."""
    monkeypatch.setattr(ti, "MOST_HOLDERS", 1)
    refused = ti.report(ti.read_only(prove), TODAY, ("sf1",), pieces=1)["refused_renames"]["sf1"]
    assert refused["ran"]
    names = {r["old_ticker"] for r in refused["all"]}
    assert ("GG" in names, "SS" in names) == (True, False)


def test_holdings_the_vendor_did_not_send_again_are_counted_only_inside_what_it_sent(proven):
    """Of 50's holdings under BMID, I2's of 2013-12-31 is under BACK too and I1's of that quarter was not sent again.

    BACK's 2012 row is from its earlier time under the name, its 2014 one was moved there, and nothing was sent for 2013-09-30.
    """
    assert proven["tables"]["sf3"]["not_resent"] == 1
    assert (proven["tables"]["sf3"]["backed_up"], proven["tables"]["sf3"]["tickers_backed_up"]) == (1, 1)


def test_more_names_than_one_query_is_told_of_stop_the_report(prove, monkeypatch):
    monkeypatch.setattr(ti, "MOST_TOLD", 1)
    report = ti.report(ti.read_only(prove), TODAY, ["sep"], pieces=1)
    assert not report["complete"] and "tables" not in report
    assert report["incomplete"][0].endswith("names, more than the 1 one query is told of; raise --pieces")


@pytest.fixture()
def stopped(port):
    """Renames a stopped run left, as sf1 and its backup hold them.

    1100 was HA, then HB: HA's row agrees with HC's, and HB has a backup row, no log entry and no stored row.
    1200 is LB. LA to LB is logged for daily only, ACTIONS no longer has it, and sf1 still holds LA's row.
    1300 was MA: one of its two rows was backed up and copied to MB, and MB has since sent another value for the other.
    """
    statements = [raw_table_ddl(t) for t in ("tickers", "actions", *(t.name for t in fr.COVERED_TABLES))]
    statements += [s + ";\n" for s in split_sql_statements((OPERATIONS / "fundamentals_renames.sql").read_text())]
    statements += [fr.backup_ddl(t) + ";\n" for t in fr.COVERED_TABLES]
    row = "('{}', '{}', 'ARQ', '{}', '{}', '" + LOADED + "', {})"
    statements += [
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate, firstquarter) VALUES "
        + _values([
            ("SEP", p, t, "N", "2000-01-03", "2026-11-30", "2000-03-31") for p, t in (("1100", "HC"), ("1200", "LB"), ("1300", "MB"))
        ]),
        _renames_insert([("2012-03-01", "HB", "HA"), ("2014-05-01", "HC", "HB"), ("2012-03-01", "MB", "MA")]),
        "INSERT INTO sf1 (ticker, date, dimension, reportperiod, calendardate, lastupdated, revenue) VALUES "
        + ", ".join(row.format(t, d, q, q, r) for t, d, q, r in [
            ("HA", "2012-02-15", "2011-12-31", 5), ("HC", "2012-02-15", "2011-12-31", 5),
            ("LA", "2012-02-15", "2011-12-31", 5),
            ("MA", "2011-02-15", "2010-12-31", 3), ("MB", "2011-02-15", "2010-12-31", 3),
            ("MA", "2012-02-15", "2011-12-31", 5), ("MB", "2012-02-15", "2011-12-31", 6),
        ]),
        "INSERT INTO sf1_rename_backup (ticker, date, dimension, reportperiod, calendardate, lastupdated, revenue, "
        "new_ticker, rename_date, reason) VALUES "
        f"('HB', '2014-02-15', 'ARQ', '2013-12-31', '2013-12-31', '{LOADED}', 9, 'HC', '2014-05-01', 'moved'), "
        f"('MA', '2011-02-15', 'ARQ', '2010-12-31', '2010-12-31', '{LOADED}', 3, 'MB', '2012-03-01', 'moved')",
        "INSERT INTO fundamentals_rename_log (source_table, rename_date, old_ticker, new_ticker) VALUES "
        "('daily', '2012-03-01', 'LA', 'LB')",
    ]
    with _world(port, statements) as client:
        yield client


def test_renames_a_stopped_run_left_join_by_the_rows_alone(stopped):
    """MA's rows disagree with MB's on one of two quarters, which is not more than half, and HA's row agrees with HC's.

    What the run logged or backed up refuses nothing. No rename gives LA a holder any more.
    """
    found = ti.report(ti.read_only(stopped), TODAY, ("sf1",), pieces=1)
    assert (found["complete"], found["refused_renames"]["sf1"]) == (True, {"ran": True, "all": []})
    sf1 = found["tables"]["sf1"]
    assert _counts(sf1) == {"one_owner": (6, 4), "no_current_holder": (1, 1)}
    # HA's one row and MA's two.
    assert (sf1["backed_up"], sf1["tickers_backed_up"]) == (3, 2)


def test_a_rename_too_large_to_check_alone_leaves_the_report_incomplete(edge):
    found = ti.report(ti.read_only(_RoomFor(edge, 0)), TODAY, ("sf1",), pieces=1)
    check = found["refused_renames"]["sf1"]
    assert (check["ran"], check["all"]) == (False, [])
    assert "MEMORY_LIMIT_EXCEEDED" in check["why"]
    assert found["complete"] is False
    # HA's and HB's rows are counted with 1100's own.
    assert _counts(found["tables"]["sf1"]) == {"one_owner": (11, 9)}


def test_examples_are_the_largest_across_pieces():
    piece = {f"{part}_{o}": ([] if part == "examples" else 0) for o in ti.OUTCOMES for part in ("rows", "tickers", "examples")}
    piece.update({name: 0 for name in ti.COUNTS})
    piece.update({f"runs_{gap}": 0 for gap in ti.RUN_GAPS})
    first = {**piece, "rows": 5, "tickers": 2, "rows_no_owner": 5, "tickers_no_owner": 2, "runs_10": 3,
             "examples_no_owner": [_example("B", 4, "2001-01-02", "2001-01-05"), _example("C", 1, "2001-01-02", "2001-01-02")]}
    second = {**piece, "rows": 4, "tickers": 1, "rows_no_owner": 4, "tickers_no_owner": 1, "runs_10": 1,
              "examples_no_owner": [_example("A", 4, "2002-01-02", "2002-01-05")]}
    merged = ti.merge_pieces([first, second], examples=2)
    assert (merged["rows"], merged["tickers"], merged["unmatched_runs"]) == (9, 3, {"10": 4, "100": 0, "400": 0})
    assert merged["outcomes"]["no_owner"]["rows"] == 9
    assert [e["ticker"] for e in merged["outcomes"]["no_owner"]["examples"]] == ["A", "B"]


def test_the_binary_refuses_a_write_from_the_reports_client(local):
    client = ti.read_only(local)
    with pytest.raises(RuntimeError, match="refusing"):
        client.insert("sep", [["X", "2020-01-02"]], column_names=["ticker", "date"])
    with pytest.raises(RuntimeError, match="refusing"):
        client.command("TRUNCATE TABLE sep")
    # Past the wrapper, the setting itself stops a write.
    with pytest.raises(RuntimeError, match="READONLY"):
        local.command("INSERT INTO sep (ticker, date) VALUES ('X', '2020-01-02')")
    assert local.query("SELECT count() FROM sep FINAL").result_rows == [(46,)]


def test_the_server_refuses_every_write_from_the_reports_client(server):
    """The command's client can't write even if its own code tried to: the server says no."""
    wrapped = ti.read_only(server)
    assert wrapped.query("SELECT count() FROM sep FINAL").result_rows == [(46,)]
    for write in (
        "INSERT INTO sep (ticker, date) VALUES ('X', '2020-01-02')",
        "ALTER TABLE sep DELETE WHERE ticker = 'NEWA'",
        "TRUNCATE TABLE sep",
        "CREATE TABLE made_by_the_report (a Int32) ENGINE = MergeTree ORDER BY a",
        "DROP TABLE sfp",
        "SET readonly = 0",
    ):
        with pytest.raises(Exception, match="readonly|READONLY"):
            server.command(write)
    with pytest.raises(Exception, match="readonly|READONLY"):
        server.insert("sep", [["X", date(2020, 1, 2)]], column_names=["ticker", "date"])
    assert wrapped.query("SELECT count() FROM sep FINAL").result_rows == [(46,)]
    assert wrapped.query("SELECT count() FROM sfp").result_rows == [(2,)]


def test_the_command_is_installed_and_refuses_to_replace_a_report(tmp_path, capsys):
    import tomllib

    scripts = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())["project"]["scripts"]
    assert scripts["sigmarail-ticker-identity"] == "sigmarail.ticker_identity:main"
    kept = tmp_path / "report.json"
    kept.write_text("an earlier report")
    assert ti.main(["--json", str(kept)]) == 2
    assert kept.read_text() == "an earlier report"
    assert "exists already" in capsys.readouterr().out


# TERMS_LISTED and the rows below: one security a case, each with a row before its first price, which its two-year start
# covers. Only what the comment names is different about it.
TERMS_LISTED = [
    ("SEP", "10", "OWN", "N", "2010-01-04", "2026-11-30", "2010-03-31"),
    ("SEP", "11", "BAD", "N", "2010-01-04", "2026-11-30", "2010-03-31"),      # events has a row of 2001
    ("SEP", "12", "PRC", "N", "2010-01-04", "2026-11-30", "2010-03-31"),      # only sep has a row of 2001
    ("SEP", "13", "LTE", "Y", "2010-01-04", "2015-06-30", "2010-03-31"),      # daily has a row 92 days after its end
    ("SEP", "14", "LTF", "Y", "2010-01-04", "2015-06-30", "2010-03-31"),      # and here 93 days after
    ("SEP", "15", "HADN", "N", "2005-01-03", "2026-11-30", "2005-03-31"),     # held HAD until 2012-01-03
    ("SEP", "16", "HAD", "N", "2013-01-02", "2026-11-30", "2013-03-31"),
    ("SEP", "17", "RNEW", "N", "2010-01-04", "2026-11-30", "2010-03-31"),     # was ROLD
    ("SEP", "18", "SNEW", "N", "2009-01-05", "2026-11-30", "2009-03-31"),     # was SOLD until 2011
    ("SEP", "19", "SOLD", "N", "2010-06-01", "2026-11-30", "2010-06-30"),     # started before SOLD was given up
    ("SEP", "20", "MIDN", "N", "2013-01-02", "2026-11-30", "2013-03-31"),     # was MID until 2016
    ("SFP", "21", "MIDO", "N", "2011-12-01", "2026-11-30", ""),               # a fund, MID until 2012-01-03
    ("SEP", "22", "TOD", "N", "2013-01-02", "2026-11-30", "2013-03-31"),
    ("SFP", "23", "TODO", "N", "2011-12-01", "2026-11-30", ""),               # a fund, TOD until 2012-01-03
    ("SEP", "24", "TWON", "N", "2010-01-04", "2026-11-30", "2010-03-31"),     # was TWO until 2011-06-01
    ("SEP", "25", "TWOX", "N", "2014-01-02", "2026-11-30", "2014-03-31"),     # was TWO until 2016
    ("SEP", "26", "LNEW", "N", "2010-01-04", "2026-11-30", "2010-03-31"),     # was LOLD: logged for every table
    ("SEP", "27", "UNEW", "N", "2010-01-04", "2026-11-30", "2010-03-31"),     # was UOLD: the same, but not logged
    ("SEP", "28", "CNEW", "N", "2010-01-04", "2026-11-30", "2010-03-31"),     # was COLD; events has a CNEW row of 2001
]
TERMS_RENAMED = [
    ("2012-01-03", "HADN", "HAD"), ("2011-06-01", "RNEW", "ROLD"), ("2011-06-01", "SNEW", "SOLD"),
    ("2016-01-04", "MIDN", "MID"), ("2012-01-03", "MIDO", "MID"),
    ("2012-01-03", "TODO", "TOD"), ("2011-06-01", "TWON", "TWO"), ("2016-01-04", "TWOX", "TWO"),
    ("2011-06-01", "LNEW", "LOLD"), ("2011-06-01", "UNEW", "UOLD"), ("2011-06-01", "CNEW", "COLD"),
]
STAMPED = "2014-01-01 00:00:00"
TERMS_SF1 = [
    ("OWN", "2009-03-31", LOADED), ("BAD", "2009-03-31", LOADED), ("BAD", "2010-06-30", LOADED), ("PRC", "2009-03-31", LOADED),
    ("LTE", "2009-03-31", LOADED), ("LTF", "2009-03-31", LOADED),
    # 92 and 93 days after HADN's company left. The stamp proves the first 16's; only 16 could own the second.
    ("HAD", "2012-04-04", STAMPED), ("HAD", "2012-04-05", LOADED),
    ("ROLD", "2009-03-31", LOADED), ("SOLD", "2007-12-31", LOADED),
    # Before the fund's first price, so not the fund's.
    ("MID", "2011-06-30", LOADED), ("TOD", "2011-06-30", LOADED),
    ("TWO", "2009-03-31", LOADED),
    # 2001 is nobody's.
    ("LOLD", "2001-03-31", LOADED), ("LOLD", "2009-03-31", LOADED), ("UOLD", "2001-03-31", LOADED), ("UOLD", "2009-03-31", LOADED),
    ("COLD", "2009-03-31", LOADED), ("CNEW", "2009-03-31", LOADED),
]


@pytest.fixture(scope="module")
def terms(port):
    statements = [raw_table_ddl(t) for t in ("tickers", "actions", "sep", *(t.name for t in fr.COVERED_TABLES))]
    statements += [s + ";\n" for s in split_sql_statements((OPERATIONS / "fundamentals_renames.sql").read_text())]
    statements += [fr.backup_ddl(t) + ";\n" for t in fr.COVERED_TABLES]
    statements += [
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate, firstquarter) "
        f"VALUES {_values(TERMS_LISTED)}",
        _renames_insert(TERMS_RENAMED),
        f"INSERT INTO sep (ticker, date, lastupdated) VALUES ('PRC', '2001-05-01', '{LOADED}')",
        # The revenue differs between COLD and CNEW.
        "INSERT INTO sf1 (ticker, date, dimension, reportperiod, calendardate, lastupdated, revenue) VALUES "
        + ", ".join(f"('{t}', '{d}', 'ARQ', '{d}', '{d}', '{u}', {6 if t == 'CNEW' else 5})" for t, d, u in TERMS_SF1),
        "INSERT INTO fundamentals_rename_log (source_table, rename_date, old_ticker, new_ticker) VALUES "
        + ", ".join(f"('{t.name}', '2011-06-01', 'LOLD', 'LNEW')" for t in fr.COVERED_TABLES),
        "INSERT INTO daily (ticker, date) VALUES ('LTE', '2015-09-30'), ('LTF', '2015-10-01')",
        "INSERT INTO events (ticker, date) VALUES ('BAD', '2001-05-01'), ('CNEW', '2001-05-01')",
    ]
    with _world(port, statements) as client:
        found = ti.report(ti.read_only(client), TODAY, ("sf1", "daily", "events"), pieces=2, examples=20)
        assert (found["complete"], found["incomplete"]) == (True, [])
        yield found


@pytest.mark.parametrize("ticker, rows", [
    ("OWN", [("one_owner", 1, "2009-03-31", "2009-03-31", ["10"])]),
    # A row nobody could own in any of the seven tables. The security's rows from its first price on stay its own.
    ("BAD", [("one_owner", 1, "2010-06-30", "2010-06-30", ["11"]), ("start_unproven", 1, "2009-03-31", "2009-03-31", [])]),
    ("PRC", [("one_owner", 1, "2009-03-31", "2009-03-31", ["12"])]),
    ("LTE", [("one_owner", 1, "2009-03-31", "2009-03-31", ["13"])]),
    ("LTF", [("start_unproven", 1, "2009-03-31", "2009-03-31", [])]),
    ("HAD", [("one_owner", 1, "2012-04-05", "2012-04-05", ["16"]), ("start_unproven", 1, "2012-04-04", "2012-04-04", [])]),
    # Two old names: the rename's own terms hold for the first. The second had another holder before the rename.
    ("ROLD", [("one_owner", 1, "2009-03-31", "2009-03-31", ["17"])]),
    ("SOLD", [("start_unproven", 1, "2007-12-31", "2007-12-31", [])]),
    # A rename moves rows only from 92 days after the fund left. Without one, the rows before it left are not in doubt.
    ("MID", [("start_unproven", 1, "2011-06-30", "2011-06-30", [])]),
    ("TOD", [("one_owner", 1, "2011-06-30", "2011-06-30", ["22"])]),
    # Another holder gave the name up too, but only after its owner had.
    ("TWO", [("one_owner", 1, "2009-03-31", "2009-03-31", ["24"])]),
    # A row nobody could own. Rule 6 refuses the rename for it, but not one logged for every table: its rows are unproven too.
    ("LOLD", [("no_current_holder", 1, "2001-03-31", "2001-03-31", []), ("start_unproven", 1, "2009-03-31", "2009-03-31", [])]),
    ("UOLD", [("no_current_holder", 1, "2001-03-31", "2001-03-31", []), ("refused_rename", 1, "2009-03-31", "2009-03-31", ["27"])]),
])
def test_a_row_only_the_two_year_start_covers_needs_the_ownership_terms(terms, ticker, rows):
    assert sorted(_of(terms, "sf1", ticker)) == rows


def test_a_security_that_fails_the_ownership_terms_could_still_own_the_row(terms):
    sf1 = terms["tables"]["sf1"]
    assert {e["ticker"]: e["could_own"] for e in sf1["outcomes"]["start_unproven"]["examples"]} == {
        "BAD": ["11"], "LTF": ["14"], "HAD": ["15", "16"], "SOLD": ["18"], "MID": ["20"],
        "LOLD": ["26"], "CNEW": ["28"],
    }
    # OWN, PRC, LTE, HAD's second row, ROLD, TOD, TWO and COLD: the rows that pass.
    assert sf1["in_start_margin"] == 8


def test_rows_that_fail_the_ownership_terms_are_not_compared_as_the_securitys_own(terms):
    """CNEW's row differs from COLD's of the same period, but it isn't proven to be 28's, so it doesn't refuse the rename."""
    assert _refused(terms, "sf1") == [("UOLD", "old_rows_unexplained", 0, 0, ["UOLD"])]
    assert _of(terms, "sf1", "COLD") == [("one_owner", 1, "2009-03-31", "2009-03-31", ["28"])]


def test_after_a_logged_rename_only_the_proven_rows_are_compared(port):
    """29's rows of 2008 and 2009 differ under its two names, and the one of 2010, after its first price, agrees.

    Nobody owns the filings of 2001, so nothing proves the early rows are 29's (rule 4), and rule 6 compares only rows
    the security owns: one shared period, no difference. The rename holds, and the row under the old name is 29's.
    """
    early, late = ("2008-12-31", "2009-03-31"), "2010-06-30"
    sf1 = [(name, day, 5 if day == late else revenue) for name, revenue in (("VOLD", 5), ("VNEW", 6)) for day in (*early, late)]
    with _world(port, [
        *(raw_table_ddl(t) for t in ("tickers", "actions", "sep", *(t.name for t in fr.COVERED_TABLES))),
        *(s + ";\n" for s in split_sql_statements((OPERATIONS / "fundamentals_renames.sql").read_text())),
        *(fr.backup_ddl(t) + ";\n" for t in fr.COVERED_TABLES),
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate, firstquarter) "
        "VALUES ('SEP', '29', 'VNEW', 'N', '2010-01-04', '2026-11-30', '2010-03-31')",
        _renames_insert([("2011-06-01", "VNEW", "VOLD")]),
        "INSERT INTO sf1 (ticker, date, dimension, reportperiod, calendardate, lastupdated, revenue) VALUES "
        + ", ".join(f"('{t}', '{d}', 'ARQ', '{d}', '{d}', '{LOADED}', {revenue})" for t, d, revenue in sf1),
        "INSERT INTO fundamentals_rename_log (source_table, rename_date, old_ticker, new_ticker) VALUES "
        + ", ".join(f"('{t.name}', '2011-06-01', 'VOLD', 'VNEW')" for t in fr.COVERED_TABLES),
        "INSERT INTO events (ticker, date) VALUES ('VOLD', '2001-05-01'), ('VNEW', '2001-05-01')",
    ]) as client:
        found = ti.report(ti.read_only(client), TODAY, ("sf1",), pieces=1)
    assert found["complete"] and _refused(found, "sf1") == []
    for name in ("VOLD", "VNEW"):
        assert _of(found, "sf1", name) == [
            ("one_owner", 1, late, late, ["29"]), ("start_unproven", 2, *early, []),
        ]


def test_a_missing_table_leaves_the_ownership_terms_incomplete(port):
    """``events`` holds the one row that would leave BAD's unproven."""
    names = [t.name for t in fr.COVERED_TABLES if t.name != "events"]
    with _world(port, [raw_table_ddl(t) for t in ("tickers", "actions", "sep", "sfp", *names)] + [
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate, firstquarter) "
        f"VALUES {_values([row for row in TERMS_LISTED if row[2] == 'BAD'])}",
        f"INSERT INTO sf1 (ticker, date, dimension, lastupdated) VALUES ('BAD', '2009-03-31', 'ARQ', '{LOADED}')",
    ]) as client:
        found = ti.report(ti.read_only(client), TODAY, ("sf1",), pieces=1)
    assert (found["complete"], found["incomplete"]) == (False, [
        "The ownership terms were read without events, which this database lacks. Rows that only those tables would leave "
        "unproven are counted under the other outcomes, including the proven ones.",
    ])
    assert _counts(found["tables"]["sf1"]) == {"one_owner": (1, 1)}
    assert found["tables"]["sf1"]["not_applied"] == [{
        "rule": "Rule 4: a row only the two-year start covers also needs ADR 0132 rule 2's ownership terms.",
        "effect": (
            "Applied without the rows of events, which this database lacks: one_owner and the proven outcomes may be too "
            "high, and start_unproven too low, by at most the 1 rows counted as only the two-year start covering them."
        ),
    }]


def test_a_delisted_security_is_still_a_current_holder(terms):
    assert _of(terms, "daily", "LTF") == [("no_owner", 1, "2015-10-01", "2015-10-01", [])]


# Two rows nobody owns, on 2 and 3 January 2019, under QQ. No security in TICKERS held it.
@pytest.mark.parametrize("day, filed, other, action, runs", [
    ("2019-01-03", "LATER", "QQ", "listed", 2),
    ("2019-01-02", "LATER", "QQ", "listed", 1),              # the run starts on that day
    ("2019-01-04", "LATER", "QQ", "listed", 1),              # after both rows
    ("2019-01-03", "QQ", "FIRST", "listed", 1),              # listed as FIRST, and QQ only since
    ("2019-01-02", "QQ", "N/A", "delisted", 2),              # the day of its last price
    ("2019-01-02", "QQ1", "N/A", "delisted", 2),             # a numbered key held the bare name
    ("2019-01-03", "QQ", "N/A", "delisted", 1),
    ("2019-01-03", "NEXT", "QQ", "tickerchangefrom", 2),     # gave QQ up
    ("2019-01-03", "NEXT", "QQ", "tickerchangeto", 2),       # took QQ
    ("2019-01-03", "NEXT", "QQ", "split", 1),
])
def test_a_listing_delisting_or_rename_of_the_name_ends_a_run(port, day, filed, other, action, runs):
    with _world(port, [raw_table_ddl(t) for t in ("tickers", "actions", "sep")] + [
        f"INSERT INTO actions (date, ticker, contraticker, action) VALUES ('{day}', '{filed}', '{other}', '{action}')",
        "INSERT INTO sep (ticker, date) VALUES ('QQ', '2019-01-02'), ('QQ', '2019-01-03')",
    ]) as client:
        sep = ti.report(ti.read_only(client), TODAY, ("sep",), pieces=1, rename_checks=False)["tables"]["sep"]
    assert sum(sep["outcomes"][o]["rows"] for o in ti.UNMATCHED) == 2
    assert sep["unmatched_runs"] == {"10": runs, "100": runs, "400": runs}
