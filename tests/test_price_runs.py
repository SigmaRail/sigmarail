"""Recover the price loads' adjustments: finish, give up, put back or accept (ADR 0131, #1682).

The command runs as a person runs it, on a real ClickHouse and the real CSV loader, with made-up tickers.
"""

from __future__ import annotations

import shutil
import threading
import uuid
from datetime import date, timedelta

import pytest

from sigmarail import database, price_adjustment as pa, price_renames, price_runs
from sigmarail.config import app_config
from tests.support.clickhouse_server import free_port, own_database, private_server
from tests.support.fundamentals_local import needs_local
from tests.support.ticker_gate import raw_table_ddl
from tests.test_price_adjustment import EDGE, OLDER, SERVED, TODAY, Stopped, World, vendor

pytestmark = needs_local

FILE = "SHARADAR_SEP.csv"
YES = "the owner said yes"


@pytest.fixture(scope="module")
def ports(tmp_path_factory):
    native = free_port()
    with private_server(tmp_path_factory.mktemp("clickhouse"), native) as port:
        yield port, native


@pytest.fixture
def world(ports, monkeypatch, tmp_path):
    monkeypatch.setattr(app_config, "mode", "prod")  # reads the environment below, which names only this test's server
    monkeypatch.setattr(app_config, "_config_cache", None)
    with own_database(ports[0], f"n_{uuid.uuid4().hex}") as client:
        for name, value in {
            "HOME": tmp_path, "DATA_ROOT": tmp_path / "data", "DATABASE_HOST": "127.0.0.1", "DATABASE_HTTP_PORT": ports[0],
            "DATABASE_PORT": ports[1], "DATABASE_USER": "loader", "DATABASE_PASSWORD": "for-tests",
            "DATABASE_NAME": client.database, "UPDATE_LOCK_FILE": tmp_path / "update.lock",
        }.items():
            monkeypatch.setenv(f"SIGMARAIL_{name}", str(value))
        monkeypatch.delenv(price_runs.APPROVAL, raising=False)
        (tmp_path / "data").mkdir()
        (tmp_path / "clickhouse-client").symlink_to(shutil.which("clickhouse"))
        monkeypatch.setenv("CLICKHOUSE_CLIENT", str(tmp_path / "clickhouse-client"))
        world = World(client)
        monkeypatch.setattr(database, "get_client", lambda: world.client)
        world.data = tmp_path / "data"
        yield world


def _file(world, name=FILE, *, px=2.0):
    """SPLT split 1 for 2 today (at ``px`` 2) and DIVD paid 2%."""
    text = vendor("SPLT", px=px, tr=px) + vendor("DIVD", tr=0.98).split("\n", 1)[1]
    (world.data / name).write_text(text, encoding="utf-8")


def _start(world):
    world.store("SPLT", OLDER + SERVED[:-1])
    world.store("DIVD", OLDER + SERVED[:-1])
    world.event("SPLT", TODAY, "split", 0.5)
    world.pays("DIVD", 0.98)
    _file(world)


def _whole(world):
    _start(world)
    assert world.load(vendor("OTHR", [TODAY]), insert=database.load_single_csv).adjusted == ["DIVD", "SPLT"]
    return _run(world)


def _run(world, state="ready", kind="load"):
    return world.real.query("SELECT max(run_id) FROM price_adjustment_run "
                            f"WHERE state = '{state}' AND kind = '{kind}'").result_rows[0][0]


def _stopped(world, *, scaled=False):
    """A load that ended before the file reached ``sep``, or after some older rows were ``scaled``. Its copy of the file is gone."""
    _start(world)
    if scaled:
        command = world.client.command

        def dies(sql, **kw):
            command(sql, **kw)
            if sql.startswith("INSERT INTO sep "):
                raise Stopped

        world.client.command = dies
        with pytest.raises(Stopped):
            world.load(vendor("OTHR", [TODAY]), insert=database.load_single_csv)
        world.client.command = command
    else:
        assert world.load(vendor("OTHR", [TODAY]),
                          insert=lambda f, t: t != "sep" and database.load_single_csv(f, t)).loaded is False
    world.real.command("TRUNCATE TABLE sep_incoming")
    return _run(world)


def closes(world, days=OLDER):
    return {t: world.rows(t, days, columns="close, closeadj") for t in ("SPLT", "DIVD")}


BEFORE = {"SPLT": [(100, 100)] * 3, "DIVD": [(100, 100)] * 3}
AFTER = {"SPLT": [(200, 200)] * 3, "DIVD": [(100, 98)] * 3}
# The older rows are written a part at a time, so a load can end with only the first ones on the new basis.
PARTLY = {"SPLT": [(200, 200), (100, 100), (100, 100)], "DIVD": [(100, 98), (100, 100), (100, 100)]}


# --- a stopped load ---------------------------------------------------------------


def test_the_error_names_the_two_commands_that_recover(world):
    run = _stopped(world)
    before = world.all()
    with pytest.raises(pa.AdjustmentError) as error:
        world.load(vendor("OTHR", [TODAY]))
    assert f"sigmarail-price-runs --finish {run} --file {FILE} --apply" in str(error.value)
    assert f"sigmarail-price-runs --abandon {run} --apply" in str(error.value)
    assert world.all() == before


@pytest.mark.parametrize("scaled", [False, True])
def test_finish_completes_the_load_from_its_file(world, capsys, scaled):
    run = _stopped(world, scaled=scaled)
    assert price_runs.main(["--finish", run, "--file", FILE, "--apply"]) == 0
    assert "OLDER SEP ROWS: 2 ticker(s) put on the vendor's new basis" in capsys.readouterr().out
    assert closes(world) == AFTER and world.rows("SPLT", [EDGE, TODAY], columns="close") == [(200,)] * 2
    assert pa.open_runs(world.client, "sep") == []
    assert world.load(vendor("OTHR", [TODAY])).adjusted == []


def test_finish_refuses_another_file(world, capsys):
    run = _stopped(world)
    before = world.all()
    _file(world, "SHARADAR_SEP_2.csv")
    assert price_runs.main(["--finish", run, "--file", "SHARADAR_SEP_2.csv", "--apply"]) == 2
    assert f"run {run} loaded {FILE}, not SHARADAR_SEP_2.csv. Nothing was changed" in capsys.readouterr().err
    _file(world, px=4.0)  # the right name and as many rows, with other prices
    assert price_runs.main(["--finish", run, "--file", FILE, "--apply"]) == 2
    assert f"{FILE} does not hold the rows that run {run} loaded. No price was changed" in capsys.readouterr().err
    (world.data / FILE).unlink()
    assert price_runs.main(["--finish", run, "--file", FILE, "--apply"]) == 2
    assert world.all() == before and [r[0] for r in pa.open_runs(world.client, "sep")] == [run]


@pytest.mark.parametrize("scaled", [False, True])
def test_abandon_puts_the_older_rows_back_and_holds_the_tickers(world, monkeypatch, capsys, scaled):
    run = _stopped(world, scaled=scaled)
    assert closes(world) == (PARTLY if scaled else BEFORE)
    monkeypatch.setenv(price_runs.APPROVAL, YES)
    assert price_runs.main(["--abandon", run, "--apply"]) == 0
    assert "download and load it again. 2 ticker(s) are held" in capsys.readouterr().out
    assert closes(world) == BEFORE and pa.open_runs(world.client, "sep") == []
    note = f"before {EDGE}: run {run} was given up; its older rows are as they were before the load"
    assert pa.check_open(world.client, "sep").held == [f"DIVD {note}", f"SPLT {note}"]
    if not scaled:  # the file never reached the table, so loading it again does all of it
        assert world.load(vendor("OTHR", [TODAY]), insert=database.load_single_csv).adjusted == ["DIVD", "SPLT"]
        assert closes(world) == AFTER


def test_a_new_event_after_abandoning_a_half_loaded_file_does_not_scale_the_older_rows(world, monkeypatch):
    """The file's rows are stored at x2 and the older ones went back to x1, so a later x0.98 is not the whole factor."""
    run = _stopped(world, scaled=True)
    monkeypatch.setenv(price_runs.APPROVAL, YES)
    assert price_runs.main(["--abandon", run, "--apply"]) == 0
    ex = TODAY + timedelta(days=1)
    world.pays("SPLT", 0.98, 200, ex)
    report = world.load(World.csv("SPLT", [*SERVED, ex], lambda d: 100.0, 2, 1.96, 1, "2026-12-19 00:00:00"))
    assert report.adjusted == [] and closes(world) == BEFORE
    assert any(x.startswith(f"SPLT before {EDGE}: run {run} was given up") and "closeadj x0.98" in x for x in report.held)


def test_abandon_does_not_use_a_damaged_copy(world, monkeypatch, capsys):
    run = _stopped(world, scaled=True)
    world.real.command("ALTER TABLE price_adjustment_rows UPDATE close = 1 WHERE ticker = 'SPLT' SETTINGS mutations_sync = 1")
    monkeypatch.setenv(price_runs.APPROVAL, YES)
    assert price_runs.main(["--abandon", run, "--apply"]) == 0
    assert "its older rows may be partly rescaled, and their saved copy is damaged" in capsys.readouterr().out
    assert closes(world) == PARTLY and pa.open_runs(world.client, "sep") == []


# --- putting a finished run back ----------------------------------------------------


def test_restore_puts_the_rows_back_and_can_itself_be_undone(world, monkeypatch, capsys):
    _start(world)
    before = world.rows("SPLT", OLDER)
    world.load(vendor("OTHR", [TODAY]), insert=database.load_single_csv)
    run, after = _run(world), world.all()
    monkeypatch.setenv(price_runs.APPROVAL, YES)
    assert price_runs.main(["--restore", run, "--apply"]) == 0
    back = _run(world, kind="restore")
    out = capsys.readouterr().out
    assert f"To undo this: --restore {back}" in out
    # The rows are wrong again, and it says so.
    assert f"SPLT {EDGE} (close x2, closeadj/close x1)" in out
    assert world.rows("SPLT", OLDER) == before and closes(world) == BEFORE
    assert price_runs.main(["--restore", back, "--apply"]) == 0
    assert world.all() == after


def test_restore_of_named_tickers_leaves_the_others(world):
    run = _whole(world)
    price_runs.restore_run(world.client, run, ["divd"])
    assert closes(world) == {"SPLT": AFTER["SPLT"], "DIVD": BEFORE["DIVD"]}
    with pytest.raises(pa.AdjustmentError, match="changed no rows of OTHR"):
        price_runs.restore_run(world.client, run, ["SPLT", "OTHR"])
    assert closes(world)["SPLT"] == AFTER["SPLT"]


def test_restore_refuses_rows_that_were_changed_since(world):
    run = _whole(world)
    world.store("SPLT", OLDER[:1], px=3, tr=3)
    before = world.all()
    with pytest.raises(pa.AdjustmentError, match=r"changed again after the run: SPLT \(1 rows\)"):
        price_runs.restore_run(world.client, run)
    assert world.all() == before
    price_runs.restore_run(world.client, run, ["DIVD"])
    assert closes(world)["DIVD"] == BEFORE["DIVD"]


def test_restore_refuses_a_damaged_copy(world):
    run = _whole(world)
    world.real.command("ALTER TABLE price_adjustment_rows UPDATE volume = 1 WHERE ticker = 'SPLT' SETTINGS mutations_sync = 1")
    before = world.all()
    with pytest.raises(pa.AdjustmentError, match="their values have changed"):
        price_runs.restore_run(world.client, run)
    assert world.all() == before


def test_a_stopped_restore_is_finished_by_the_next_load(world):
    run = _whole(world)
    command = world.client.command

    def dies(sql, **kw):
        if sql.startswith("INSERT INTO sep "):
            raise Stopped
        command(sql, **kw)

    world.client.command = dies
    with pytest.raises(Stopped):
        price_runs.restore_run(world.client, run)
    world.client.command = command
    assert closes(world) == AFTER
    world.load(vendor("OTHR", [TODAY]))
    assert closes(world) == BEFORE


# --- accepting, listing and the command's refusals ------------------------------------


def test_accept_stops_the_reports_of_that_item_only(world, monkeypatch, capsys):
    for ticker in ("OLDB", "OLDC"):
        world.store(ticker, OLDER, tr=0.8)
    world.load(vendor("OLDB"), vendor("OLDC"))
    assert price_runs.main([]) == 0
    line = f"  break: OLDB {EDGE} (close x1, closeadj/close x1.25)"
    assert line in capsys.readouterr().out.splitlines()
    monkeypatch.setenv(price_runs.APPROVAL, YES)
    assert price_runs.main(["--accept", f"sep:OLDB:{EDGE}", "--apply"]) == 0
    assert line in capsys.readouterr().out.splitlines()
    assert pa.check_recent(world.client, "sep").problems == [f"OLDC {EDGE} (close x1, closeadj/close x1.25)"]
    assert [(i.ticker, i.note) for i in pa.read_items(world.client, "sep", ("accepted",))] == [("OLDB", YES)]
    assert price_runs.main(["--accept", f"sep:OLDB:{EDGE}", "--apply"]) == 2


def test_the_list_names_the_stopped_run_and_the_copy(world, capsys):
    assert price_runs.main([]) == 0
    assert capsys.readouterr().out == "No price load has recorded a run yet.\n"
    run = _stopped(world)
    writes = world.client.writes
    assert price_runs.main(["--abandon", run]) == 0
    out = capsys.readouterr().out.splitlines()
    assert "SEP: 1 run(s) stopped part-way, 0 ticker(s) or step(s) waiting for a person" in out
    assert f"  stopped: {run} (load {FILE})" in out and f"  saved copy: {run} (load): 2 ticker(s), 6 rows" in out
    assert out[-1] == "Nothing was changed: add --apply to do it." and world.client.writes == writes


def test_the_command_refuses_without_the_owners_reason_or_the_lock(world, monkeypatch, tmp_path, capsys):
    run = _whole(world)
    writes = world.client.writes
    for wanted in (["--restore", run], ["--abandon", run], ["--accept", f"sep:SPLT:{EDGE}"]):
        assert price_runs.main([*wanted, "--apply"]) == 2
        assert "This needs the owner's yes" in capsys.readouterr().err
    assert price_runs.main(["--finish", run, "--apply"]) == 2 and price_runs.main(["--apply"]) == 2
    monkeypatch.setenv(price_runs.APPROVAL, YES)
    held = price_renames.hold_daily_update_lock(tmp_path / "update.lock")
    assert price_runs.main(["--restore", run, "--apply"]) == 2
    assert "the daily update's lock could not be taken" in capsys.readouterr().err
    held.close()
    assert price_runs.main(["--restore", "no-such-run", "--apply"]) == 2
    assert world.client.writes == writes and closes(world) == AFTER


# --- the hand-run rename ----------------------------------------------------------------


@pytest.fixture
def renamed(world):
    """OLDN became NEWN on the edge. OLDN's own older rows miss a dividend that nothing records."""
    world.real.command(raw_table_ddl("tickers").strip().rstrip(";"))
    world.store("OLDN", OLDER, tr=0.8)
    world.store("OLDN", SERVED[:3])
    world.store("NEWN", SERVED)
    world.real.command("INSERT INTO actions (date, action, ticker, contraticker) VALUES "
                       f"('{EDGE}', 'tickerchangefrom', 'NEWN', 'OLDN')")
    world.real.insert("tickers", [["SEP", "77", "NEWN", str(OLDER[0]), str(TODAY), "Domestic Common Stock"]],
                      column_names=["table", "permaticker", "ticker", "firstpricedate", "lastpricedate", "category"])
    return world


def test_the_hand_run_rename_is_refused_while_a_load_writes_prices(renamed, capsys):
    before, codes = renamed.all(), []
    with pa.price_writer(renamed.client):
        other = threading.Thread(target=lambda: codes.append(price_renames.main(["--apply"])))
        other.start()
        other.join()
    assert codes == [2] and "No row was moved. another process is writing prices" in capsys.readouterr().err
    assert renamed.all() == before


def test_the_hand_run_rename_reports_a_break_through_its_exit_code_each_time(renamed, capsys):
    line = f"NEWN {EDGE} (close x1, closeadj/close x1.25)"
    assert price_renames.main(["--apply"]) == 1
    assert line in capsys.readouterr().out
    # A second run moves nothing, and the break is still there.
    assert price_renames.main(["--apply"]) == 1
    assert line in capsys.readouterr().out
