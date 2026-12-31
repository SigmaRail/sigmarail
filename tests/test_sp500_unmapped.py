"""Each populate of ``sp500_membership_periods`` reports the tickers that map to no company (#1299).

On the membership test's lists and stocks rows (test_sp500_membership_periods), two tickers map to
nothing, both on the list of 2020-03-31: GHOST has no stocks row, and AMB has two related rows that
nothing tells apart. The SQL runs in ``clickhouse local``.
"""
from contextlib import nullcontext
from datetime import date

import pytest

from sigmarail import fingerprints, lineage, sp500_unmapped
from sigmarail.populate import DataPopulator
from sigmarail.transform_sql import discover_transform_specs
from tests.support.fundamentals_local import needs_local
from tests.test_sp500_membership_periods import _membership_world
from tests.test_ticker_gate import LocalClient

TARGET = "sp500_membership_periods"
LINES = [f"S&P 500 ticker {t} maps to no company, so its list and event rows are not used on: {days}"
         for t, days in (("AMB", "2020-03-31"), ("GHOST", "2020-03-31, 2020-05-20"))]
#: A second date for GHOST: an event between two lists.
WORLD_EVENT = "INSERT INTO sp500 (date, action, ticker, name) VALUES ('2020-05-20','removed','GHOST','GHOST');\n"


def _spec(target):
    return next(s for s in discover_transform_specs() if s.target == target)


def _reported(capsys):
    return [line.removeprefix("⚠️ ") for line in capsys.readouterr().out.splitlines() if "S&P 500" in line]


@pytest.fixture
def populator(monkeypatch):
    """A populator on the synthetic tables whose run does nothing but its start and its report."""
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = LocalClient(_membership_world() + WORLD_EVENT)
    pop.modules = []
    pop.gate_written = False

    def sources(self, today=None, write_gate=False):
        self.gate_written = write_gate

    class Driver:
        results = []
        restamped = {}

        def __init__(self, *args, **kwargs):
            pass

        def plan(self):
            pass

        def run(self, manual=None):
            pass

    monkeypatch.setattr(DataPopulator, "fingerprint_sources", sources)
    monkeypatch.setattr(DataPopulator, "_get_transform_specs",
                        lambda self, metrics=None: [_spec(t) for t in metrics or [TARGET]])
    monkeypatch.setattr(DataPopulator, "_populate_query_settings", lambda self, spec=None: {"max_threads": 4})
    monkeypatch.setattr(DataPopulator, "_lineage_lock_path", lambda self: None)
    monkeypatch.setattr(DataPopulator, "_retrying_client", lambda self: self.client)
    monkeypatch.setattr(DataPopulator, "_rebuild_table",  # its last argument lists the tables swapped in
                        lambda self, spec, *a: a[-1].append(spec.target) or True)
    for name in ("_run_freshness_transform", "_register_scheduled_views", "_warn_on_empty_targets",
                 "_check_ticker_gate", "_refresh_screens"):
        monkeypatch.setattr(DataPopulator, name, lambda self, *a, **k: None)
    monkeypatch.setattr(fingerprints, "table_exists", lambda *a: True)
    monkeypatch.setattr(lineage, "effective_today", lambda client, today: today)
    monkeypatch.setattr(lineage, "populate_lock", lambda path: nullcontext())
    monkeypatch.setattr(lineage, "drop_unscheduled_state", lambda *a: None)
    monkeypatch.setattr(lineage, "Driver", Driver)
    return pop


def _populate(pop, target, lineage_run, **options):
    return pop.populate_metrics(start_date="2020-01-01", end_date="2020-12-31", metrics_to_process=[target],
                                lineage=lineage_run, **options)


@needs_local
@pytest.mark.parametrize("run", [
    lambda pop: _populate(pop, TARGET, False),
    lambda pop: _populate(pop, TARGET, True),
    lambda pop: pop.rebuild_and_swap([TARGET]) == 0,
], ids=["refresh plan", "lineage", "rebuild"])
def test_every_populate_of_the_periods_reports_each_unmapped_ticker_and_date(populator, capsys, caplog, run):
    with caplog.at_level("WARNING"):
        assert run(populator)
    assert _reported(capsys) == LINES
    assert [r.getMessage() for r in caplog.records if "S&P 500" in r.getMessage()] == LINES
    assert populator.gate_written  # the mapping reads the ticker gate this run wrote
    assert populator.client.settings == [{"max_threads": 4}]


@pytest.mark.parametrize("lineage_run", [False, True])
def test_a_plan_and_a_populate_of_another_table_read_nothing(populator, capsys, lineage_run):
    assert _populate(populator, TARGET, lineage_run, plan_only=True)
    assert _populate(populator, "daily_price_sequence", lineage_run)
    assert _reported(capsys) == []
    assert populator.client.settings == []


def test_a_failed_read_is_reported_and_does_not_stop_the_populate(capsys):
    class Down:
        def query(self, sql, settings=None):
            raise RuntimeError("memory limit exceeded")

    sp500_unmapped.report(Down(), _spec(TARGET).body)
    assert _reported(capsys) == [
        "Could not check for S&P 500 tickers that map to no company: memory limit exceeded"]


def test_the_report_runs_the_views_own_mapping():
    # Everything before the view's final SELECT, unchanged; a view without exactly one is refused.
    body = _spec(TARGET).body
    mapping, _ = body.split("\nSELECT\n")
    assert sp500_unmapped.unmapped_sql(body).startswith(mapping + "\nSELECT n.ticker AS ticker")
    with pytest.raises(ValueError, match="exactly one final SELECT"):
        sp500_unmapped.unmapped_sql(mapping)
