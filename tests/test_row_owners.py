"""Who owns each row a load wrote, and whether the load counts (issue #1531, ADR 0142), on made-up rows.

``judge_load`` runs on a private ClickHouse server, as the daily job would reach it, with the load's downloaded files in a
temporary folder. Each expected answer is worked out by hand from the rules.
"""

from __future__ import annotations

import gzip
import json
import os
import shutil
import signal
import sys
import time
import uuid
import zipfile
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from sigmarail import fundamentals_renames as fr, load, row_owners, sharadar_client, ticker_identity as ti
from sigmarail.config import app_config, get_database_config
from sigmarail.sql_script import split_sql_statements
from tests.support.clickhouse_server import free_port, own_database, private_server
from tests.support.fundamentals_local import needs_local
from tests.support.ticker_gate import raw_table_ddl

TODAY = date(2026, 12, 1)
OPERATIONS = Path(ti.__file__).parent / "sql" / "operations"
KEYS = {t.name: ("ticker", *t.key) for t in ti.TABLES}
#: What a row's other key columns hold where a test does not say.
FILL = {"dimension": "ARQ", "ownername": "A PERSON", "formtype": "4", "rownum": "1", "investorid": "7", "securitytype": "SHR"}

# table, permaticker, ticker, isdelisted, firstpricedate, lastpricedate, firstquarter
LISTED = [
    ("SEP", "500", "DUP1", "Y", "2000-01-03", "2010-06-30", "2000-03-31"),   # held DUP until it was delisted ...
    ("SEP", "501", "DUP", "N", "2008-01-02", "2026-11-30", "2008-03-31"),    # ... and this one holds it today
    ("SEP", "301", "HELD", "N", "2020-06-01", "2026-11-30", "2020-06-30"),
    ("SEP", "302", "RVW", "N", "2010-01-04", "2026-11-30", "2010-03-31"),
    ("SEP", "30", "TWO", "N", "2010-01-04", "2026-11-30", "2010-03-31"),
    ("SFP", "31", "TWO", "N", "2015-01-02", "2026-11-30", ""),
    ("SEP", "10", "OWN", "N", "2010-01-04", "2026-11-30", "2010-03-31"),
    ("SEP", "11", "BAD", "N", "2010-01-04", "2026-11-30", "2010-03-31"),     # events has a row of 2001
    ("SEP", "12", "ERL", "N", "2010-01-04", "2026-11-30", "2010-03-31"),
]
# date, ticker, contraticker, action
ACTIONS = [
    ("2019-01-03", "LATER", "LST", "listed"), ("2019-01-02", "DEL", "N/A", "delisted"),
    ("2019-01-03", "NEXT", "REN", "tickerchangefrom"), ("2019-01-03", "NEXT", "NEXT", "tickerchangeto"),
]
# The stored placeholders: ticker, first day, last day.
STORED = [
    ("HELD", "2004-03-01", "2004-03-05"), ("HELD", "2004-03-20", "2004-03-22"), ("RVW", "2012-03-01", "2012-03-05"),
]
SENT = {
    "sep": [
        ("DUP", "2009-05-05"), ("DUP1", "2005-01-04"), ("DUP1", "2012-01-04"),
        ("HELD", "2020-06-01"), ("HELD", "2003-01-02"),
        ("HELD", "2004-02-20"),                                               # ten days before the first stored run
        ("HELD", "2004-03-03"), ("HELD", "2004-03-12"), ("HELD", "2004-03-30"), ("HELD", "2004-04-10"),
        ("RVW", "2012-03-02"), ("RVW", "2012-03-07"),
        ("TWO", "2026-11-27"),
        ("GONE", "2010-01-04"), ("GONE", "2010-01-14"), ("GONE", "2010-01-25"),
        *((name, day) for name in ("LST", "DEL", "REN") for day in ("2019-01-02", "2019-01-03")),
    ],
    "events": [("GONE", "2010-01-04"), ("GONE", "2010-04-14"), ("GONE", "2010-07-24"), ("ERL", "2007-06-29")],
    "sf1": [("OWN", "2009-03-31"), ("BAD", "2009-03-31"), ("BAD", "2010-06-30")],
}


@pytest.fixture(scope="module")
def native():
    return free_port()


@pytest.fixture(scope="module")
def port(tmp_path_factory, native):
    with private_server(tmp_path_factory.mktemp("clickhouse"), native) as port:
        yield port


@contextmanager
def _world(port, listed=LISTED, actions=(), stored=()):
    """The nine tables, empty, with these securities, actions and stored placeholders."""
    statements = [raw_table_ddl(t) for t in ("tickers", "actions", *KEYS)]
    for name in ("price_renames.sql", "fundamentals_renames.sql"):
        statements += [s + ";\n" for s in split_sql_statements((OPERATIONS / name).read_text())]
    statements += [fr.backup_ddl(t) + ";\n" for t in fr.COVERED_TABLES]
    statements += split_sql_statements((OPERATIONS.parent / "schema" / "012-schema-ticker_identity.sql").read_text())
    statements.append(
        "INSERT INTO tickers (`table`, permaticker, ticker, isdelisted, firstpricedate, lastpricedate, firstquarter, "
        f"lastupdated) VALUES {_values([(*row, '2026-11-27') for row in listed])}")
    if actions:
        statements.append(f"INSERT INTO actions (date, ticker, contraticker, action) VALUES {_values(actions)}")
    if stored:
        names = [f"UNKNOWN:SEP:{ticker}:{first}" for ticker, first, _ in stored]
        rows = [(name, name, first, last, "unidentified") for name, (_, first, last) in zip(names, stored)]
        statements.append(f"INSERT INTO ticker_identity (permaticker, ticker, held_from, held_to, evidence) VALUES {_values(rows)}")
    with own_database(port, f"o_{uuid.uuid4().hex}") as client:
        for statement in statements:
            client.command(statement)
        yield client


def _values(rows):
    return ", ".join("(" + ", ".join(f"'{v}'" for v in row) + ")" for row in rows)


def _full(table, rows):
    """Each (ticker, date) as its whole key."""
    return [(t, d, *({"reportperiod": d, **FILL}[k] for k in KEYS[table][2:])) for t, d in rows]


def _load(client, folder, sent, *, stored=None, suffix=""):
    """What a load does: the vendor's rows in files, and the same rows, or ``stored``, in the tables."""
    files = {}
    for table, rows in sent.items():
        path = folder / f"SHARADAR_{table.upper()}_2026-11-30.csv{suffix}"
        lines = [KEYS[table], *_full(table, rows)]
        with (gzip.open if suffix else open)(path, "wt") as out:
            out.write("".join(",".join((*line, "x")) + "\n" for line in lines))
        files[table] = [str(path)]
        rows = rows if stored is None else stored.get(table, [])
        if rows:
            client.command(f"INSERT INTO {table} ({', '.join(KEYS[table])}) VALUES {_values(_full(table, rows))}")
    return files


def _judge(client, files, prices=(), fundamentals=()):
    return row_owners.judge_load(client, TODAY, files, {"prices": list(prices), "fundamentals": list(fundamentals)})


def _given(report, table, *tickers):
    """What each ticker's rows were given: ticker, security or placeholder, reason, rows, first day, last day."""
    return sorted(
        (e["ticker"], e.get("permaticker") or e["placeholder"], e["reason"], e["rows"], e["first_date"], e["last_date"])
        for e in report["tables"][table]["tickers"] if not tickers or e["ticker"] in tickers)


@pytest.fixture(scope="module")
def judged(port, tmp_path_factory):
    with _world(port, LISTED, ACTIONS, STORED) as client:
        client.command("INSERT INTO events (ticker, date) VALUES ('BAD', '2001-05-01')")
        files = _load(client, tmp_path_factory.mktemp("files"), SENT)
        before = _contents(client)
        first = _judge(client, files)
        yield {"report": first, "again": _judge(client, files), "before": before, "after": _contents(client)}


def _contents(client):
    return {t: client.query(f"SELECT * FROM {t} ORDER BY ALL").result_rows for t in (*KEYS, "ticker_identity")}


@needs_local
@pytest.mark.parametrize("table, ticker, given", [
    # An earlier company held DUP on that day too. The row is the current holder's all the same.
    ("sep", "DUP", [("501", "current_holder", 1, "2009-05-05", "2009-05-05")]),
    # A delisted security is a holder, and its life ends with its prices.
    ("sep", "DUP1", [("500", "current_holder", 1, "2005-01-04", "2005-01-04"),
                     ("UNKNOWN:SEP:DUP1:2012-01-04", "outside_life", 1, "2012-01-04", "2012-01-04")]),
    ("sep", "HELD", [
        ("301", "current_holder", 1, "2020-06-01", "2020-06-01"),
        ("UNKNOWN:SEP:HELD:2003-01-02", "outside_life", 1, "2003-01-02", "2003-01-02"),
        # Ten days before the first stored run, and between the two: that joins them, and takes the earlier.
        ("UNKNOWN:SEP:HELD:2004-03-01", "outside_life", 2, "2004-02-20", "2004-03-12"),
        ("UNKNOWN:SEP:HELD:2004-03-01", "stored_run", 1, "2004-03-03", "2004-03-03"),
        ("UNKNOWN:SEP:HELD:2004-03-20", "outside_life", 1, "2004-03-30", "2004-03-30"),
        ("UNKNOWN:SEP:HELD:2004-04-10", "outside_life", 1, "2004-04-10", "2004-04-10"),   # eleven days later
    ]),
    # In a stored run even though 302 could own it. The next row is 302's, which ends the run.
    ("sep", "RVW", [("302", "current_holder", 1, "2012-03-07", "2012-03-07"),
                    ("UNKNOWN:SEP:RVW:2012-03-01", "stored_run", 1, "2012-03-02", "2012-03-02")]),
    ("sep", "TWO", [("UNKNOWN:SEP:TWO:2026-11-27", "two_current_holders", 1, "2026-11-27", "2026-11-27")]),
    # Ten days apart is one run and eleven is two. For fundamentals that is 100 and 101.
    ("sep", "GONE", [("UNKNOWN:SEP:GONE:2010-01-04", "no_current_holder", 2, "2010-01-04", "2010-01-14"),
                     ("UNKNOWN:SEP:GONE:2010-01-25", "no_current_holder", 1, "2010-01-25", "2010-01-25")]),
    ("events", "GONE", [("UNKNOWN:EVENTS:GONE:2010-01-04", "no_current_holder", 2, "2010-01-04", "2010-04-14"),
                        ("UNKNOWN:EVENTS:GONE:2010-07-24", "no_current_holder", 1, "2010-07-24", "2010-07-24")]),
    # A listing, a delisting and a rename each end a run.
    *(("sep", name, [(f"UNKNOWN:SEP:{name}:{day}", "no_current_holder", 1, day, day) for day in ("2019-01-02", "2019-01-03")])
      for name in ("LST", "DEL", "REN")),
    # Fundamentals start two years before the first price. Those rows also need the ownership terms, and BAD's fail:
    # nobody known could own its row of 2001.
    ("sf1", "OWN", [("10", "current_holder", 1, "2009-03-31", "2009-03-31")]),
    ("events", "ERL", [("UNKNOWN:EVENTS:ERL:2007-06-29", "outside_life", 1, "2007-06-29", "2007-06-29")]),
    ("sf1", "BAD", [("11", "current_holder", 1, "2010-06-30", "2010-06-30"),
                    ("UNKNOWN:SF1:BAD:2009-03-31", "start_unproven", 1, "2009-03-31", "2009-03-31")]),
])
def test_each_new_row_has_a_security_or_a_placeholder_with_its_reason(judged, table, ticker, given):
    assert _given(judged["report"], table, ticker) == [(ticker, *row) for row in given]


@needs_local
def test_each_table_adds_up_and_conflicts_are_named(judged):
    report = judged["report"]
    sep = report["tables"]["sep"]
    assert (sep["rows"], sep["with_security"], sep["security_by"]) == (22, 4, {"current_holder": 4})
    assert sep["unknown"] == {"outside_life": 6, "stored_run": 2, "two_current_holders": 1, "no_current_holder": 9}
    # DUP1 1, HELD 2, TWO 1, GONE 2, and 2 each for LST, DEL and REN.
    assert (sep["new_placeholders"], sep["unaccounted"], sep["adds_up"]) == (12, {}, True)
    assert sep["review"] == [
        {"ticker": "RVW", "date": "2012-03-02", "placeholder": "UNKNOWN:SEP:RVW:2012-03-01", "permaticker": "302"}]
    assert report["two_current_holders"] == {"TWO": ["30", "31"]}
    assert report["last_session"] == "2026-11-27"


@needs_local
def test_a_second_run_answers_the_same_and_neither_writes(judged):
    assert judged["again"] == judged["report"]
    assert judged["after"] == judged["before"]


@needs_local
def test_a_sent_key_that_is_not_stored_is_unaccounted_for_unless_a_rename_replaced_it(port, tmp_path):
    with _world(port) as client:
        client.command(
            "INSERT INTO price_history_backup (source_table, ticker, date, new_ticker, rename_date, reason) VALUES "
            "('sep', 'OLD', '2015-01-05', 'OWN', '2015-06-01', 'superseded'), ('sfp', 'OWN', '2015-01-07', 'X', '2015-06-01', 'moved')")
        # OLD's row was replaced, and OWN's of 2015-01-07 only in the other table.
        sent = {"sep": [("OWN", "2015-01-05"), ("OLD", "2015-01-05"), ("OWN", "2015-01-07")]}
        files = _load(client, tmp_path, sent, stored={"sep": [("OWN", "2015-01-05")]}, suffix=".gz")
        sep = _judge(client, files)["tables"]["sep"]
    assert (sep["rows"], sep["with_security"], sep["replaced"], sep["unaccounted"]) == (2, 1, 1, {"not_stored": 1})
    assert (sep["not_stored"], sep["adds_up"]) == (["OWN 2015-01-07"], True)


@needs_local
def test_a_row_sent_twice_counts_once(port, tmp_path):
    with _world(port) as client:
        files = _load(client, tmp_path, {"sf2": [("OWN", "2015-01-05"), ("OWN", "2015-01-05")]})
        sf2 = _judge(client, files)["tables"]["sf2"]
    assert (sf2["rows"], sf2["with_security"], sf2["adds_up"]) == (1, 1, True)


# 60 was RP, then RO, then RN. The closes of RO and RN differ on two of their three shared days, so rule 6 keeps RO apart.
CHAIN = [("SEP", "60", "RN", "N", "2000-01-03", "2026-11-30", "2000-03-31"), ("SEP", "61", "MN", "N", "2000-01-03", "2026-11-30", "2000-03-31")]
CHAIN_ACTIONS = [
    (day, new, *row) for day, new, old in (("2012-03-01", "RO", "RP"), ("2014-05-01", "RN", "RO"), ("2014-05-01", "MN", "MO"))
    for row in ((old, "tickerchangefrom"), (new, "tickerchangeto"))]


@needs_local
def test_the_rows_a_rename_moved_in_this_load_are_judged_by_rules_4_and_6(port, tmp_path):
    with _world(port, CHAIN, CHAIN_ACTIONS) as client:
        client.command(
            "INSERT INTO sep (ticker, date, close) VALUES ('RO', '2013-01-02', 1), ('RO', '2013-01-03', 2), ('RO', '2013-01-04', 3), "
            "('RN', '2013-01-02', 9), ('RN', '2013-01-03', 9), ('RN', '2013-01-04', 3), ('RO', '2011-01-04', 5), "
            "('MN', '2011-01-04', 5), ('MN', '2011-01-05', 5), ('MN', '2011-01-06', 5)")
        moved = [("sep", "RP", "2011-01-04", "RO", "2012-03-01"), ("sep", "MO", "2011-01-04", "MN", "2014-05-01"),
                 ("sep", "MO", "2011-01-05", "MN", "2014-05-01"), ("sep", "MX", "2011-01-06", "MN", "2014-05-01")]
        client.command(
            "INSERT INTO price_history_backup (source_table, ticker, date, new_ticker, rename_date, reason) VALUES "
            + _values([(*row, "moved") for row in moved]))
        client.command(
            "INSERT INTO price_rename_log (source_table, rename_date, old_ticker, new_ticker) VALUES "
            "('sep', '2012-03-01', 'RP', 'RO'), ('sep', '2014-05-01', 'MO', 'MN'), ('sep', '2014-05-01', 'MX', 'MN')")
        # The vendor sent one of MN's moved days again. It counts once, as a new row.
        files = _load(client, tmp_path, {"sep": [("MN", "2011-01-05")]}, stored={})
        report = _judge(client, files, prices=[("RP", "RO", "2012-03-01"), ("MO", "MN", "2014-05-01")])
    assert _given(report, "sep") == [
        ("MN", "61", "current_holder", 1, "2011-01-05", "2011-01-05"),
        ("MN", "61", "one_owner", 1, "2011-01-04", "2011-01-04"),
        ("RO", "UNKNOWN:SEP:RO:2011-01-04", "refused_rename", 1, "2011-01-04", "2011-01-04"),
    ]
    assert (report["tables"]["sep"]["rows"], report["tables"]["sep"]["adds_up"]) == (3, True)


@needs_local
def test_fundamentals_a_rename_moved_in_this_load_are_judged_too(port, tmp_path):
    with _world(port, CHAIN, CHAIN_ACTIONS) as client:
        client.command("INSERT INTO events (ticker, date) VALUES ('MN', '2011-01-04')")
        client.command("INSERT INTO events_rename_backup (ticker, date, new_ticker, rename_date, reason) "
                       "VALUES ('MO', '2011-01-04', 'MN', '2014-05-01', 'moved')")
        client.command("INSERT INTO fundamentals_rename_log (source_table, rename_date, old_ticker, new_ticker) "
                       "VALUES ('events', '2014-05-01', 'MO', 'MN')")
        report = _judge(client, {}, fundamentals=[("MO", "MN", "2014-05-01")])
    assert _given(report, "events") == [("MN", "61", "one_owner", 1, "2011-01-04", "2011-01-04")]


def test_a_row_a_known_security_owns_ends_a_run():
    (sf1,) = [t for t in ti.TABLES if t.name == "sf1"]
    days = [date(2012, 3, 31), date(2012, 5, 15)]
    first, second = (f"UNKNOWN:SF1:AB:{day}" for day in days)
    assert row_owners.placeholders(sf1, "AB", days, []) == {days[0]: first, days[1]: first}
    assert row_owners.placeholders(sf1, "AB", days, [], owned=[date(2012, 4, 30)]) == {days[0]: first, days[1]: second}


def _found(session="2026-11-30", unaccounted=None, adds_up=True):
    return {"last_session": session, "tables": {"sep": {"unaccounted": unaccounted or {}, "adds_up": adds_up}}}


BEFORE = {"code": "a", "in_a_row": 2, "session": "2026-11-27"}


@pytest.mark.parametrize("found, before, code, counts, in_a_row, session, why", [
    (_found(), BEFORE, "a", True, 3, "2026-11-30", ""),
    (_found(), {}, "a", True, 1, "2026-11-30", ""),
    # No later session: neither counted nor broken, even with rows unaccounted for.
    (_found("2026-11-27"), BEFORE, "a", False, 2, "2026-11-27", "it brought no price session after 2026-11-27"),
    (_found(unaccounted={"not_stored": 2}), BEFORE, "a", False, 0, "2026-11-27", "sep has 2 rows unaccounted for"),
    (_found(adds_up=False), BEFORE, "a", False, 0, "2026-11-27", "sep's rows don't add up"),
    (_found(), BEFORE, "b", True, 1, "2026-11-30", "the first since the matching code changed"),
])
def test_which_loads_count(found, before, code, counts, in_a_row, session, why):
    assert row_owners.count_load(found, before, code) == {
        "code": code, "counts": counts, "in_a_row": in_a_row, "session": session, "why": why}


# The whole load: ``main()`` as the daily job runs it, with a real server, files and processes. Only the vendor is made up.

def _raises(*_):
    raise ValueError("the step broke")


def _is_killed(*_):
    os.kill(os.getpid(), signal.SIGKILL)


def _never_ends(*_):
    time.sleep(600)


PRICED = {"open": 5, "high": 5, "low": 5, "close": 5, "volume": 100, "closeadj": 5, "closeunadj": 5, "lastupdated": "2026-11-30"}


@pytest.fixture
def daily(port, native, tmp_path, monkeypatch):
    """Run the daily load on a database of its own. ``sent`` is what the vendor has by table, and ``refused`` a table it fails."""
    monkeypatch.setattr(app_config, "mode", "prod")
    monkeypatch.setattr(app_config, "_config_cache", None)
    with _world(port) as client:
        # Each table has a day stored, from which the load goes on.
        for table in ("sf3b", "sp500"):
            client.command(raw_table_ddl(table))
        client.command("INSERT INTO sf3b (date) VALUES ('2026-11-27')")
        for table in KEYS:
            stamp = ", lastupdated" if table in ("sep", "sfp", "sf1", "metrics") else ""
            client.command(f"INSERT INTO {table} (ticker, date{stamp}) VALUES ('OWN', '2026-11-27'{', now()' if stamp else ''})")
        client.command("INSERT INTO actions (date, ticker, action) VALUES ('2026-11-27', 'OWN', 'dividend')")
        client.command("INSERT INTO sp500 (date, ticker, action) VALUES ('2026-11-27', 'OWN', 'added')")
        for name, value in {
            "HOME": tmp_path, "DATA_ROOT": tmp_path / "data", "LOG_DIR": tmp_path / "logs", "SHARADAR_API_KEY": "none",
            "DATABASE_HOST": "127.0.0.1", "DATABASE_HTTP_PORT": port, "DATABASE_PORT": native, "DATABASE_USER": "loader",
            "DATABASE_PASSWORD": "for-tests", "DATABASE_NAME": client.database,
        }.items():
            monkeypatch.setenv(f"SIGMARAIL_{name}", str(value))
        monkeypatch.setattr(sys, "argv", ["load", "--download", "--backup", "--mode", "prod", "--apply-renames"])
        assert (get_database_config().http_port, get_database_config().database) == (port, client.database)
        # The load runs ``clickhouse-client``. The binary is that program when it is called by that name.
        native_client = tmp_path / "clickhouse-client"
        native_client.symlink_to(shutil.which("clickhouse"))
        monkeypatch.setenv("CLICKHOUSE_CLIENT", str(native_client))
        seen, judge = [], load.report_row_owners

        def watched(*args):
            before = _contents(client)
            judge(*args)
            seen.append(_contents(client) == before)

        monkeypatch.setattr(load, "report_row_owners", watched)

        def run(sent, refused=None):
            def get(url, **_):
                table = url.rsplit("/", 1)[1]
                rows = sent.get(table.lower(), [])
                status = 400 if table.lower() == refused else 200
                body = {"data": rows}
                return SimpleNamespace(
                    status_code=status, reason="refused", headers={}, content=json.dumps(body).encode(), json=lambda: body)

            monkeypatch.setattr(sharadar_client.requests, "get", get)
            seen.clear()
            code = load.main()
            reports = [json.loads(p.read_text()) for p in sorted((tmp_path / "logs" / "identity").glob("*.json"))]
            zips = sorted((tmp_path / "data" / "backup").glob("*.zip"))
            return SimpleNamespace(
                code=code, unchanged=list(seen), reports=reports,
                backed_up=[name for path in zips for name in zipfile.ZipFile(path).namelist()])

        yield run


def _price(day):
    return {"ticker": "OWN", "date": day, **PRICED}


@needs_local
def test_a_daily_load_counts_once_for_each_new_session(daily, capsys):
    ran = daily({"sep": [_price("2026-11-30")]})
    assert (ran.code, ran.unchanged, len(ran.backed_up)) == (0, [True], 1)
    assert [(e["permaticker"], e["rows"], e["first_date"]) for e in ran.reports[0]["tables"]["sep"]["tickers"]] == [("10", 1, "2026-11-30")]
    assert "NEW ROWS' OWNERS: this load counts, 1 of 5 in a row" in capsys.readouterr().out
    again = daily({"sep": [_price("2026-11-30")]})
    assert (again.code, again.unchanged) == (0, [True])
    assert [(r["count"]["counts"], r["count"]["in_a_row"]) for r in again.reports] == [(True, 1), (False, 1)]


@needs_local
@pytest.mark.parametrize("breaks, seconds, says", [
    (_raises, 120, "the step broke"), (_is_killed, 120, "exit code -9"), (_never_ends, 8, "was stopped after 8 seconds"),
])
def test_a_failure_of_the_owner_step_changes_nothing_and_fails_nothing(daily, monkeypatch, capsys, breaks, seconds, says):
    monkeypatch.setattr(row_owners, "judge_load", breaks)
    monkeypatch.setattr(row_owners, "JUDGE_SECONDS", seconds)
    ran = daily({"sep": [_price("2026-11-30")]})
    assert (ran.code, ran.unchanged, len(ran.backed_up), ran.reports) == (0, [True], 1, [])
    (line,) = [line for line in capsys.readouterr().out.splitlines() if line.startswith("NEW ROWS' OWNERS")]
    assert line.startswith("NEW ROWS' OWNERS FAILED, so this load does not count: ") and says in line


@needs_local
def test_a_load_with_a_failed_download_does_not_count(daily, capsys):
    ran = daily({"sep": [_price("2026-11-30")]}, refused="events")
    assert (ran.code, ran.unchanged, ran.reports) == (1, [], [])
    assert "NEW ROWS' OWNERS: this load does not count, because" in capsys.readouterr().out
