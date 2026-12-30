"""Populate's exit codes and its line in populate-runs.jsonl (#1256).

The populator here stands in for the database: these tests check what ``main()`` does with
the outcome of a run, not the run itself (that is ``test_lineage_driver_clickhouse.py``).
"""

from __future__ import annotations

import itertools
import json
import sys

import pytest

from sigmarail import lineage, populate, populate_runs

MODE = populate.app_config.mode
TRANSFORM = {
    "target": "daily_metrics", "pieces": 12, "stale": {"new": 12}, "chunks": 2,
    "retries": 1, "seconds": 3.5, "failed": False,
}


class StandInPopulator:
    """Answers what ``main()`` asks of a populator; ``outcome`` is what the run does."""

    outcome = "completed"

    def __init__(self, modules=None):
        self.client = None
        self.modules = modules
        self.build_id = 7
        self.run_transforms = []

    def _get_all_derived_tables(self):
        return ["daily_metrics"]

    @staticmethod
    def _lineage_enabled(requested):
        return True

    def populate_metrics(self, **options):
        self.run_transforms = [dict(TRANSFORM)]
        if self.outcome == "lock_held":
            raise lineage.PopulateLockHeld("/data/populate-sigmarail.lock", 1765800000.0)
        if self.outcome == "held":
            raise populate.HistoryNeedsApproval("The history rebuild was not started: 7 pieces are stale.")
        if self.outcome == "failed":
            self.run_transforms[0].update(failed=True)
            raise RuntimeError("daily_metrics: chunk 2020-05-15 to 2020-05-21 failed")
        return True


@pytest.fixture
def run_main(tmp_path, monkeypatch):
    """``main()`` with the stand-in populator, logs in ``tmp_path/logs`` and a fixed clock."""
    logs = tmp_path / "logs"
    logs.mkdir()
    monkeypatch.setenv("SIGMARAIL_LOG_DIR", str(logs))
    monkeypatch.setenv("SIGMARAIL_SKIP_SCHEMA", "1")
    times = itertools.cycle(["2026-12-15T01:00:00+00:00", "2026-12-15T02:30:00+00:00"])
    monkeypatch.setattr(populate_runs, "now_text", lambda: next(times))

    # The command line's mode and logging setup would change them for the whole test process:
    # later tests' fresh clients would then lose the session's test ClickHouse.
    monkeypatch.setattr(populate, "process_shared_args", lambda args: None)

    def run(*argv, outcome="completed"):
        stand_in = type("Run", (StandInPopulator,), {"outcome": outcome})
        monkeypatch.setattr(populate, "DataPopulator", stand_in)
        monkeypatch.setattr(sys, "argv", ["sigmarail-populate", *argv])
        return populate.main()

    return run, logs


def _lines(logs):
    path = logs / "populate-runs.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_a_completed_run_appends_one_line_with_its_transforms(run_main):
    run, logs = run_main

    assert run("--metrics", "all") == 0
    assert _lines(logs) == [{
        "build_id": 7, "started": "2026-12-15T01:00:00+00:00", "ended": "2026-12-15T02:30:00+00:00",
        "outcome": "completed", "exit_code": 0, "error": None, "lineage": True, "manual": False,
        "mode": MODE, "history": False, "approved": False, "whole_schedule": True,
        "transforms": [TRANSFORM],
    }]


def test_a_failed_run_keeps_the_cause_and_the_counts_so_far(run_main):
    run, logs = run_main

    assert run("--metrics", "all", outcome="failed") == 1
    assert _lines(logs) == [{
        "build_id": 7, "started": "2026-12-15T01:00:00+00:00", "ended": "2026-12-15T02:30:00+00:00",
        "outcome": "failed", "exit_code": 1,
        "error": "daily_metrics: chunk 2020-05-15 to 2020-05-21 failed",
        "lineage": True, "manual": False,
        "mode": MODE, "history": False, "approved": False, "whole_schedule": True,
        "transforms": [dict(TRANSFORM, failed=True)],
    }]


def test_a_held_lock_exits_75_and_says_since_when(run_main, capsys):
    run, logs = run_main

    assert run("--metrics", "all", outcome="lock_held") == 75
    out = capsys.readouterr().out
    assert "Skipped: another populate holds the lock, running since 2025-12-15 12:00:00 UTC." in out
    [line] = _lines(logs)
    assert (line["outcome"], line["exit_code"]) == ("lock_held", 75)


def test_a_held_history_run_exits_76_and_leaves_the_record_to_the_populator(run_main, capsys):
    run, logs = run_main

    assert run("--metrics", "all", "--history", outcome="held") == 76
    assert "The history rebuild was not started: 7 pieces are stale." in capsys.readouterr().out
    assert _lines(logs) == []  # the populator writes it under the lock; this one stands in for it


def test_a_history_run_records_its_approval_and_its_scope(run_main, monkeypatch):
    run, logs = run_main
    monkeypatch.setenv("SIGMARAIL_OWNER_APPROVED_REBUILD", " ")
    run("--metrics", "daily_metrics", "--history")
    monkeypatch.setenv("SIGMARAIL_OWNER_APPROVED_REBUILD", "a restated price file")
    run("--metrics", "all", "--history")
    run("--metrics", "all", "--recent")

    assert [(line["mode"], line["history"], line["approved"], line["whole_schedule"]) for line in _lines(logs)] == [
        (MODE, True, False, False), (MODE, True, True, True), (MODE, False, False, True)]


def _record(outcome, build=1, mode="prod", history=True, approved=False, whole=True):
    return {"build_id": build, "outcome": outcome, "mode": mode, "history": history, "approved": approved,
            "whole_schedule": whole}


def _since_complete(tmp_path, monkeypatch, lines):
    monkeypatch.setenv("SIGMARAIL_LOG_DIR", str(tmp_path))
    (tmp_path / "populate-runs.jsonl").write_text("".join(
        (line if isinstance(line, str) else json.dumps(line)) + "\n" for line in lines))
    since = populate_runs.history_since_complete("prod")
    return since.held, since.unapproved


@pytest.mark.parametrize("records, stands", [
    ([], False),
    ([_record("held")], True),
    ([_record("held"), _record("completed")], False),
    ([_record("held"), _record("completed", approved=True)], False),
    ([_record("held"), _record("completed", approved=True, whole=False)], True),  # the other tables still wait
    ([_record("held"), _record("completed", whole=False)], True),     # some tables had nothing stale
    ([_record("held"), _record("completed", history=False)], True),   # a recent or manual run
    ([_record("held"), _record("failed", approved=True)], True),
    ([_record("held"), _record("lock_held", approved=True)], True),
    ([_record("held", mode="dev")], False),
    ([_record("held"), _record("completed", mode="dev")], True),
    ([{"outcome": "held"}, {"outcome": "completed"}], True),          # lines from before these fields
    ([_record("completed"), _record("failed")], False),
])
def test_the_hold_is_set_and_cleared_by_history_runs_of_the_mode(tmp_path, monkeypatch, records, stands):
    assert _since_complete(tmp_path, monkeypatch, records) == (stands, [])


@pytest.mark.parametrize("records, builds", [
    ([_record("started", 1), _record("failed", 1), _record("started", 2)], [1, 2]),  # 2 was killed
    ([_record("started", 1), _record("started", 2), _record("completed", 2)], []),
    ([_record("started", 1), _record("started", 2), _record("completed", 2, whole=False)], [1, 2]),
    ([_record("started", 1), _record("started", 2, approved=True), _record("failed", 2, approved=True)], [1]),
    ([_record("started", 1, mode="dev")], []),
])
def test_the_runs_to_count_are_the_unapproved_ones_since_the_last_complete_one(tmp_path, monkeypatch, records, builds):
    assert _since_complete(tmp_path, monkeypatch, records) == (False, builds)


def test_a_completed_line_written_after_the_next_run_began_does_not_clear_that_run(tmp_path, monkeypatch):
    records = [_record("started", 1, approved=True), _record("started", 2), _record("held", 2),
               _record("completed", 1, approved=True)]

    assert _since_complete(tmp_path, monkeypatch, records) == (True, [2])


def test_a_line_that_cannot_be_read_matters_only_after_the_last_complete_run(tmp_path, monkeypatch):
    torn = '{"outcome": "comp'

    assert _since_complete(tmp_path, monkeypatch, [torn, _record("completed")]) == (False, [])
    with pytest.raises(ValueError, match="line 2 is not a record"):
        _since_complete(tmp_path, monkeypatch, [_record("completed"), torn])


def test_without_lineage_the_history_run_has_nothing_to_do(run_main, monkeypatch, capsys):
    run, _ = run_main
    monkeypatch.setattr(StandInPopulator, "_lineage_enabled", staticmethod(lambda requested: False))

    # The stand-in's populate would fail: the history run must not reach it.
    assert run("--metrics", "all", "--history", outcome="failed") == 0
    assert "The history run has nothing to do" in capsys.readouterr().out


@pytest.mark.parametrize("which", ["--recent", "--history"])
@pytest.mark.parametrize("extra", [
    ("--start-date", "2026-12-01"), ("--end-date", "2026-12-01"), ("--force-refresh",), ("--plan",),
    ("--tickers", "AAPL"), ("--rebuild",), ("--audit",), ("--register-views",),
])
def test_recent_and_history_choose_their_own_dates_and_pieces(run_main, capsys, which, extra):
    run, _ = run_main

    assert run("--metrics", "all", which, *extra) == 2
    assert "--recent and --history each need --metrics" in capsys.readouterr().out


@pytest.mark.parametrize("text, limit", [(None, 100_000), ("", 100_000), ("250", 250)])
def test_the_history_limit_is_100_000_pieces_unless_set(monkeypatch, tmp_path, text, limit):
    monkeypatch.setenv("SIGMARAIL_LOG_DIR", str(tmp_path))
    monkeypatch.delenv("SIGMARAIL_OWNER_APPROVED_REBUILD", raising=False)
    if text is None:
        monkeypatch.delenv("SIGMARAIL_HISTORY_PIECE_LIMIT", raising=False)
    else:
        monkeypatch.setenv("SIGMARAIL_HISTORY_PIECE_LIMIT", text)

    def check(pieces):
        populate._HistoryLimit(lambda line: None, None).check_start(
            [lineage.NodeResult("daily_metrics", counts={"new": pieces})])

    check(limit)
    with pytest.raises(populate.HistoryNeedsApproval):
        check(limit + 1)


def test_a_record_that_cannot_be_written_keeps_the_exit_code(run_main, capsys):
    run, logs = run_main
    blocker = logs / "populate-runs.jsonl"
    blocker.mkdir()  # a folder where the record file should be: no line can be appended to it

    assert run("--metrics", "all") == 0
    assert run("--metrics", "all", outcome="lock_held") == 75
    out = capsys.readouterr().out
    assert out.count("⚠️ The populate run record was not written to populate-runs.jsonl") == 2
    assert list(blocker.iterdir()) == []


def test_a_line_cut_short_does_not_swallow_the_next_record(run_main):
    run, logs = run_main
    path = logs / "populate-runs.jsonl"
    path.write_text('{"outcome": "comp')

    assert run("--metrics", "all") == 0
    assert run("--metrics", "all") == 0

    torn, first, second = path.read_text().splitlines()
    assert torn == '{"outcome": "comp'
    assert [json.loads(line)["outcome"] for line in (first, second)] == ["completed", "completed"]


def test_a_record_that_cannot_be_built_keeps_the_exit_code(run_main, monkeypatch, capsys):
    run, logs = run_main

    def broken(requested):
        raise KeyError("lineage")

    monkeypatch.setattr(StandInPopulator, "_lineage_enabled", staticmethod(broken))
    assert run("--metrics", "all") == 0
    assert run("--metrics", "all", outcome="failed") == 1
    out = capsys.readouterr().out
    assert out.count("⚠️ The populate run record was not written to populate-runs.jsonl: 'lineage'") == 2
    assert _lines(logs) == []


@pytest.mark.parametrize("argv", [
    ("--metrics", "all", "--plan"),
    ("--register-views",),
    ("--tickers", "AAPL", "--rebuild", "--metrics", "all"),
])
def test_runs_that_populate_nothing_write_no_line(run_main, monkeypatch, argv):
    run, logs = run_main
    monkeypatch.setattr(populate, "register_all_transform_views", lambda client, modules: ([], []))

    run(*argv)
    assert _lines(logs) == []


def test_the_lock_names_its_holders_start(tmp_path):
    path = tmp_path / "populate-test.lock"
    with lineage.populate_lock(path):
        written = float(path.read_text().strip())
        with pytest.raises(lineage.PopulateLockHeld) as held:
            with lineage.populate_lock(path):
                pass
    assert held.value.since == written
    assert held.value.path == path


def test_a_lock_file_without_a_time_gives_no_start():
    held = lineage.PopulateLockHeld("/data/x.lock", None)
    assert populate._lock_held_line(held) == "Skipped: another populate holds the lock."


def test_the_refresh_plan_path_records_each_target_with_its_retries_and_time(monkeypatch):
    """Without the lineage driver, each target gets a record: its retries and seconds counted,
    its pieces, stale reasons and chunks unknown, and a target that raised marked failed."""
    from types import SimpleNamespace

    from sigmarail.populate import DataPopulator

    pop = DataPopulator.__new__(DataPopulator)
    pop.client = None
    pop.modules = []
    specs = [SimpleNamespace(target="first_target", config={}, param_names=()),
             SimpleNamespace(target="second_target", config={}, param_names=())]
    monkeypatch.setattr(DataPopulator, "_get_transform_specs", lambda self, metrics=None: specs)
    monkeypatch.setattr(DataPopulator, "fingerprint_sources", lambda self, today=None, write_gate=False: [])

    def run(self, spec, *args, **kwargs):
        if spec.target == "first_target":
            self.retries += 2
            return
        self.retries += 1
        raise RuntimeError("second_target: chunk 2026-12-01 to 2026-12-07 failed (test)")

    monkeypatch.setattr(DataPopulator, "_run_freshness_transform", run)
    clock = iter([100.0, 102.25, 110.0, 110.5])
    monkeypatch.setattr(populate.time, "monotonic", lambda: next(clock))

    with pytest.raises(RuntimeError, match="second_target: chunk"):
        pop.populate_metrics(start_date="2026-12-01", end_date="2026-12-07", lineage=False)

    assert pop.run_transforms == [
        {"target": "first_target", "pieces": None, "stale": None, "chunks": None,
         "retries": 2, "seconds": 2.2, "failed": False},
        {"target": "second_target", "pieces": None, "stale": None, "chunks": None,
         "retries": 1, "seconds": 0.5, "failed": True},
    ]
