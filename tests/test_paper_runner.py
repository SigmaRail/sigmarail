"""The paper-runner launches and supervises paper deployments (ADR 0100; #883). No Docker, no broker."""

from __future__ import annotations

import http.client
import json
import logging
import stat
import urllib.error
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from sigmarail_lab.live import engine, project
from sigmarail_lab.live.alpaca import (
    AlpacaPaper,
    BrokerKeysError,
    Keys,
    Liquidation,
    load_keys,
)
from sigmarail_lab.live.corporate_actions import SplitsUnreadable
from sigmarail_lab.live.minute_prices import SOURCES
from sigmarail_lab.live.paper_runner import (
    Deployment,
    PaperRunner,
    Produced,
    SettingError,
    Settings,
    held_now,
    listed,
    produce_due,
    settings_from_env,
)
from sigmarail_lab.v3 import account_file, morning_splits, paper_actions, paper_sale
from sigmarail_lab.v3.run_package import canonical_json, parse_run_package
from tests.test_v3_pyramiding import _pyramid_doc
from sigmarail_spec.lang.screener import use_screener_components

NOW = datetime(2026, 12, 11, 23, 0, tzinfo=timezone.utc)
DEPLOYMENT = "3f2a9c41-5b6d-4e7f-8a9b-0c1d2e3f4a5b"
NAME = "sigmarail-live-3f2a9c41"
SECRET = "PKSECRETVALUE-not-for-logs"  # a trading key: a start never reads it
DATA_KEYS = Keys("DATAKEYID-not-for-logs", "DATASECRET-not-for-logs")
CH_PASSWORD = "CHPASSWORD-not-for-logs"
#: The runner's own clock sentences, which Studio's tests read too: its page tells the two apart by them.
ALERTS = json.loads((Path(__file__).resolve().parents[1] /
                     "packages/webapp/src/sigmaRail/api/runnerAlerts.fixture.json").read_text(encoding="utf-8"))
APPROVAL = {"start": "2025-01-02", "end": "2025-12-31", "cash": 100000.0, "benchmark": "SPY",
            "costs": {"commission_per_share": 0, "commission_minimum": 0, "slippage_bps": 5},
            "brokerage": {"model": "default", "account_type": "cash"}}


class FakeStore:
    def __init__(self, deployments):
        self.rows, self.reports, self.passes = deployments, [], 0

    def deployments(self):
        self.passes += 1
        # As DjangoStore: a fresh read, so a request recorded during a pass doesn't change what it acts on.
        return [replace(d) for d in self.rows if listed(d.requested_action, d.runner_status)]

    def report(self, deployment_id, runner_status, container_name=None, *, action=None):
        """As DjangoStore: written only while ``action`` is still the requested one."""
        for d in self.rows:
            if d.deployment_id == deployment_id:
                if action is not None and d.requested_action != action:
                    return False
                d.runner_status = runner_status
        self.reports.append((runner_status, container_name))
        return True


class FakeDocker:
    def __init__(self, states=None, others=(), on_run="running", log=""):
        self.states, self.others, self.calls = dict(states or {}), set(others), []
        self.on_run, self.launches, self.log = on_run, [], log

    def run(self, launch):
        self.launches.append(launch)
        if self.on_run:
            self.states[launch.name] = self.on_run

    def logs(self, name):
        self.calls.append(("logs", name))
        return 137, self.log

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
    """A stop and sell's broker. A start has none (#1578): it offers no cash, clock or positions."""

    def __init__(self):
        self.liquidated = False

    def liquidate(self):
        self.liquidated = True
        return Liquidation(closed=["AAA"], held={})


class FakeTime:
    """The time server, ``skew`` seconds ahead of ``at()``, or None when it can't be read."""

    def __init__(self, skew=0.0, at=lambda: NOW):
        self.skew, self.asked, self.at = skew, 0, at

    def __call__(self):
        self.asked += 1
        if self.skew is None:
            raise OSError("time.test: timed out")
        return self.at() + timedelta(seconds=self.skew)


@pytest.fixture
def setup(tmp_path):
    repo = tmp_path / "repo"
    (repo / "trading_lab" / "sigmarail_spec").mkdir(parents=True)
    (repo / "trading_lab" / "scripts").mkdir()
    (repo / "trading_lab" / "scripts" / "lean_backtest_composite.py").write_text("# wrapper\n")
    (repo / "trading_lab" / "scripts" / "insert_strategy_run.py").write_text("# recorder\n")
    (repo / "src" / "sigmarail_lab" / "models").mkdir(parents=True)
    (repo / "trading_lab" / "config.json.template").write_text('{"description": "lab"}')
    (repo / "src" / "sigmarail_lab" / "v3").mkdir(parents=True)
    (repo / "src" / "sigmarail_lab" / "__init__.py").write_text("")
    (repo / "src" / "sigmarail_lab" / "v3" / "lean_main.py").write_text("# v3 entry\n")
    (repo / "src" / "sigmarail_lab" / "live").mkdir()
    for name in ("__init__.py", "alpaca.py", "minute_prices.py", "paper_runner.py"):
        (repo / "src" / "sigmarail_lab" / "live" / name).write_text(f"# {name}\n")
    lean_json = tmp_path / "lean_config_template.json"
    lean_json.write_text(json.dumps({
        "data-folder": "data", "map-file-provider": "QuantConnect.Lean.Engine.DataFeeds.ClickHouseMapFileProvider",
        "data-provider": "QuantConnect.Lean.Engine.DataFeeds.CompositeDataProvider",
        "composite-data-providers": '["QuantConnect.Lean.Engine.DataFeeds.ClickHouseDataProvider"]',
        "clickhouse-password": "a template never has one", "environments": {"backtesting": {}}}))
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"alpaca-paper-1": {"key_id": "PKID", "secret_key": SECRET}}))
    keys.chmod(0o600)
    tmp_root = tmp_path / "tmp"
    tmp_root.mkdir(mode=0o700)
    settings = Settings(root=tmp_path / "deployments", tmp_root=tmp_root, repo_root=repo, lean_config=lean_json,
                        image="lean-live:test", data_folder=tmp_path / "lean-data",
                        clickhouse=engine.ClickHouse("10.0.0.2", 8123, "sigmarail", "lean", CH_PASSWORD),
                        data_keys=DATA_KEYS, price_source="alpaca_iex", keys_file=keys,
                        network="sigmarail_default", oom_score_adj=-500,
                        monitor_root=tmp_path / "monitor")
    return settings


def _deployment(action="start", status=""):
    return Deployment(deployment_id=DEPLOYMENT, requested_action=action, runner_status=status,
                      account_profile_id="alpaca-paper-1", document=_pyramid_doc(max_entries=1, max_exposure=0.95),
                      params={}, approval_spec=APPROVAL, starting_cash=25000.0, account_type="margin")


def _no_splits(since, through):
    return morning_splits.MorningList()


def _runner(settings, deployment, docker, broker, *, on_launch="running", corrections=None, late=None, time=None,
            splits=_no_splits, now=lambda: NOW):
    docker.on_run = on_launch
    captured = []
    store = FakeStore([deployment])
    runner = PaperRunner(store=store, docker=docker, settings=settings,
                         broker_for=lambda profile: broker,
                         produce=lambda folder, package: captured.append(package["run_spec"]["start"]) or Produced(),
                         time_source=time or FakeTime(), splits=splits,
                         now=now, monotonic=lambda: 60.0 * store.passes,  # a pass a minute
                         corrections=corrections, late_actions=late,
                         # A test that hands in a broker is of the sale at a broker, which is kept (#1582).
                         account_at_broker=broker is not None)
    return runner, docker.launches, captured


def test_a_start_stages_the_package_and_launches_the_named_container(setup):
    docker, broker = FakeDocker(), FakeBroker()
    runner, launched, captured = _runner(setup, _deployment(), docker, broker)

    runner.tick()

    assert runner.store.reports == [("starting", NAME), ("running", NAME)]
    folder = project.deployment_folder(setup.root, DEPLOYMENT)
    package = parse_run_package(folder.package())
    spec = package.run_spec
    assert (spec.mode, spec.cash, spec.benchmark, spec.brokerage.model, spec.start) == (
        "paper", 25000.0, "SPY", "default", date(2026, 12, 14))  # Friday 11th: Monday's session
    assert spec.brokerage.account_type == "margin"  # as stated; ``default`` is the model that uses it
    assert package.capture["members"] == {}  # every date comes from a session file
    # Issue #1234: written as the canonical text its hashes are over, not indented.
    assert folder.package_path.read_text(encoding="utf-8") == canonical_json(folder.package())
    assert (folder.project / "main.py").read_text() == "# v3 entry\n"
    config = json.loads((folder.project / "config.json").read_text())
    assert config["algorithm-type-name"] == "SigmaRailV3Algorithm"
    # The run identity is the project's, fixed per deployment; the runner copies it at each start.
    assert config["parameters"] == {"sigmarail-run-package": project.RUN_PACKAGE_FILE,
                                    "sigmarail-run-package-sha256": folder.package()["hashes"]["package"],
                                    "deployment-id": DEPLOYMENT}
    assert (folder.project / "capture").is_dir()
    (launch,) = launched
    assert (launch.name, launch.project, launch.output, launch.image) == (
        NAME, folder.project, folder.output, "lean-live:test")
    assert json.loads(launch.config.read_text())["parameters"] == config["parameters"]
    assert captured == ["2026-12-14"]  # the capture job ran for the first decision's session


def test_the_data_key_is_only_in_its_mode_600_file_and_no_trading_key_is_anywhere(setup, caplog):
    caplog.set_level(logging.DEBUG)
    docker, broker = FakeDocker(), FakeBroker()
    runner, launched, _ = _runner(setup, _deployment(), docker, broker)

    runner.tick()

    (launch,) = launched
    for path in (launch.config, launch.data_key):
        assert path.parent == setup.tmp_root / DEPLOYMENT and stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(launch.config.parent.stat().st_mode) == 0o700
    # The shape and variable the data updater's own secret has (sigmarail.credentials).
    assert json.loads(launch.data_key.read_text()) == {"api_key": DATA_KEYS.key_id, "api_secret": DATA_KEYS.secret_key}
    kwargs = launch.run_kwargs()
    assert kwargs["environment"]["SIGMARAIL_ALPACA_CREDENTIALS_FILE"] == "/Lean/Launcher/alpaca-data-key.json"
    assert kwargs["environment"]["SIGMARAIL_PAPER_PRICE_SOURCE"] == "alpaca_iex"
    assert kwargs["volumes"][str(launch.data_key)] == {"bind": "/Lean/Launcher/alpaca-data-key.json", "mode": "ro"}
    assert kwargs["volumes"][str(launch.config)] == {"bind": "/Lean/Launcher/config.json", "mode": "ro"}
    folder = project.deployment_folder(setup.root, DEPLOYMENT)
    places = {str(p): p.read_text(errors="ignore")
              for root in (folder.root, setup.monitor_root) for p in root.rglob("*") if p.is_file()}
    places.update(config=launch.config.read_text(), container=json.dumps(kwargs), log=caplog.text,
                  settings=repr(setup))
    for place, text in places.items():
        for key in ("PKID", SECRET, DATA_KEYS.key_id, DATA_KEYS.secret_key):
            assert key not in text, f"{place} holds a key"
    assert SECRET not in launch.data_key.read_text() and CH_PASSWORD not in caplog.text


def test_a_strategy_starts_with_no_paper_account_key_file(setup):
    setup.keys_file = None
    deployment = _deployment()
    deployment.account_profile_id = ""  # as a start records it now
    runner, launched, _ = _runner(setup, deployment, FakeDocker(), None)

    runner.tick()

    assert runner.store.reports == [("starting", NAME), ("running", NAME)] and len(launched) == 1


def test_a_running_container_is_reported_with_a_heartbeat_and_captured(setup):
    docker, broker = FakeDocker({NAME: "running"}), FakeBroker()
    runner, launched, captured = _runner(setup, _deployment(status="running"), docker, broker)
    runner.tick()  # no package yet: nothing to capture
    project.stage(project.deployment_folder(setup.root, DEPLOYMENT), repo_root=setup.repo_root,
                  deployment_id=DEPLOYMENT, package=project.build_package(
                      _deployment().document, {}, APPROVAL, cash=1.0, account_type="cash",
                      today=NOW.date()))
    runner.tick()

    assert launched == [] and runner.store.reports == [("running", NAME), ("running", NAME)]
    assert captured == ["2026-12-14"]


def test_a_restart_reuses_the_package_and_keeps_its_cash(setup):
    docker, broker = FakeDocker(), FakeBroker()
    runner, launched, _ = _runner(setup, _deployment(), docker, broker)
    runner.tick()
    first = project.deployment_folder(setup.root, DEPLOYMENT).package()["hashes"]["package"]
    docker.states[NAME] = "exited"  # it stopped unexpectedly
    runner.store.rows[0].starting_cash = 9.0  # the package's cash is the deployment's

    runner.tick()

    assert docker.calls == [("logs", NAME), ("remove", NAME)] and len(launched) == 2
    assert json.loads(launched[1].config.read_text())["live-cash-balance"] == '[{"Amount": 25000.0, "Currency": "USD"}]'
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
    runner, launched, _ = _runner(setup, _deployment(), FakeDocker(), None, time=FakeTime(skew))
    runner.tick()
    assert launched == [] and runner.store.reports == [("clock_skew", None)]


def test_a_running_deployment_raises_a_clock_alert_once_a_day(setup):
    docker, broker = FakeDocker({NAME: "running"}), None
    runner, _, _ = _runner(setup, _deployment(status="running"), docker, broker, time=FakeTime(5.0))
    runner.tick()
    assert runner.store.reports == [("clock_alert", NAME)]


def test_at_most_two_deployments_run_at_once(setup):
    docker = FakeDocker(others={"sigmarail-live-aaaaaaaa", "sigmarail-live-bbbbbbbb"})
    runner, launched, _ = _runner(setup, _deployment(), docker, FakeBroker())
    runner.tick()
    assert launched == [] and runner.store.reports == [("waiting_slot", None)]


@pytest.mark.parametrize("action, liquidated, status", [("stop", False, "stopped"),
                                                         ("stop_and_liquidate", True, "liquidated")])
def test_a_stop_stops_the_container_and_wipes_its_temporary_folder(setup, action, liquidated, status):
    docker, broker = FakeDocker(), FakeBroker()
    deployment = _deployment()
    runner, _, _ = _runner(setup, deployment, docker, broker)
    runner.tick()
    deployment.requested_action = action

    runner.tick()
    runner.tick()  # already stopped: nothing more

    assert docker.calls == [("stop", NAME), ("logs", NAME), ("remove", NAME)]
    assert broker.liquidated is liquidated
    assert not (setup.tmp_root / DEPLOYMENT).exists()  # the engine config with the keys is gone
    assert runner.store.reports[-1] == (status, NAME)
    assert project.deployment_folder(setup.root, DEPLOYMENT).package() is not None  # its record stays


@pytest.mark.parametrize("missing, message", [
    (["starting_cash"], "The deployment wasn't started because it has no starting cash on record. Deploy the strategy "
                        "again and enter an amount in US dollars."),
    (["account_type"], "The deployment wasn't started because it has no account type on record. Deploy the strategy "
                       "again and choose Cash or Margin."),
    (["starting_cash", "account_type"], "The deployment wasn't started because it has no starting cash and no account "
                                        "type on record. Deploy the strategy again, enter an amount in US dollars, and "
                                        "choose Cash or Margin."),
])
def test_a_start_that_states_no_cash_or_account_type_fails_naming_it(setup, missing, message):
    deployment = _deployment()
    for name in missing:
        setattr(deployment, name, None)
    runner, launched, _ = _runner(setup, deployment, FakeDocker(), None)
    runner.tick()
    runner.tick()  # ended: the store no longer lists it
    assert launched == [] and runner.store.reports == [("failed", NAME)]
    assert not project.deployment_folder(setup.root, DEPLOYMENT).package_path.exists()
    (line,) = _runner_alerts(setup)
    assert (line["kind"], line["message"]) == ("setup_failed", message)


def test_any_other_set_up_failure_says_what_to_do_and_leaves_its_cause_to_the_log(setup, monkeypatch, caplog):
    def refuse(*args, **kwargs):
        raise project.DeploymentSetupError("approval_spec has no field 'costs'")

    monkeypatch.setattr(project, "build_package", refuse)
    runner, launched, _ = _runner(setup, _deployment(), FakeDocker(), None)
    runner.tick()

    assert launched == [] and runner.store.reports == [("failed", NAME)]
    (line,) = _runner_alerts(setup)
    assert line["message"] == (
        "The deployment wasn't started because the strategy or backtest saved with it can't be used for paper "
        "trading. Run a new backtest and deploy that run.")
    assert "approval_spec has no field 'costs'" in caplog.text


def test_every_start_of_a_deployment_writes_to_the_same_output_folder(setup):
    """#896 finding 9: sessions/ is in /Results, the deployment's output folder on the host."""
    docker, broker = FakeDocker(), FakeBroker()
    runner, launched, _ = _runner(setup, _deployment(), docker, broker)
    runner.tick()
    docker.states.clear()  # the container is recreated, not restarted
    runner.tick()
    outputs = {str(launch.output) for launch in launched}
    assert outputs == {str(project.deployment_folder(setup.root, DEPLOYMENT).output)}


def test_a_running_deployment_captures_every_10_minutes_and_checks_corrections_daily(setup, caplog):
    docker, broker = FakeDocker({NAME: "running"}), FakeBroker()
    checked = []
    runner, _, captured = _runner(setup, _deployment(status="running"), docker, broker,
                                  corrections=lambda folder: checked.append(folder) or ["2026-12-10: reloaded"])
    project.stage(project.deployment_folder(setup.root, DEPLOYMENT), repo_root=setup.repo_root,
                  deployment_id=DEPLOYMENT, package=project.build_package(
                      _deployment().document, {}, APPROVAL, cash=1.0, account_type="cash",
                      today=NOW.date()))
    clock = [NOW]
    runner.now = lambda: clock[0]
    runner.tick()
    runner.tick()  # a minute later: not yet
    clock[0] = NOW + timedelta(minutes=11)
    runner.tick()
    assert len(captured) == 2 and len(checked) == 1
    assert "alert: 2026-12-10: reloaded" in caplog.text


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


# ----- the runner's settings (#1578) -----------------------------------------------------------


@pytest.fixture
def environ(tmp_path):
    """Every setting the runner needs, with no paper account key file."""
    key = tmp_path / "alpaca_credentials"
    key.write_text(json.dumps({"api_key": DATA_KEYS.key_id, "api_secret": DATA_KEYS.secret_key}))
    return {"SIGMARAIL_PAPER_ROOT": "/paper/deployments", "SIGMARAIL_PAPER_CONFIG_ROOT": "/paper/tmp",
            "SIGMARAIL_PAPER_LEAN_CONFIG": "/lean.json", "LEAN_IMAGE": "lean-live:test",
            "SIGMARAIL_PAPER_DATA_FOLDER": "/data", "CLICKHOUSE_DOCKER_HOST": "10.0.0.2",
            "CLICKHOUSE_USER": "lean", "CLICKHOUSE_PASSWORD": CH_PASSWORD,
            "SIGMARAIL_ALPACA_CREDENTIALS_FILE": str(key), "SIGMARAIL_PAPER_PRICE_SOURCE": "alpaca_iex"}


def test_the_runners_settings_need_no_paper_account_key_file(environ):
    settings = settings_from_env(environ)
    assert (settings.keys_file, settings.data_keys, settings.price_source, settings.image) == (
        None, DATA_KEYS, "alpaca_iex", "lean-live:test")


@pytest.mark.parametrize("value", [None, "", "  "])
@pytest.mark.parametrize("name", ["SIGMARAIL_PAPER_ROOT", "SIGMARAIL_PAPER_CONFIG_ROOT", "SIGMARAIL_PAPER_LEAN_CONFIG",
                                  "LEAN_IMAGE", "SIGMARAIL_PAPER_DATA_FOLDER", "SIGMARAIL_ALPACA_CREDENTIALS_FILE",
                                  "SIGMARAIL_PAPER_PRICE_SOURCE", "CLICKHOUSE_USER", "CLICKHOUSE_PASSWORD"])
def test_one_missing_setting_is_refused_by_its_name(environ, name, value):
    environ.pop(name)
    if value is not None:
        environ[name] = value
    with pytest.raises(SettingError) as error:
        settings_from_env(environ)
    assert str(error.value) == (f"The paper runner can't start, because {name} isn't set. Set it in the runner's "
                                "Compose settings, then recreate the runner's container.")


def test_a_price_source_nobody_built_is_refused(environ):
    environ["SIGMARAIL_PAPER_PRICE_SOURCE"] = "alpaca_sip"
    with pytest.raises(SettingError) as error:
        settings_from_env(environ)
    assert str(error.value) == (
        "The paper runner can't start, because SIGMARAIL_PAPER_PRICE_SOURCE is alpaca_sip, which isn't a price source. "
        f"Set it to one of these, then recreate the runner's container: {', '.join(sorted(SOURCES))}.")


@pytest.mark.parametrize("content", [None, "", "{}", '{"api_key": "DATAKEYID-not-for-logs"}',
                                     '{"api_key": "DATAKEYID-not-for-logs", "api_secret": " "}', "[1]"])
def test_a_data_key_file_with_no_key_is_refused_by_its_settings_name_and_never_quoted(environ, tmp_path, content):
    path = tmp_path / "alpaca_credentials"
    path.unlink() if content is None else path.write_text(content)
    with pytest.raises(SettingError) as error:
        settings_from_env(environ)
    assert str(error.value) == (
        "The paper runner can't start, because the file that SIGMARAIL_ALPACA_CREDENTIALS_FILE names can't be read or "
        "holds no usable key. Save the data updater's key for market prices there, then recreate the runner's "
        "container.")


# ----- the engine container (ADR 0100, amended in #898) ----------------------------------------


def test_the_engine_config_is_the_whole_live_config_with_no_quantconnect_account(setup):
    docker = FakeDocker()
    runner, launched, _ = _runner(setup, _deployment(), docker, FakeBroker())
    runner.tick()

    (launch,) = launched
    config = json.loads(launch.config.read_text())
    live = config["environments"][config["environment"]]
    assert list(config["environments"]) == [config["environment"]]  # no backtesting block
    assert live["live-mode"] is True and live["live-mode-brokerage"] == "PaperBrokerage"
    assert live["transaction-handler"] == (
        "QuantConnect.Lean.Engine.TransactionHandlers.BacktestingTransactionHandler")
    assert live["data-queue-handler"] == []  # the strategy asks for its own prices (ADR 0156)
    # From disk alone: LEAN never sees the warehouse's splits and dividends, so it can't apply one the
    # strategy applies itself (#1581).
    assert live["data-provider"] == config["data-provider"] == "QuantConnect.Lean.Engine.DataFeeds.DefaultDataProvider"
    assert "composite-data-providers" not in config and "composite-data-providers" not in live
    assert config["live-cash-balance"] == '[{"Amount": 25000.0, "Currency": "USD"}]'
    assert config["live-holdings"] == "[]"
    assert "alpaca" not in json.dumps(config).lower()  # no broker key or setting
    assert (config["job-user-id"], config["api-access-token"]) == ("0", "")  # no QuantConnect account
    assert (config["algorithm-location"], config["algorithm-type-name"]) == ("/LeanCLI/main.py", "SigmaRailV3Algorithm")
    assert (config["data-folder"], config["results-destination-folder"], config["object-store-root"]) == (
        "/Lean/Data", "/Results", "/Storage")
    assert config["map-file-provider"].endswith("ClickHouseMapFileProvider")
    assert (config["clickhouse-host"], config["clickhouse-password"]) == ("10.0.0.2", CH_PASSWORD)
    assert "lean-cli" not in json.dumps(config) and config["parameters"]["deployment-id"] == DEPLOYMENT


def test_the_container_is_named_labelled_and_mounted_as_a_backtest_and_supervised_by_the_runner(setup):
    docker = FakeDocker()
    runner, launched, _ = _runner(setup, _deployment(), docker, FakeBroker())
    runner.tick()

    (launch,) = launched
    kwargs = launch.run_kwargs()
    folder = project.deployment_folder(setup.root, DEPLOYMENT)
    assert kwargs["name"] == NAME and kwargs["command"] == ["--config", "/Lean/Launcher/config.json"]
    assert kwargs["labels"] == {"org.sigmarail.purpose": "live", "org.sigmarail.deployment": DEPLOYMENT}
    assert kwargs["volumes"] == {
        str(folder.project): {"bind": "/LeanCLI", "mode": "rw"},
        str(folder.output): {"bind": "/Results", "mode": "rw"},
        str(setup.data_folder): {"bind": "/Lean/Data", "mode": "rw"},
        str(folder.storage): {"bind": "/Storage", "mode": "rw"},
        str(launch.config): {"bind": "/Lean/Launcher/config.json", "mode": "ro"},
        str(launch.data_key): {"bind": "/Lean/Launcher/alpaca-data-key.json", "mode": "ro"},
        str(setup.monitor_root / DEPLOYMENT): {"bind": "/Monitor", "mode": "rw"},  # #883
    }
    assert folder.storage.is_dir() and kwargs["environment"]["PYTHONPATH"] == "/LeanCLI"
    assert (kwargs["network"], kwargs["oom_score_adj"]) == ("sigmarail_default", -500)
    assert kwargs["detach"] is True and kwargs["auto_remove"] is False and kwargs["restart_policy"] == {"Name": "no"}


def test_a_stopped_container_keeps_its_exit_and_log_without_keys_and_its_config_is_written_again(setup):
    docker = FakeDocker(log=f"engine started\nkey {DATA_KEYS.secret_key} host password {CH_PASSWORD}\nexiting")
    runner, launched, _ = _runner(setup, _deployment(), docker, FakeBroker())
    runner.tick()
    first = launched[0].config
    first.write_text("{}")  # the restart writes it afresh from the secret
    docker.states[NAME] = "exited"

    runner.tick()

    log = project.deployment_folder(setup.root, DEPLOYMENT).engine_log.read_text()
    assert f"{NAME} exited 137" in log and "engine started" in log and "exiting" in log
    assert DATA_KEYS.secret_key not in log and CH_PASSWORD not in log and log.count("[redacted]") == 2
    assert docker.calls == [("logs", NAME), ("remove", NAME)] and len(launched) == 2
    assert json.loads(launched[1].config.read_text())["parameters"]["deployment-id"] == DEPLOYMENT


def test_at_its_start_the_runner_removes_only_configs_whose_deployment_has_no_running_container(setup):
    other = "aaaaaaaa-0000-4000-8000-000000000000"
    for deployment_id in (DEPLOYMENT, other):
        (engine.deployment_tmp(setup.tmp_root, deployment_id) / engine.CONFIG_FILE).write_text("{}")
    docker = FakeDocker({NAME: "running"})
    runner, _, _ = _runner(setup, _deployment(status="running"), docker, FakeBroker())

    runner.tick()

    assert (setup.tmp_root / DEPLOYMENT / engine.CONFIG_FILE).exists()  # its engine is running
    assert not (setup.tmp_root / other).exists()


def test_a_container_that_cant_be_created_leaves_no_config(setup, caplog):
    class Refusing(FakeDocker):
        def run(self, launch):
            self.launches.append(launch)
            raise RuntimeError("409 Conflict: the name is in use")

    docker = Refusing()
    runner, launched, _ = _runner(setup, _deployment(), docker, FakeBroker())
    runner.tick()

    assert len(launched) == 1 and runner.store.reports[-1] == ("start_failed", NAME)
    assert not (setup.tmp_root / DEPLOYMENT).exists() and "the name is in use" in caplog.text
    assert SECRET not in caplog.text


def test_a_failed_capture_is_tried_again_at_the_next_pass(setup):
    """#896 round 3, finding 6: not 10 minutes later."""
    docker = FakeDocker({NAME: "running"})
    calls = []

    def produce(folder, package):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("the warehouse is away")
        return Produced()

    runner, _, _ = _runner(setup, _deployment(status="running"), docker, None)
    runner.produce = produce
    project.stage(project.deployment_folder(setup.root, DEPLOYMENT), repo_root=setup.repo_root,
                  deployment_id=DEPLOYMENT, package=project.build_package(
                      _deployment().document, {}, APPROVAL, cash=1.0, account_type="cash", today=NOW.date()))
    clock = [NOW]
    runner.now = lambda: clock[0]
    runner.tick()
    clock[0] = NOW + timedelta(minutes=1)
    runner.tick()
    assert calls == [1, 1]


# ----- the capture job -------------------------------------------------------------------------


def test_the_capture_job_writes_loaded_sessions_in_order_from_the_one_before_the_first_decision(setup):
    from sigmarail.v3_session_capture import NotLoaded

    package = project.build_package(_deployment().document, {}, APPROVAL, cash=1.0, account_type="cash",
                                    today=date(2026, 12, 9))  # first decision 2026-12-10
    folder = project.deployment_folder(setup.root, DEPLOYMENT)
    project.stage(folder, repo_root=setup.repo_root, package=package, deployment_id=DEPLOYMENT)
    (folder.project / "capture" / "index.jsonl").write_text('{"date":"2026-12-09","sha256":"sha256:x"}\n')
    calls = []

    def producer(project_dir, document, params, *, data_date, held, client, cost_fields, benchmark):
        if data_date == "2026-12-11":
            raise NotLoaded(data_date, ["screener_price_tech_daily"])
        calls.append((data_date, sorted(held), cost_fields, benchmark))

    produced = produce_due(folder, package, {"AAA"}, client_factory=lambda: SimpleNamespace(),
                           sessions=lambda client, through, since: ["2026-12-11", "2026-12-10", "2026-12-09",
                                                                    "2026-12-08"],
                           producer=producer)

    assert produced.written == ["2026-12-10"] and calls == [("2026-12-10", ["AAA"], [], "SPY")]


class _Screener:
    """ClickHouse for ``universe_session_dates``: the sessions on or before ``through``, newest
    first, as many as the query's LIMIT allows."""

    def __init__(self, days):
        self.days = sorted(days)

    def query(self, sql, parameters):
        import re

        limit = int(re.search(r"LIMIT (\d+)", sql).group(1))
        rows = [d for d in reversed(self.days) if d <= parameters["through"]][:limit]
        return SimpleNamespace(result_rows=[(date.fromisoformat(d),) for d in rows])


# Sessions from just before the first decision (2026-12-10) to 2026-12-29: 13 after 2026-12-09.
SESSIONS = ["2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16",
            "2026-12-17", "2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24", "2026-12-28",
            "2026-12-29"]


def _capture_folder(setup, index_text):
    package = project.build_package(_deployment().document, {}, APPROVAL, cash=1.0, account_type="cash",
                                    today=date(2026, 12, 9))  # first decision 2026-12-10
    folder = project.deployment_folder(setup.root, DEPLOYMENT)
    project.stage(folder, repo_root=setup.repo_root, package=package, deployment_id=DEPLOYMENT)
    (folder.project / "capture" / "index.jsonl").write_text(index_text)
    return folder, package


def _on(monkeypatch, day):
    from sigmarail_lab.live import paper_runner

    class Today(date):
        @classmethod
        def today(cls):
            return day

    monkeypatch.setattr(paper_runner, "date", Today)


def test_an_outage_of_more_than_ten_sessions_writes_every_missed_session_in_order(setup, monkeypatch):
    # ADR 0099 rule 1: every data date the deployment reads gets its file; files go in date order.
    folder, package = _capture_folder(setup, '{"date":"2026-12-09","sha256":"sha256:x"}\n')
    _on(monkeypatch, date(2026, 12, 29))
    calls = []

    def producer(project_dir, document, params, *, data_date, held, client, cost_fields, benchmark):
        calls.append(data_date)

    produced = produce_due(folder, package, {"AAA"}, client_factory=lambda: _Screener(SESSIONS), producer=producer)

    assert calls == SESSIONS[2:] and produced.written == SESSIONS[2:]
    assert produced.alerts == []


def test_a_gap_in_the_capture_index_is_an_alert_and_not_written_out_of_order(setup, monkeypatch):
    # Files go in date order, so a session missing before the last indexed one can't be filled: an alert.
    folder, package = _capture_folder(setup, '{"date":"2026-12-09","sha256":"sha256:x"}\n'
                                             '{"date":"2026-12-11","sha256":"sha256:y"}\n')
    _on(monkeypatch, date(2026, 12, 14))
    calls = []

    def producer(project_dir, document, params, *, data_date, held, client, cost_fields, benchmark):
        calls.append(data_date)

    produced = produce_due(folder, package, {"AAA"}, client_factory=lambda: _Screener(SESSIONS), producer=producer)

    assert calls == ["2026-12-14"] and produced.written == ["2026-12-14"]
    ((kind, message),) = produced.alerts
    assert kind == "capture_gap" and "2026-12-10" in message


def test_with_no_answer_for_what_is_held_only_the_session_before_the_first_decision_is_written(setup, monkeypatch):
    # Before its first decision the account is new and holds nothing. After it, an empty answer would be a guess.
    folder, package = _capture_folder(setup, "")
    _on(monkeypatch, date(2026, 12, 11))
    calls = []

    def producer(project_dir, document, params, *, data_date, held, client, cost_fields, benchmark):
        calls.append((data_date, held))

    produced = produce_due(folder, package, None, client_factory=lambda: _Screener(SESSIONS), producer=producer)

    assert calls == [("2026-12-09", set())] and produced.written == ["2026-12-09"]
    ((kind, message),) = produced.alerts
    assert (kind, message) == ("held_unknown", (
        "The strategy can't make new decisions, because the runner can't tell which stocks its account holds. The "
        "data file for 2026-12-10 wasn't written, so the strategy skips the session after it and every later one. Any "
        "protective stops it has keep working. Leaving it running doesn't fix this. You can stop it, which sells "
        "nothing."))


def test_a_torn_last_line_of_the_capture_index_is_an_alert(setup, monkeypatch):
    # #932: the producer cuts it at its next append and only logs that; the deployment's alerts say so too.
    folder, package = _capture_folder(setup, '{"date":"2026-12-09","sha256":"sha256:x"}\n{"date":"2026-12-1')
    _on(monkeypatch, date(2026, 12, 10))

    produced = produce_due(folder, package, {"AAA"}, client_factory=lambda: _Screener(SESSIONS),
                           producer=lambda *args, **kwargs: None)

    ((kind, message),) = produced.alerts
    assert kind == "capture_repaired" and '{"date":"2026-12-1' in message


def test_the_runner_raises_the_capture_jobs_alerts_once_each(setup):
    docker = FakeDocker({NAME: "running"})
    runner, _, _ = _runner(setup, _deployment(status="running"), docker, FakeBroker())
    project.stage(project.deployment_folder(setup.root, DEPLOYMENT), repo_root=setup.repo_root,
                  package=project.build_package(_pyramid_doc(max_entries=1, max_exposure=0.95), {}, APPROVAL,
                                                cash=25000.0, account_type="cash", today=NOW.date()),
                  deployment_id=DEPLOYMENT)
    runner.produce = lambda folder, package: Produced([], [("capture_gap", "2026-12-10 has no file")])
    clock = [NOW]
    runner.now = lambda: clock[0]
    runner.tick()
    clock[0] = NOW + timedelta(hours=1)  # past the capture interval: the job runs again
    runner.tick()

    assert [(a["kind"], a["message"]) for a in _runner_alerts(setup) if a["kind"] == "capture_gap"] == [
        ("capture_gap", "2026-12-10 has no file")]


# ----- pieces ----------------------------------------------------------------------------------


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


# Alpaca's answer to DELETE /v2/positions: 207 Multi-Status, one entry per position.
PARTIAL_207 = [
    {"symbol": "AAA", "status": 200, "body": {"id": "o-1", "symbol": "AAA", "side": "sell", "qty": "10"}},
    {"symbol": "BBB", "status": 403, "body": {"code": 40310000, "message": "insufficient qty available for order"}},
    {"symbol": "CCC", "status": 500, "body": None},
]


def test_a_liquidation_reads_each_positions_status_from_alpacas_207():
    # #917 item 1: a refused close is a position still held, not a sale.
    seen = []

    def fetch(request):
        seen.append((request.get_method(), request.full_url.removeprefix("https://paper-api.alpaca.markets")))
        return PARTIAL_207

    result = AlpacaPaper(Keys("PKID", SECRET), fetch=fetch).liquidate()

    assert seen == [("DELETE", "/v2/positions?cancel_orders=true")]
    assert result.closed == ["AAA"]
    assert result.held == {"BBB": "insufficient qty available for order (403)", "CCC": "HTTP 500"}


def test_a_liquidation_with_no_positions_closes_nothing_and_holds_nothing():
    for answer in (None, []):
        result = AlpacaPaper(Keys("PKID", SECRET), fetch=lambda request, a=answer: a).liquidate()
        assert (result.closed, result.held) == ([], {})


@pytest.mark.parametrize("answer", [{"code": 1}, ["AAA"], [{"symbol": "AAA"}], [{"symbol": "AAA", "status": "x"}]])
def test_a_liquidation_answer_alpaca_never_sends_is_an_error(answer):
    with pytest.raises(ValueError, match="207"):
        AlpacaPaper(Keys("PKID", SECRET), fetch=lambda request: answer).liquidate()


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
    import contextlib
    import sys
    import types

    from sigmarail_lab.live import store as store_module

    written = []

    class _Query(list):
        def filter(self, **criteria):
            if "requested_action__in" in criteria:
                return _Query(r for r in self if r.requested_action in criteria["requested_action__in"])
            if "deployment_id" in criteria:
                return types.SimpleNamespace(update=lambda **u: written.append((criteria, u)) or 1)
            return _Query([run]) if criteria.get("run_id") == "run-1" else _Query()

        def exclude(self, **criteria):
            return _Query(r for r in self if r.runner_status not in criteria["runner_status__in"])

        def first(self):
            return self[0] if self else None

    row = types.SimpleNamespace(deployment_id=DEPLOYMENT, requested_action="start", runner_status="", tenant="t",
                                ir_id="ir-1", approval_run_id="run-1", strategy_snapshot={"kind": "doc"},
                                configuration={"starting_cash": 25000.0, "account_type": "margin"},
                                requested_at=NOW - timedelta(minutes=3))
    # Made before cash and account type were stated: unrecorded stays unknown.
    unstated = types.SimpleNamespace(**{**vars(row), "deployment_id": "unstated",
                                        "configuration": {"account_profile_id": "alpaca-paper-1"}})
    ended = types.SimpleNamespace(**{**vars(row), "deployment_id": "other", "requested_action": "stop",
                                     "runner_status": "stopped"})
    # #896: a stop and sell is carried out on an ended deployment, once; a start on an ended one
    # is listed again when the backend resets its status to "".
    to_sell = [types.SimpleNamespace(**{**vars(row), "deployment_id": f"sell-{status}",
                                        "requested_action": "stop_and_liquidate", "runner_status": status})
               for status in ("stopped", "failed", "liquidated")]
    stale = types.SimpleNamespace(**{**vars(row), "deployment_id": "stale", "runner_status": "liquidated"})
    run = types.SimpleNamespace(configuration={"v3_run_spec": APPROVAL})
    models = types.SimpleNamespace(WorkspaceDeploymentReference=types.SimpleNamespace(objects=_Query([row, unstated, ended, *to_sell, stale])),
                                   WorkspaceBacktestReference=types.SimpleNamespace(objects=_Query([run])))
    monkeypatch.setattr(store_module, "_django", lambda: models)
    monkeypatch.setitem(sys.modules, "common", types.ModuleType("common"))
    monkeypatch.setitem(sys.modules, "common.database",
                        types.SimpleNamespace(short_database_use=contextlib.nullcontext))
    monkeypatch.setitem(sys.modules, "django.utils", types.SimpleNamespace(timezone=types.SimpleNamespace(now=lambda: "now")))

    deployment, old, *selling = store_module.DjangoStore().deployments()
    assert [d.deployment_id for d in selling] == ["sell-stopped", "sell-failed"]
    assert (deployment.deployment_id, deployment.starting_cash, deployment.account_type, deployment.approval_spec,
            deployment.params) == (DEPLOYMENT, 25000.0, "margin", APPROVAL, {})
    assert deployment.requested_at == datetime(2026, 12, 11, 22, 57, tzinfo=timezone.utc)
    assert (old.account_profile_id, old.starting_cash, old.account_type) == ("alpaca-paper-1", None, None)
    # #909 finding 3: written only while the action the runner carried out is still the requested one.
    assert store_module.DjangoStore().report(DEPLOYMENT, "running", NAME, action="start") is True
    assert written == [({"deployment_id": DEPLOYMENT, "requested_action": "start"},
                        {"runner_status": "running", "heartbeat_at": "now", "updated_at": "now",
                         "container_name": NAME})]


# ----- alerts the backend reads (#883, step 10's monitor) -----------------------------------------


def _runner_alerts(settings):
    """The monitor tree's runner alerts (#883): never in the deployment's folder."""
    assert not (project.deployment_folder(settings.root, DEPLOYMENT).output / "runner-alerts.jsonl").exists()
    path = settings.monitor_root / DEPLOYMENT / "runner-alerts.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_a_refused_start_on_the_clock_is_an_alert_line(setup):
    runner, _, _ = _runner(setup, _deployment(), FakeDocker(), None, time=FakeTime(3.0))
    runner.tick()

    (line,) = _runner_alerts(setup)
    assert (line["at"], line["source"], line["kind"]) == ("2026-12-11T23:00:00Z", "runner", "clock")
    assert line["message"] == ALERTS["clock_skewed"]


def test_a_correction_is_an_alert_line(setup):
    docker = FakeDocker({NAME: "running"})
    runner, _, _ = _runner(setup, _deployment(status="running"), docker, FakeBroker(),
                           corrections=lambda folder: ["2025-06-03: daily_prices loaded again after its file"])
    project.stage(project.deployment_folder(setup.root, DEPLOYMENT), repo_root=setup.repo_root,
                  package=project.build_package(_pyramid_doc(max_entries=1, max_exposure=0.95), {}, APPROVAL,
                                                cash=25000.0, account_type="cash", today=NOW.date()),
                  deployment_id=DEPLOYMENT)
    runner.tick()

    assert [(a["kind"], a["message"]) for a in _runner_alerts(setup)] == [
        ("correction", "2025-06-03: daily_prices loaded again after its file")]


def test_a_late_dividend_or_split_is_said_once_also_after_the_runner_restarts(setup):
    """Text 5 of #1581, word for word; one alert per ticker, date and action."""
    from sigmarail.v3_session_capture import LateAction

    found = [LateAction("2025-06-03", "AAA", "dividend"), LateAction("2025-06-03", "AAA", "split")]
    project.stage(project.deployment_folder(setup.root, DEPLOYMENT), repo_root=setup.repo_root,
                  package=project.build_package(_pyramid_doc(max_entries=1, max_exposure=0.95), {}, APPROVAL,
                                                cash=25000.0, account_type="cash", today=NOW.date()),
                  deployment_id=DEPLOYMENT)
    for _ in range(2):  # the second is a new runner on the same folders
        runner, _, _ = _runner(setup, _deployment(status="running"), FakeDocker({NAME: "running"}), FakeBroker(),
                               corrections=lambda folder: [], late=lambda folder, package: found)
        runner.tick()
    found.append(LateAction("2025-06-04", "AAA", "dividend"))
    runner, _, _ = _runner(setup, _deployment(status="running"), FakeDocker({NAME: "running"}), FakeBroker(),
                           corrections=lambda folder: [], late=lambda folder, package: found)
    runner.tick()

    dividend = ("AAA: a dividend for {} arrived after that day's data file was written. The file isn't changed, so the "
                "dividend isn't added to this strategy's cash. Using the corrected data means starting a new paper run.")
    assert [(a["kind"], a["ticker"], a["session"], a["message"]) for a in _runner_alerts(setup)] == [
        ("late_dividend", "AAA", "2025-06-03", dividend.format("2025-06-03")),
        ("late_split", "AAA", "2025-06-03",
         "AAA: a split for 2025-06-03 arrived after that day's data file was written. The file isn't changed. Using "
         "the corrected data means starting a new paper run."),
        ("late_dividend", "AAA", "2025-06-04", dividend.format("2025-06-04"))]


def test_a_failed_capture_is_an_alert_line_with_no_keys(setup):
    docker = FakeDocker({NAME: "running"})
    runner, _, _ = _runner(setup, _deployment(status="running"), docker, FakeBroker())
    project.stage(project.deployment_folder(setup.root, DEPLOYMENT), repo_root=setup.repo_root,
                  package=project.build_package(_pyramid_doc(max_entries=1, max_exposure=0.95), {}, APPROVAL,
                                                cash=25000.0, account_type="cash", today=NOW.date()),
                  deployment_id=DEPLOYMENT)

    def failing(folder, package):
        raise OSError(f"login failed for lean:{CH_PASSWORD} with key {DATA_KEYS.secret_key}")

    runner.produce = failing
    runner.tick()

    (line,) = _runner_alerts(setup)
    assert line["kind"] == "capture_failed" and "login failed" in line["message"]
    raw = (setup.monitor_root / DEPLOYMENT / "runner-alerts.jsonl").read_text()
    assert CH_PASSWORD not in raw and DATA_KEYS.secret_key not in raw


def test_a_deployment_given_up_on_is_an_alert_line(setup):
    docker = FakeDocker()
    runner, _, _ = _runner(setup, _deployment(), docker, FakeBroker(), on_launch=None)
    for _ in range(4):
        runner.tick()

    assert [a["kind"] for a in _runner_alerts(setup)][-1] == "gave_up"


def test_the_engine_mounts_only_its_own_monitor_folder(setup):
    runner, launched, _ = _runner(setup, _deployment(), FakeDocker(), FakeBroker())
    runner.tick()

    volumes = launched[-1].run_kwargs()["volumes"]
    assert volumes[str(setup.monitor_root / DEPLOYMENT)] == {"bind": "/Monitor", "mode": "rw"}


def test_no_file_under_the_monitor_tree_holds_a_key(setup):
    """The backend mounts the monitor tree (#883): whatever a deployment does, no key, secret or
    warehouse password is ever written there, though alerts quote errors that held them."""
    docker, broker = FakeDocker(), FakeBroker()
    runner, _, _ = _runner(setup, _deployment(), docker, broker)
    runner.tick()  # started: the keyed engine config exists, outside the monitor tree

    def failing(folder, package):
        raise OSError(f"key {DATA_KEYS.key_id} secret {DATA_KEYS.secret_key} password {CH_PASSWORD}")

    runner.produce = failing
    runner.captured_at.clear()
    runner.tick()
    runner.time_source = FakeTime(9.0)
    runner.clock_checked.clear()
    runner.tick()

    files = [p for p in setup.monitor_root.rglob("*") if p.is_file()]
    # The runner writes only its two files there; the engine's are checked in its own tests.
    assert {p.relative_to(setup.monitor_root / DEPLOYMENT).as_posix() for p in files} == {
        "runner-alerts.jsonl", "runner-status.json"}
    for path in files:
        raw = path.read_bytes()
        for secret in (SECRET, CH_PASSWORD, "PKID", DATA_KEYS.key_id, DATA_KEYS.secret_key):
            assert secret.encode() not in raw, f"{path} holds a key"
    assert not any(setup.monitor_root in p.parents for p in setup.tmp_root.rglob("*"))



# ----- the runner's status (#883) -----------------------------------------------------------------


def _runner_status(settings):
    return json.loads((settings.monitor_root / DEPLOYMENT / "runner-status.json").read_text())


@pytest.mark.parametrize("skew", [3.0, -0.4])
def test_each_clock_check_writes_the_signed_skew(setup, skew):
    """Host minus time server: a server ahead of the host's is a negative skew."""
    runner, _, _ = _runner(setup, _deployment(), FakeDocker(), None, time=FakeTime(skew))
    runner.tick()

    assert _runner_status(setup) == {"at": "2026-12-11T23:00:00Z", "clock_skew_seconds": -skew}
    assert not list((setup.monitor_root / DEPLOYMENT).glob("*.tmp"))


def test_the_runners_status_and_first_alert_sync_their_folder(setup, monkeypatch):
    """#1651: without it a hard crash of the machine can lose the file's name."""
    from tests.test_v3_durable_files import record_syncs

    folder = setup.monitor_root / DEPLOYMENT
    folder.mkdir(parents=True)
    runner, _, _ = _runner(setup, _deployment(), FakeDocker(), None, time=FakeTime(3.0))
    syncs = record_syncs(monkeypatch, folder)

    runner._write_status(runner.store.rows[0], -3.0)
    assert syncs == [55, ["runner-status.json"]]
    runner._write_status(runner.store.rows[0], None)
    assert syncs[2:] == [55, ["runner-status.json"]]
    runner._alert(runner.store.rows[0], "clock", "slow")
    assert syncs[4:] == [80, ["runner-alerts.jsonl", "runner-status.json"]]


def test_a_time_server_that_cant_be_read_blocks_the_start_with_a_null_skew(setup, caplog):
    runner, launched, _ = _runner(setup, _deployment(), FakeDocker(), None, time=FakeTime(None))
    runner.tick()

    assert launched == [] and runner.store.reports == [("clock_skew", None)]
    (line,) = _runner_alerts(setup)
    assert (line["kind"], line["message"]) == ("clock", ALERTS["clock_unread"])
    assert "time.test: timed out" in caplog.text  # the cause is in the runner's log only
    assert _runner_status(setup) == {"at": "2026-12-11T23:00:00Z", "clock_skew_seconds": None}


def _status_skews(settings):
    paths = settings.monitor_root.glob("*/runner-status.json")
    return [json.loads(path.read_text())["clock_skew_seconds"] for path in paths]


def _waiting(settings, time, count=5):
    """A runner with ``count`` starts, all waiting for the clock."""
    runner, launched, _ = _runner(settings, _deployment(), FakeDocker(), None, time=time)
    runner.store.rows = [replace(_deployment(), deployment_id=f"{n}{DEPLOYMENT[1:]}") for n in range(count)]
    return runner, launched


@pytest.mark.parametrize("skew", [3.0, None])
def test_a_pass_asks_the_time_server_once_for_every_deployment(setup, skew):
    time = FakeTime(skew)
    runner, launched = _waiting(setup, time)
    runner.tick()

    assert time.asked == 1 and launched == []
    assert runner.store.reports == [("clock_skew", None)] * 5
    assert _status_skews(setup) == [None if skew is None else -3.0] * 5


def _clocked(settings, skew, count=1):
    """Waiting starts, the seconds that have passed, and by how many the host's clock was changed."""
    passed, changed = [0.0], [0.0]
    true = lambda: NOW + timedelta(seconds=passed[0])  # noqa: E731
    time = FakeTime(skew, at=true)
    runner, launched = _waiting(settings, time, count)
    runner.monotonic = lambda: 100.0 + passed[0]
    runner.now = lambda: true() + timedelta(seconds=changed[0])
    return runner, launched, time, passed, changed


@pytest.mark.parametrize("skew", [3.0, None])
def test_the_time_server_is_asked_at_most_once_a_minute(setup, skew):
    runner, launched, time, passed, _ = _clocked(setup, skew, count=2)
    asked = []
    for passed[0] in (0.0, 1.0, 59.9, 60.0, 119.9, 120.0):
        runner.tick()
        asked.append(time.asked)
    assert asked == [1, 1, 1, 2, 2, 3] and launched == []
    assert _status_skews(setup) == [None if skew is None else -3.0] * 2


@pytest.mark.parametrize(("change", "status", "skew"), [(0.0, "running", 0.0), (3.0, "clock_skew", 3.0)])
def test_an_answer_under_a_minute_old_still_catches_a_clock_that_has_since_gone_wrong(setup, change, status, skew):
    runner, launched, time, passed, changed = _clocked(setup, 0.0)
    first, second = runner.store.rows[0], replace(_deployment(), deployment_id=f"1{DEPLOYMENT[1:]}")
    runner.tick()
    assert (first.runner_status, len(launched)) == ("running", 1)

    runner.store.rows = [second]
    passed[0], changed[0] = 30.0, change
    runner.tick()

    assert time.asked == 1
    assert (second.runner_status, len(launched)) == (status, 2 if status == "running" else 1)
    path = setup.monitor_root / second.deployment_id / "runner-status.json"
    assert json.loads(path.read_text())["clock_skew_seconds"] == skew


def test_each_cause_of_a_failing_clock_check_is_one_alert_until_it_passes(setup):
    time = FakeTime(None)
    docker = FakeDocker({NAME: "running"})
    runner, _, _ = _runner(setup, _deployment(status="running"), docker, None, time=time)
    seen = []
    for skew in (None, None, 3.0, 5.0, None, 0.0, 3.0):  # 5.0 is the same failure as 3.0, only further off
        time.skew = skew
        runner.clock_checked.clear()  # the next day's check, after one that passed
        runner.tick()
        seen.append(len(_runner_alerts(setup)))
    assert seen == [1, 1, 2, 2, 2, 2, 3]
    assert [a["message"] for a in _runner_alerts(setup)] == [
        ALERTS["clock_unread"], ALERTS["clock_skewed"], ALERTS["clock_skewed"]]


@pytest.mark.parametrize(("off", "shown", "status"), [(2.004, "2.01", 2.004), (2.0004, "2.01", 2.001), (3.0, "3.00", 3.0)])
def test_a_refused_clock_never_reads_as_within_the_limit(setup, off, shown, status):
    runner, launched, _ = _runner(setup, _deployment(), FakeDocker(), None, time=FakeTime(-off))
    runner.tick()

    assert launched == [] and _runner_status(setup)["clock_skew_seconds"] == status
    (line,) = _runner_alerts(setup)
    assert line["message"] == ALERTS["clock_skewed"].replace("3.00", shown)


def test_a_persons_new_start_raises_the_clock_alert_again(setup):
    runner, _, _ = _runner(setup, _deployment(), FakeDocker(), None, time=FakeTime(3.0))
    runner.tick()
    runner.tick()
    assert len(_runner_alerts(setup)) == 1
    runner.store.rows[0].runner_status = ""  # as a new request records it
    runner.tick()
    assert [a["message"] for a in _runner_alerts(setup)] == [ALERTS["clock_skewed"]] * 2



# ----- ended deployments (#896 blocking 1) --------------------------------------------------------


@pytest.mark.parametrize("ended", ["stopped", "failed"])
def test_a_stop_and_sell_on_an_ended_deployment_sells_at_the_broker_once(setup, ended):
    docker, broker = FakeDocker(), FakeBroker()
    runner, _, _ = _runner(setup, _deployment("stop_and_liquidate", ended), docker, broker)

    runner.tick()
    broker.liquidated = False
    runner.tick()  # sold: the store no longer lists it

    assert docker.calls == []  # no container to stop
    assert broker.liquidated is False and runner.store.reports == [("liquidated", NAME)]
    assert [(a["kind"], a["message"]) for a in _runner_alerts(setup)] == [
        ("liquidated", "stop and sell: the broker's open orders canceled and every position closed")]


def test_a_start_recorded_while_the_sale_runs_is_kept_and_the_sale_recorded(setup):
    # #909 finding 3: a start with cancelPendingSale lands while the runner sells. The sale stands
    # and is recorded; the start isn't overwritten with "liquidated", so the next pass carries it out.
    docker, broker = FakeDocker(), FakeBroker()
    runner, _, _ = _runner(setup, _deployment("stop_and_liquidate", "stopped"), docker, broker)
    (row,) = runner.store.rows

    def sold_as_the_start_lands():
        broker.liquidated = True
        row.requested_action, row.runner_status = "start", ""  # the backend's _record of a start on an ended one
        return Liquidation(closed=["AAA"], held={})

    broker.liquidate = sold_as_the_start_lands
    runner.tick()

    assert broker.liquidated is True
    assert (row.requested_action, row.runner_status) == ("start", "")
    assert [d.deployment_id for d in runner.store.deployments()] == [DEPLOYMENT]  # the next pass starts it
    alerts = _runner_alerts(setup)
    assert [a["kind"] for a in alerts] == ["liquidated", "request_changed"]
    assert alerts[1]["message"] == ("a new request arrived while the runner carried out 'stop_and_liquidate', which "
                                    "ended 'liquidated': the sale stands, and the new request is carried out at the "
                                    "next pass")


def test_a_partial_sale_is_its_own_status_naming_what_is_still_held(setup):
    # #917 item 1: Alpaca closed AAA and refused BBB. The request ends as partially_liquidated, not
    # liquidated, with an alert naming BBB; the runner doesn't sell again until a new request.
    docker, broker = FakeDocker(), FakeBroker()
    runner, _, _ = _runner(setup, _deployment("stop_and_liquidate", "stopped"), docker, broker)
    broker.liquidate = lambda: Liquidation(closed=["AAA"], held={"BBB": "insufficient qty available for order"})

    runner.tick()
    sold_again = []
    broker.liquidate = lambda: sold_again.append(True)
    runner.tick()

    assert runner.store.reports == [("partially_liquidated", NAME)] and sold_again == []
    assert [(a["kind"], a["message"]) for a in _runner_alerts(setup)] == [(
        "partially_liquidated",
        ("stop and sell: the broker's open orders canceled and AAA closed; still held: BBB "
         "(insufficient qty available for order). Ask for another stop and sell to try again."))]
    assert not listed("stop_and_liquidate", "partially_liquidated")


def _sale_runner(settings, broker_for):
    """A runner with one pending stop and sell and a clock the test moves; ``walk`` ticks once a
    minute, as the service does, and returns the minutes the sale was tried at."""
    clock = [NOW]
    runner = PaperRunner(store=FakeStore([_deployment("stop_and_liquidate", "stopped")]), docker=FakeDocker(),
                         settings=settings, broker_for=broker_for, produce=lambda *a: Produced(),
                         time_source=FakeTime(), splits=_no_splits, now=lambda: clock[0], account_at_broker=True)
    return runner, clock


def _walk(runner, clock, minutes, tried):
    for _ in range(minutes):
        runner.tick()
        clock[0] += timedelta(minutes=1)
    return [int((at - NOW).total_seconds() // 60) for at in tried]


def test_a_sale_the_broker_refuses_is_tried_again_after_a_wait(setup):
    # #954 (the Architect's review of #942): a pass runs every minute, so tries a minute apart
    # gave up in a 3-minute outage. After a failure the sale waits SALE_RETRY_WAITS before the next.
    tried, broker = [], FakeBroker()

    def refused():
        tried.append(clock[0])
        if clock[0] < NOW + timedelta(minutes=3):  # a 3-minute outage
            raise urllib.error.HTTPError("https://broker.test", 403, f"for key {SECRET}", {}, None)
        return Liquidation(closed=["AAA"], held={})

    broker.liquidate = refused
    runner, clock = _sale_runner(setup, lambda profile: broker)

    assert _walk(runner, clock, 10, tried) == [0, 5]
    assert runner.store.reports == [("stopped", NAME)] * 5 + [("liquidated", NAME)]  # a report per pass of the wait
    alerts = _runner_alerts(setup)
    assert [a["kind"] for a in alerts] == ["liquidate_failed", "liquidated"]
    assert alerts[0]["message"] == "The sale failed: HTTP Error 403: for key [redacted]. The runner tries again in 5 minutes."


def test_a_sale_waiting_to_be_tried_again_reports_at_every_pass(setup):
    # #958 point 1: the wait after a failed try reports each pass, so the record's heartbeat
    # stays fresh through the 5- and 15-minute waits; the sale isn't tried early.
    tried, broker = [], FakeBroker()

    def refused():
        tried.append(clock[0])
        raise OSError("HTTP 503")

    broker.liquidate = refused
    runner, clock = _sale_runner(setup, lambda profile: broker)

    assert _walk(runner, clock, 20, tried) == [0, 5]
    assert runner.store.reports == [("stopped", NAME)] * 20  # one per pass, the waits included


def test_a_sale_whose_account_has_no_keys_gives_up_after_its_tries_and_says_to_sell_at_the_broker(setup, caplog):
    # #942 point 1: the account is active in the database but missing from the keys file. The
    # sale is tried MAX_SALE_TRIES times, spaced out, then ends liquidation_failed with one alert
    # saying to sell at the broker; the cause is in the log, and the runner no longer lists it.
    tried = []

    def no_keys(profile):
        tried.append(clock[0])
        raise BrokerKeysError(f"the keys file has no keys for paper account {profile!r}")

    runner, clock = _sale_runner(setup, no_keys)

    assert _walk(runner, clock, 40, tried) == [0, 5, 20]
    assert runner.store.reports == [("stopped", NAME)] * 20 + [("liquidation_failed", NAME)]  # each pass of the waits
    alerts = _runner_alerts(setup)
    assert [a["message"] for a in alerts[:-1]] == [
        "The sale failed: the keys file has no keys for paper account 'alpaca-paper-1'. The runner tries again in 5 minutes.",
        "The sale failed: the keys file has no keys for paper account 'alpaca-paper-1'. The runner tries again in 15 minutes."]
    assert alerts[-1] == {"at": "2026-12-11T23:20:00Z", "source": "runner", "kind": "liquidation_failed",
                          "message": ALERTS["liquidation_failed"]}
    assert "tried again: the keys file has no keys for paper account 'alpaca-paper-1'" in caplog.text
    assert not listed("stop_and_liquidate", "liquidation_failed")


def test_a_sale_the_broker_keeps_refusing_gives_up_after_as_many_tries_and_a_new_sale_starts_afresh(setup, caplog):
    # #942 point 1: a broker error ends the sale after the same tries, with the same words; a person's
    # new stop and sell (the backend clears the status) is tried at once, from a count of none.
    tried, broker = [], FakeBroker()

    def refused():
        tried.append(clock[0])
        raise urllib.error.HTTPError("https://broker.test", 403, f"for key {SECRET}", {}, None)

    broker.liquidate = refused
    runner, clock = _sale_runner(setup, lambda profile: broker)

    assert _walk(runner, clock, 40, tried) == [0, 5, 20]
    assert runner.store.reports[-1] == ("liquidation_failed", NAME)
    assert _runner_alerts(setup)[-1]["message"] == ALERTS["liquidation_failed"]
    assert "HTTP Error 403: for key [redacted]" in caplog.text and SECRET not in caplog.text

    (row,) = runner.store.rows
    row.runner_status = ""  # the backend's _record of a person's new stop and sell
    tried.clear()
    assert _walk(runner, clock, 6, tried) == [40, 45]  # at once, then after the first wait
    assert runner.store.reports[-2:] == [("stopped", NAME), ("stopped", NAME)]  # not given up
    del broker.liquidate  # the broker answers again
    _walk(runner, clock, 15, tried)
    assert broker.liquidated is True and runner.store.reports[-1] == ("liquidated", NAME)


def test_a_sale_with_no_keys_file_set_ends_at_its_first_failure(setup, caplog):
    runner, clock = _sale_runner(replace(setup, keys_file=None), lambda profile: pytest.fail("no broker to ask"))
    _walk(runner, clock, 40, [])

    assert runner.store.reports == [("liquidation_failed", NAME)]
    assert [(a["kind"], a["message"]) for a in _runner_alerts(setup)] == [
        ("liquidation_failed", ALERTS["liquidation_failed"])]
    assert "SIGMARAIL_PAPER_BROKER_KEYS isn't set" in caplog.text


REFUSED = urllib.error.HTTPError("https://broker.test", 403, "Forbidden", {}, None)
UNREACHED = urllib.error.URLError("connection refused")


@pytest.mark.parametrize(("tries", "status"), [
    ([UNREACHED, REFUSED, UNREACHED], "liquidation_failed"),  # none reached an order
    ([TimeoutError("timed out")] * 3, "liquidation_unknown"),  # sent, and no answer came
    ([TimeoutError("timed out"), REFUSED, REFUSED], "liquidation_unknown"),  # the first may have sold
    ([UNREACHED, UNREACHED, ValueError("not a list")], "liquidation_unknown"),
    ([UNREACHED, UNREACHED, http.client.IncompleteRead(b"[")], "liquidation_unknown"),
    ([UNREACHED, UNREACHED, urllib.error.HTTPError("https://broker.test", 504, "Timeout", {}, None)],
     "liquidation_unknown"),
])
def test_a_sale_the_broker_may_have_taken_never_says_nothing_was_sold(setup, tries, status):
    left, broker = list(tries), FakeBroker()

    def fail():
        raise left.pop(0)

    broker.liquidate = fail
    runner, clock = _sale_runner(setup, lambda profile: broker)
    _walk(runner, clock, 40, [])

    assert left == [] and runner.store.reports[-1] == (status, NAME)
    last = _runner_alerts(setup)[-1]
    assert (last["kind"], last["message"]) == (status, ALERTS[status])
    assert not listed("stop_and_liquidate", status)


def test_a_try_with_no_clear_answer_says_the_sale_may_have_gone_through_and_a_refused_one_that_it_failed(setup, caplog):
    left, broker = [TimeoutError(f"timed out for key {SECRET}"), REFUSED], FakeBroker()

    def fail():
        raise left.pop(0)

    broker.liquidate = fail
    runner, clock = _sale_runner(setup, lambda profile: broker)
    _walk(runner, clock, 6, [])

    assert [(a["kind"], a["message"]) for a in _runner_alerts(setup)] == [
        ("liquidate_failed", ALERTS["liquidate_unanswered"]),
        ("liquidate_failed", "The sale failed: HTTP Error 403: Forbidden. The runner tries again in 15 minutes.")]
    assert "timed out for key [redacted]" in caplog.text and SECRET not in caplog.text


def test_a_keys_file_that_cant_be_read_sold_nothing(setup):
    def unreadable(profile):
        raise PermissionError("permission denied")

    runner, clock = _sale_runner(setup, unreadable)
    _walk(runner, clock, 40, [])

    assert runner.store.reports[-1] == ("liquidation_failed", NAME)


def test_a_plain_stop_never_touches_a_liquidated_deployment(setup):
    docker, broker = FakeDocker(), FakeBroker()
    runner, _, _ = _runner(setup, _deployment("stop", "liquidated"), docker, broker)
    runner.tick()

    assert runner.store.reports == [] and docker.calls == [] and broker.liquidated is False


def test_a_start_on_a_deployment_that_gave_up_today_starts_it_again(setup):
    """The backend resets an ended deployment's status to "" on a person's start: the day's
    restart count is cleared, so it starts though it gave up earlier today."""
    docker = FakeDocker()
    deployment = _deployment()
    runner, launched, _ = _runner(setup, deployment, docker, FakeBroker(), on_launch=None)
    for _ in range(5):
        runner.tick()
    assert deployment.runner_status == "failed"
    started = len(launched)

    deployment.runner_status = ""  # the backend's start on an ended deployment
    runner.tick()  # it fails to start once more: the first failure of a new start, not a sixth

    assert len(launched) == started + 1 and deployment.runner_status == "start_failed"


# ----- the saved account (#1580) -----------------------------------------------------------------


def _save_account(settings, **fields):
    """What the engine leaves: 1,204.5 settled, 312 not, 10 AAA at 48 last at 51, and a buy of 3 BBB."""
    folder = project.deployment_folder(settings.root, DEPLOYMENT)
    account_file.write_account(folder.output / account_file.ACCOUNT_FILE, {
        "deployment": DEPLOYMENT, "run_package": folder.package()["hashes"]["package"],
        "saved_at": "2026-12-14T15:00:00+00:00", "last_session": "2026-12-14", "cash": 1204.5,
        "unsettled": [{"amount": 312.0, "settles_at": "2026-12-15T11:00:00+00:00"}],
        "holdings": [{"ticker": "AAA", "lean_id": "AAA R735QTJ8XC9X", "quantity": 10, "average_price": 48.0,
                      "price": 51.0}],
        "prices": {}, "fills": {}, "state": None, "protection": None, "results_seq": 0, "close_priced": None,
        "corporate_actions": {"through": "2026-12-14", "sessions": {}, "settled": {}, "stopped": [],
                              "far_session": None, "far": [], "opened": [], "unpriced": [], "unread": None,
                              "unreadable": {}, "unapplied": {}, "caught_up": [], "lines": []},
        "orders": [{"order_id": 1, "symbol": "BBB", "quantity": 3, "status": "pending"},
                   {"order_id": 2, "symbol": "CCC", "quantity": 3, "status": "filled"}], **fields})
    return folder


def _started_once(setup, **runner):
    docker = FakeDocker()
    made, launched, _ = _runner(setup, _deployment(), docker, None, **runner)
    made.tick()
    return made, docker, launched


def test_a_restart_gives_lean_the_saved_cash_and_holdings_and_is_always_an_alert(setup):
    runner, docker, launched = _started_once(setup)
    config = json.loads(launched[0].config.read_text())
    assert (config["live-cash-balance"], config["live-holdings"]) == (
        '[{"Amount": 25000.0, "Currency": "USD"}]', "[]")
    assert _runner_alerts(setup) == []  # a person started it
    _save_account(setup)
    docker.states[NAME] = "exited"

    runner.tick()

    config = json.loads(launched[1].config.read_text())
    assert json.loads(config["live-cash-balance"]) == [{"Amount": 1204.5, "Currency": "USD"}]
    assert json.loads(config["live-holdings"]) == [
        {"symbol": {"value": "AAA", "id": "AAA R735QTJ8XC9X"}, "a": 48.0, "q": 10, "p": 51.0}]
    assert [line["kind"] for line in _runner_alerts(setup)] == ["restarted"]
    assert _runner_alerts(setup)[0]["message"] == ALERTS["restarted"]


def test_a_host_restart_is_an_alert_and_a_persons_stop_and_start_is_not(setup):
    runner, docker, launched = _started_once(setup)
    docker.states.clear()  # the host restarted: no containers
    runner.tick()
    runner.tick()  # it runs: no second alert
    assert [line["kind"] for line in _runner_alerts(setup)] == ["restarted"]

    runner.store.rows[0].requested_action = "stop"
    runner.tick()
    runner.store.rows[0].requested_action, runner.store.rows[0].runner_status = "start", ""
    runner.tick()
    assert len(launched) == 3 and [line["kind"] for line in _runner_alerts(setup)] == ["restarted"]


def _tear(folder):
    path = folder.output / account_file.ACCOUNT_FILE
    path.write_bytes(path.read_bytes()[:200])


def _remove(folder):
    (folder.output / account_file.ACCOUNT_FILE).unlink()
    (folder.output / "sessions").mkdir()
    (folder.output / "sessions" / "2026-12-14.json").write_text("{}")


@pytest.mark.parametrize("damage, why", [
    (_tear, "the file is incomplete or damaged"), (_remove, "the file is missing, although the deployment has run before")])
def test_an_account_that_cannot_be_used_ends_the_deployment_and_starts_nothing(setup, damage, why):
    runner, docker, launched = _started_once(setup)
    damage(_save_account(setup))
    docker.states[NAME] = "exited"

    runner.tick()
    runner.tick()

    assert len(launched) == 1 and runner.store.reports[-1] == ("failed", NAME)
    assert [(line["kind"], line["message"]) for line in _runner_alerts(setup)] == [
        ("restarted", ALERTS["restarted"]),
        ("account_unusable", ALERTS["account_unusable"].replace("{why}", why))]


def test_the_session_files_tickers_come_from_the_saved_account(setup):
    _started_once(setup)
    folder = project.deployment_folder(setup.root, DEPLOYMENT)
    assert held_now(folder, folder.package()) == set()  # it never ran: it holds nothing
    _save_account(setup)
    assert held_now(folder, folder.package()) == {"AAA", "BBB"}
    _tear(folder)
    assert held_now(folder, folder.package()) is None


# ----- the morning's splits (ADR 0150 rule 3, #1581) ----------------------------------------------


class Splits:
    """Answers with ``splits``, or raises it; keeps each range asked for."""

    def __init__(self, *splits, error=None):
        self.listed, self.error, self.asked = morning_splits.MorningList(splits), error, []

    def __call__(self, since, through):
        self.asked.append((since.isoformat(), through.isoformat()))
        if self.error is not None:
            raise self.error
        return self.listed


def _new_york(day, clock):
    hour, minute = map(int, clock.split(":"))
    return datetime(2026, 12, day, hour + 5, minute, tzinfo=timezone.utc)


def test_the_days_splits_are_asked_for_once_from_nine_since_the_last_day_the_account_has(setup):
    split = morning_splits.ListedSplit(date(2026, 12, 16), "AAA", 2.0, 1.0)
    clock, splits = [_new_york(14, "08:00")], Splits(split)
    runner, _, _ = _runner(setup, _deployment(), FakeDocker(), None, splits=splits, now=lambda: clock[0],
                           time=FakeTime(at=lambda: clock[0]))
    runner.tick()
    folder = _save_account(setup)  # its splits are applied through Monday the 14th
    for day, at in ((16, "08:59"), (16, "09:00"), (16, "09:01")):
        clock[0] = _new_york(day, at)
        runner.tick()
        assert splits.asked == ([] if at == "08:59" else [("2026-12-15", "2026-12-16")])

    written = morning_splits.read_list(folder.project, date(2026, 12, 16), date(2026, 12, 15))
    assert written == morning_splits.MorningList((split,))
    clock[0] = _new_york(19, "10:00")  # a Saturday
    runner.tick()
    assert len(splits.asked) == 1


def test_the_list_goes_on_covering_the_day_of_a_split_that_couldnt_be_read(setup):
    clock, splits = [_new_york(14, "08:00")], Splits()
    runner, _, _ = _runner(setup, _deployment(), FakeDocker(), None, splits=splits, now=lambda: clock[0],
                           time=FakeTime(at=lambda: clock[0]))
    runner.tick()
    unread = paper_actions.UnreadSplit(date(2026, 12, 14), date(2026, 12, 14), morning_splits.BAD_FIGURES)
    _save_account(setup, corporate_actions=paper_actions.CorporateActions(
        through=date(2026, 12, 16), unreadable={"AAA": unread}).to_json())
    clock[0] = _new_york(17, "09:00")
    runner.tick()
    assert splits.asked == [("2026-12-14", "2026-12-17")]


def test_splits_that_cant_be_read_leave_no_file_and_are_asked_for_again_next_minute(setup):
    clock, splits = [_new_york(14, "09:00")], Splits(error=SplitsUnreadable("no answer"))
    runner, _, launched = _runner(setup, _deployment(), FakeDocker(), None, splits=splits, now=lambda: clock[0],
                           time=FakeTime(at=lambda: clock[0]))
    folder = project.deployment_folder(setup.root, DEPLOYMENT)
    runner.tick()  # a start: the engine is launched all the same, and says it itself at 09:25

    assert len(launched) == 1 and not morning_splits.list_path(folder.project, date(2026, 12, 14)).exists()
    splits.error = None
    clock[0] = _new_york(14, "09:01")
    runner.tick()
    # A new deployment has no account yet: from ten days before its first session, the 15th.
    assert splits.asked == [("2026-12-05", "2026-12-14")] * 2
    assert morning_splits.read_list(folder.project, date(2026, 12, 14), date(2026, 12, 14)) == morning_splits.MorningList()


@use_screener_components(False)  # the former single table; test_screener_components.py covers the divided ones
def test_late_dividends_are_looked_for_by_what_the_account_held_before_each_open(setup, monkeypatch):
    from sigmarail.v3_session_capture import LateAction
    from sigmarail_lab.live.paper_runner import check_late_actions
    from tests.test_v3_session_capture import DATES, FAKE_ACTIONS, FAKE_ROWS, _Warehouse, produce

    folder = project.deployment_folder(setup.root, DEPLOYMENT)
    package = project.build_package(_deployment().document, {}, APPROVAL, cash=1.0, account_type="cash",
                                    today=NOW.date())
    project.stage(folder, repo_root=setup.repo_root, package=package, deployment_id=DEPLOYMENT)
    client = _Warehouse(FAKE_ROWS)
    for day in DATES[:2]:
        produce(folder.project, client, day)
    assert check_late_actions(folder, package, client_factory=lambda: client) == []  # a new account

    _save_account(setup, corporate_actions={
        "through": "2032-03-02", "sessions": {"2032-03-02": {"held": {"A": 5}, "splits": {}}},
        "settled": {"2032-03-01": ["B"]}, "stopped": [], "far_session": None, "far": [], "opened": [], "unpriced": [],
        "unread": None, "unreadable": {}, "unapplied": {}, "caught_up": [], "lines": []})
    for day in DATES[:2]:
        monkeypatch.setitem(FAKE_ACTIONS, day, {t: ([("dividend", 0.5)], []) for t in ("A", "B")})
    assert check_late_actions(folder, package, client_factory=lambda: client) == [
        LateAction("2032-03-01", "B", "dividend"), LateAction("2032-03-02", "A", "dividend")]

    (folder.output / account_file.ACCOUNT_FILE).write_text("{")  # a start on it has its own alert
    assert check_late_actions(folder, package, client_factory=lambda: client) == []


# ----- stop and sell in the deployment's own account (ADR 0150 rule 4, #1582) ------------------


def _selling(setup, status="running", *, others=()):
    """A started deployment with the saved account of ``_save_account`` (10 AAA and a buy that
    waits), and a stop and sell asked for. No broker: the account is in the engine."""
    runner, docker, launched = _started_once(setup)
    folder = _save_account(setup)
    docker.others = set(others)
    row = runner.store.rows[0]
    row.requested_action, row.runner_status = "stop_and_liquidate", status
    runner.store.reports.clear()
    return runner, docker, launched, folder.output


def _sold_account(setup, request, sold, *, holdings=(), orders=()):
    """The account the engine saved after its sales for ``request`` filled."""
    sales = [{"order_id": 10 + i, "symbol": t, "quantity": -q, "status": "filled", "fill_quantity": -q,
              "tag": f"{paper_sale.SALE_TAG}#{request}"} for i, (t, q) in enumerate(sorted(sold.items()))]
    _save_account(setup, holdings=[{"ticker": t, "lean_id": t, "quantity": q, "average_price": 48.0, "price": 51.0}
                                   for t, q in holdings], orders=[*sales, *orders])


def _answer(setup, output, sold, unsold, *, holdings=(), orders=(), stops=(), request=None):
    """What the engine leaves when it is done: its answer, and the account it saved."""
    request = request or paper_sale.read_request(output)
    _sold_account(setup, request, sold, holdings=holdings, orders=orders)
    (output / paper_sale.RESULT_FILE).write_text(json.dumps(
        {"request": request, "finished_at": "2026-12-14T15:01:00+00:00", "sold": sold, "unsold": unsold,
         "stops": list(stops)}))


def _kinds(setup):
    return [(a["kind"], a["message"]) for a in _runner_alerts(setup)]


def test_a_stop_and_sell_asks_the_running_engine_once_and_reports_nothing_sold_until_it_answers(setup):
    runner, docker, launched, output = _selling(setup)

    runner.tick()
    request = paper_sale.read_request(output)
    runner.tick()
    runner.tick()

    assert len(request) == 32 and paper_sale.read_request(output) == request  # asked once
    assert docker.states[NAME] == "running" and ("stop", NAME) not in docker.calls
    assert runner.store.reports == [("running", NAME)] * 3
    assert _kinds(setup) == [("sale_requested", ALERTS["sell_requested"])]
    assert len(launched) == 1


def test_the_engines_answer_that_the_saved_account_agrees_with_is_reported_sold(setup):
    runner, docker, _, output = _selling(setup)
    runner.tick()
    _answer(setup, output, {"AAA": 10}, {})

    runner.tick()

    assert runner.store.reports[-1] == ("liquidated", NAME)
    assert _kinds(setup)[-1] == ("liquidated", ALERTS["sell_done"])
    assert NAME not in docker.states and docker.calls[-3:] == [("stop", NAME), ("logs", NAME), ("remove", NAME)]
    assert not (output / paper_sale.REQUEST_FILE).exists() and not (output / paper_sale.RESULT_FILE).exists()
    runner.tick()  # and it is no longer acted on
    assert len(runner.store.reports) == 2


def test_shares_the_engine_could_not_sell_read_partly_sold_and_are_named(setup):
    runner, _, _, output = _selling(setup)
    runner.tick()
    # ZZZ's protective stop couldn't be cancelled, so it is still in place.
    _answer(setup, output, {"AAA": 4, "SATS": 4}, {"AAA": 6, "ZZZ": 1}, holdings=[("AAA", 6), ("ZZZ", 1)], stops=["ZZZ"],
            orders=[{"order_id": 7, "symbol": "ZZZ", "quantity": -1, "status": "pending",
                     "order_type": "protective_stop"}])

    runner.tick()

    assert runner.store.reports[-1] == ("partially_liquidated", NAME)
    assert _kinds(setup)[-1] == ("partially_liquidated", ALERTS["sell_partly"])
    assert "Still held: AAA (6 shares, no protective stop), ZZZ (1 share, protective stop still in place)." \
        in ALERTS["sell_partly"]


@pytest.mark.parametrize("stops, orders", [
    (["AAA"], []),  # the answer says a stop is in place; the account has none
    ([], [{"order_id": 7, "symbol": "AAA", "quantity": -6, "status": "pending", "order_type": "protective_stop"}]),
    (["SATS"], []),  # a stop for a ticker that isn't held
], ids=["no such stop", "a stop the answer doesn't name", "not a holding"])
def test_an_answer_whose_stops_the_saved_account_does_not_show_is_never_reported_sold(setup, stops, orders):
    runner, _, _, output = _selling(setup)
    runner.tick()
    _answer(setup, output, {"AAA": 4}, {"AAA": 6}, holdings=[("AAA", 6)], stops=stops, orders=orders)

    runner.tick()

    assert runner.store.reports[-1] == ("liquidation_unknown", NAME)


@pytest.mark.parametrize("left", [
    {"holdings": [("AAA", 10)]},  # the answer says all was sold; the account still holds it
    {"orders": [{"order_id": 1, "symbol": "BBB", "quantity": 3, "status": "pending"}]},
], ids=["still held", "an order still waits"])
def test_an_answer_the_saved_account_does_not_agree_with_is_never_reported_sold(setup, left):
    runner, _, _, output = _selling(setup)
    runner.tick()
    _answer(setup, output, {"AAA": 10}, {}, **left)

    runner.tick()

    assert runner.store.reports[-1] == ("liquidation_unknown", NAME)
    assert _kinds(setup)[-1] == ("liquidation_unknown", ALERTS["sell_unknown"])


def test_a_runner_that_restarts_during_the_sale_keeps_the_same_request(setup):
    runner, docker, _, output = _selling(setup)
    runner.tick()
    request = paper_sale.read_request(output)

    again, _, _ = _runner(setup, _deployment("stop_and_liquidate", "running"), docker, None)
    again.tick()
    assert paper_sale.read_request(output) == request
    assert [kind for kind, _ in _kinds(setup)] == ["sale_requested"]
    _answer(setup, output, {"AAA": 10}, {})
    again.tick()
    assert again.store.reports == [("running", NAME), ("liquidated", NAME)]


def test_a_runner_that_stopped_before_its_report_reports_the_same_end_and_asks_for_no_second_sale(setup):
    runner, docker, _, output = _selling(setup)
    runner.tick()
    _answer(setup, output, {"AAA": 4}, {"AAA": 6}, holdings=[("AAA", 6)])
    runner.store.report = lambda *a, **k: pytest.fail("the runner stopped here")
    with pytest.raises(BaseException, match="the runner stopped here"):
        runner._stop(replace(runner.store.rows[0]))
    # The request stays with its answer until the report is made: no answer is ever read without it.
    assert (output / paper_sale.REQUEST_FILE).exists() and (output / paper_sale.RESULT_FILE).exists()

    again, launched, _ = _runner(setup, _deployment("stop_and_liquidate", "running"), docker, None)
    again.tick()

    assert again.store.reports == [("partially_liquidated", NAME)] and len(launched) == 1  # never started again
    assert not (output / paper_sale.REQUEST_FILE).exists() and not (output / paper_sale.RESULT_FILE).exists()


def test_a_new_stop_and_sell_never_repeats_the_answer_a_stopped_runner_left_behind(setup):
    # The runner reported the first sale's end and stopped before it removed the request and its answer.
    runner, docker, launched, output = _selling(setup)
    runner.tick()
    first = paper_sale.read_request(output)
    _answer(setup, output, {"AAA": 4}, {"AAA": 6}, holdings=[("AAA", 6)])
    clear, paper_sale.clear = paper_sale.clear, lambda output: pytest.fail("the runner stopped here")
    try:
        with pytest.raises(BaseException, match="the runner stopped here"):
            runner._stop(replace(runner.store.rows[0]))
    finally:
        paper_sale.clear = clear
    assert runner.store.reports[-1] == ("partially_liquidated", NAME)
    assert (output / paper_sale.REQUEST_FILE).exists() and (output / paper_sale.RESULT_FILE).exists()

    # The person asks again a minute later, which clears the status. The 6 shares left are asked for anew.
    asked_again = replace(_deployment("stop_and_liquidate", ""), requested_at=NOW + timedelta(minutes=1))
    later = lambda: NOW + timedelta(minutes=2)
    again, _, _ = _runner(setup, asked_again, docker, None, now=later, time=FakeTime(at=later))
    again.tick()

    second = paper_sale.read_request(output)
    assert second is not None and second != first and not (output / paper_sale.RESULT_FILE).exists()
    assert again.store.reports == [("starting", NAME), ("running", NAME)] and len(launched) == 2
    assert [kind for kind, _ in _kinds(setup)] == ["sale_requested", "partially_liquidated", "sale_requested"]


def test_a_request_the_runner_wrote_after_the_person_asked_is_kept_when_no_report_was_made(setup):
    runner, docker, _, output = _selling(setup, "")
    runner.store.rows[0].requested_at = NOW - timedelta(minutes=1)
    runner.store.report = lambda *a, **k: pytest.fail("the runner stopped here")
    with pytest.raises(BaseException, match="the runner stopped here"):
        runner._stop(replace(runner.store.rows[0]))
    request = paper_sale.read_request(output)
    _answer(setup, output, {"AAA": 10}, {})

    asked = replace(_deployment("stop_and_liquidate", ""), requested_at=NOW - timedelta(minutes=1))
    again, _, _ = _runner(setup, asked, docker, None)
    again.tick()

    assert request is not None and again.store.reports == [("liquidated", NAME)]
    assert _kinds(setup) == [("sale_requested", ALERTS["sell_requested"]), ("liquidated", ALERTS["sell_done"])]


def test_a_runner_that_restarts_between_the_sales_engine_starts_goes_on_counting_them(setup):
    runner, docker, launched, output = _selling(setup)
    runner.tick()
    reports = []
    for _ in range(5):  # the engine exits each time, and each pass is a runner that just started
        docker.states[NAME] = "exited"
        again, _, _ = _runner(setup, replace(runner.store.rows[0]), docker, None)
        again.store.rows = runner.store.rows
        again.tick()
        reports += again.store.reports

    assert len(launched) == 1 + 3  # the first start, then three tries for the sale and no more
    assert paper_sale.read_request(output) is None
    assert reports == [("starting", NAME), ("running", NAME)] * 3 + [("liquidation_failed", NAME)]
    assert [kind for kind, _ in _kinds(setup)] == ["sale_requested", "liquidation_failed"]


def test_a_runner_that_restarts_while_the_sale_waits_for_the_extra_engine_does_not_say_so_again(setup):
    others = {"sigmarail-live-a", "sigmarail-live-b", "sigmarail-live-c"}
    runner, docker, launched, output = _selling(setup, "stopped", others=others)
    docker.states.pop(NAME)
    runner.tick()
    assert paper_sale.read_progress(output) == (0, True)

    again, _, _ = _runner(setup, _deployment("stop_and_liquidate", "waiting_slot"), docker, None)
    again.tick()

    assert len(launched) == 1 and again.store.reports == [("waiting_slot", None)]
    assert _kinds(setup) == [("sale_requested", ALERTS["sell_requested"]), ("sale_waiting", ALERTS["sell_waits"])]


def test_the_runners_notes_in_a_request_leave_the_request_and_its_time_as_they_were(tmp_path):
    assert paper_sale.read_progress(tmp_path) == (0, False)
    with pytest.raises(paper_sale.SaleFileError, match="sell-request.json is missing"):
        paper_sale.note_progress(tmp_path, starts=1)
    paper_sale.write_request(tmp_path, "r1", "2026-12-11T23:00:00+00:00")
    assert paper_sale.read_progress(tmp_path) == (0, False)

    paper_sale.note_progress(tmp_path, starts=2)
    paper_sale.note_progress(tmp_path, waits_said=True)

    assert paper_sale.read_progress(tmp_path) == (2, True)
    assert paper_sale.read_asked(tmp_path) == ("r1", datetime(2026, 12, 11, 23, 0, tzinfo=timezone.utc))
    (tmp_path / paper_sale.REQUEST_FILE).write_text('{"request": "r1", "asked_at": "x", "starts": true, "waits_said": 1}')
    assert paper_sale.read_progress(tmp_path) == (0, False)


def test_asked_while_the_engine_is_down_it_is_started_so_the_sale_is_in_that_account(setup):
    runner, docker, launched, output = _selling(setup, "stopped")
    docker.states.pop(NAME)

    runner.tick()

    assert len(launched) == 2 and docker.states[NAME] == "running"
    assert json.loads(json.loads(launched[1].config.read_text())["live-holdings"])[0]["q"] == 10
    assert paper_sale.read_request(output) is not None
    assert runner.store.reports == [("starting", NAME), ("running", NAME)]
    runner.tick()
    assert runner.store.reports[-1] == ("running", NAME) and len(launched) == 2
    assert [kind for kind, _ in _kinds(setup)] == ["sale_requested"]


def test_asked_while_the_engine_is_down_the_sale_does_not_wait_for_a_free_slot(setup):
    # Two other deployments run, which is the limit for starts. A person's exit starts above it.
    runner, docker, launched, output = _selling(setup, "stopped", others={"sigmarail-live-a", "sigmarail-live-b"})
    docker.states.pop(NAME)

    runner.tick()

    assert len(launched) == 2 and docker.states[NAME] == "running"
    assert runner.store.reports == [("starting", NAME), ("running", NAME)]
    assert [kind for kind, _ in _kinds(setup)] == ["sale_requested"]


def test_a_second_sale_that_needs_an_engine_waits_for_the_first_and_says_so_once(setup):
    # Three others run: the two the limit allows and another deployment's stop and sell.
    others = {"sigmarail-live-a", "sigmarail-live-b", "sigmarail-live-c"}
    runner, docker, launched, output = _selling(setup, "stopped", others=others)
    docker.states.pop(NAME)

    runner.tick()
    runner.tick()

    assert len(launched) == 1 and runner.store.reports == [("waiting_slot", None)] * 2
    assert _kinds(setup) == [("sale_requested", ALERTS["sell_requested"]), ("sale_waiting", ALERTS["sell_waits"])]

    docker.others = others - {"sigmarail-live-c"}  # the first sale ended
    runner.tick()
    assert len(launched) == 2 and runner.store.reports[-1] == ("running", NAME)


OTHER = "7c1d0e52-1a2b-4c3d-8e9f-a0b1c2d3e4f5"


@pytest.mark.parametrize("selling, reports", [
    (True, [("starting", NAME), ("running", NAME)]),  # the sale's engine is the one above the limit
    (False, [("waiting_slot", None)]),
], ids=["beside a stop and sell's engine", "beside two that run"])
def test_a_start_counts_one_stop_and_sells_engine_as_taking_no_slot(setup, selling, reports):
    from sigmarail_lab.live import engine

    other = engine.container_name(OTHER)
    docker = FakeDocker(states={other: "running"}, others={"sigmarail-live-a"})
    runner, launched, _ = _runner(setup, _deployment(), docker, None)
    runner.store.rows.append(replace(_deployment("stop_and_liquidate" if selling else "start", "running"),
                                     deployment_id=OTHER))

    runner.tick()

    assert [r for r in runner.store.reports if r[1] in (NAME, None)][:len(reports)] == reports
    assert len([launch for launch in launched if launch.deployment_id == DEPLOYMENT]) == (1 if selling else 0)


def test_an_engine_that_cannot_be_started_ends_the_sale_once_as_failed_with_what_is_still_held(setup):
    runner, docker, launched, output = _selling(setup, "stopped")
    docker.states.pop(NAME)
    docker.on_run = None  # the container never appears

    for _ in range(6):
        runner.tick()

    assert len(launched) == 1 + 3  # the first start, then three tries for the sale
    assert runner.store.reports == [("starting", NAME), ("start_failed", NAME)] * 3 + [("liquidation_failed", NAME)]
    assert _kinds(setup) == [("sale_requested", ALERTS["sell_requested"]),
                             ("liquidation_failed", ALERTS["sell_engine_failed"])]
    assert ALERTS["sell_engine_failed"].startswith(
        "Stop and sell failed and nothing was sold: SigmaRail couldn't keep this deployment's engine running in 3 "
        "tries. The account still holds AAA (10 shares, no protective stop). 1 order is still waiting. ")
    assert not (output / paper_sale.REQUEST_FILE).exists() and runner.store.rows[0].runner_status == "liquidation_failed"


def test_an_engine_that_stopped_after_it_sold_and_before_it_answered_is_reported_sold(setup):
    runner, docker, launched, output = _selling(setup)
    runner.tick()
    _sold_account(setup, paper_sale.read_request(output), {"AAA": 10})
    docker.states[NAME] = "exited"  # no answer was written

    runner.tick()

    assert len(launched) == 1 and runner.store.reports[-1] == ("liquidated", NAME)
    assert _kinds(setup)[-1] == ("liquidated", ALERTS["sell_done"])
    assert NAME not in docker.states and not (output / paper_sale.REQUEST_FILE).exists()


def test_an_engine_that_sold_part_and_then_kept_stopping_says_what_sold_and_what_is_left(setup):
    runner, docker, launched, output = _selling(setup)
    runner.tick()
    _sold_account(setup, paper_sale.read_request(output), {"SATS": 4}, holdings=[("AAA", 10)], orders=[
        {"order_id": 7, "symbol": "AAA", "quantity": -10, "status": "pending", "order_type": "protective_stop"}])
    for _ in range(4):
        docker.states[NAME] = "exited"
        runner.tick()

    assert len(launched) == 4 and runner.store.reports[-1] == ("partially_liquidated", NAME)
    assert _kinds(setup)[-1] == ("partially_liquidated", ALERTS["sell_engine_partly"])
    assert ("Sold: SATS (4 shares). The account still holds AAA (10 shares, protective stop still in place). Nothing "
            "fills while") in ALERTS["sell_engine_partly"]


@pytest.mark.parametrize("left", [
    "{not json",
    json.dumps({"request": "0" * 32, "finished_at": "2026-12-01T15:01:00+00:00", "sold": {"AAA": 10}, "unsold": {},
                "stops": []}),
], ids=["can't be read", "a withdrawn sale's"])
def test_an_answer_that_is_not_this_requests_is_never_read_as_the_sales_end(setup, left):
    runner, docker, launched, output = _selling(setup)
    (output / paper_sale.RESULT_FILE).write_text(left)  # left in the folder before this request

    runner.tick()
    request = paper_sale.read_request(output)
    assert len(request) == 32 and request != "0" * 32
    assert not (output / paper_sale.RESULT_FILE).exists()  # gone before the request is written
    (output / paper_sale.RESULT_FILE).write_text(left)  # and one that appears beside the request
    runner.tick()

    assert runner.store.reports == [("running", NAME)] * 2 and docker.states[NAME] == "running"
    assert [kind for kind, _ in _kinds(setup)] == ["sale_requested"]


def test_a_plain_stop_after_a_sale_was_asked_takes_the_request_back(setup):
    runner, docker, _, output = _selling(setup)
    runner.tick()
    first = paper_sale.read_request(output)
    row = runner.store.rows[0]

    row.requested_action = "stop"
    runner.tick()
    assert runner.store.reports[-1] == ("stopped", NAME)
    assert not (output / paper_sale.REQUEST_FILE).exists()

    row.requested_action, docker.states[NAME] = "stop_and_liquidate", "running"
    runner.tick()
    assert paper_sale.read_request(output) not in (None, first)  # a new request, so its sales are placed


@pytest.mark.parametrize("ran", [True, False], ids=["an empty saved account", "never ran"])
def test_an_account_with_nothing_to_sell_is_done_without_starting_the_engine(setup, ran):
    runner, docker, launched, output = _selling(setup, "stopped")
    docker.states.pop(NAME)
    if ran:
        _save_account(setup, holdings=[], orders=[{"order_id": 2, "symbol": "CCC", "quantity": 3, "status": "filled"}])
    else:
        (output / account_file.ACCOUNT_FILE).unlink()

    runner.tick()

    assert len(launched) == 1 and runner.store.reports == [("liquidated", NAME)]
    assert _kinds(setup) == [("liquidated", ALERTS["sell_nothing"])]
    assert not (output / paper_sale.REQUEST_FILE).exists()


def test_a_saved_account_that_cannot_be_used_fails_the_sale_and_sells_nothing(setup):
    runner, docker, launched, output = _selling(setup, "stopped")
    docker.states.pop(NAME)
    (output / account_file.ACCOUNT_FILE).write_text("{not json")

    runner.tick()

    assert len(launched) == 1 and runner.store.reports == [("liquidation_failed", NAME)]
    ((kind, message),) = _kinds(setup)
    assert kind == "liquidation_failed"
    assert message.startswith("Stop and sell failed and nothing was sold, because this deployment's saved account "
                              "can't be used: ")
    assert message.endswith(". Ask whoever runs the server to restore the file, then ask for Stop and sell again.")


@pytest.mark.parametrize("saved", ["{not json", "[]", '{"hashes": {}}'])
def test_a_saved_version_that_cannot_be_read_fails_the_sale_in_its_own_words(setup, saved, caplog):
    """#1665: what failed is the deployment's saved version, not its account file, so the alert doesn't
    name the account; the cause is only in the log."""
    runner, docker, launched, output = _selling(setup, "stopped")
    docker.states.pop(NAME)
    account = (output / account_file.ACCOUNT_FILE).read_bytes()
    project.deployment_folder(setup.root, DEPLOYMENT).package_path.write_text(saved)

    runner.tick()

    assert len(launched) == 1 and runner.store.reports == [("liquidation_failed", NAME)]
    assert _kinds(setup) == [("liquidation_failed", ALERTS["sell_setup_failed"])]
    assert "sigmarail-run-package.json can't be read" in caplog.text
    assert (output / account_file.ACCOUNT_FILE).read_bytes() == account
    assert not (output / paper_sale.REQUEST_FILE).exists()


def test_a_start_whose_saved_version_cannot_be_read_ends_as_a_set_up_failure(setup):
    runner, docker, launched = _started_once(setup)
    docker.states.pop(NAME)
    project.deployment_folder(setup.root, DEPLOYMENT).package_path.write_text("{not json")
    runner.store.rows[0].runner_status = ""
    runner.store.reports.clear()

    runner.tick()

    assert len(launched) == 1 and runner.store.reports == [("failed", NAME)]
    assert _kinds(setup) == [("setup_failed", (
        "The deployment wasn't started because the strategy or backtest saved with it can't be used for paper "
        "trading. Run a new backtest and deploy that run."))]


def test_an_engine_that_keeps_stopping_before_it_answers_fails_the_sale(setup):
    runner, docker, launched, output = _selling(setup)
    runner.tick()
    for _ in range(4):  # it exits, and is started again three times
        docker.states[NAME] = "exited"
        runner.tick()

    assert len(launched) == 4
    assert runner.store.reports[-1] == ("liquidation_failed", NAME)
    assert _kinds(setup)[-1] == ("liquidation_failed", ALERTS["sell_engine_failed"])
    assert [kind for kind, _ in _kinds(setup)].count("liquidation_failed") == 1
    assert not (output / paper_sale.REQUEST_FILE).exists()


def test_a_start_takes_the_request_back_and_a_plain_stop_leaves_the_saved_account_as_it_was(setup):
    runner, docker, _, output = _selling(setup)
    runner.tick()
    saved = (output / account_file.ACCOUNT_FILE).read_bytes()
    row = runner.store.rows[0]

    row.requested_action = "start"
    runner.tick()
    assert not (output / paper_sale.REQUEST_FILE).exists() and docker.states[NAME] == "running"

    row.requested_action = "stop"
    runner.tick()
    assert runner.store.reports[-1] == ("stopped", NAME) and NAME not in docker.states
    assert (output / account_file.ACCOUNT_FILE).read_bytes() == saved
    assert not (output / paper_sale.REQUEST_FILE).exists()


def test_a_try_the_broker_may_have_taken_is_remembered_by_a_runner_that_restarts(setup):
    # The broker's sale, which is kept: the first try got no answer, then the runner restarted.
    # The new runner has its three tries again, and the broker refuses each: without the note on
    # disk it would say nothing was sold.
    left, broker = [TimeoutError("timed out"), REFUSED, REFUSED, REFUSED], FakeBroker()

    def fail():
        raise left.pop(0)

    broker.liquidate = fail
    first, clock = _sale_runner(setup, lambda profile: broker)
    _walk(first, clock, 1, [])
    assert left == [REFUSED, REFUSED, REFUSED]

    again, clock = _sale_runner(setup, lambda profile: broker)
    _walk(again, clock, 40, [])

    assert left == [] and again.store.reports[-1] == ("liquidation_unknown", NAME)
    assert _kinds(setup)[-1] == ("liquidation_unknown", ALERTS["liquidation_unknown"])
