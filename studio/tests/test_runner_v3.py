"""Version 3 jobs in the backtest runner: capture, run package, project and LEAN command (#33 M1)."""

from __future__ import annotations

import base64
import errno
import gc
import hashlib
import io
import json
import os
import stat
import sys
import tempfile
import threading
import types
import weakref
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from sigmarail_studio_mcp.backtest_runner import runner
from sigmarail_studio_mcp.backtest_runner import v3 as v3_jobs

REPO = Path(__file__).resolve().parents[2]
SPY_DOCUMENT = json.loads((REPO / "packages/sigmarail-spec/examples/v3/spy-buy-and-hold.json").read_text())
COSTS = {"commission_per_share": 0.005, "commission_minimum": 1.0, "slippage_bps": 5.0}
STATED = {
    "start": "2024-12-02", "end": "2024-12-05", "cash": 100000.0, "benchmark": "SPY", "costs": COSTS,
    "brokerage": {"model": "default", "account_type": "cash"},
}
SESSIONS = ["2024-11-29", "2024-12-02", "2024-12-03", "2024-12-04", "2024-12-05"]


class _Result:
    def __init__(self, names, rows):
        self.column_names = names
        self.result_rows = rows


class _SpyScreener:
    """The screener has SPY on every session, and each table it is divided into holds every session."""

    def __init__(self):
        self.calls = []
        self.closed = False

    def query(self, sql, parameters=None):
        self.calls.append((sql, parameters))
        if sql.startswith("SELECT DISTINCT date FROM "):  # the days a table has (#1682)
            days = [date.fromisoformat(d) for d in SESSIONS]
            return _Result(["date"], [(d,) for d in days if parameters["first"] <= d <= parameters["last"]])
        if "classification_pit" in sql:
            return _Result(["d", "n"], [])  # ADR 0047 counts: every row point-in-time
        if "GROUP BY date" in sql:
            return _Result(["date"], [(date.fromisoformat(d),) for d in reversed(SESSIONS) if d <= parameters["through"]])
        if "range_start" in (parameters or {}):  # the capture reads a month at a time (ADR 0158)
            days = [date.fromisoformat(d) for d in SESSIONS if parameters["range_start"] <= d <= parameters["range_end"]]
            if "_sigmarail_ticker" in sql:
                return _Result(["_sigmarail_date", "_sigmarail_ticker", "ticker"], [(d, "SPY", "SPY") for d in days])
            return _Result(["date", "ticker", "position"], [(d, "SPY", 1) for d in days])
        if "build_state" in sql:  # what is loaded for the run (ADR 0159 rule 8)
            return _Result(["marker"], [("1",)])
        if " IN " in sql:
            return _Result(["ticker"], [])
        return _Result(["ticker"], [("SPY",)])

    def close(self):
        self.closed = True


def _env(run_spec=STATED, strategy=SPY_DOCUMENT):
    return {
        "SIGMARAIL_STRATEGY_BASE64": base64.b64encode(json.dumps(strategy).encode()).decode(),
        "SIGMARAIL_STRATEGY_CONTENT_HASH": "f" * 64,
        "SIGMARAIL_STRATEGY_SCHEMA_VERSION": "3",
        v3_jobs.V3_RUN_SPEC_ENV: json.dumps(run_spec),
    }


def _params(cmd):
    out = {}
    for i, token in enumerate(cmd):
        if token == "--parameter":
            out[cmd[i + 1]] = cmd[i + 2]
    return out


def test_only_schema_version_3_jobs_take_the_v3_path():
    assert v3_jobs.is_v3_job(_env())
    # Legacy specs also carry schema version 3; only a v3 run spec selects the v3 path.
    legacy = {k: v for k, v in _env().items() if k != v3_jobs.V3_RUN_SPEC_ENV}
    assert not v3_jobs.is_v3_job(legacy)
    assert not v3_jobs.is_v3_job({})
    with pytest.raises(v3_jobs.V3JobError, match="version 3 strategy document"):
        v3_jobs.v3_job_inputs(_env(strategy={"SchemaVersion": 3}))


@pytest.mark.parametrize("change, message", [
    (lambda s: {k: v for k, v in s.items() if k != "cash"}, "missing cash"),
    (lambda s: {**s, "data_snapshot": "x"}, "unexpected data_snapshot"),
])
def test_job_inputs_require_exactly_the_stated_run_spec(change, message):
    with pytest.raises(v3_jobs.V3JobError, match=message):
        v3_jobs.v3_job_inputs(_env(change(STATED)))
    with pytest.raises(v3_jobs.V3JobError):
        v3_jobs.v3_job_inputs({**_env(), v3_jobs.V3_RUN_SPEC_ENV: ""})


def test_run_package_pins_capture_params_and_complete_run_spec():
    from sigmarail_lab.v3.run_package import content_hash, parse_run_package

    package, capture = v3_jobs.build_v3_run_package(SPY_DOCUMENT, STATED, client=_SpyScreener(), source="clickhouse:h:8123/db")

    parsed = parse_run_package(package)
    assert list(capture["members"]) == ["2024-11-29", "2024-12-02", "2024-12-03", "2024-12-04"]
    assert all(rows == [{"ticker": "SPY"}] for rows in capture["members"].values())
    assert package["params"] == {"target": 0.95}
    # ADR 0159: the package has the query's fields and hash and no rows; the snapshot names the source.
    assert package["run_spec"] == {**STATED, "data_snapshot": "clickhouse:h:8123/db"}
    assert package["capture"] == {
        "kind": "sigmarail.universe_capture", "version": 2, "fields": ["ticker"], "members": {}, "others": {},
        "classification": {}, "query_sql_hash": capture["query_sql_hash"]}
    assert parsed.hashes["capture"] == content_hash(package["capture"])


def test_lean_command_carries_only_the_package_and_the_hashes_to_check(tmp_path):
    from sigmarail_lab.v3.run_package import LEAN_PARAMETER_INDEX_SHA256, LEAN_PARAMETER_PATH, LEAN_PARAMETER_SHA256

    cmd = v3_jobs.build_v3_lean_cmd(python="python", wrapper=tmp_path / "w.py", project="proj", output_rel="out",
                                    image="img", lean_config=tmp_path / "lean.json", package_hash="sha256:abc",
                                    index_hash="sha256:def")
    assert _params(cmd) == {LEAN_PARAMETER_PATH: "run-package.json", LEAN_PARAMETER_SHA256: "sha256:abc",
                            LEAN_PARAMETER_INDEX_SHA256: "sha256:def"}
    docker = json.loads(cmd[cmd.index("--extra-docker-config") + 1])
    assert docker == {"environment": {"PYTHONPATH": "/LeanCLI"}}


def test_staged_project_runs_the_v3_algorithm_from_its_package(tmp_path):
    from sigmarail_lab.v3.run_package import canonical_json

    package, capture = v3_jobs.build_v3_run_package(SPY_DOCUMENT, STATED, client=_SpyScreener(),
                                                    source="clickhouse:h:8123/db")
    staged, index_hash = v3_jobs.stage_v3_project(tmp_path, job_id="job-v3", ir_id="spy", package=package, capture=capture)

    config = json.loads((staged.root / "config.json").read_text())
    assert config["algorithm-type-name"] == "SigmaRailV3Algorithm"
    assert config["parameters"] == {}
    assert (staged.root / "main.py").read_text() == (staged.root / "sigmarail_lab/v3/lean_main.py").read_text()
    assert json.loads((staged.root / "run-package.json").read_text()) == package
    # Issue #1234: written as the canonical text its hashes are over, not indented.
    assert (staged.root / "run-package.json").read_text() == canonical_json(package)
    # ADR 0159: the rows are beside it, one file per data date.
    assert index_hash == "sha256:" + hashlib.sha256((staged.root / "capture/index.jsonl").read_bytes()).hexdigest()
    index = [json.loads(line) for line in (staged.root / "capture/index.jsonl").read_text().splitlines()]
    assert [entry["date"] for entry in index] == ["2024-11-29", "2024-12-02", "2024-12-03", "2024-12-04"]
    assert json.loads((staged.root / "capture/2024-12-03.json").read_text())["members"] == {
        "2024-12-03": [{"ticker": "SPY"}]}


def test_v3_jobs_never_detach(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "lean_workspace_root", lambda: tmp_path)
    _lean_files(tmp_path)
    with pytest.raises(ValueError, match="blocking"):
        runner.run_job("job-v3", "spy", "2024-12-02", "2024-12-05", extra_env=_env(), detach=True)


def _lean_files(workspace: Path) -> None:
    """The two files a run needs in its LEAN workspace (#1541)."""
    for name in ("symbol-properties/symbol-properties-database.csv", "market-hours/market-hours-database.json"):
        path = workspace / "data" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("synthetic")


@pytest.mark.parametrize("missing", [
    "symbol-properties/symbol-properties-database.csv", "market-hours/market-hours-database.json"])
def test_run_job_without_either_lean_file_is_refused_before_its_capture_and_lean(tmp_path, monkeypatch, missing):
    def never(*args, **kwargs):
        raise AssertionError("a refused run reads no data and starts no LEAN")

    monkeypatch.setattr("sigmarail_studio_mcp.backtest_runner.ch_client.get_client", never)
    monkeypatch.setattr(runner, "lean_workspace_root", lambda: tmp_path)
    monkeypatch.setattr(runner.subprocess, "Popen", never)
    _lean_files(tmp_path)
    (tmp_path / "data" / missing).unlink()

    with pytest.raises(runner.BacktestRefused) as refused:
        runner.run_job("job-v3", "spy", "2024-12-02", "2024-12-05", extra_env=_env(), detach=False)

    assert str(refused.value) == (
        "This backtest didn't start because LEAN's market hours file or symbol file is missing. "
        "Restart the backtest worker, then run the backtest again.")
    assert not (tmp_path / ".sigmarail").exists()  # nothing was staged


def _open_unnamed_files() -> int:
    """This process's open regular files that no folder lists any more."""
    count = 0
    for name in os.listdir("/dev/fd"):
        try:
            status = os.fstat(int(name))
        except OSError:  # the listing's own descriptor
            continue
        count += stat.S_ISREG(status.st_mode) and status.st_nlink == 0
    return count


def _workspace_reference(monkeypatch, *, cancelled=False):
    models = types.ModuleType("apps.sigmarail_bridge.models")

    class _Refs:
        class objects:
            @staticmethod
            def filter(**kw):
                return types.SimpleNamespace(exists=lambda: cancelled)

    models.WorkspaceBacktestReference = _Refs
    for name in ("apps", "apps.sigmarail_bridge"):
        monkeypatch.setitem(sys.modules, name, sys.modules.get(name) or types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "apps.sigmarail_bridge.models", models)


def test_run_job_v3_runs_lean_with_the_package_and_records_the_sessions_artifact(tmp_path, monkeypatch):
    """The whole worker path with LEAN and the stores replaced by fakes."""
    screener = _SpyScreener()
    monkeypatch.setattr("sigmarail_studio_mcp.backtest_runner.ch_client.get_client", lambda: screener)
    monkeypatch.setattr(runner, "lean_workspace_root", lambda: tmp_path)
    _lean_files(tmp_path)
    monkeypatch.setattr(runner, "python_for_lean", lambda: "python")
    monkeypatch.setattr(runner, "_clickhouse_host_for_lean_container", lambda: "ch-host")
    statuses = []
    updates = []
    monkeypatch.setattr(runner, "_update_postgres_job",
                        lambda job_id, *, status, **kw: statuses.append(status) or updates.append(kw) or True)
    monkeypatch.setattr(runner, "_postgres_job_status", lambda job_id: "running")
    monkeypatch.setattr(runner, "_read_lean_result_summary", lambda path: {"total_return": 0.01})
    recorded = {}
    monkeypatch.setattr(runner, "_insert_strategy_run", lambda **kw: recorded.update(kw))
    _workspace_reference(monkeypatch)
    launched = {}

    # Issue #1234: once the package is on disk the worker lets go of its capture while LEAN runs.
    build = v3_jobs.build_v3_run_package
    held = {}
    gc.collect()  # a file an earlier test left open must not close during this one
    open_before = _open_unnamed_files()

    def _build(*args, **kwargs):
        package, capture = build(*args, **kwargs)
        held["rows"] = weakref.ref(capture["members"])
        return package, capture

    monkeypatch.setattr(v3_jobs, "build_v3_run_package", _build)

    class _Proc:
        def __init__(self, cmd, cwd, stdout, stderr):
            gc.collect()
            launched["capture_released"] = held["rows"]() is None
            launched["open_temporary_files"] = _open_unnamed_files()
            launched["cmd"] = cmd
            launched["lean_config"] = json.loads(Path(cmd[cmd.index("--lean-config") + 1]).read_text())
            out = tmp_path / cmd[cmd.index("--output") + 1]
            (out / v3_jobs.SESSIONS_ARTIFACT).write_text('{"kind":"sigmarail.v3.sessions"}')
            stdout.write(b"Engine.Main(): Analysis Complete\n")

        def wait(self):
            return 0

        def poll(self):
            return 0

    monkeypatch.setattr(runner.subprocess, "Popen", _Proc)

    result = runner.run_job("job-v3", "spy", "2024-12-02", "2024-12-05", extra_env=_env(), detach=False)

    assert result["status"] == "done", result
    # ADR 0159: the finished run's record says which files it read.
    index = (tmp_path / ".sigmarail/runs/job-v3/project/capture/index.jsonl").read_bytes()
    assert json.loads(recorded["v3_sessions_json"].read_text()) == {
        "kind": "sigmarail.v3.sessions", "capture_index_sha256": "sha256:" + hashlib.sha256(index).hexdigest()}
    assert launched["capture_released"] is True
    assert launched["open_temporary_files"] == open_before  # issue #1331
    assert statuses[0] == "running" and statuses[-1] == "done"
    # Issue #135: the capture reports its stage, progress and a heartbeat before LEAN starts.
    stages = [u.get("stage") for u in updates]
    assert stages.index("capture") < stages.index("backtest")
    capture = [u for u in updates if u.get("stage") == "capture"]
    assert [(u["capture_phase"], u["capture_dates_done"], u["capture_dates_total"]) for u in capture] == [
        ("members", 0, 4), ("members", 4, 4)]
    assert all(u["last_heartbeat"] and u["last_log_line"].startswith("Preparing data: ") and "of 4 sessions" in u["last_log_line"] for u in capture)
    # Issue #183: the run's clock starts with its capture, and LEAN's updates keep that start.
    started = capture[0]["started_at"]
    assert started is not None and all(u["started_at"] == started for u in capture)
    assert next(u for u in updates if u.get("stage") == "backtest")["started_at"] == started
    cmd = launched["cmd"]
    package = json.loads((tmp_path / ".sigmarail/runs/job-v3/project/run-package.json").read_text())
    assert _params(cmd) == {"sigmarail-run-package": "run-package.json",
                            "sigmarail-run-package-sha256": package["hashes"]["package"],
                            "sigmarail-capture-index-sha256": "sha256:" + hashlib.sha256(index).hexdigest()}
    assert recorded["v3_sessions_json"].name == "sigmarail-v3-sessions.json"
    assert screener.closed
    # The provider's in-memory range is the run's dates; the overlay is removed after the run.
    assert launched["lean_config"]["clickhouse-backtest-start"] == "2024-12-02"
    assert launched["lean_config"]["clickhouse-backtest-end"] == "2024-12-05"
    assert not (tmp_path / ".lean-config-job-v3.json").exists()


def test_capture_progress_is_throttled_but_reports_each_phase_start_and_end(monkeypatch):
    calls = []
    monkeypatch.setattr(runner, "_update_postgres_job", lambda job_id, *, status, **kw: calls.append(kw) or True)
    clock = iter([0.0, 1.0, 2.0, 11.0, 12.0, 13.0])
    monkeypatch.setattr(runner.time, "monotonic", lambda: next(clock))
    report = runner._v3_capture_progress("job-v3", _env())
    for done in (0, 1, 2, 3, 4):
        report("members", done, 4)
    report("others", 0, 4)
    # 0 (start), 3 (10 s after the last report), 4 (end); then the next phase's start.
    assert [(c["capture_phase"], c["capture_dates_done"]) for c in calls] == [
        ("members", 0), ("members", 3), ("members", 4), ("others", 0)]
    assert {c["stage"] for c in calls} == {"capture"}


def test_capture_progress_is_only_for_jobs_with_a_postgres_record():
    assert runner._v3_capture_progress("job-legacy", {}) is None


def test_a_failed_lean_run_is_recorded_and_its_job_error_names_the_cause(tmp_path, monkeypatch):
    """#148: the worker records a failed run's evidence instead of leaving its report not_found."""
    output = tmp_path / "results"
    output.mkdir()
    (output / "1-log.txt").write_text("2025-09-09 16:00:00 Runtime Error: AAA: no raw close for the decision date\n")
    (output / "1-order-events.json").write_text("[]")
    calls = []
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda cmd, **kw: calls.append((cmd, kw["env"])) or types.SimpleNamespace(returncode=0, stderr=""))

    message = runner._record_failed_run(
        lean_root=tmp_path, project={"id": "sigmarail-run"}, output_path=output, job_id="job-1",
        start_date="2025-01-02", end_date="2025-12-31", returncode=1, error_message="lean exited rc=1",
        engine_log="", clickhouse=("ch", "8123", "u", "p", "db"), v3_sessions_json=output / "absent.json",
    )

    assert message == "lean exited rc=1: AAA: no raw close for the decision date"
    (cmd, env), = calls
    assert cmd[1].endswith("sigmarail-run/scripts/insert_strategy_run.py")
    assert cmd[cmd.index("--failure-json") + 1] == str(output / "sigmarail-run-failure.json")
    assert cmd[cmd.index("--order-events-json") + 1] == str(output / "1-order-events.json")
    assert "--v3-sessions-json" not in cmd
    assert (env["CLICKHOUSE_HOST"], env["CLICKHOUSE_DATABASE"]) == ("ch", "db")


def test_recording_a_failed_run_never_changes_the_job_outcome(tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("sigmarail_lab.run_failure.write_failure_record", broken)

    assert runner._record_failed_run(
        lean_root=tmp_path, project={"id": "p"}, output_path=tmp_path, job_id="job-1",
        start_date="2025-01-02", end_date="2025-12-31", returncode=1, error_message="lean exited rc=1",
        engine_log="", clickhouse=("ch", "8123", "u", "p", "db"), v3_sessions_json=None,
    ) == "lean exited rc=1"


def test_capture_stops_when_the_job_is_cancelled(monkeypatch):
    """Issue #183: a refused update on a cancelled job stops the capture."""
    monkeypatch.setattr(runner, "_update_postgres_job", lambda job_id, *, status, **kw: False)
    monkeypatch.setattr(runner, "_postgres_job_status", lambda job_id: "cancelled")
    report = runner._v3_capture_progress("job-v3", _env())
    with pytest.raises(runner.CaptureStopped) as stopped:
        report("members", 0, 4)
    assert stopped.value.status == "cancelled"


@pytest.mark.parametrize("status", ["done", "failed", None])
def test_capture_stops_when_the_job_finished_elsewhere_or_is_gone(monkeypatch, status):
    monkeypatch.setattr(runner, "_update_postgres_job", lambda job_id, *, status, **kw: False)
    monkeypatch.setattr(runner, "_postgres_job_status", lambda job_id: status)
    with pytest.raises(runner.CaptureStopped):
        runner._v3_capture_progress("job-v3", _env())("members", 0, 4)


def test_a_database_hiccup_does_not_stop_the_capture(monkeypatch):
    # The update was refused but the job is still running: carry on.
    monkeypatch.setattr(runner, "_update_postgres_job", lambda job_id, *, status, **kw: False)
    monkeypatch.setattr(runner, "_postgres_job_status", lambda job_id: "running")
    runner._v3_capture_progress("job-v3", _env())("members", 0, 4)

    # The status can't be read either: carry on, the next update checks again.
    def unreadable(job_id):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(runner, "_postgres_job_status", unreadable)
    runner._v3_capture_progress("job-v3", _env())("members", 0, 4)


@pytest.mark.parametrize("stop_at", [("members", 0), ("members", 1), ("members", 4)])
def test_the_captured_rows_file_never_has_a_name_and_goes_away_on_a_cancel(tmp_path, monkeypatch, stop_at):
    """Issue #1331: a run's rows are gigabytes on disk while they are captured. The file has no name,
    so a killed worker leaves nothing behind; a cancel frees it at once."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    before, seen = _open_unnamed_files(), []

    def progress(phase, done, total):
        seen.append((os.listdir(tmp_path), _open_unnamed_files() - before))
        if (phase, done) == stop_at:
            raise runner.CaptureStopped("job-v3", "cancelled")

    with pytest.raises(runner.CaptureStopped) as stopped:
        v3_jobs.build_v3_run_package(SPY_DOCUMENT, STATED, client=_SpyScreener(), source="s", progress=progress)
    # ``stopped`` still holds the capture's frames, so only an explicit close frees the file here.
    assert stopped.value.status == "cancelled"
    assert seen and all(state == ([], 1) for state in seen)
    assert _open_unnamed_files() == before


class _FullDisk(io.FileIO):
    """A file on a full disk: each write is refused, also the one that closing repeats."""

    def write(self, data):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))


def test_a_disk_that_fills_during_the_capture_ends_the_run_with_its_own_reason(tmp_path, monkeypatch):
    """Issue #1331: the worker records the error's text, and that text names the full disk."""
    from sigmarail_lab.run_failure import failure_reason

    def on_a_full_disk():
        path = tmp_path / "rows"
        path.touch()
        file = io.BufferedRandom(_FullDisk(path, "r+b"))
        path.unlink()
        return file

    before = _open_unnamed_files()
    monkeypatch.setattr(tempfile, "TemporaryFile", on_a_full_disk)
    with pytest.raises(OSError) as failed:
        v3_jobs.build_v3_run_package(SPY_DOCUMENT, STATED, client=_SpyScreener(), source="s")
    assert failed.value.errno == errno.ENOSPC and _open_unnamed_files() == before
    recorded = f"Backtest worker failed: {type(failed.value).__name__}: {failed.value}"  # as the worker writes it
    assert recorded == "Backtest worker failed: OSError: [Errno 28] No space left on device"
    assert failure_reason("failed", recorded)["code"] == "disk_full"


def test_a_failure_after_the_capture_frees_its_file():
    before = _open_unnamed_files()
    with pytest.raises(ValueError, match="run_spec.cash must be a positive number") as failed:
        v3_jobs.build_v3_run_package(SPY_DOCUMENT, {**STATED, "cash": -1.0}, client=_SpyScreener(), source="s")
    assert failed.value is not None and _open_unnamed_files() == before


def test_a_failure_while_staging_the_package_frees_the_captured_rows(tmp_path, monkeypatch):
    monkeypatch.setattr("sigmarail_studio_mcp.backtest_runner.ch_client.get_client", _SpyScreener)
    monkeypatch.setattr(runner, "lean_workspace_root", lambda: tmp_path)
    _lean_files(tmp_path)
    monkeypatch.setattr(runner, "_update_postgres_job", lambda job_id, *, status, **kw: True)
    monkeypatch.setattr(runner, "_postgres_job_status", lambda job_id: "running")

    def full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(v3_jobs, "stage_lean_project", full)
    before = _open_unnamed_files()
    with pytest.raises(OSError, match="No space left on device") as failed:
        runner.run_job("job-v3", "spy", "2024-12-02", "2024-12-05", extra_env=_env(), detach=False)
    assert failed.value.errno == errno.ENOSPC and _open_unnamed_files() == before


def test_run_job_v3_cancelled_during_capture_never_starts_lean(tmp_path, monkeypatch):
    screener = _SpyScreener()
    monkeypatch.setattr("sigmarail_studio_mcp.backtest_runner.ch_client.get_client", lambda: screener)
    monkeypatch.setattr(runner, "lean_workspace_root", lambda: tmp_path)
    _lean_files(tmp_path)
    statuses = []
    monkeypatch.setattr(runner, "_update_postgres_job",
                        lambda job_id, *, status, **kw: statuses.append(status) and False)
    monkeypatch.setattr(runner, "_postgres_job_status", lambda job_id: "cancelled")

    def no_lean(*args, **kwargs):
        raise AssertionError("LEAN must not start for a cancelled job")

    monkeypatch.setattr(runner.subprocess, "Popen", no_lean)

    result = runner.run_job("job-v3", "spy", "2024-12-02", "2024-12-05", extra_env=_env(), detach=False)

    assert result["status"] == "cancelled"
    # Only the capture's progress update was attempted: the job is never marked failed.
    assert statuses == ["running"]
    assert screener.closed


@pytest.mark.parametrize("log, lost_line, outcome", [
    (b"Engine.Main(): Analysis Complete\n", False, "done"),
    (b"Runtime Error: x\n", False, "failed"),
    (b"Engine.Main(): Analysis Complete\n", False, "cancelled"),
    (b"Engine.Main(): Analysis Complete\n", True, "failed"),
])
def test_only_a_finished_runs_record_has_the_hash_of_its_files(tmp_path, monkeypatch, log, lost_line, outcome):
    """ADR 0159: a failed or cancelled run did not read every file, so its hash stays
    unknown; so does that of a run whose index lost a line while it ran."""
    monkeypatch.setattr("sigmarail_studio_mcp.backtest_runner.ch_client.get_client", _SpyScreener)
    monkeypatch.setattr(runner, "lean_workspace_root", lambda: tmp_path)
    _lean_files(tmp_path)
    monkeypatch.setattr(runner, "python_for_lean", lambda: "python")
    monkeypatch.setattr(runner, "_clickhouse_host_for_lean_container", lambda: "ch-host")
    monkeypatch.setattr(runner, "_insert_strategy_run", lambda **kw: None)
    monkeypatch.setattr(runner, "_read_strategy_run_summary", lambda job_id: None)
    monkeypatch.setattr(runner, "_read_lean_result_summary", lambda path: {"total_return": 0.01})
    monkeypatch.setattr(runner, "_record_failed_run", lambda **kw: "failed")
    monkeypatch.setattr(runner, "_update_postgres_job", lambda job_id, *, status, **kw: True)
    _workspace_reference(monkeypatch, cancelled=outcome == "cancelled")
    monkeypatch.setattr(runner, "_postgres_job_status", lambda job_id: "running")
    launched = {}

    class _Proc:
        returncode = 0

        def __init__(self, cmd, cwd, stdout, stderr):
            launched["record"] = tmp_path / cmd[cmd.index("--output") + 1] / v3_jobs.SESSIONS_ARTIFACT
            launched["record"].write_text('{"kind":"sigmarail.v3.sessions"}')
            if lost_line:
                index = tmp_path / ".sigmarail/runs/job-v3/project/capture/index.jsonl"
                index.write_text("".join(index.read_text().splitlines(keepends=True)[:-1]))
            stdout.write(log)

        def wait(self, timeout=None):
            return 0

        def poll(self):
            return 0

        def terminate(self):
            pass

    monkeypatch.setattr(runner.subprocess, "Popen", _Proc)

    result = runner.run_job("job-v3", "spy", "2024-12-02", "2024-12-05", extra_env=_env(), detach=False)

    assert result["status"] == outcome, result
    assert ("capture_index_sha256" in json.loads(launched["record"].read_text())) is (outcome == "done")
    if lost_line:
        assert ("The list of the run's data files changed while it was running, so its result was not saved. "
                "Run it again.") in str(result), result


def test_a_result_whose_data_was_loaded_again_during_the_run_is_refused():
    from sigmarail.v3_run_answers import DataLoadedDuringRun

    def changed():
        raise DataLoadedDuringRun("The data was loaded again while the run was under way.")

    with pytest.raises(v3_jobs.V3JobError, match="^The data was loaded again while the backtest ran, so its "
                                                 "result was not saved. Run it again.$"):
        v3_jobs.check_data_unchanged(SimpleNamespace(check_data_unchanged=changed))


def test_the_worker_answers_a_run_while_lean_is_up_and_records_the_hash_with_its_answers(tmp_path, monkeypatch):
    """ADR 0159 rule 8: the engine asks through the run's folder; the record's hash covers the answer."""
    from sigmarail_lab.v3.run_requests import RunRequests

    monkeypatch.setattr("sigmarail_studio_mcp.backtest_runner.ch_client.get_client", _SpyScreener)
    monkeypatch.setattr(runner, "lean_workspace_root", lambda: tmp_path)
    _lean_files(tmp_path)
    monkeypatch.setattr(runner, "python_for_lean", lambda: "python")
    monkeypatch.setattr(runner, "_clickhouse_host_for_lean_container", lambda: "ch-host")
    monkeypatch.setattr(runner, "_insert_strategy_run", lambda **kw: None)
    monkeypatch.setattr(runner, "_read_strategy_run_summary", lambda job_id: None)
    monkeypatch.setattr(runner, "_read_lean_result_summary", lambda path: {"total_return": 0.01})
    monkeypatch.setattr(runner, "_update_postgres_job", lambda job_id, *, status, **kw: True)
    _workspace_reference(monkeypatch, cancelled=False)
    monkeypatch.setattr(runner, "_postgres_job_status", lambda job_id: "running")
    folder = tmp_path / ".sigmarail/runs/job-v3/project/capture"
    launched = {}

    class _Proc:
        returncode = 0

        def __init__(self, cmd, cwd, stdout, stderr):
            launched["record"] = tmp_path / cmd[cmd.index("--output") + 1] / v3_jobs.SESSIONS_ARTIFACT
            launched["record"].write_text('{"kind":"sigmarail.v3.sessions"}')
            launched["staged"] = (folder / "index.jsonl").read_bytes()
            requests = RunRequests(folder, launched["staged"], wait_seconds=30)
            launched["answers"] = requests.files(SESSIONS[0], {"SPY"})
            stdout.write(b"Engine.Main(): Analysis Complete\n")

        def wait(self, timeout=None):
            return 0

        def poll(self):
            return 0

    monkeypatch.setattr(runner.subprocess, "Popen", _Proc)

    result = runner.run_job("job-v3", "spy", "2024-12-02", "2024-12-05", extra_env=_env(), detach=False)

    assert result["status"] == "done", result
    ((name, raw, _, _),) = launched["answers"]
    assert name == f"capture/request-0001/{SESSIONS[0]}.json"
    assert json.loads(raw)["others"] == {SESSIONS[0]: {"SPY": {"ticker": "SPY"}}}
    index = (folder / "index.jsonl").read_bytes()
    assert index.startswith(launched["staged"]) and index != launched["staged"]
    assert json.loads(launched["record"].read_text())["capture_index_sha256"] == (
        "sha256:" + hashlib.sha256(index).hexdigest())
    assert not [t for t in threading.enumerate() if t.name == "run-answers"]
