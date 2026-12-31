"""The repair of price rows an earlier load left on the wrong basis (ADR 0131, #1682), on a real ClickHouse."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest

from sigmarail import database, price_adjustment as pa, repair_price_steps as rp
from tests.support.clickhouse_server import own_database
from tests.support.fundamentals_local import needs_local
from tests.test_price_adjustment import (  # noqa: F401 (port is the module's server)
    EDGE, NEW_STAMP, OLD_STAMP, OLDER, SERVED, TODAY, Stopped, World, port,
)

pytestmark = needs_local
HEALED = "2026-12-16 20:34:32"  # the old heal stamped its own time; the vendor stamps midnight
OLD = [EDGE - timedelta(days=n) for n in (40, 30, 20, 10, 3)]


@pytest.fixture
def world(port):  # noqa: F811
    with own_database(port, f"r_{uuid.uuid4().hex}") as client:
        yield World(client)


def found(world, ticker=None):
    return [(f.ticker, f.day, f.cause) for f in rp.find(world.real, "sep").found if ticker in (None, f.ticker)]


def served(world, ticker, price=lambda d: 100.0, **kw):
    world.store(ticker, SERVED, price, stamp=NEW_STAMP, **kw)


def test_a_split_the_older_rows_never_got(world):
    world.store("IESX", OLD, px=1, tr=1)
    served(world, "IESX", px=0.5, tr=0.5)
    world.event("IESX", TODAY, "split", 2)
    assert found(world) == [("IESX", EDGE, rp.MISSED_SPLIT)]
    rp.repair(world.real, "sep", "yes")
    assert world.rows("IESX", OLD) == [(50, 50.5, 49.5, 50, 2400, 50, 100)] * 5
    assert found(world) == []


def test_a_false_dividend_step_from_the_traded_price(world):
    """NFE: 5.00 on an ex-day close of 1,220 is 0.41%, but the older rows were cut by 5 / 24.66 = 20%."""
    world.store("NFEX", OLD, lambda d: 1233.0, tr=1220 / 1225 * (1 - 5 / 24.66), unadj=0.02)
    # An earlier dividend the vendor sent whole shows that its dividends go with close.
    world.store("NFEX", [EDGE - timedelta(days=60)], lambda d: 1233.0,
                tr=1220 / 1225 * (1 - 5 / 24.66) / (1 + 10 / 1233), unadj=0.02)
    world.event("NFEX", OLD[0], "dividend", 10)
    world.event("NFEX", EDGE, "dividend", 5)
    served(world, "NFEX", lambda d: 1220.0, unadj=0.02)
    assert found(world) == [("NFEX", EDGE, rp.WRONG_DIVIDEND)]
    rp.repair(world.real, "sep", "yes")
    ((close, closeadj),) = world.rows("NFEX", OLD[-1:], columns="close, closeadj")
    assert close == 1233 and closeadj == pytest.approx(1233 * 1220 / 1225, abs=0.002)


def test_a_dividend_of_unknown_basis_is_left(world):
    world.store("NFEX", OLD, lambda d: 1233.0, tr=0.79, unadj=0.02)
    world.event("NFEX", EDGE, "dividend", 5)
    served(world, "NFEX", lambda d: 1220.0, unadj=0.02)
    assert found(world) == [("NFEX", EDGE, rp.BASIS)]
    assert rp.find(world.real, "sep").factors == []


@pytest.mark.parametrize("factor, ratio", [(7.0004, 7), (1 / 30, 1 / 30), (1.05, 1.05), (1.5, 1.5), (1.2345, None), (0.81, None)])
def test_only_a_ratio_a_split_can_have_is_one(factor, ratio):
    assert rp.split_ratio(factor, 1e-4) == (ratio and pytest.approx(ratio, abs=1e-12))


def test_two_small_steps_add_up_for_the_oldest_rows(world):
    world.store("QRTR", OLD[:3], stamp="2026-10-01 00:00:00", tr=0.98)
    world.store("QRTR", OLD[3:], stamp="2026-11-01 00:00:00", tr=0.96)
    served(world, "QRTR", tr=0.95)
    world.pays("QRTR", 0.96 / 0.98, day=date(2026, 10, 15))
    world.pays("QRTR", 0.95 / 0.96, day=date(2026, 11, 15))
    assert found(world) == [("QRTR", EDGE, rp.MISSED_DIVIDEND), ("QRTR", OLD[3], rp.MISSED_DIVIDEND)]
    rp.repair(world.real, "sep", "yes")
    assert world.rows("QRTR", OLD, columns="close, closeadj") == [(100, pytest.approx(95, abs=1e-3))] * 5


def test_a_drift_no_recorded_dividend_explains_is_left(world):
    """NONE has no dividend, SIZE one of another size, LATE one paid after the later rows were sent."""
    for ticker in ("NONE", "SIZE", "LATE"):
        world.store(ticker, OLD)
        world.store(ticker, SERVED, tr=0.98, stamp="2026-12-10 00:00:00")
    world.pays("SIZE", 0.97, day=date(2026, 11, 15))
    world.pays("LATE", 0.98, day=date(2026, 12, 15))
    assert found(world) == [(t, EDGE, rp.NO_DIVIDEND) for t in ("LATE", "NONE", "SIZE")]
    before = world.all()
    rp.repair(world.real, "sep", "yes")
    assert world.all() == before


def test_rounding_once_applied_as_a_factor(world):
    world.store("NAIX", OLD, px=0.991, tr=0.991, stamp=HEALED)
    served(world, "NAIX")
    assert found(world) == [("NAIX", EDGE, rp.ROUNDING)]
    rp.repair(world.real, "sep", "yes")
    assert world.rows("NAIX", OLD[:1], columns="close, closeadj, closeunadj") == [(100, 100, 100)]


def test_rows_the_old_heal_rewrote_later_than_the_vendors_rows(world):
    """NFE again: the heal's stamp is newer than the stamps of the rows after the step, and the step is still ours."""
    late = "2026-12-20 20:34:32"
    world.store("NFEX", OLD, lambda d: 1233.0, tr=0.79, unadj=0.02, stamp=late)
    world.event("NFEX", EDGE, "dividend", 5)
    paid = SERVED[10]
    world.event("NFEX", paid, "dividend", 5)  # a dividend the vendor sent whole goes with close
    world.store("NFEX", [d for d in SERVED if d < paid], lambda d: 1220.0, tr=1220 / 1225, unadj=0.02, stamp=NEW_STAMP)
    world.store("NFEX", [d for d in SERVED if d >= paid], lambda d: 1220.0, unadj=0.02, stamp=NEW_STAMP)
    # Dividends before the vendor's five years are as traded in the events, and must not vote.
    for day in OLD[1:]:
        world.event("NFEX", day, "dividend", 0.1)
    plan = rp.find(world.real, "sep")
    (step,) = [f for f in plan.found if f.cause not in rp.LEFT]
    assert (step.day, step.cause) == (EDGE, rp.WRONG_DIVIDEND)
    # (1220/1225) / 0.79 over the dividend's own 1 + 5/1220
    assert step.tr == pytest.approx((1220 / 1225) / 0.79 / (1225 / 1220), abs=1e-5)


def test_one_wrong_rows_ratio_spread_over_the_history(world):
    world.store("CVMX", OLD, px=1.04, tr=1.04, stamp=HEALED)
    served(world, "CVMX")
    assert found(world) == [("CVMX", EDGE, rp.ROUNDING)]
    rp.repair(world.real, "sep", "yes")
    assert world.rows("CVMX", OLD, columns="close, closeadj, closeunadj") == [(100, 100, 100)] * 5


def test_rows_that_came_one_day_at_a_time_were_not_restated(world):
    for i, day in enumerate(OLD):
        world.store("JITR", [day], tr=1 + 0.002 * (-1) ** i, stamp=f"{day + timedelta(days=1)} 00:00:00")
    assert {cause for _, _, cause in found(world)} == {rp.VENDOR}
    assert rp.find(world.real, "sep").factors == []


def test_a_split_the_events_lack_and_a_reused_ticker_are_left(world):
    world.store("CYCX", OLD)
    served(world, "CYCX", px=7, tr=7)                          # traded 100 before and after: the same company
    world.store("VIVX", OLD)
    served(world, "VIVX", px=4, tr=4, unadj=0.4)               # traded 100, then 40: another company's shares
    world.event("VIVX", TODAY, "split", 0.1)
    assert found(world) == [("CYCX", EDGE, rp.NO_EVENT), ("VIVX", EDGE, rp.NO_EVENT)]


def test_a_split_event_the_traded_price_never_showed(world):
    world.store("HYDX", OLD, px=0.04, tr=0.04)
    served(world, "HYDX", px=0.04, tr=0.04)
    world.event("HYDX", EDGE, "split", 0.04)
    assert found(world) == [("HYDX", EDGE, rp.NO_EVENT)]


def test_a_stale_row_after_the_edge_does_not_hide_the_missed_split(world):
    """CYCN: the rows before the edge lack the split, and so does one row the vendor left out when it sent the rest."""
    world.store("CYCX", OLD)
    world.store("CYCX", [d for d in SERVED if d != SERVED[10]], px=7, tr=7, stamp=NEW_STAMP)
    world.store("CYCX", [SERVED[10]])
    world.event("CYCX", TODAY, "split", 1 / 7)
    assert found(world) == [
        ("CYCX", SERVED[11], rp.STALE_STRETCH), ("CYCX", SERVED[10], rp.VENDOR), ("CYCX", EDGE, rp.MISSED_SPLIT)]
    rp.repair(world.real, "sep", "yes")
    assert world.rows("CYCX", OLD, columns="close") == [(700,)] * 5
    # The row between is the vendor's to send; only rows before the edge change.
    assert world.rows("CYCX", [SERVED[10]], columns="close") == [(100,)]


def test_a_row_stored_the_day_it_traded_does_not_hide_the_missed_split_either(world):
    """The same with a row that came as new: it is the vendor's, but it is not the basis of the rows after it."""
    world.store("CYCY", OLD)
    world.store("CYCY", [d for d in SERVED if d != SERVED[10]], px=7, tr=7, stamp=NEW_STAMP)
    world.event("CYCY", TODAY, "split", 1 / 7)
    world.store("CYCY", [SERVED[10]], stamp=f"{SERVED[11]} 00:00:00")
    assert ("CYCY", EDGE, rp.MISSED_SPLIT) in found(world)
    rp.repair(world.real, "sep", "yes")
    assert world.rows("CYCY", OLD, columns="close") == [(700,)] * 5


def test_one_row_sent_again_between_healed_rows(world):
    world.store("LABX", OLD, stamp=HEALED)
    world.store("LABX", [EDGE], px=1.02, tr=1.02, stamp=NEW_STAMP)
    world.store("LABX", SERVED[1:], stamp=HEALED)
    assert [cause for _, _, cause in found(world)] == [rp.VENDOR, rp.RESENT]


def test_what_is_not_ours_is_counted_and_left(world):
    world.store("VEND", OLD, px=2, tr=2, stamp=NEW_STAMP)     # sent together with the rows after it
    world.store("SPIN", OLD, tr=0.9)
    world.event("SPIN", EDGE, "spinoff", 10)
    world.store("EVNT", OLD, unadj=0.1)                       # close is continuous; the traded price moved tenfold
    world.store("ODDS", OLD, px=1.2345, tr=1.2345)
    world.store("HOLE", OLD, stamp=NEW_STAMP)
    world.store("HOLE", [EDGE - timedelta(days=1)], tr=1.1)   # one row the vendor stopped sending
    for ticker in ("VEND", "SPIN", "EVNT", "ODDS", "HOLE"):
        served(world, ticker)
    before = world.all()
    assert found(world) == [
        ("EVNT", EDGE, rp.NO_EVENT), ("HOLE", EDGE, rp.STALE_STRETCH), ("HOLE", EDGE - timedelta(days=1), rp.VENDOR),
        ("ODDS", EDGE, rp.OTHER), ("SPIN", EDGE, rp.UNSURE), ("VEND", EDGE, rp.VENDOR)]
    rp.repair(world.real, "sep", "yes")
    assert world.all() == before


def test_a_repair_that_stops_is_finished_by_the_next_load(world):
    world.store("IESX", OLD)
    served(world, "IESX", px=0.5, tr=0.5)
    world.event("IESX", TODAY, "split", 2)
    world.client.stop_at = 4  # factors, saved rows, ready, then the scaled rows
    with pytest.raises(Stopped):
        rp.repair(world.client, "sep", "yes")
    assert world.rows("IESX", OLD[:1], columns="close") == [(100,)]
    world.client.stop_at = None
    world.load(World.csv("OTHR", [TODAY], lambda d: 9.0, 1, 1, 1, NEW_STAMP))
    assert world.rows("IESX", OLD, columns="close") == [(50,)] * 5


@pytest.fixture
def command(world, monkeypatch, tmp_path):
    monkeypatch.setattr(database, "get_client", lambda: world.client)
    monkeypatch.setenv("SIGMARAIL_UPDATE_LOCK_FILE", str(tmp_path / "lock"))
    monkeypatch.delenv(rp.APPROVAL, raising=False)
    world.store("IESX", OLD)
    served(world, "IESX", px=0.5, tr=0.5)
    world.event("IESX", TODAY, "split", 2)
    return world


def test_the_command_only_reads_unless_told(command, capsys):
    tables = command.real.query("SHOW TABLES").result_rows
    before = command.all()
    assert rp.main([]) == 0
    assert command.client.writes == 0 and command.all() == before
    assert command.real.query("SHOW TABLES").result_rows == tables
    out = capsys.readouterr().out
    assert "SEP: 1 ticker(s) and 5 older rows to repair" in out
    assert "repair: a split was not applied: 1 step(s) in 1 ticker(s)" in out


@pytest.mark.parametrize("reason", [None, "  "])
def test_apply_needs_the_owners_reason(command, monkeypatch, reason):
    if reason is not None:
        monkeypatch.setenv(rp.APPROVAL, reason)
    before = command.all()
    assert rp.main(["--apply"]) == 2
    assert command.client.writes == 0 and command.all() == before


def test_apply_needs_the_daily_updates_lock(command, monkeypatch, tmp_path):
    from sigmarail.price_renames import hold_daily_update_lock

    monkeypatch.setenv(rp.APPROVAL, "the owner said yes")
    held = hold_daily_update_lock(tmp_path / "lock")
    assert rp.main(["--apply"]) == 2 and command.client.writes == 0
    held.close()


def test_apply_keeps_the_rows_as_they_were(command, monkeypatch):
    monkeypatch.setenv(rp.APPROVAL, "the owner said yes")
    assert rp.main(["--apply", "--table", "sep"]) == 0
    assert command.rows("IESX", OLD, columns="close") == [(50,)] * 5
    assert command.real.query("SELECT close, count() FROM price_adjustment_rows GROUP BY close").result_rows == [(100, 5)]
    assert command.real.query("SELECT kind, file FROM price_adjustment_run WHERE state = 'ready'").result_rows == [
        ("repair", "the owner said yes")]
    assert rp.main(["--apply", "--table", "sep"]) == 0
    assert command.rows("IESX", OLD, columns="close") == [(50,)] * 5


def test_the_derived_pieces_are_counted(world):
    ddl = (pa.Path(pa.__file__).parent / "sql/schema/211-schema-build_state.sql").read_text()
    world.real.command(ddl.rstrip().rstrip(";"))
    world.store("IESX", OLD)
    served(world, "IESX", px=0.5, tr=0.5)
    world.event("IESX", TODAY, "split", 2)
    year = OLD[0].year
    world.real.command(
        "INSERT INTO build_state (table, kind, ticker, period_start, period_end, fp, code_fp) VALUES "
        f"('daily_prices', 'ticker_period', 'IESX', '{year}-01-01', '{year}-12-31', 1, 7), "
        f"('ema_daily', 'ticker_period', 'IESX', '{year}-01-01', '{year}-12-31', 1, 7), "
        "('ema_daily', 'ticker_period', 'IESX', '2024-01-01', '2024-12-31', 1, 7), "
        f"('sep', 'ticker_period', 'IESX', '{year}-01-01', '{year}-12-31', 1, 0), "
        f"('screener', 'date', '', '{OLD[0]}', '{OLD[0]}', 1, 7), ('screener', 'date', '', '{TODAY}', '{TODAY}', 1, 7)")
    assert rp.find(world.real, "sep").pieces == {"ticker_period": 2, "date": 1}
