"""The ``paper-runner`` service: launches and supervises paper deployments (ADR 0100, #883).

Each pass (:meth:`PaperRunner.tick`) reads the deployments with something to do from the
canonical record (``WorkspaceDeploymentReference``) and:

* **start**: checks the host clock against a time server's (rule 4), stages the project and
  builds the package at the first start, with the cash and account type stated there (ADR 0150
  rule 2), and starts the LEAN engine container ``sigmarail-live-<8>`` itself, through the Docker SDK, with no LEAN
  CLI and no QuantConnect account (rule 2, amended in #898; :mod:`sigmarail_lab.live.engine`).
  A running container is reported with a heartbeat. One that stopped unexpectedly has its exit
  and log kept in the output folder, is removed, and is started again, up to
  :data:`MAX_RESTARTS` a day; after a host restart every deployment whose request is ``start``
  is started again. Every restart nobody asked for is an alert. The first start gives the engine
  the stated cash; each later one gives it the account the engine saved (ADR 0150 rule 4,
  :mod:`sigmarail_lab.v3.account_file`). A saved account that can't be used stops the start.
* **stop** / **stop_and_liquidate**: stops the container (60 seconds, then killed), keeps its
  exit and log, removes it, closes the positions and orders only when asked, deletes the
  deployment's engine config and data key, and reports ``stopped``; a stop and sell reports
  ``liquidated``, or ``partially_liquidated`` when the broker refused some positions' closes.
  A sale that fails :data:`MAX_SALE_TRIES` times, spaced by :data:`SALE_RETRY_WAITS`, the account's
  keys missing or the broker refusing, ends ``liquidation_failed`` (#942, #954), or
  ``liquidation_unknown`` when the broker may have taken one of the tries. With no broker keys
  file set, the first failure ends it (#1578).
* **capture** (ADR 0099 rule 1, rule 3 of 0100): for each started deployment, writes each loaded
  session's capture file in date order, from the session before its first decision.

At most :data:`MAX_LIVE` containers run at once on this host. Containers outlive the runner: a
rebuilt or restarted runner finds them by name, and at its start removes only the engine configs
whose deployment has no running container. A start needs no broker account. The one key a
container gets is the data updater's, for prices: the runner reads it from the mounted secret and
writes it only to a mode-600 file, at every start. Agents never handle keys.
"""

from __future__ import annotations

import http.client
import json
import logging
import math
import os
import re
import time
import urllib.error
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol
from zoneinfo import ZoneInfo

from sigmarail_lab.live import engine, project
from sigmarail_lab.live.alpaca import KEYS_FILE_ENV, AlpacaPaper, BrokerKeysError, Keys, load_keys
from sigmarail_lab.live.corporate_actions import SplitsUnreadable, splits_between
from sigmarail_lab.live.minute_prices import SOURCES
from sigmarail_lab.live.network_time import network_time
from sigmarail_lab.live.statuses import (
    CLOCK_ALERT,
    CLOCK_SKEW,
    ENDED,
    FAILED,
    LIQUIDATED,
    LIQUIDATION_FAILED,
    LIQUIDATION_UNKNOWN,
    PARTIALLY_LIQUIDATED,
    RUNNING,
    SALE_DONE,
    SALE_NOT_DONE,
    START_FAILED,
    STARTING,
    STOPPED,
    WAITING_SLOT,
)
from sigmarail_lab.v3 import account_file, morning_splits, paper_actions, paper_sale
from sigmarail_lab.v3.durable_files import append_line, replace_file, sync_folder
from sigmarail_lab.v3.order_records import is_open, is_stop

if TYPE_CHECKING:
    from sigmarail.v3_session_capture import LateAction

logger = logging.getLogger("sigmarail.paper_runner")

#: ADR 0100 rule 2: at most this many deployments run at once on this Mac.
MAX_LIVE = 2
#: ADR 0100 rule 4: the host clock may differ from the time server's by at most this.
MAX_CLOCK_SKEW_SECONDS = 2.0
#: The time server is a shared public one: asked at most this often, whatever the answer.
CLOCK_ASK_SECONDS = 60.0
#: Unexpected exits started again in one day before the runner gives up (``failed``).
MAX_RESTARTS = 3
#: How often a running deployment's capture job looks for a newly loaded session.
CAPTURE_EVERY = timedelta(minutes=10)
#: Calendar days before a deployment's start that the session before its first decision lies
#: within, a long weekend with a holiday included.
SESSION_BEFORE_START_DAYS = 10
STOP_ACTIONS = ("stop", "stop_and_liquidate")
#: The waits after a stop and sell's failed tries before the next (#954): a pass runs every
#: minute, and a broker outage of a few minutes mustn't end a sale.
SALE_RETRY_WAITS = (timedelta(minutes=5), timedelta(minutes=15))
#: A stop and sell's tries before it gives up (``liquidation_failed``, #942): one, then one after each wait.
MAX_SALE_TRIES = len(SALE_RETRY_WAITS) + 1
#: A stop and sell's ends: a new stop and sell, recorded by a person, lists it again. The
#: statuses and their sets are :mod:`sigmarail_lab.live.statuses` (ADR 0103 rule 1).
SALE_ENDED = SALE_DONE | SALE_NOT_DONE


def listed(requested_action: str, runner_status: str) -> bool:
    """Whether the runner acts on a deployment: a stop and sell on any deployment until it is
    done, ended ones included; a start or plain stop until the deployment ended (#896)."""
    if requested_action == "stop_and_liquidate":
        return runner_status not in SALE_ENDED
    return requested_action in ("start", "stop") and runner_status not in ENDED
#: The runner's alerts, one JSON line each, in the deployment's monitor folder; the backend
#: serves them with the engine's ``alerts.jsonl`` (#883). One writer per file.
RUNNER_ALERTS_FILE = "runner-alerts.jsonl"
#: A dividend or split that arrived after its session's file: the alert's kind and words.
LATE_ACTIONS = {"dividend": (paper_actions.LATE_DIVIDEND, paper_actions.late_dividend_words),
                "split": (paper_actions.LATE_SPLIT, paper_actions.late_split_words)}
#: The runner's status for the monitor (#883): the last clock check's signed skew, host minus
#: time server, or null when the time server couldn't be read. Replaced whole.
RUNNER_STATUS_FILE = "runner-status.json"


#: What a person reads in the runner's alerts, agreed in #1578. The cause of an unread clock, a
#: set-up that failed and a sale given up on is in the runner's log only.
CLOCK_SKEWED = (
    "This server's clock is {skew} seconds off the correct time, and the limit is 2 seconds. No deployment starts "
    "until the clock passes this check. One already running keeps running, but if it stops, it can't start again until "
    "then. The runner checks again each minute. Ask whoever runs the server to correct its clock.")
CLOCK_UNREAD = (
    "This server's clock couldn't be checked, because the public time server it is compared with gave no usable "
    "answer. No deployment starts until the clock passes this check. One already running keeps running, but if it "
    "stops, it can't start again until then. The runner checks again each minute. If this goes on, tell whoever runs "
    "the server.")
SETUP_FAILED = (
    "The deployment wasn't started because the strategy or backtest saved with it can't be used for paper trading. "
    "Run a new backtest and deploy that run.")
RESTARTED = (
    "SigmaRail's engine for this deployment stopped unexpectedly. The runner will start it again from its saved "
    "account, with its cash, positions, orders and stops. Nothing fills until it is running again, so its stops don't "
    "sell either. An open order whose time passes in the meantime expires, with its own alert. If this keeps "
    "happening, tell whoever runs the server.")
ACCOUNT_UNUSABLE = (
    "This deployment wasn't started, because its saved account can't be used: {why}. SigmaRail doesn't start it as an "
    "empty account, and nothing was sold or changed. Until this is fixed, nothing fills and its stops don't sell. Ask "
    "whoever runs the server to restore the file, then start the deployment again. If it can't be restored, start a new "
    "deployment, which begins with its own starting cash and no positions.")
HELD_UNKNOWN = (
    "The strategy can't make new decisions, because the runner can't tell which stocks its account holds. The data "
    "file for {day} wasn't written, so the strategy skips the session after it and every later one. Any protective "
    "stops it has keep working. Leaving it running doesn't fix this. You can stop it, which sells nothing.")
SALE_FAILED = (
    "The strategy is stopped, but its stop and sell failed and nothing was sold. SigmaRail can't sell from this "
    "account. The account may still hold its positions and open orders. Sign in to the paper account at the broker, "
    "cancel any open orders and sell the positions there.")
#: The same, when the broker may have taken one of the tries.
SALE_UNKNOWN = (
    "The strategy is stopped, but SigmaRail can't tell whether its positions were sold. The broker may have sold "
    "them, or may still be selling them. The runner has stopped trying. Sign in to the paper account at the "
    "broker and look at its positions and open orders first. Leave any position that is already being sold; a "
    "stop order that is only waiting doesn't count. Then cancel the other open orders and sell what is left.")
#: After a try that isn't the last, which the broker may have taken.
SALE_UNANSWERED = (
    "The runner asked the broker to sell everything but got no clear answer, so the sale may have gone through. "
    "The runner asks again in {minutes} minutes.")


#: Stop and sell inside the deployment's own account (ADR 0150 rule 4, #1582). The words are the
#: issue's.
SELL_REQUESTED = (
    "Stop and sell was asked for. SigmaRail cancels this strategy's waiting orders and protective stops, then sells "
    "every position at the next minute's price of a regular session. Until that is done the strategy makes no new "
    "decisions. You don't need to do anything.")
SELL_DONE = (
    "Stop and sell is done: the waiting orders and protective stops were cancelled, every position was sold, and "
    "the strategy is stopped. You don't need to do anything.")
SELL_NOTHING = (
    "Stop and sell is done: the account held no positions and had no waiting orders, so nothing was sold. The "
    "strategy is stopped.")
SELL_PARTLY = (
    "Stop and sell sold only part of the account, and the strategy is stopped. Still held: {held}. A holding is left "
    "when no price came for it before the close, when its sale was refused or filled only in part, or when its "
    "protective stop couldn't be cancelled that day. Nothing fills while the strategy is stopped, so a protective "
    "stop that is still in place doesn't sell either. To try again in the next regular session, ask for Stop and sell "
    "again.")
SELL_UNKNOWN = (
    "The strategy is stopped, but SigmaRail can't tell whether everything was sold: the saved account doesn't "
    "match what the engine reported. Nothing more is sold until you ask. Tell whoever runs the server, then ask for "
    "Stop and sell again.")
SELL_ACCOUNT_UNUSABLE = (
    "Stop and sell failed and nothing was sold, because this deployment's saved account can't be used: {why}. Ask "
    "whoever runs the server to restore the file, then ask for Stop and sell again.")
#: The deployment's own saved version can't be read, so no engine can be prepared: the cause is in the log.
SELL_SETUP_FAILED = (
    "Stop and sell failed and nothing was sold, because SigmaRail couldn't prepare this deployment to run: the "
    "strategy version saved with it can't be read. Nothing fills while the strategy is stopped, so a protective stop "
    "that is still in place doesn't sell either. Tell whoever runs the server, then ask for Stop and sell again.")
#: The engine didn't stay up for the sale: what the saved account shows, with nothing sold and with some.
SELL_ENGINE_FAILED = (
    "Stop and sell failed and nothing was sold: SigmaRail couldn't keep this deployment's engine running in {tries} "
    "tries. {left} Nothing fills while the strategy is stopped, so a protective stop that is still in place doesn't "
    "sell either. Tell whoever runs the server, then ask for Stop and sell again.")
SELL_ENGINE_PARTLY = (
    "Stop and sell sold only part of the account, and the strategy is stopped: SigmaRail couldn't keep this "
    "deployment's engine running in {tries} tries. Sold: {sold}. {left} Nothing fills while the strategy is stopped, "
    "so a protective stop that is still in place doesn't sell either. Tell whoever runs the server, then ask for Stop "
    "and sell again.")
SELL_WAITS = (
    "Stop and sell is waiting to begin, and nothing has been sold yet. SigmaRail's engine for this deployment has to "
    "be started for the sale, and the one extra engine a stop and sell may use is busy with another deployment's "
    "stop and sell. This one begins when that sale ends. You don't need to do anything.")
#: The file, in the output folder, that says a try of a sale at a broker may have been taken.
SALE_UNKNOWN_FILE = "sale-unknown"
_NEW_YORK = ZoneInfo("America/New_York")


def round_up(seconds: float, digits: int) -> float:
    """The size of ``seconds``, rounded up, so a clock just past the limit never reads as at it."""
    micros, step = round(abs(seconds) * 1e6), 10 ** (6 - digits)
    return math.ceil(micros / step) * step / 1e6


def may_have_sold(exc: Exception) -> bool:
    """Whether the broker may have acted on a sale it was asked for that failed with ``exc``. Not
    when it refused the request (4xx) or no connection was made (``URLError``). Any other failure
    came after the request went out: no answer, an unreadable one, or a server's error."""
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code >= 500
    return not isinstance(exc, urllib.error.URLError)


@dataclass
class Deployment:
    """What the runner reads of a deployment's record."""

    deployment_id: str
    requested_action: str
    runner_status: str
    account_profile_id: str
    document: Mapping[str, Any]
    params: Mapping[str, Any]
    approval_spec: Mapping[str, Any]
    #: What the person stated at the start (ADR 0150 rule 2); None when the record has none.
    starting_cash: float | None = None
    account_type: str | None = None
    #: When the person recorded the requested action; None when the record doesn't say.
    requested_at: datetime | None = None


class Store(Protocol):
    def deployments(self) -> list[Deployment]: ...

    def report(self, deployment_id: str, runner_status: str, container_name: str | None = None, *,
               action: str) -> bool: ...  # written only while ``action`` is still the requested one


class Docker(Protocol):
    def state(self, name: str) -> str | None: ...  # "running", "exited", ... or None (no container)

    def stop(self, name: str) -> None: ...

    def remove(self, name: str) -> None: ...

    def running_live(self) -> set[str]: ...  # names of running containers labelled purpose=live

    def run(self, launch: engine.EngineLaunch) -> None: ...  # create and start it, detached

    def logs(self, name: str) -> tuple[int | None, str]: ...  # a stopped container's exit code and log


@dataclass
class Settings:
    root: Path  # deployments' folders; the same path on the host and in the runner
    tmp_root: Path  # the engine configs' root: mode 700, outside the repository, a host path
    repo_root: Path
    lean_config: Path  # the engine settings backtests use, without secrets (trading_lab/lean_config_template.json)
    image: str  # the one pinned LEAN fork image, as backtests
    data_folder: Path  # the host's LEAN data folder, mounted at /Lean/Data as backtests
    clickhouse: engine.ClickHouse
    data_keys: Keys  # the data updater's Alpaca key, for prices only (ADR 0150)
    price_source: str  # one of minute_prices.SOURCES (ADR 0150 rule 3)
    #: The paper accounts' trading keys, only for a stop and sell at the broker; a start reads none.
    keys_file: Path | None = None
    network: str | None = None  # the stack's network, so the engine reaches ClickHouse as backtests do
    oom_score_adj: int | None = None  # as backtests (#447)
    #: What Studio's monitor reads (#883): ``<monitor_root>/<deployment>/`` holds the engine's
    #: alerts and sessions index copy and the runner's alerts, and nothing else. The backend
    #: mounts it read-only. None: no monitor files.
    monitor_root: Path | None = None


@dataclass
class Produced:
    """What a pass of the capture job did: the data dates it wrote, in order, and the alerts it
    found, each ``(kind, message)``."""

    written: list[str] = field(default_factory=list)
    alerts: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class PaperRunner:
    store: Store
    docker: Docker
    settings: Settings
    broker_for: Callable[[str], AlpacaPaper]
    produce: Callable[[project.DeploymentFolder, Mapping[str, Any]], Produced]
    #: The time now, from a source that needs no account (ADR 0150). Raises when it can't be read.
    time_source: Callable[[], datetime]
    #: Every stock split from one day through another, or :class:`SplitsUnreadable` (ADR 0150 rule 3).
    splits: Callable[[date, date], morning_splits.MorningList]
    #: ``find_corrections`` for a deployment: one message per table loaded again after its file.
    corrections: Callable[[project.DeploymentFolder], list[str]] | None = None
    #: The dividends and splits that arrived after their session's file, for the tickers held then.
    late_actions: Callable[[project.DeploymentFolder, Mapping[str, Any]], Iterable[LateAction]] | None = None
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    restarts: dict[str, tuple[date, int]] = field(default_factory=dict)
    clock_checked: dict[str, date] = field(default_factory=dict)
    #: The causes, ``unread`` and ``skewed``, each deployment has had a clock alert for: each is
    #: said once, until a check passes.
    clock_alerted: dict[str, set[str]] = field(default_factory=dict)
    #: The time server's last answer (None when it couldn't be read), shared by a pass's
    #: deployments, and when it came, by a clock that a change to the host's time doesn't move.
    clock_answer: datetime | None = None
    clock_asked: float | None = None
    clock_in_pass: bool = False
    monotonic: Callable[[], float] = time.monotonic
    captured_at: dict[str, datetime] = field(default_factory=dict)
    corrections_checked: dict[str, date] = field(default_factory=dict)
    #: The capture job's alerts already raised for each deployment: a gap stays until someone
    #: acts, and is raised once per runner process, not at every pass.
    capture_alerted: dict[str, set[tuple[str, str]]] = field(default_factory=dict)
    #: A stop and sell's failed tries and when it is tried next, per deployment (#942, #954). In
    #: memory, as ``restarts``: a runner restart clears them, so a failing sale gets its tries
    #: again, which is acceptable; every failure is still an alert.
    sale_failures: dict[str, tuple[int, datetime]] = field(default_factory=dict)
    #: The engines of this pass's stop and sells: one of them may run above :data:`MAX_LIVE`.
    selling: set[str] = field(default_factory=set)
    #: The pending sales with a try the broker may have taken (:func:`may_have_sold`).
    sale_unknown: set[str] = field(default_factory=set)
    #: Whether the deployments' accounts are at a broker, which then does the selling. They aren't:
    #: a paper deployment's account is in its own engine (ADR 0150), and it is sold there (#1582).
    account_at_broker: bool = False
    swept: bool = False

    # ----- one pass ------------------------------------------------------------------------

    def tick(self) -> None:
        if not self.swept:
            self._sweep()
            self.swept = True
        self.clock_in_pass = False
        deployments = self.store.deployments()
        self.selling = set() if self.account_at_broker else {
            engine.container_name(d.deployment_id) for d in deployments if d.requested_action == "stop_and_liquidate"}
        for deployment in deployments:
            try:
                if deployment.requested_action == "start":
                    self._run(deployment)
                elif deployment.requested_action in STOP_ACTIONS:
                    self._stop(deployment)
            except Exception:
                logger.exception("paper deployment %s: the pass failed", deployment.deployment_id)

    def _run(self, deployment: Deployment) -> None:
        if not deployment.runner_status:
            # A person's start, a new one or of an ended deployment (#896): not a restart.
            self.restarts.pop(deployment.deployment_id, None)
            self.sale_failures.pop(deployment.deployment_id, None)
            self._forget_unknown(deployment)
            self.clock_alerted.pop(deployment.deployment_id, None)
        # A start takes a stop and sell back: the engine cancels the sales that haven't filled.
        paper_sale.clear(project.deployment_folder(self.settings.root, deployment.deployment_id).output)
        name = engine.container_name(deployment.deployment_id)
        state = self.docker.state(name)
        if state == "running":
            if not self._clock_ok(deployment, daily=True):
                self._report(deployment, CLOCK_ALERT, name)
            else:
                self._report(deployment, RUNNING, name)
            self._morning_splits(deployment)
            self._capture(deployment)
            return
        if state is not None:
            # It stopped though its request is still start: start it again, a few times a day.
            self._retire(deployment, name)
            if self._gave_up(deployment, name, "stopped"):
                return
        started = deployment.runner_status in (STARTING, RUNNING, CLOCK_ALERT)
        if started or (state is not None and deployment.runner_status):
            # It had started, and nobody asked for a stop: always an alert (#1578).
            self._alert(deployment, "restarted", RESTARTED)
        others = self.docker.running_live() - {name}
        # One stop and sell's engine runs above the limit, so it takes no start's slot (#1582).
        if len(others) - min(1, len(others & self.selling)) >= MAX_LIVE:
            self._report(deployment, WAITING_SLOT)
            return
        if not self._clock_ok(deployment, daily=False):
            self._report(deployment, CLOCK_SKEW)  # refused; tried again next pass
            return
        self._start(deployment, name)

    def _start(self, deployment: Deployment, name: str, *, sale: bool = False) -> None:
        """``sale``: started for a stop and sell, whose own tries and end are counted and reported
        by :meth:`_sell_in_engine`; what can't be used is raised to it."""
        folder = project.deployment_folder(self.settings.root, deployment.deployment_id)
        try:
            package = folder.package()
            if package is None:
                cash, account_type = _stated_account(deployment)
                package = project.build_package(deployment.document, deployment.params, deployment.approval_spec,
                                                cash=cash, account_type=account_type, today=self.now().date())
                project.stage(folder, repo_root=self.settings.repo_root, package=package,
                              deployment_id=deployment.deployment_id)
        except project.DeploymentSetupError as exc:
            if sale:
                raise
            # A retry can't change it: it can't start as recorded, so it ends, and its slot frees (ENDED).
            if isinstance(exc, AccountNotStated):
                message = str(exc)
            else:
                message = SETUP_FAILED
                logger.error("paper deployment %s can't be set up: %s", deployment.deployment_id,
                             engine.redact(str(exc), self._secrets(deployment)))
            self._alert(deployment, "setup_failed", message)
            self._report(deployment, FAILED, name)
            return
        try:
            account = saved_account(folder, package, deployment.deployment_id)
        except account_file.AccountFileError as exc:
            if sale:
                raise
            # Never an empty account instead. A retry can't change it either: it ends, as above.
            self._alert(deployment, "account_unusable", ACCOUNT_UNUSABLE.format(why=exc))
            self._report(deployment, FAILED, name)
            return
        self._report(deployment, STARTING, name)
        # The session before the first decision, if it's loaded. A failed capture doesn't hold
        # the launch: the engine waits for its file until 09:25 (ADR 0099 rule 3), and the
        # capture is tried again at every pass while it runs (#896 round 3, finding 6).
        self._capture(deployment, force=True)
        # After 09:00 the engine needs the day's splits as soon as it is up.
        self._morning_splits(deployment)
        try:
            self.docker.run(self._launch(deployment, folder, package, account))
        except Exception as exc:  # noqa: BLE001 - the config is never in the message: it holds only paths
            self._alert(deployment, "start_failed", f"the engine container didn't start: {exc}")
        if self.docker.state(name) != "running":
            if self.docker.state(name) is None:
                engine.wipe_tmp(self.settings.tmp_root, deployment.deployment_id)  # no container, no keys
                if not sale and self._gave_up(deployment, name, "failed to start"):
                    return
            # A container that exited is kept, counted and removed when the next pass finds it.
            self._report(deployment, START_FAILED, name)
            return
        self._report(deployment, RUNNING, name)

    def _launch(self, deployment: Deployment, folder: project.DeploymentFolder,
                package: Mapping[str, Any], account: Mapping[str, Any] | None) -> engine.EngineLaunch:
        """The engine's config and the data key, written afresh at every start, and the container."""
        staged = json.loads((folder.project / "config.json").read_text(encoding="utf-8"))
        template = json.loads(self.settings.lean_config.read_text(encoding="utf-8"))
        tmp = engine.deployment_tmp(self.settings.tmp_root, deployment.deployment_id)
        config = engine.write_config(tmp, engine.engine_config(
            template,
            cash=(account_file.lean_cash(account) if account is not None
                  else [{"Amount": package["run_spec"]["cash"], "Currency": "USD"}]),
            holdings=account_file.lean_holdings(account) if account is not None else [],
            clickhouse=self.settings.clickhouse, deployment_id=deployment.deployment_id, parameters=staged["parameters"],
            algorithm_type=staged["algorithm-type-name"]))
        data_key = engine.write_data_key(tmp, self.settings.data_keys)
        folder.storage.mkdir(parents=True, exist_ok=True)
        monitor = self._monitor(deployment)
        if monitor is not None:
            monitor.mkdir(parents=True, exist_ok=True)
        return engine.EngineLaunch(
            deployment_id=deployment.deployment_id, image=self.settings.image, config=config,
            project=folder.project, output=folder.output, storage=folder.storage,
            data_folder=self.settings.data_folder, data_key=data_key,
            price_source=self.settings.price_source, network=self.settings.network,
            oom_score_adj=self.settings.oom_score_adj, monitor=monitor)

    def _monitor(self, deployment: Deployment) -> Path | None:
        """The deployment's folder of the monitor tree, or None without one (#883)."""
        if self.settings.monitor_root is None:
            return None
        return project.deployment_folder(self.settings.monitor_root, deployment.deployment_id).root

    def _retire(self, deployment: Deployment, name: str) -> None:
        """A stopped container: keep its exit and log in the output folder, remove it, and
        delete its config (ADR 0100, amended in #898)."""
        folder = project.deployment_folder(self.settings.root, deployment.deployment_id)
        try:
            code, log = self.docker.logs(name)
            folder.output.mkdir(parents=True, exist_ok=True)
            with folder.engine_log.open("a", encoding="utf-8") as handle:
                handle.write(f"=== {name} exited {code}, read {self.now().isoformat()} ===\n")
                handle.write(engine.redact(log, self._secrets(deployment)))
                handle.write("\n")
        except Exception:
            logger.exception("paper deployment %s: the engine's log can't be kept", deployment.deployment_id)
        self.docker.remove(name)
        engine.wipe_tmp(self.settings.tmp_root, deployment.deployment_id)

    def _secrets(self, deployment: Deployment) -> list[str]:
        data = self.settings.data_keys
        secrets = [self.settings.clickhouse.password, data.key_id, data.secret_key]
        try:
            keys = load_keys(deployment.account_profile_id, self.settings.keys_file)
            secrets += [keys.key_id, keys.secret_key]
        except BrokerKeysError:
            pass
        return secrets

    def _sweep(self) -> None:
        """At the runner's start, remove an engine config only when its deployment has no
        running container: a running engine keeps its own."""
        root = self.settings.tmp_root
        if not root.is_dir():
            return
        for path in root.iterdir():
            if path.is_dir() and _DEPLOYMENT_ID.fullmatch(path.name) and \
                    self.docker.state(engine.container_name(path.name)) != "running":
                engine.wipe_tmp(root, path.name)

    def _gave_up(self, deployment: Deployment, name: str, what: str) -> bool:
        """Count a stop or failed start today; after :data:`MAX_RESTARTS`, report ``failed``."""
        today = self.now().date()
        day, count = self.restarts.get(deployment.deployment_id, (today, 0))
        count = count + 1 if day == today else 1
        self.restarts[deployment.deployment_id] = (today, count)
        if count <= MAX_RESTARTS:
            return False
        self._alert(deployment, "gave_up", f"{what} {count} times today; giving up")
        self._report(deployment, FAILED, name)
        return True

    def _stop(self, deployment: Deployment) -> None:
        if not listed(deployment.requested_action, deployment.runner_status):
            return
        name = engine.container_name(deployment.deployment_id)
        if deployment.requested_action == "stop_and_liquidate" and not self.account_at_broker:
            self._sell_in_engine(deployment, name)
            return
        if self.docker.state(name) is not None:
            self.docker.stop(name)
            self._retire(deployment, name)
        # ADR 0100 rule 5 (amended): the engine config with the keys goes when the container stops.
        engine.wipe_tmp(self.settings.tmp_root, deployment.deployment_id)
        self.restarts.pop(deployment.deployment_id, None)
        if deployment.requested_action == "stop":
            # A plain stop after a stop and sell takes the request back: a later one is a new request.
            paper_sale.clear(project.deployment_folder(self.settings.root, deployment.deployment_id).output)
        if deployment.requested_action == "stop_and_liquidate":
            # At the broker, with or without an engine: an ended deployment's positions too (#896).
            failed, next_try = self.sale_failures.get(deployment.deployment_id, (0, None))
            if next_try is not None and self.now() < next_try:
                # Waiting after a failed try (#954); reported at each pass, so the record's
                # heartbeat stays fresh through the wait (#958 point 1).
                self._report(deployment, STOPPED, name)
                return
            asked = False
            try:
                if self.settings.keys_file is None:
                    raise BrokerKeysError(f"{KEYS_FILE_ENV} isn't set")
                broker = self.broker_for(deployment.account_profile_id)
                asked = True
                sold = broker.liquidate()
            except (BrokerKeysError, OSError, ValueError, KeyError, http.client.HTTPException) as exc:
                unanswered = asked and may_have_sold(exc)
                if unanswered:
                    self._remember_unknown(deployment)
                self._sale_failed(deployment, name, failed + 1, exc, unanswered=unanswered)
                return
            self.sale_failures.pop(deployment.deployment_id, None)
            self._forget_unknown(deployment)
            if sold.held:
                still = ", ".join(f"{symbol} ({reason})" for symbol, reason in sold.held.items())
                self._alert(deployment, "partially_liquidated", (
                    f"stop and sell: the broker's open orders canceled and {', '.join(sold.closed) or 'no position'} "
                    f"closed; still held: {still}. Ask for another stop and sell to try again."))
                self._report(deployment, PARTIALLY_LIQUIDATED, name)
                return
            self._alert(deployment, "liquidated",
                        "stop and sell: the broker's open orders canceled and every position closed")
            self._report(deployment, LIQUIDATED, name)
            return
        self._report(deployment, STOPPED, name)

    def _sale_failed(self, deployment: Deployment, name: str, count: int, exc: Exception, *,
                     unanswered: bool) -> None:
        """A stop and sell's ``count``-th failure: tried again after the next of
        :data:`SALE_RETRY_WAITS`; after :data:`MAX_SALE_TRIES` failures, ``liquidation_failed`` with
        one alert saying to sell at the broker, which the runner doesn't act on until a person's
        new stop and sell (#942 point 1, #954). The account stays held: nothing shows
        what it still holds. With no keys file set no try can work, so the first failure is the
        last. If the broker may have taken any of the tries, it ends ``liquidation_unknown``."""
        if count < MAX_SALE_TRIES and self.settings.keys_file is not None:
            wait = SALE_RETRY_WAITS[count - 1]
            self.sale_failures[deployment.deployment_id] = (count, self.now() + wait)
            minutes = f"{wait.total_seconds() / 60:g}"
            if unanswered:
                logger.warning("paper deployment %s: no clear answer to the sale: %s",
                               deployment.deployment_id, engine.redact(str(exc), self._secrets(deployment)))
            # The cause may be the broker, the network or the account's keys, so it isn't named a refusal.
            self._alert(deployment, "liquidate_failed", SALE_UNANSWERED.format(minutes=minutes) if unanswered else
                        f"The sale failed: {exc}. The runner tries again in {minutes} minutes.")
            self._report(deployment, STOPPED, name)
            return
        self.sale_failures.pop(deployment.deployment_id, None)
        unknown = self._unknown_file(deployment).exists() or deployment.deployment_id in self.sale_unknown
        self._forget_unknown(deployment)
        logger.warning("paper deployment %s: the sale failed (tries: %d) and isn't tried again: %s",
                       deployment.deployment_id, count, engine.redact(str(exc), self._secrets(deployment)))
        if unknown:
            self._alert(deployment, "liquidation_unknown", SALE_UNKNOWN)
            self._report(deployment, LIQUIDATION_UNKNOWN, name)
            return
        self._alert(deployment, "liquidation_failed", SALE_FAILED)
        self._report(deployment, LIQUIDATION_FAILED, name)

    def _unknown_file(self, deployment: Deployment) -> Path:
        return project.deployment_folder(self.settings.root, deployment.deployment_id).output / SALE_UNKNOWN_FILE

    def _remember_unknown(self, deployment: Deployment) -> None:
        """A try the broker may have taken, kept on disk: a runner that restarts between the tries
        still ends ``liquidation_unknown``, never ``liquidation_failed`` (#1582)."""
        self.sale_unknown.add(deployment.deployment_id)
        path = self._unknown_file(deployment)
        path.parent.mkdir(parents=True, exist_ok=True)
        replace_file(path, _json_bytes({"at": self.now().isoformat()}))

    def _forget_unknown(self, deployment: Deployment) -> None:
        self.sale_unknown.discard(deployment.deployment_id)
        path = self._unknown_file(deployment)
        if path.exists():
            path.unlink()
            sync_folder(path.parent)

    # ----- stop and sell in the deployment's own account (ADR 0150 rule 4, #1582) -----------

    def _sell_in_engine(self, deployment: Deployment, name: str) -> None:
        """One pass of a stop and sell. Only the engine can trade in its simulated account, so the
        runner asks it with a file, keeps it running until it answers, and reports the sale only
        from the answer to that request and the saved account. Everything it knows is on disk: a
        runner or an engine that restarts continues the same request."""
        folder = project.deployment_folder(self.settings.root, deployment.deployment_id)
        try:
            asked = paper_sale.read_asked(folder.output)
        except paper_sale.SaleFileError:
            asked = None  # written again below
        earlier = deployment.requested_at is not None and deployment.requested_at.tzinfo is not None \
            and asked is not None and asked[1] < deployment.requested_at
        if earlier and not deployment.runner_status:
            # Asked before the person's request, which the runner hasn't reported on yet: it is an
            # earlier stop and sell's, left by a runner that stopped after its report. Its answer
            # is never this request's.
            paper_sale.clear(folder.output)
            asked = None
        request = None if asked is None else asked[0]
        result = paper_sale.read_answer(folder.output, request)
        if result is not None:
            self._sale_answered(deployment, name, folder, request, result)
            return
        state, account = self.docker.state(name), None
        if state != "running":
            # No engine, so nothing changes under this read: the saved account is what there is.
            try:
                account = self._account_to_sell(deployment, folder)
            except (account_file.AccountFileError, project.DeploymentSetupError) as exc:
                self._sale_cannot_begin(deployment, name, folder, exc)
                return
            if account is None or not (account["holdings"] or any(is_open(o) for o in account["orders"])):
                # An engine that stopped after it sold and before it answered has sold all the same.
                done = SELL_DONE if account is not None and _sold(account, request) else SELL_NOTHING
                self._sale_ended(deployment, name, folder, "liquidated", done, LIQUIDATED)
                return
        if request is None:
            paper_sale.clear(folder.output)  # an earlier request's answer is never this one's
            folder.output.mkdir(parents=True, exist_ok=True)
            request = uuid.uuid4().hex
            paper_sale.write_request(folder.output, request, self.now().astimezone(timezone.utc).isoformat())
            self._alert(deployment, "sale_requested", SELL_REQUESTED)
        if state == "running":
            if self._clock_ok(deployment, daily=True):
                self._report(deployment, RUNNING, name)
            else:
                self._report(deployment, CLOCK_ALERT, name)
            self._morning_splits(deployment)
            self._capture(deployment)
            return
        # The engine is down: it is started, so the sale happens in the account the run used.
        if state is not None:
            self._retire(deployment, name)
        # A person's exit doesn't wait for a slot: one sale's engine may run above the limit. A
        # second waits for the first.
        if len(self.docker.running_live() - {name}) > MAX_LIVE:
            if not paper_sale.read_progress(folder.output)[1]:
                self._alert(deployment, "sale_waiting", SELL_WAITS)
                paper_sale.note_progress(folder.output, waits_said=True)
            self._report(deployment, WAITING_SLOT)
            return
        if not self._clock_ok(deployment, daily=False):
            self._report(deployment, CLOCK_SKEW)
            return
        # The tries and the alert above are kept in the request, so a runner that restarts goes on
        # from them: it doesn't count again from one, or say again that the sale waits.
        tries = paper_sale.read_progress(folder.output)[0] + 1
        if tries > MAX_RESTARTS:
            self._sale_engine_failed(deployment, name, folder, request, account)
            return
        paper_sale.note_progress(folder.output, starts=tries)
        try:
            self._start(deployment, name, sale=True)
        except (account_file.AccountFileError, project.DeploymentSetupError) as exc:
            self._sale_cannot_begin(deployment, name, folder, exc)

    def _sale_cannot_begin(self, deployment: Deployment, name: str, folder: project.DeploymentFolder,
                           exc: Exception) -> None:
        """No engine can be started for the sale: the saved account can't be used, or the deployment
        can't be prepared to run. The second one's cause is for whoever runs the server, in the log."""
        if isinstance(exc, project.DeploymentSetupError):
            logger.error("paper deployment %s can't be prepared for its stop and sell: %s", deployment.deployment_id,
                         engine.redact(str(exc), self._secrets(deployment)))
            message = SELL_SETUP_FAILED
        else:
            message = SELL_ACCOUNT_UNUSABLE.format(why=exc)
        self._sale_ended(deployment, name, folder, "liquidation_failed", message, LIQUIDATION_FAILED)

    def _account_to_sell(self, deployment: Deployment, folder: project.DeploymentFolder) -> dict[str, Any] | None:
        """The saved account, or None for a deployment that never ran. Raises when it can't be used."""
        package = folder.package()
        return None if package is None else saved_account(folder, package, deployment.deployment_id)

    def _sale_engine_failed(self, deployment: Deployment, name: str, folder: project.DeploymentFolder, request: str,
                            account: Mapping[str, Any]) -> None:
        """The engine couldn't be started for the sale, or kept stopping before it answered. The
        sale ends once, and says what the saved account shows: what was sold and what is still there."""
        stops = {o["symbol"] for o in account["orders"] if is_open(o) and is_stop(o)}
        waiting = sum(1 for o in account["orders"] if is_open(o) and not is_stop(o))
        holdings = {h["ticker"]: h["quantity"] for h in account["holdings"]}
        left = f"The account still holds {_held_words(holdings, stops)}." if holdings else "The account holds no positions."
        if waiting:
            left += f" {waiting} {'order is' if waiting == 1 else 'orders are'} still waiting."
        sold = _sold(account, request)
        if sold:
            self._sale_ended(deployment, name, folder, "partially_liquidated", SELL_ENGINE_PARTLY.format(
                tries=MAX_RESTARTS, sold=_shares_words(sold), left=left), PARTIALLY_LIQUIDATED)
        else:
            self._sale_ended(deployment, name, folder, "liquidation_failed", SELL_ENGINE_FAILED.format(
                tries=MAX_RESTARTS, left=left), LIQUIDATION_FAILED)

    def _sale_answered(self, deployment: Deployment, name: str, folder: project.DeploymentFolder, request: str,
                       result: Mapping[str, Any]) -> None:
        """The engine answered. It is stopped first, so nothing changes under the check; the sale
        is reported sold only if the saved account agrees: what the engine left unsold and nothing
        else held, and no order waiting but the protective stops it says it left in place."""
        if self.docker.state(name) is not None:
            self.docker.stop(name)
            self._retire(deployment, name)
        unsold, stops = result["unsold"], set(result["stops"])
        try:
            account = self._account_to_sell(deployment, folder)
            waiting = [] if account is None else [o for o in account["orders"] if is_open(o)]
            agrees = account is not None and {h["ticker"]: h["quantity"] for h in account["holdings"]} == unsold \
                and stops <= set(unsold) and all(is_stop(o) for o in waiting) \
                and {o["symbol"] for o in waiting} == stops
        except (account_file.AccountFileError, project.DeploymentSetupError):
            agrees = False
        if not agrees:
            self._sale_ended(deployment, name, folder, "liquidation_unknown", SELL_UNKNOWN, LIQUIDATION_UNKNOWN)
        elif unsold:
            self._sale_ended(deployment, name, folder, "partially_liquidated",
                             SELL_PARTLY.format(held=_held_words(unsold, stops)), PARTIALLY_LIQUIDATED)
        elif result["sold"]:
            self._sale_ended(deployment, name, folder, "liquidated", SELL_DONE, LIQUIDATED)
        else:
            self._sale_ended(deployment, name, folder, "liquidated", SELL_NOTHING, LIQUIDATED)

    def _sale_ended(self, deployment: Deployment, name: str, folder: project.DeploymentFolder, kind: str,
                    message: str, status: str) -> None:
        """A stop and sell's end: the engine stopped, then the alert and the report. The request
        and its answer go last, so a runner that stops before its report finds them and reports
        the same end again, and a later stop and sell is a new request with no answer waiting."""
        if self.docker.state(name) is not None:
            self.docker.stop(name)
            self._retire(deployment, name)
        engine.wipe_tmp(self.settings.tmp_root, deployment.deployment_id)
        self.restarts.pop(deployment.deployment_id, None)
        self._alert(deployment, kind, message)
        self._report(deployment, status, name)
        paper_sale.clear(folder.output)

    # ----- the clock (rule 4) --------------------------------------------------------------

    def _clock_ok(self, deployment: Deployment, *, daily: bool) -> bool:
        today = self.now().date()
        if daily and self.clock_checked.get(deployment.deployment_id) == today:
            return True
        signed = self._ask_clock()
        self._write_status(deployment, None if signed is None else math.copysign(round_up(signed, 3), signed))
        if signed is None:
            self._clock_failed(deployment, "unread", CLOCK_UNREAD)
            return False
        if abs(signed) > MAX_CLOCK_SKEW_SECONDS:
            self._clock_failed(deployment, "skewed", CLOCK_SKEWED.format(skew=f"{round_up(signed, 2):.2f}"))
            return False
        self.clock_alerted.pop(deployment.deployment_id, None)
        self.clock_checked[deployment.deployment_id] = today
        return True

    def _ask_clock(self) -> float | None:
        """How many seconds the host's clock is ahead of the time server's, or None when that
        can't be read. Asked once a pass at most, and no sooner than :data:`CLOCK_ASK_SECONDS`
        after the last answer or failure. Until then that answer, moved on by the time since, is
        compared with the host's clock as it is now, so a clock that goes wrong meanwhile fails."""
        due = self.clock_asked is None or self.monotonic() - self.clock_asked >= CLOCK_ASK_SECONDS
        if due and not self.clock_in_pass:
            self.clock_answer = None  # an old answer never stands in for one that fails
            try:
                self.clock_answer = self.time_source()
            except (OSError, ValueError) as exc:
                logger.warning("the time server couldn't be read: %s", exc)
            finally:
                self.clock_asked = self.monotonic()  # when it answered: a slow lookup comes before the request
        self.clock_in_pass = True
        if self.clock_answer is None:
            return None
        since = timedelta(seconds=self.monotonic() - self.clock_asked)
        return (self.now() - self.clock_answer - since).total_seconds()

    def _clock_failed(self, deployment: Deployment, cause: str, message: str) -> None:
        alerted = self.clock_alerted.setdefault(deployment.deployment_id, set())
        if cause not in alerted:
            alerted.add(cause)
            self._alert(deployment, "clock", message)

    # ----- the morning's splits (ADR 0150 rule 3) -------------------------------------------

    def _morning_splits(self, deployment: Deployment) -> None:
        """From 09:00 New York, write the day's list of splits for the engine, once. It covers every
        day since the last list the account applied, and since any split it couldn't read. While it can't be read no file is written, and
        the next pass asks again; the engine says so to the person, when it has waited long enough.
        A failure here never stops a start or a heartbeat."""
        local = self.now().astimezone(_NEW_YORK)
        today = local.date()
        folder = project.deployment_folder(self.settings.root, deployment.deployment_id)
        if local.time() < morning_splits.ASK_FROM or today.weekday() >= 5 or \
                morning_splits.list_path(folder.project, today).exists():
            return
        try:
            package = folder.package()
            if package is None:
                return
            account = saved_account(folder, package, deployment.deployment_id)
            since = (paper_actions.CorporateActions.from_json(account["corporate_actions"]).ask_from()
                     if account is not None
                     else date.fromisoformat(str(package["run_spec"]["start"])) - timedelta(days=SESSION_BEFORE_START_DAYS))
            if since <= today:
                morning_splits.write_list(folder.project, today, since, self.splits(since, today))
        except SplitsUnreadable as exc:
            logger.warning("paper deployment %s: the day's splits couldn't be read; asked again at the next pass: %s",
                           deployment.deployment_id, exc)
        except Exception as exc:  # noqa: BLE001 - tried again at the next pass
            logger.error("paper deployment %s: the day's splits couldn't be written: %s", deployment.deployment_id,
                         engine.redact(str(exc), self._secrets(deployment)))

    # ----- the capture job (ADR 0099 rule 1) -------------------------------------------------

    def _capture(self, deployment: Deployment, *, force: bool = False) -> None:
        folder = project.deployment_folder(self.settings.root, deployment.deployment_id)
        package = folder.package()
        if package is None:
            return
        now = self.now()
        last = self.captured_at.get(deployment.deployment_id)
        if not force and last is not None and now - last < CAPTURE_EVERY:
            return
        # A failure here (the warehouse briefly away) is logged and tried again
        # at the next pass, not 10 minutes later (#896 round 3, finding 6); it never stops a
        # start or a heartbeat.
        try:
            produced = self.produce(folder, package)
        except Exception as exc:  # tried again at the next pass
            logger.debug("paper deployment %s: the capture job's error", deployment.deployment_id, exc_info=True)
            self._alert(deployment, "capture_failed", f"the capture job failed; tried again: {exc}")
            return
        self.captured_at[deployment.deployment_id] = now
        if produced.written:
            logger.info("paper deployment %s: captured %s", deployment.deployment_id, ", ".join(produced.written))
        alerted = self.capture_alerted.setdefault(deployment.deployment_id, set())
        for kind, message in produced.alerts:
            if (kind, message) not in alerted:
                alerted.add((kind, message))
                self._alert(deployment, kind, message)
        if self.corrections is not None and self.corrections_checked.get(deployment.deployment_id) != now.date():
            # ADR 0099 rule 2 (amended): a table loaded again after a file was written is an
            # alert; the file stays, and a correction needs a new deployment.
            try:
                messages = self.corrections(folder)
                late = list(self.late_actions(folder, package)) if self.late_actions is not None else []
            except Exception as exc:  # noqa: BLE001 - tried again at the next pass
                self._alert(deployment, "capture_failed", f"the corrections check failed; tried again: {exc}")
                return
            # Marked done only once it ran (#896 round 2, finding 7).
            self.corrections_checked[deployment.deployment_id] = now.date()
            for message in messages:
                self._alert(deployment, "correction", message)
            for found in late:
                kind, words = LATE_ACTIONS[found.action]
                self._alert_once(deployment, kind, words(found.ticker, found.data_date), ticker=found.ticker,
                                 session=found.data_date)

    # ----- the record (ADR 0100 rule 1) --------------------------------------------------------

    def _report(self, deployment: Deployment, runner_status: str, container_name: str | None = None) -> bool:
        """Report what this pass did for the deployment's requested action. If another request
        was recorded meanwhile, nothing is written and that request is carried out at the next
        pass (#909 finding 3); what this pass did is an alert, so the record keeps it."""
        if self.store.report(deployment.deployment_id, runner_status, container_name,
                             action=deployment.requested_action):
            return True
        self._alert(deployment, "request_changed", (
            f"a new request arrived while the runner carried out {deployment.requested_action!r}, which ended "
            f"{runner_status!r}"
            + (": the sale stands, and the new request is carried out at the next pass"
               if runner_status == LIQUIDATED else "; the new request is carried out at the next pass")))
        return False

    # ----- alerts (#883) ------------------------------------------------------------------------

    def _write_status(self, deployment: Deployment, skew: float | None) -> None:
        """``runner-status.json`` in the deployment's monitor folder, replaced whole (#883)."""
        monitor = self._monitor(deployment)
        if monitor is None:
            return
        at = self.now().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            replace_file(monitor / RUNNER_STATUS_FILE, _json_bytes({"at": at, "clock_skew_seconds": skew}))
        except OSError:
            logger.exception("paper deployment %s: the runner's status can't be written", deployment.deployment_id)

    def _alert_once(self, deployment: Deployment, kind: str, message: str, *, ticker: str, session: str) -> None:
        """An alert said once for its kind, ticker and session, also after the runner restarts: its line in
        ``runner-alerts.jsonl`` is the record."""
        monitor = self._monitor(deployment)
        path = None if monitor is None else monitor / RUNNER_ALERTS_FILE
        if path is not None and path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    said = json.loads(line)
                except ValueError:  # a line a crash cut short
                    continue
                if (said.get("kind"), said.get("ticker"), said.get("session")) == (kind, ticker, session):
                    return
        self._alert(deployment, kind, message, ticker=ticker, session=session)

    def _alert(self, deployment: Deployment, kind: str, message: str, **about: str) -> None:
        """An alert: the runner's log and a line of ``runner-alerts.jsonl`` in the deployment's
        monitor folder, appended and fsynced, with the keys and the warehouse password redacted.
        Never fails the pass."""
        message = engine.redact(message, self._secrets(deployment))
        logger.error("paper deployment %s alert: %s", deployment.deployment_id, message)
        try:
            monitor = self._monitor(deployment)
            if monitor is None:
                return
            at = self.now().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            append_line(monitor / RUNNER_ALERTS_FILE,
                        _json_bytes({"at": at, "source": "runner", "kind": kind, "message": message, **about}))
        except (OSError, project.DeploymentSetupError):
            logger.exception("paper deployment %s: the alert can't be written", deployment.deployment_id)


class AccountNotStated(project.DeploymentSetupError):
    """The record has no starting cash or no account type. The message is what the person reads."""


def _stated_account(deployment: Deployment) -> tuple[float, str]:
    """The cash and account type the person stated; there is no default for either."""
    cash, account_type = deployment.starting_cash, deployment.account_type
    if cash is None and account_type is None:
        raise AccountNotStated(
            "The deployment wasn't started because it has no starting cash and no account type on record. Deploy the "
            "strategy again, enter an amount in US dollars, and choose Cash or Margin.")
    if cash is None:
        raise AccountNotStated("The deployment wasn't started because it has no starting cash on record. Deploy the "
                               "strategy again and enter an amount in US dollars.")
    if account_type is None:
        raise AccountNotStated("The deployment wasn't started because it has no account type on record. Deploy the "
                               "strategy again and choose Cash or Margin.")
    return cash, account_type


def _json_bytes(document: Mapping[str, Any]) -> bytes:
    return json.dumps(document, separators=(",", ":"), sort_keys=True).encode("utf-8")


# ----- the production collaborators --------------------------------------------------------------


def saved_account(folder: project.DeploymentFolder, package: Mapping[str, Any],
                  deployment_id: str) -> dict[str, Any] | None:
    """What the engine saved of the account, or None for a deployment that never ran. Raises
    :class:`~sigmarail_lab.v3.account_file.AccountFileError` when there is one that can't be used."""
    return account_file.read_account(folder.output, deployment=deployment_id,
                                     run_package=package["hashes"]["package"])


def _sold(account: Mapping[str, Any], request: str | None) -> dict[str, int]:
    """The shares the saved account shows sold for ``request``: its sales carry it in their tag."""
    sold: dict[str, int] = {}
    for order in account["orders"]:
        if request is not None and order.get("tag") == f"{paper_sale.SALE_TAG}#{request}" and order.get("fill_quantity"):
            sold[order["symbol"]] = sold.get(order["symbol"], 0) + abs(int(order["fill_quantity"]))
    return sold


def _shares_words(shares: Mapping[str, int]) -> str:
    return ", ".join(f"{ticker} ({count} {'share' if abs(count) == 1 else 'shares'})"
                     for ticker, count in sorted(shares.items()))


def _held_words(held: Mapping[str, int], stops: set[str]) -> str:
    """Each holding left, with whether its protective stop is still in place."""
    return ", ".join(
        f"{ticker} ({count} {'share' if abs(count) == 1 else 'shares'}, "
        f"{'protective stop still in place' if ticker in stops else 'no protective stop'})"
        for ticker, count in sorted(held.items()))


def held_now(folder: project.DeploymentFolder, package: Mapping[str, Any]) -> set[str] | None:
    """The tickers the saved account needs in a session's file, or None when it can't be read."""
    try:
        return account_file.held_tickers(saved_account(folder, package, folder.root.name))
    except account_file.AccountFileError as exc:
        logger.error("paper deployment %s: the saved account can't be used: %s", folder.root.name, exc)
        return None


def produce_due(folder: project.DeploymentFolder, package: Mapping[str, Any], held: set[str] | None, *,
                client_factory: Callable[[], Any], sessions: Callable[[Any, str, str], Iterable[str]] | None = None,
                producer: Callable[..., Any] | None = None) -> Produced:
    """Write every loaded session's file the deployment doesn't have yet, in date order, from
    the session before its first decision (ADR 0099 rule 1). Stops at the first date that isn't
    loaded.

    The sessions are listed from the deployment's start, not a fixed number back, so an outage
    of any length is caught up (#932). Files go in date order, so a session missing before the
    last indexed date can't be written: it is a ``capture_gap`` alert. A torn last line of the
    index (a crash mid-append, which the producer cuts at its next append and only logs) is a
    ``capture_repaired`` alert.

    ``held`` is what the account holds, or None when nothing can say. A session before the first
    decision needs no answer: the account is new and holds nothing. A later one isn't written
    without it, since the file is never rewritten: it is a ``held_unknown`` alert."""
    from sigmarail_spec.run_costs import ExpressionCosts, parse_run_costs

    from sigmarail.v3_session_capture import (
        NotLoaded,
        produce_session_capture,
        read_index,
    )

    produce = producer or produce_session_capture
    start = str(package["run_spec"]["start"])
    produced = Produced()
    torn = _torn_index_line(folder.project)
    if torn is not None:
        produced.alerts.append(("capture_repaired", (
            f"capture/index.jsonl ended in a torn line, a crash mid-append: {torn!r}. It isn't a record, and "
            "the capture job cuts it at its next append.")))
    have = {line["date"] for line in read_index(folder.project)}
    costs = parse_run_costs(package["run_spec"]["costs"])
    cost_fields = list(costs.row_fields()) if isinstance(costs, ExpressionCosts) else []
    client = client_factory()
    try:
        # From before the start, so the session before the first decision is listed too.
        since = (date.fromisoformat(start) - timedelta(days=SESSION_BEFORE_START_DAYS)).isoformat()
        listed = sorted(set((sessions or _sessions)(client, date.today().isoformat(), since)))
        before = [s for s in listed if s < start]
        expected = [s for s in listed if s >= (before[-1] if before else start)]
        last = max(have, default="")
        missing = [s for s in expected if s < last and s not in have]
        if missing:
            produced.alerts.append(("capture_gap", (
                f"no capture file for {', '.join(missing)}: the capture index skips past it, and files are written "
                "in date order, so it can't be written now. Those sessions' members are missing from the record.")))
        for day in [s for s in expected if s > last]:
            if held is None and day >= start:
                produced.alerts.append(("held_unknown", HELD_UNKNOWN.format(day=day)))
                break
            try:
                produce(folder.project, package["strategy"], package["params"], data_date=day, held=held or set(),
                        client=client, cost_fields=cost_fields, benchmark=package["run_spec"]["benchmark"])
            except NotLoaded as exc:
                logger.info("paper capture %s waits: %s", day, exc)
                break
            produced.written.append(day)
        return produced
    finally:
        close = getattr(client, "close", None)
        if close is not None:
            close()


def check_corrections(folder: project.DeploymentFolder, *, client_factory: Callable[[], Any]) -> list[str]:
    """The data area's ``find_corrections`` for the deployment's written dates."""
    from sigmarail.v3_session_capture import find_corrections

    client = client_factory()
    try:
        return [c.message() for c in find_corrections(folder.project, client)]
    finally:
        close = getattr(client, "close", None)
        if close is not None:
            close()


def check_late_actions(folder: project.DeploymentFolder, package: Mapping[str, Any], *,
                       client_factory: Callable[[], Any]) -> list[LateAction]:
    """The data area's ``find_late_actions`` for the tickers the account held before each session's open."""
    from sigmarail.v3_session_capture import find_late_actions

    try:
        account = saved_account(folder, package, folder.root.name)
    except account_file.AccountFileError as exc:  # the next start says so in its own alert
        logger.error("paper deployment %s: the saved account can't be used: %s", folder.root.name, exc)
        return []
    if account is None:
        return []
    client = client_factory()
    try:
        held = paper_actions.CorporateActions.from_json(account["corporate_actions"]).held_on()
        return find_late_actions(folder.project, held, client)
    finally:
        close = getattr(client, "close", None)
        if close is not None:
            close()


def _sessions(client: Any, through: str, since: str) -> list[str]:
    """The screener's sessions from ``since`` through ``through``: no more than one a calendar day."""
    from sigmarail.universe import universe_session_dates

    days = (date.fromisoformat(through) - date.fromisoformat(since)).days + 1
    listed = universe_session_dates(through=through, limit=max(days, 1), client=client)
    return [s for s in listed if s >= since]


def _torn_index_line(project_dir: Path) -> str | None:
    """The capture index's last line when a crash left it without its newline, else None."""
    from sigmarail.v3_session_capture import CAPTURE_DIR, INDEX_NAME

    path = Path(project_dir) / CAPTURE_DIR / INDEX_NAME
    if not path.exists():
        return None
    data = path.read_bytes()
    if not data or data.endswith(b"\n"):
        return None
    return data[data.rfind(b"\n") + 1:].decode("utf-8", errors="replace")


class DockerSdk:
    """The runner's Docker access, through the host's socket."""

    def __init__(self, client: Any = None) -> None:
        if client is None:
            import docker

            client = docker.from_env()
        self.client = client

    def _get(self, name: str) -> Any:
        import docker.errors

        try:
            return self.client.containers.get(name)
        except docker.errors.NotFound:
            return None

    def state(self, name: str) -> str | None:
        container = self._get(name)
        return None if container is None else str(container.status)

    def stop(self, name: str) -> None:
        container = self._get(name)
        if container is not None:
            container.stop(timeout=engine.STOP_TIMEOUT)

    def remove(self, name: str) -> None:
        container = self._get(name)
        if container is not None:
            container.remove(force=True)

    def running_live(self) -> set[str]:
        return {c.name for c in self.client.containers.list(filters={"label": f"{engine.PURPOSE_LABEL}=live"})}

    def run(self, launch: engine.EngineLaunch) -> None:
        self.client.containers.run(launch.image, **launch.run_kwargs())

    def logs(self, name: str) -> tuple[int | None, str]:
        container = self._get(name)
        if container is None:
            return None, ""
        container.reload()
        code = (container.attrs.get("State") or {}).get("ExitCode")
        return code, container.logs().decode("utf-8", errors="replace")


_DEPLOYMENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


class SettingError(RuntimeError):
    """One of the runner's settings is missing or can't be used. The message names it."""


def _required(environ: Mapping[str, str], name: str) -> str:
    value = (environ.get(name) or "").strip()
    if not value:
        raise SettingError(f"The paper runner can't start, because {name} isn't set. Set it in the runner's "
                           "Compose settings, then recreate the runner's container.")
    return value


def settings_from_env(environ: Mapping[str, str]) -> Settings:
    """The runner's settings, all checked before any deployment is read or container started."""
    price_source = _required(environ, engine.PRICE_SOURCE_ENV)
    if price_source not in SOURCES:
        raise SettingError(f"The paper runner can't start, because {engine.PRICE_SOURCE_ENV} is {price_source}, "
                           "which isn't a price source. Set it to one of these, then recreate the runner's "
                           f"container: {', '.join(sorted(SOURCES))}.")
    for name in ("CLICKHOUSE_USER", "CLICKHOUSE_PASSWORD"):
        _required(environ, name)
    oom = (environ.get("SIGMARAIL_LEAN_OOM_SCORE_ADJ") or "").strip()
    keys_file, monitor = environ.get(KEYS_FILE_ENV), environ.get("SIGMARAIL_PAPER_MONITOR_ROOT")
    return Settings(
        root=Path(_required(environ, "SIGMARAIL_PAPER_ROOT")),
        tmp_root=Path(_required(environ, "SIGMARAIL_PAPER_CONFIG_ROOT")),
        repo_root=Path(environ.get("SIGMARAIL_REPO_ROOT", "/workspace")),
        lean_config=Path(_required(environ, "SIGMARAIL_PAPER_LEAN_CONFIG")),
        image=_required(environ, "LEAN_IMAGE"),
        data_folder=Path(_required(environ, "SIGMARAIL_PAPER_DATA_FOLDER")),
        clickhouse=engine.ClickHouse.from_env(environ),
        data_keys=_data_keys(Path(_required(environ, engine.DATA_KEY_ENV))),
        price_source=price_source,
        keys_file=Path(keys_file) if keys_file else None,
        network=environ.get("SIGMARAIL_PAPER_DOCKER_NETWORK") or None,
        oom_score_adj=int(oom) if oom else None,
        monitor_root=Path(monitor) if monitor else None)


def _data_keys(path: Path) -> Keys:
    """The data updater's Alpaca key, from its secret file. An error never quotes the file."""
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
        keys = Keys(entry["api_key"].strip(), entry["api_secret"].strip())
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        keys = None
    if keys is None or not keys.key_id or not keys.secret_key:
        raise SettingError(f"The paper runner can't start, because the file that {engine.DATA_KEY_ENV} names can't be "
                           "read or holds no usable key. Save the data updater's key for market prices there, then "
                           "recreate the runner's container.")
    return keys


def main() -> int:  # pragma: no cover - the service's entry point
    from sigmarail_lab.live.store import DjangoStore

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        settings = settings_from_env(os.environ)
        time_server = _required(os.environ, "SIGMARAIL_PAPER_TIME_SERVER")
    except SettingError as exc:
        logger.error("%s", exc)
        return 2

    def client_factory() -> Any:
        from sigmarail.database import get_client

        return get_client()

    runner = PaperRunner(
        store=DjangoStore(), docker=DockerSdk(), settings=settings,
        broker_for=lambda profile: AlpacaPaper(load_keys(profile, settings.keys_file)),
        produce=lambda folder, package: produce_due(folder, package, held_now(folder, package),
                                                    client_factory=client_factory),
        time_source=lambda: network_time(time_server),
        splits=lambda since, through: splits_between(since, through, settings.data_keys),
        corrections=lambda folder: check_corrections(folder, client_factory=client_factory),
        late_actions=lambda folder, package: check_late_actions(folder, package, client_factory=client_factory))
    interval = float(os.environ.get("SIGMARAIL_PAPER_RUNNER_INTERVAL", "60"))
    while True:
        runner.tick()
        time.sleep(interval)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
