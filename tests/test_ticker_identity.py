"""Which security each stored row belongs to (ADR 0142, step 1), on made-up rows.

Every query runs on a real ClickHouse: the ``clickhouse`` binary's own database in a temporary
folder, and once more on a private server, as the daily job would reach it. Nothing is mocked; the
small client below only carries the command's queries to the binary.
"""

from __future__ import annotations

import json
import subprocess
import uuid
from datetime import date
from pathlib import Path

import pytest

from sigmarail import fundamentals_renames as fr, ticker_identity as ti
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
    ("SEP", "700", "DISN", "N", "2000-01-03", "2026-11-30", "2000-03-31"),   # was DISO, then DIS until 2012
    ("SEP", "701", "DIS", "N", "2013-01-02", "2026-11-30", "2013-03-31"),    # took DIS afterwards
]
# date, new ticker, old ticker. ZNEW is on no list: somebody held ZOLD, and nobody can say who.
RENAMED = [
    ("2015-06-01", "NEWA", "OLDA"), ("2012-03-01", "BBB", "AAA"), ("2014-05-01", "CCC", "BBB"),
    ("2011-01-03", "ZNEW", "ZOLD"), ("2005-03-01", "DIS", "DISO"), ("2012-01-03", "DISN", "DIS"),
]
# ticker, date, lastupdated
SEP = [
    ("NEWA", "2010-01-04", LOADED), ("NEWA", "2015-06-02", LOADED),
    ("OLDA", "2014-01-02", LOADED),
    ("OLDA", "2016-01-04", LOADED),            # more than 92 days after the name was given up
    ("AAA", "2010-01-04", LOADED), ("BBB", "2013-01-02", LOADED), ("CCC", "2015-01-02", LOADED),
    ("XYZ", "2003-01-02", LOADED),             # the delisted company's
    ("XYZ", "2012-01-03", LOADED),             # between the two companies: outside every life
    ("XYZ", "2021-01-04", LOADED),             # the new company's
    ("XYZ1", "2004-01-02", LOADED),
    ("NOPE", "2019-01-02", LOADED), ("NOPE", "2019-01-03", LOADED), ("NOPE", "2019-02-01", LOADED),
    ("DUP", "2009-01-02", "2012-05-01 00:00:00"),   # a vendor stamp from after 501 took the name
    ("DUP", "2009-01-05", LOADED),
    ("DUP", "2009-01-06", LOADED),                  # a logged rename moved it here
    ("DUP", "2009-01-07", "2007-06-01 00:00:00"),   # a vendor stamp, but an older one
    ("DUP", "2021-01-04", LOADED),
    ("ZOLD", "2010-01-04", LOADED),
    ("UNKNOWN:SEP:WBD:2026-10-07", "2026-10-07", LOADED), ("UNKNOWN:SEP:WBD:2026-10-07", "2026-10-08", LOADED),
    ("RCH", "2015-01-12", LOADED), ("RCH", "2015-01-05", LOADED), ("RCH", "2014-12-30", LOADED),
    ("RCH", "2014-12-01", LOADED),             # 29 days before the next row
]
SFP = [("FND", "2015-01-02", LOADED), ("FND", "2014-06-02", LOADED)]
SF1 = [
    ("DIS", "2012-02-01", "2014-01-01 00:00:00"),   # the stamp says 701, the backup says 700
    ("DIS", "2012-03-01", LOADED),
    ("DIS", "2012-03-02", "2014-01-01 00:00:00"),
    ("DIS", "2014-01-02", LOADED),                  # 700 gave the name up more than 92 days before
    ("NEWA", "2009-06-30", LOADED),                 # within two years before its first price
    ("NEWA", "2007-12-31", LOADED),                 # earlier than that
]
# XYZ: 300's alone; either's, to 92 days after 301 took the name (2020-09-01); 301's alone.
SF2 = ["2012-01-03", "2019-01-02", "2020-09-01", "2020-09-02"]


def _values(rows):
    return ", ".join("(" + ", ".join(f"'{v}'" for v in row) + ")" for row in rows)


def setup_statements() -> list[str]:
    sf1 = fr.COVERED_TABLES[0]
    assert sf1.name == "sf1"
    statements = [raw_table_ddl(t) for t in ("tickers", "actions", "sep", "sfp", "sf1", "sf2")]
    for name in ("price_renames.sql", "fundamentals_renames.sql"):
        statements += [s + ";\n" for s in split_sql_statements((OPERATIONS / name).read_text())]
    statements += [
        fr.backup_ddl(sf1) + ";\n",
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate, firstquarter) "
        f"VALUES {_values(LISTED)};\n",
        "INSERT INTO actions (date, ticker, contraticker, action) VALUES "
        + ", ".join(f"('{d}', '{n}', '{o}', 'tickerchangefrom')" for d, n, o in RENAMED) + ";\n",
        f"INSERT INTO sep (ticker, date, lastupdated) VALUES {_values(SEP)};\n",
        f"INSERT INTO sfp (ticker, date, lastupdated) VALUES {_values(SFP)};\n",
        "INSERT INTO sf1 (ticker, date, dimension, reportperiod, calendardate, lastupdated) VALUES "
        + ", ".join(f"('{t}', '{d}', 'ARQ', '{d}', '{d}', '{u}')" for t, d, u in SF1) + ";\n",
        "INSERT INTO sf2 (ticker, date, ownername, formtype, rownum) VALUES "
        + ", ".join(f"('XYZ', '{d}', 'A HOLDER', '4', 1)" for d in SF2) + ";\n",
        # A rename moved DOLD's row to DUP, and the rename is logged. The second backup row's isn't.
        "INSERT INTO price_history_backup (source_table, ticker, date, new_ticker, rename_date, reason) VALUES "
        "('sep', 'DOLD', '2009-01-06', 'DUP', '2009-06-01', 'moved'), "
        "('sep', 'DOLD', '2009-01-05', 'DUP', '2009-07-01', 'moved');\n",
        "INSERT INTO price_rename_log (source_table, rename_date, old_ticker, new_ticker) VALUES "
        "('sep', '2009-06-01', 'DOLD', 'DUP');\n",
        "INSERT INTO sf1_rename_backup (ticker, date, dimension, reportperiod, calendardate, new_ticker, rename_date, reason) "
        "VALUES ('DISO', '2012-02-01', 'ARQ', '2012-02-01', '2012-02-01', 'DIS', '2005-03-01', 'moved');\n",
        "INSERT INTO fundamentals_rename_log (source_table, rename_date, old_ticker, new_ticker) VALUES "
        "('sf1', '2005-03-01', 'DISO', 'DIS');\n",
    ]
    return statements


class _Result:
    def __init__(self, names, rows):
        self.column_names, self.result_rows, self.summary = tuple(names), rows, {}


def _literal(value) -> str:
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join("'" + str(v) + "'" for v in value) + "]"
    return str(value)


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
        lines = [f"SET {k} = {v};\n" for k, v in {**self.settings, **(settings or {})}.items()]
        for name, value in (parameters or {}).items():
            escaped = _literal(value).replace("\\", "\\\\").replace("'", "\\'")
            lines.append(f"SET param_{name} = '{escaped}';\n")
        return "".join(lines)

    def set_client_setting(self, name, value):
        self.settings[name] = value

    def command(self, sql, parameters=None, settings=None):
        self._run(self._set(settings, parameters) + sql.rstrip().rstrip(";") + ";")

    def query(self, sql, parameters=None, settings=None):
        out = json.loads(self._run(
            self._set(settings, parameters) + "SET output_format_json_quote_64bit_integers = 0;\n"
            + sql.rstrip().rstrip(";") + " FORMAT JSONCompact;"
        ))
        return _Result([m["name"] for m in out["meta"]], [tuple(row) for row in out["data"]])


@pytest.fixture(scope="module")
def local(tmp_path_factory):
    client = LocalClient(tmp_path_factory.mktemp("local"))
    for statement in setup_statements():
        client.command(statement)
    return client


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    with private_server(tmp_path_factory.mktemp("clickhouse")) as port:
        with own_database(port, f"t_{uuid.uuid4().hex}") as client:
            for statement in setup_statements():
                client.command(statement)
            yield client


def _rows(client, sql):
    return [tuple(None if v is None else str(v) for v in row)
            for row in client.query(sql, parameters={"today": TODAY.isoformat()}).result_rows]


def test_identity_gives_each_name_its_holders_and_dates(local):
    """A plain rename, a chain, a reused ticker, a numbered key, a fund and an unidentified holder."""
    assert _rows(local, ti.identity_sql()) == [
        ("200", "AAA", None, "2012-03-01", "rename"),
        ("200", "BBB", "2012-03-01", "2014-05-01", "rename"),
        ("200", "CCC", "2014-05-01", None, "rename+tickers"),
        ("700", "DIS", "2005-03-01", "2012-01-03", "rename"),
        ("701", "DIS", None, None, "tickers"),
        ("700", "DISN", "2012-01-03", None, "rename+tickers"),
        ("700", "DISO", None, "2005-03-01", "rename"),
        # The numbered key: DUP1 and XYZ1 held the bare name through their last price.
        ("500", "DUP", None, "2010-07-01", "numbered_key"),
        ("501", "DUP", None, None, "tickers"),
        ("500", "DUP1", None, None, "tickers"),
        ("400", "FND", None, None, "tickers"),
        ("100", "NEWA", "2015-06-01", None, "rename+tickers"),
        ("100", "OLDA", None, "2015-06-01", "rename"),
        ("600", "RCH", None, None, "tickers"),
        ("300", "XYZ", None, "2005-12-31", "numbered_key"),
        ("301", "XYZ", None, None, "tickers"),
        ("300", "XYZ1", None, None, "tickers"),
        # ZNEW is on no list, so the holder is not named: unknown, never a guess.
        ("", "ZNEW", "2011-01-03", None, "rename"),
        ("", "ZOLD", None, "2011-01-03", "rename"),
    ]


def test_a_ticker_two_securities_held_on_one_day_is_reported(local):
    """500 was priced as DUP to 2010-06-30 and 501's prices start in 2008. XYZ and DIS changed hands cleanly."""
    assert _rows(local, ti.conflicts_sql()) == [
        ("DUP", "500", "501", "overlap", "2008-01-02", "2010-06-30", "numbered_key", "tickers"),
    ]
    assert _rows(local, ti.unchecked_sql()) == [("0",)]


def _example(ticker, rows, first, last, owner=(), could=()):
    return {"ticker": ticker, "rows": rows, "first_date": first, "last_date": last,
            "owner": list(owner), "could_own": list(could)}


def _counts(table):
    return {o: (got["rows"], got["tickers"]) for o, got in table["outcomes"].items()}


@pytest.fixture(scope="module", params=["local", "server"])
def found(request):
    client = ti.read_only(request.getfixturevalue(request.param))
    return ti.report(client, TODAY, ("sep", "sfp", "sf1", "sf2", "events"), pieces=3, examples=5)


def test_price_rows_are_counted_by_what_is_known_of_their_owner(found):
    sep = found["tables"]["sep"]
    assert (sep["rows"], sep["tickers"], sep["backup_read"]) == (26, 12, "price_history_backup")
    assert _counts(sep) == {
        "one_owner": (13, 9), "proven_backup": (1, 1), "proven_stamp": (1, 1), "two_could_own": (2, 1),
        "proofs_disagree": (0, 0), "no_owner": (7, 5), "placeholder": (2, 1),
    }
    outcomes = sep["outcomes"]
    # The row outside every span, the unknown ticker, the row after the name was given up, the row
    # too far before the first price, and the holder nobody can name.
    assert outcomes["no_owner"]["examples"] == [
        _example("NOPE", 3, "2019-01-02", "2019-02-01"),
        _example("OLDA", 1, "2016-01-04", "2016-01-04"),
        _example("RCH", 1, "2014-12-01", "2014-12-01"),
        _example("XYZ", 1, "2012-01-03", "2012-01-03"),
        _example("ZOLD", 1, "2010-01-04", "2010-01-04", could=["unidentified"]),
    ]
    assert outcomes["proven_stamp"]["examples"] == [_example("DUP", 1, "2009-01-02", "2009-01-02", ["501"], ["500", "501"])]
    assert outcomes["proven_backup"]["examples"] == [_example("DUP", 1, "2009-01-06", "2009-01-06", ["501"], ["500", "501"])]
    # An unlogged rename's backup and a stamp older than the holder's arrival prove nothing.
    assert outcomes["two_could_own"]["examples"] == [_example("DUP", 2, "2009-01-05", "2009-01-07", could=["500", "501"])]
    assert outcomes["placeholder"]["examples"] == [
        _example("UNKNOWN:SEP:WBD:2026-10-07", 2, "2026-10-07", "2026-10-08"),
    ]
    owners = {e["ticker"]: (e["rows"], e["owner"]) for e in outcomes["one_owner"]["examples"]}
    # RCH's two rows within ten days before its first price are its own; XYZ's two are two companies'.
    assert owners == {
        "RCH": (3, ["600"]), "NEWA": (2, ["100"]), "XYZ": (2, ["300", "301"]), "AAA": (1, ["200"]), "BBB": (1, ["200"]),
    }
    assert sep["stored_placeholders"] == 1
    # NOPE's third row is 29 days after its second: two runs at ten days, one at a hundred.
    assert sep["unmatched_runs"] == {"10": 8, "100": 7, "400": 7}


def test_a_fund_owns_rows_from_its_first_price(found):
    sfp = found["tables"]["sfp"]
    assert _counts(sfp) == {
        "one_owner": (1, 1), "proven_backup": (0, 0), "proven_stamp": (0, 0), "two_could_own": (0, 0),
        "proofs_disagree": (0, 0), "no_owner": (1, 1), "placeholder": (0, 0),
    }
    assert sfp["outcomes"]["one_owner"]["examples"] == [_example("FND", 1, "2015-01-02", "2015-01-02", ["400"], ["400"])]
    assert sfp["outcomes"]["no_owner"]["examples"] == [_example("FND", 1, "2014-06-02", "2014-06-02")]


def test_fundamentals_rows_use_the_two_year_start_and_both_proofs(found):
    sf1 = found["tables"]["sf1"]
    assert (sf1["rows"], sf1["backup_read"], sf1["stamped"]) == (6, "sf1_rename_backup", True)
    assert _counts(sf1) == {
        "one_owner": (2, 2), "proven_backup": (0, 0), "proven_stamp": (1, 1), "two_could_own": (1, 1),
        "proofs_disagree": (1, 1), "no_owner": (1, 1), "placeholder": (0, 0),
    }
    outcomes = sf1["outcomes"]
    assert outcomes["proofs_disagree"]["examples"] == [_example("DIS", 1, "2012-02-01", "2012-02-01", could=["700", "701"])]
    assert outcomes["proven_stamp"]["examples"] == [_example("DIS", 1, "2012-03-02", "2012-03-02", ["701"], ["700", "701"])]
    assert outcomes["one_owner"]["examples"] == [
        _example("DIS", 1, "2014-01-02", "2014-01-02", ["701"], ["701"]),
        _example("NEWA", 1, "2009-06-30", "2009-06-30", ["100"], ["100"]),
    ]
    assert outcomes["no_owner"]["examples"] == [_example("NEWA", 1, "2007-12-31", "2007-12-31")]
    assert sf1["unmatched_runs"] == {"10": 3, "100": 2, "400": 2}


def test_a_table_with_no_stamp_and_no_backup_leaves_two_possible_owners_unmatched(found):
    """300 is delisted, so its later rows stay its own until 92 days after 301 takes XYZ (2020-09-01)."""
    sf2 = found["tables"]["sf2"]
    assert (sf2["rows"], sf2["backup_read"], sf2["stamped"]) == (4, None, False)
    assert _counts(sf2) == {
        "one_owner": (2, 1), "proven_backup": (0, 0), "proven_stamp": (0, 0), "two_could_own": (2, 1),
        "proofs_disagree": (0, 0), "no_owner": (0, 0), "placeholder": (0, 0),
    }
    assert sf2["outcomes"]["one_owner"]["examples"] == [_example("XYZ", 2, "2012-01-03", "2020-09-02", ["300", "301"], ["300", "301"])]
    assert sf2["outcomes"]["two_could_own"]["examples"] == [_example("XYZ", 2, "2019-01-02", "2020-09-01", could=["300", "301"])]
    # 2019 and 2020 are 608 days apart: two runs, whatever the gap.
    assert sf2["unmatched_runs"] == {"10": 2, "100": 2, "400": 2}


def test_the_report_names_what_it_read(found):
    assert found["tables"]["events"] == {"missing": True}
    assert found["held_by_two"]["count"] == 1
    assert found["held_by_two"]["examples"][0]["ticker"] == "DUP"
    assert found["held_by_two"]["spans_not_checked"] == 0
    assert found["identity"] == [
        {"evidence": "numbered_key", "spans": 2, "securities": 2, "unidentified_holders": 0},
        {"evidence": "rename", "spans": 7, "securities": 3, "unidentified_holders": 2},
        {"evidence": "rename+tickers", "spans": 3, "securities": 3, "unidentified_holders": 0},
        {"evidence": "tickers", "spans": 7, "securities": 7, "unidentified_holders": 0},
    ]
    text = ti.as_text(found)
    assert "Tickers two securities held on one day: 1 (none expected)." in text
    assert "DUP: 500 and 501, 2008-01-02 to 2010-06-30 (overlap)" in text
    assert "            7 rows,       5 tickers: no known security could own them" in text
    assert "      ZOLD: 1 rows, 2010-01-04 to 2010-01-04; could own: unidentified" in text
    assert "events: no such table." in text


@pytest.mark.parametrize("pieces", [1, 2, 7])
def test_pieces_add_up_to_the_same_counts(local, pieces):
    """Each ticker is in exactly one piece, whatever their number."""
    found = ti.report(ti.read_only(local), TODAY, ("sep",), pieces=pieces, examples=5)["tables"]["sep"]
    assert _counts(found) == {
        "one_owner": (13, 9), "proven_backup": (1, 1), "proven_stamp": (1, 1), "two_could_own": (2, 1),
        "proofs_disagree": (0, 0), "no_owner": (7, 5), "placeholder": (2, 1),
    }
    assert found["unmatched_runs"] == {"10": 8, "100": 7, "400": 7}


def test_examples_are_the_largest_across_pieces():
    piece = {f"{part}_{o}": ([] if part == "examples" else 0) for o in ti.OUTCOMES for part in ("rows", "tickers", "examples")}
    piece.update({"rows": 0, "tickers": 0, **{f"runs_{gap}": 0 for gap in ti.RUN_GAPS}})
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
    assert local.query("SELECT count() FROM sep").result_rows == [(26,)]


def test_the_server_refuses_every_write_from_the_reports_client(server):
    """The command's client can't write even if its own code tried to: the server says no."""
    wrapped = ti.read_only(server)
    assert wrapped.query("SELECT count() FROM sep").result_rows == [(26,)]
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
    assert wrapped.query("SELECT count() FROM sep").result_rows == [(26,)]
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
