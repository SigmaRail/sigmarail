"""The paper-runner launches and supervises paper deployments (ADR 0100; #883). No Docker, no broker."""

from __future__ import annotations

import json
import logging
import stat
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from sigmarail_lab.live import lean_live, project
from sigmarail_lab.live.alpaca import AlpacaPaper, BrokerKeysError, Keys, load_keys
from sigmarail_lab.live.paper_runner import (
    Deployment,
    PaperRunner,
    Settings,
    produce_due,
)
from sigmarail_lab.v3.run_package import parse_run_package
from tests.test_v3_pyramiding import _pyramid_doc

NOW = datetime(2026, 12, 11, 23, 0, tzinfo=timezone.utc)
DEPLOYMENT = "3f2a9c41-5b6d-4e7f-8a9b-0c1d2e3f4a5b"
NAME = "sigmarail-live-3f2a9c41"
SECRET = "PKSECRETVALUE-not-for-logs"
APPROVAL = {"start": "2025-01-02", "end": "2025-12-31", "cash": 100000.0, "benchmark": "SPY",
            "costs": {"commission_per_share": 0, "commission_minimum": 0, "slippage_bps": 5},
            "brokerage": {"model": "default", "account_type": "cash"}}


class FakeStore:
    def __init__(self, deployments):
        self.rows, self.reports = deployments, []

    def deployments(self):
        return [d for d in self.rows if d.runner_status not in ("stopped", "failed")]  # as DjangoStore

    def report(self, deployment_id, runner_status, container_name=None):
        self.reports.append((runner_status, container_name))
        for d in self.rows:
            if d.deployment_id == deployment_id:
                d.runner_status = runner_status


class FakeDocker:
    def __init__(self, states=None, others=()):
        self.states, self.others, self.calls = dict(states or {}), set(others), []

    def state(self, name):
        return self.states.get(name)

    def stop(self, name):
        self.calls.append(("stop", name))
        self.states[name] = "exited"

    def remove(self, name):
        self.calls.append(("remove", name))
        self.states.pop(name, None)

    def running_live(self):
        return self.others | {n for n, s in self.states.items() if s == "running"}


class FakeBroker:
    def __init__(self, skew=0.0):
        self.skew, self.liquidated, self.cash_reads = skew, False, 0

    def clock(self):
        return NOW + timedelta(seconds=self.skew)

    def cash_and_type(self):
        self.cash_reads += 1
        return 25000.0, "cash"

    def held_tickers(self):
        return {"AAA"}

    def liquidate(self):
        self.liquidated = True


@pytest.fixture
def setup(tmp_path):
    repo = tmp_path / "repo"
    (repo / "trading_lab").mkdir(parents=True)
    (repo / "trading_lab" / "main.py").write_text("# legacy\n")
    (repo / "trading_lab" / "config.json.template").write_text('{"description": "lab"}')
    (repo / "src" / "sigmarail_lab" / "v3").mkdir(parents=True)
    (repo / "src" / "sigmarail_lab" / "v3" / "lean_main.py").write_text("# v3 entry\n")
    lean_json = tmp_path / "lean.json"
    lean_json.write_text(json.dumps({"data-folder": "/Lean/Data"}))
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"alpaca-paper-1": {"key_id": "PKID", "secret_key": SECRET}}))
    keys.chmod(0o600)
    tmp_root = tmp_path / "tmp"
    tmp_root.mkdir(mode=0o700)
    settings = Settings(root=tmp_path / "deployments", tmp_root=tmp_root, repo_root=repo, lean_config=lean_json,
                        image="lean-live:test", keys_file=keys)
    return settings


def _deployment(action="start", status=""):
    return Deployment(deployment_id=DEPLOYMENT, requested_action=action, runner_status=status,
                      account_profile_id="alpaca-paper-1", document=_pyramid_doc(max_entries=1, max_exposure=0.95),
                      params={}, approval_spec=APPROVAL)


def _runner(settings, deployment, docker, broker, *, launched=None, on_launch="running", corrections=None):
    launched = launched if launched is not None else []

    def launch(command, env):
        launched.append((command, env))
        if on_launch:
            docker.states[NAME] = on_launch
        return 0

    captured = []
    runner = PaperRunner(store=FakeStore([deployment]), docker=docker, settings=settings,
                         broker_for=lambda profile: broker, launch=launch,
                         produce=lambda folder, package, held: captured.append(sorted(held)) or [], now=lambda: NOW,
                         corrections=corrections)
    return runner, launched, captured


def test_a_start_stages_the_package_and_launches_the_named_container(setup):
    docker, broker = FakeDocker(), FakeBroker()
    runner, launched, captured = _runner(setup, _deployment(), docker, broker)

    runner.tick()

    assert runner.store.reports == [("starting", NAME), ("running", NAME)]
    folder = project.deployment_folder(setup.root, DEPLOYMENT)
    package = parse_run_package(folder.package())
    spec = package.run_spec
    assert (spec.mode, spec.cash, spec.benchmark, spec.brokerage.model, spec.start) == (
        "paper", 25000.0, "SPY", "alpaca", date(2026, 12, 14))  # Friday 11th: Monday's session
    assert package.capture["members"] == {}  # every date comes from a session file
    assert (folder.project / "main.py").read_text() == "# v3 entry\n"
    config = json.loads((folder.project / "config.json").read_text())
    assert config["algorithm-type-name"] == "SigmaRailV3Algorithm"
    # lean live deploy has no --parameter: the run identity is the project's, fixed per deployment.
    assert config["parameters"] == {"sigmarail-run-package": project.RUN_PACKAGE_FILE,
                                    "sigmarail-run-package-sha256": folder.package()["hashes"]["package"],
                                    "deployment-id": DEPLOYMENT}
    assert (folder.project / "capture").is_dir()
    ((command, env),) = launched
    assert "--parameter" not in command and command[command.index("--output") + 1] == str(folder.output)
    assert "--detach" in command and "--verbose" not in command
    assert (env[lean_live.NAME_ENV], env["TMPDIR"]) == (NAME, str(setup.tmp_root / DEPLOYMENT))
    assert captured == [["AAA"]]  # the capture job ran for the first decision's session


def test_the_keys_are_only_in_the_mode_600_config_in_the_deployments_mode_700_folder(setup, caplog):
    caplog.set_level(logging.DEBUG)
    docker, broker = FakeDocker(), FakeBroker()
    runner, launched, _ = _runner(setup, _deployment(), docker, broker)

    runner.tick()

    ((command, env),) = launched
    config = Path(command[command.index("--lean-config") + 1])
    assert config.parent == setup.tmp_root / DEPLOYMENT
    assert stat.S_IMODE(config.stat().st_mode) == 0o600 and stat.S_IMODE(config.parent.stat().st_mode) == 0o700
    assert json.loads(config.read_text())["alpaca-api-secret"] == SECRET
    folder = project.deployment_folder(setup.root, DEPLOYMENT)
    in_project = [p.read_text(errors="ignore") for p in folder.root.rglob("*") if p.is_file()]
    assert not any(SECRET in text for text in in_project)  # not in the package or the project
    assert SECRET not in json.dumps(command) and SECRET not in caplog.text
    assert not any(SECRET in str(v) for k, v in env.items() if k != "TMPDIR")


def test_a_running_container_is_reported_with_a_heartbeat_and_captured(setup):
    docker, broker = FakeDocker({NAME: "running"}), FakeBroker()
    runner, launched, captured = _runner(setup, _deployment(status="running"), docker, broker)
    runner.tick()  # no package yet: nothing to capture
    project.stage(project.deployment_folder(setup.root, DEPLOYMENT), repo_root=setup.repo_root,
                  deployment_id=DEPLOYMENT, package=project.build_package(_deployment().document, {}, APPROVAL, cash=1.0, account_type="cash",
                                                today=NOW.date()))
    runner.tick()

    assert launched == [] and runner.store.reports == [("running", NAME), ("running", NAME)]
    assert captured == [["AAA"]]


def test_a_restart_reuses_the_package_and_never_reads_the_cash_again(setup):
    docker, broker = FakeDocker(), FakeBroker()
    runner, launched, _ = _runner(setup, _deployment(), docker, broker)
    runner.tick()
    first = project.deployment_folder(setup.root, DEPLOYMENT).package()["hashes"]["package"]
    docker.states[NAME] = "exited"  # it stopped unexpectedly

    runner.tick()

    assert ("remove", NAME) in docker.calls and len(launched) == 2 and broker.cash_reads == 1
    config = json.loads((project.deployment_folder(setup.root, DEPLOYMENT).project / "config.json").read_text())
    assert config["parameters"]["sigmarail-run-package-sha256"] == first


def test_a_container_that_keeps_stopping_is_given_up_on(setup):
    docker, broker = FakeDocker(), FakeBroker()
    runner, launched, _ = _runner(setup, _deployment(), docker, broker, on_launch="exited")
    runner.tick()  # launched, but the container isn't running
    for _ in range(4):
        runner.tick()
    assert runner.store.reports[-1] == ("failed", NAME) and len(launched) == 4


def test_a_launch_that_starts_no_container_is_given_up_on(setup):
    docker, broker = FakeDocker(), FakeBroker()
    runner, launched, _ = _runner(setup, _deployment(), docker, broker, on_launch=None)
    for _ in range(5):
        runner.tick()
    assert len(launched) == 4 and runner.store.reports[-1] == ("failed", NAME)


def test_after_a_host_restart_a_started_deployment_is_started_again(setup):
    docker, broker = FakeDocker(), FakeBroker()
    runner, launched, _ = _runner(setup, _deployment(), docker, broker)
    runner.tick()
    docker.states.clear()  # the host restarted: no containers
    runner.tick()
    assert len(launched) == 2 and runner.store.reports[-1] == ("running", NAME)


@pytest.mark.parametrize("skew", [2.5, -3.0])
def test_a_start_is_refused_when_the_clocks_differ_by_more_than_2_seconds(setup, skew):
    docker, broker = FakeDocker(), FakeBroker(skew=skew)
    runner, launched, _ = _runner(setup, _deployment(), docker, broker)
    runner.tick()
    assert launched == [] and runner.store.reports == [("clock_skew", None)]


def test_a_running_deployment_raises_a_clock_alert_once_a_day(setup):
    docker, broker = FakeDocker({NAME: "running"}), FakeBroker(skew=5.0)
    runner, _, _ = _runner(setup, _deployment(status="running"), docker, broker)
    runner.tick()
    assert runner.store.reports == [("clock_alert", NAME)]


def test_at_most_two_deployments_run_at_once(setup):
    docker = FakeDocker(others={"sigmarail-live-aaaaaaaa", "sigmarail-live-bbbbbbbb"})
    runner, launched, _ = _runner(setup, _deployment(), docker, FakeBroker())
    runner.tick()
    assert launched == [] and runner.store.reports == [("waiting_slot", None)]


@pytest.mark.parametrize("action, liquidated", [("stop", False), ("stop_and_liquidate", True)])
def test_a_stop_stops_the_container_and_wipes_its_temporary_folder(setup, action, liquidated):
    docker, broker = FakeDocker(), FakeBroker()
    deployment = _deployment()
    runner, _, _ = _runner(setup, deployment, docker, broker)
    runner.tick()
    deployment.requested_action = action

    runner.tick()
    runner.tick()  # already stopped: nothing more

    assert docker.calls == [("stop", NAME), ("remove", NAME)]
    assert broker.liquidated is liquidated
    assert not (setup.tmp_root / DEPLOYMENT).exists()  # the LEAN config with the keys is gone
    assert runner.store.reports[-1] == ("stopped", NAME)
    assert project.deployment_folder(setup.root, DEPLOYMENT).package() is not None  # its record stays


def test_a_deployment_that_cant_be_set_up_ends_as_failed(setup):
    docker, broker = FakeDocker(), FakeBroker()
    deployment = _deployment()
    deployment.account_profile_id = "alpaca-paper-unknown"  # no keys for it
    runner, launched, _ = _runner(setup, deployment, docker, broker)
    runner.tick()
    runner.tick()  # ended: the store no longer lists it
    assert launched == [] and runner.store.reports == [("failed", NAME)]
    assert not project.deployment_folder(setup.root, DEPLOYMENT).package_path.exists()


def test_every_start_of_a_deployment_writes_to_the_same_output_folder(setup):
    """#896 finding 9: sessions/ is in /Results, the deployment's output folder on the host."""
    docker, broker = FakeDocker(), FakeBroker()
    runner, launched, _ = _runner(setup, _deployment(), docker, broker)
    runner.tick()
    docker.states.clear()  # the container is recreated, not restarted
    runner.tick()
    outputs = {command[command.index("--output") + 1] for command, _ in launched}
    assert outputs == {str(project.deployment_folder(setup.root, DEPLOYMENT).output)}


def test_a_running_deployment_captures_every_10_minutes_and_checks_corrections_daily(setup, caplog):
    docker, broker = FakeDocker({NAME: "running"}), FakeBroker()
    checked = []
    runner, _, captured = _runner(setup, _deployment(status="running"), docker, broker,
                                  corrections=lambda folder: checked.append(folder) or ["2026-12-10: reloaded"])
    project.stage(project.deployment_folder(setup.root, DEPLOYMENT), repo_root=setup.repo_root,
                  deployment_id=DEPLOYMENT, package=project.build_package(_deployment().document, {}, APPROVAL, cash=1.0, account_type="cash",
                                                today=NOW.date()))
    clock = [NOW]
    runner.now = lambda: clock[0]
    runner.tick()
    runner.tick()  # a minute later: not yet
    clock[0] = NOW + timedelta(minutes=11)
    runner.tick()
    assert len(captured) == 2 and len(checked) == 1
    assert "alert: 2026-12-10: reloaded" in caplog.text


def test_a_bad_broker_reply_is_tried_again_not_failed(setup):
    class Flaky(FakeBroker):
        def cash_and_type(self):
            raise ValueError("the broker's reply had no cash")

    docker = FakeDocker()
    runner, launched, _ = _runner(setup, _deployment(), docker, Flaky())
    runner.tick()
    assert "failed" not in [status for status, _ in runner.store.reports] and launched == []


def test_an_approval_spec_that_cant_make_a_package_fails(setup):
    deployment = _deployment()
    deployment.approval_spec = {k: v for k, v in APPROVAL.items() if k != "costs"}
    runner, launched, _ = _runner(setup, deployment, FakeDocker(), FakeBroker())
    runner.tick()
    assert runner.store.reports == [("failed", NAME)] and launched == []


def test_a_corrections_check_that_fails_is_tried_again_the_same_day(setup):
    docker, broker = FakeDocker({NAME: "running"}), FakeBroker()
    calls = []

    def corrections(folder):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("the warehouse is away")
        return []

    runner, _, _ = _runner(setup, _deployment(status="running"), docker, broker, corrections=corrections)
    project.stage(project.deployment_folder(setup.root, DEPLOYMENT), repo_root=setup.repo_root,
                  deployment_id=DEPLOYMENT, package=project.build_package(
                      _deployment().document, {}, APPROVAL, cash=1.0, account_type="cash", today=NOW.date()))
    clock = [NOW]
    runner.now = lambda: clock[0]
    runner.tick()
    clock[0] = NOW + timedelta(minutes=11)
    runner.tick()
    assert len(calls) == 2


# ----- the capture job -------------------------------------------------------------------------


def test_the_capture_job_writes_loaded_sessions_in_order_from_the_one_before_the_first_decision(setup):
    from sigmarail.v3_session_capture import NotLoaded

    package = project.build_package(_deployment().document, {}, APPROVAL, cash=1.0, account_type="cash",
                                    today=date(2026, 12, 9))  # first decision 2026-12-10
    folder = project.deployment_folder(setup.root, DEPLOYMENT)
    project.stage(folder, repo_root=setup.repo_root, package=package, deployment_id=DEPLOYMENT)
    (folder.project / "capture" / "index.jsonl").write_text('{"date":"2026-12-09","sha256":"sha256:x"}\n')
    calls = []

    def producer(project_dir, document, params, *, data_date, held, client, cost_fields):
        if data_date == "2026-12-11":
            raise NotLoaded(data_date, ["screener_price_tech_daily"])
        calls.append((data_date, sorted(held), cost_fields))

    written = produce_due(folder, package, {"AAA"}, client_factory=lambda: SimpleNamespace(),
                          sessions=lambda client, through: ["2026-12-11", "2026-12-10", "2026-12-09", "2026-12-08"],
                          producer=producer)

    assert written == ["2026-12-10"] and calls == [("2026-12-10", ["AAA"], [])]


# ----- pieces ----------------------------------------------------------------------------------


def test_the_launcher_names_and_labels_the_container():
    seen = {}
    wrapped = lean_live._named(lambda self, image, **kwargs: seen.update(kwargs), NAME, DEPLOYMENT)
    wrapped(None, "lean-live:test", name="lean_cli_123", labels={"x": "1"})
    assert seen["name"] == NAME
    assert seen["labels"] == {"x": "1", "org.sigmarail.purpose": "live", "org.sigmarail.deployment": DEPLOYMENT}


def test_the_launcher_refuses_verbose(monkeypatch):
    monkeypatch.setenv(lean_live.NAME_ENV, NAME)
    monkeypatch.setenv(lean_live.DEPLOYMENT_ENV, DEPLOYMENT)
    with pytest.raises(SystemExit, match="--verbose"):
        lean_live.main(["project", "--verbose"])


def test_the_broker_reads_and_keeps_its_keys_out_of_its_repr(tmp_path):
    answers = {"/v2/clock": {"timestamp": "2026-12-11T18:00:00.123-05:00"},
               "/v2/account": {"cash": "25000.5", "multiplier": "2"},
               "/v2/positions": [{"symbol": "AAA"}], "/v2/orders?status=open&limit=500": [{"symbol": "BBB"}]}
    seen = []

    def fetch(request):
        seen.append(request.get_header("Apca-api-secret-key"))
        return answers[request.full_url.removeprefix("https://paper-api.alpaca.markets")]

    broker = AlpacaPaper(Keys("PKID", SECRET), fetch=fetch)
    assert broker.clock() == datetime(2026, 12, 11, 23, 0, 0, 123000, tzinfo=timezone.utc)
    assert broker.cash_and_type() == (25000.5, "margin")
    assert broker.held_tickers() == {"AAA", "BBB"}
    assert SECRET not in repr(broker) and set(seen) == {SECRET}


def test_a_keys_file_readable_by_others_is_refused(tmp_path):
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"p": {"key_id": "a", "secret_key": "b"}}))
    keys.chmod(0o644)
    with pytest.raises(BrokerKeysError, match="mode 600"):
        load_keys("p", keys)
    keys.chmod(0o600)
    assert load_keys("p", keys).key_id == "a"
    with pytest.raises(BrokerKeysError, match="no keys for paper account 'q'"):
        load_keys("q", keys)


def test_the_store_reads_requests_and_reports_only_the_runners_fields(monkeypatch):
    import sys
    import types

    from sigmarail_lab.live import store as store_module

    written = []

    class _Query(list):
        def filter(self, **criteria):
            if "requested_action__in" in criteria:
                return _Query(r for r in self if r.requested_action in criteria["requested_action__in"])
            if "deployment_id" in criteria:
                return types.SimpleNamespace(update=lambda **u: written.append((criteria["deployment_id"], u)))
            return _Query([run]) if criteria.get("run_id") == "run-1" else _Query()

        def exclude(self, **criteria):
            return _Query(r for r in self if r.runner_status not in criteria["runner_status__in"])

        def first(self):
            return self[0] if self else None

    row = types.SimpleNamespace(deployment_id=DEPLOYMENT, requested_action="start", runner_status="", tenant="t",
                                ir_id="ir-1", approval_run_id="run-1", strategy_snapshot={"kind": "doc"},
                                configuration={"account_profile_id": "alpaca-paper-1"})
    ended = types.SimpleNamespace(**{**vars(row), "deployment_id": "other", "requested_action": "stop",
                                     "runner_status": "stopped"})
    run = types.SimpleNamespace(configuration={"v3_run_spec": APPROVAL})
    models = types.SimpleNamespace(WorkspaceDeploymentReference=types.SimpleNamespace(objects=_Query([row, ended])),
                                   WorkspaceBacktestReference=types.SimpleNamespace(objects=_Query([run])))
    monkeypatch.setattr(store_module, "_django", lambda: models)
    monkeypatch.setitem(sys.modules, "django.utils", types.SimpleNamespace(timezone=types.SimpleNamespace(now=lambda: "now")))

    (deployment,) = store_module.DjangoStore().deployments()
    assert (deployment.deployment_id, deployment.account_profile_id, deployment.approval_spec, deployment.params) == (
        DEPLOYMENT, "alpaca-paper-1", APPROVAL, {})
    store_module.DjangoStore().report(DEPLOYMENT, "running", NAME)
    assert written == [(DEPLOYMENT, {"runner_status": "running", "heartbeat_at": "now", "updated_at": "now",
                                     "container_name": NAME})]
