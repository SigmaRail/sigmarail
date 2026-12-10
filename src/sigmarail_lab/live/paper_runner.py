"""The ``paper-runner`` service: launches and supervises paper deployments (ADR 0100, #883).

Each pass (:meth:`PaperRunner.tick`) reads the deployments with something to do from the
canonical record (``WorkspaceDeploymentReference``) and:

* **start**: checks the host clock against the broker's (rule 4), stages the project and
  builds the package at the first start (ADR 0099 rule 5, cash from the broker), and launches
  the LEAN live container ``sigmarail-live-<8>`` (rule 2). A running container is reported with
  a heartbeat. One that stopped unexpectedly is started again, up to :data:`MAX_RESTARTS` a day;
  after a host restart every deployment whose request is ``start`` is started again, and its
  state restores as ADR 0012 says.
* **stop** / **stop_and_liquidate**: stops the container, closes the positions and orders only
  when asked, deletes the deployment's temporary folder (its LEAN config, keys included), and
  reports ``stopped``.
* **capture** (ADR 0099 rule 1, rule 3 of 0100): for each started deployment, writes each loaded
  session's capture file in date order, from the session before its first decision.

At most :data:`MAX_LIVE` containers run at once on this host. Containers outlive the runner: a
rebuilt or restarted runner finds them by name. Agents never handle keys: the runner reads them
from the mounted secret and passes them only to the ``lean`` call that starts the container.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol

from sigmarail_lab.live import lean_live, project
from sigmarail_lab.live.alpaca import AlpacaPaper, BrokerKeysError, load_keys

logger = logging.getLogger("sigmarail.paper_runner")

#: ADR 0100 rule 2: at most this many deployments run at once on this Mac.
MAX_LIVE = 2
#: ADR 0100 rule 4: the host clock may differ from the broker's by at most this.
MAX_CLOCK_SKEW_SECONDS = 2.0
#: Unexpected exits started again in one day before the runner gives up (``failed``).
MAX_RESTARTS = 3
#: How often a running deployment's capture job looks for a newly loaded session.
CAPTURE_EVERY = timedelta(minutes=10)
STOP_ACTIONS = ("stop", "stop_and_liquidate")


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


class Store(Protocol):
    def deployments(self) -> list[Deployment]: ...

    def report(self, deployment_id: str, runner_status: str, container_name: str | None = None) -> None: ...


class Docker(Protocol):
    def state(self, name: str) -> str | None: ...  # "running", "exited", ... or None (no container)

    def stop(self, name: str) -> None: ...

    def remove(self, name: str) -> None: ...

    def running_live(self) -> set[str]: ...  # names of running containers labelled purpose=live


@dataclass
class Settings:
    root: Path  # deployments' folders; the same path on the host and in the runner
    tmp_root: Path  # the runner's TMPDIR: mode 700, outside the repository
    repo_root: Path
    lean_config: Path  # the stack's lean.json, without secrets
    image: str
    keys_file: Path | None = None


@dataclass
class PaperRunner:
    store: Store
    docker: Docker
    settings: Settings
    broker_for: Callable[[str], AlpacaPaper]
    launch: Callable[[list[str], Mapping[str, str]], int]
    produce: Callable[[project.DeploymentFolder, Mapping[str, Any], set[str]], list[str]]
    #: ``find_corrections`` for a deployment: one message per table loaded again after its file.
    corrections: Callable[[project.DeploymentFolder], list[str]] | None = None
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    restarts: dict[str, tuple[date, int]] = field(default_factory=dict)
    clock_checked: dict[str, date] = field(default_factory=dict)
    captured_at: dict[str, datetime] = field(default_factory=dict)
    corrections_checked: dict[str, date] = field(default_factory=dict)

    # ----- one pass ------------------------------------------------------------------------

    def tick(self) -> None:
        for deployment in self.store.deployments():
            try:
                if deployment.requested_action == "start":
                    self._run(deployment)
                elif deployment.requested_action in STOP_ACTIONS:
                    self._stop(deployment)
            except Exception:
                logger.exception("paper deployment %s: the pass failed", deployment.deployment_id)

    def _run(self, deployment: Deployment) -> None:
        name = lean_live.container_name(deployment.deployment_id)
        state = self.docker.state(name)
        if state == "running":
            if not self._clock_ok(deployment, daily=True):
                self.store.report(deployment.deployment_id, "clock_alert", name)
            else:
                self.store.report(deployment.deployment_id, "running", name)
            self._capture(deployment)
            return
        if state is not None:
            # It stopped though its request is still start: start it again, a few times a day.
            self.docker.remove(name)
            if self._gave_up(deployment, name, "stopped"):
                return
        if len(self.docker.running_live() - {name}) >= MAX_LIVE:
            self.store.report(deployment.deployment_id, "waiting_slot")
            return
        if not self._clock_ok(deployment, daily=False):
            self.store.report(deployment.deployment_id, "clock_skew")  # refused; tried again next pass
            return
        self._start(deployment, name)

    def _start(self, deployment: Deployment, name: str) -> None:
        folder = project.deployment_folder(self.settings.root, deployment.deployment_id)
        try:
            keys = load_keys(deployment.account_profile_id, self.settings.keys_file)
            package = folder.package()
            if package is None:
                cash, account_type = self.broker_for(deployment.account_profile_id).cash_and_type()
                package = project.build_package(deployment.document, deployment.params, deployment.approval_spec,
                                                cash=cash, account_type=account_type, today=self.now().date())
                project.stage(folder, repo_root=self.settings.repo_root, package=package,
                              deployment_id=deployment.deployment_id)
        except (BrokerKeysError, project.DeploymentSetupError) as exc:
            # Only what can't change on a retry; a bad broker reply is tried again next pass.
            # It can't start as recorded; it ends, and its slot frees (the backend's RUNNER_ENDED).
            logger.error("paper deployment %s can't be set up: %s", deployment.deployment_id, exc)
            self.store.report(deployment.deployment_id, "failed", name)
            return
        self.store.report(deployment.deployment_id, "starting", name)
        self._capture(deployment, force=True)  # the session before the first decision, if it's loaded
        tmp = lean_live.deployment_tmp(self.settings.tmp_root, deployment.deployment_id)
        config = lean_live.write_lean_config(self.settings.lean_config, tmp, keys)
        command = lean_live.launch_command(
            python=sys.executable, project=folder.project, output=folder.output, image=self.settings.image,
            lean_config=config)
        code = self.launch(command, lean_live.launch_env(os.environ, tmp=tmp, deployment_id=deployment.deployment_id))
        if code != 0 or self.docker.state(name) != "running":
            logger.error("paper deployment %s: lean live deploy exited %s", deployment.deployment_id, code)
            if self.docker.state(name) is None and self._gave_up(deployment, name, "failed to start"):
                return  # a container that exited is counted when the next pass finds it
            self.store.report(deployment.deployment_id, "start_failed", name)
            return
        self.store.report(deployment.deployment_id, "running", name)

    def _gave_up(self, deployment: Deployment, name: str, what: str) -> bool:
        """Count a stop or failed start today; after :data:`MAX_RESTARTS`, report ``failed``."""
        today = self.now().date()
        day, count = self.restarts.get(deployment.deployment_id, (today, 0))
        count = count + 1 if day == today else 1
        self.restarts[deployment.deployment_id] = (today, count)
        if count <= MAX_RESTARTS:
            return False
        logger.error("paper deployment %s %s %d times today; giving up", deployment.deployment_id, what, count)
        self.store.report(deployment.deployment_id, "failed", name)
        return True

    def _stop(self, deployment: Deployment) -> None:
        if deployment.runner_status == "stopped":
            return
        name = lean_live.container_name(deployment.deployment_id)
        if self.docker.state(name) is not None:
            self.docker.stop(name)
            self.docker.remove(name)
        if deployment.requested_action == "stop_and_liquidate":
            self.broker_for(deployment.account_profile_id).liquidate()
        # ADR 0100 rule 5 (amended): the LEAN config with the keys goes when the container stops.
        lean_live.wipe_tmp(self.settings.tmp_root, deployment.deployment_id)
        self.restarts.pop(deployment.deployment_id, None)
        self.store.report(deployment.deployment_id, "stopped", name)

    # ----- the clock (rule 4) --------------------------------------------------------------

    def _clock_ok(self, deployment: Deployment, *, daily: bool) -> bool:
        today = self.now().date()
        if daily and self.clock_checked.get(deployment.deployment_id) == today:
            return True
        try:
            broker = self.broker_for(deployment.account_profile_id).clock()
        except (BrokerKeysError, OSError, ValueError, KeyError) as exc:
            logger.error("paper deployment %s: the broker's clock can't be read: %s", deployment.deployment_id, exc)
            return False
        skew = abs((self.now() - broker).total_seconds())
        if skew > MAX_CLOCK_SKEW_SECONDS:
            logger.error("paper deployment %s: the host clock is %.1f s from the broker's", deployment.deployment_id, skew)
            return False
        self.clock_checked[deployment.deployment_id] = today
        return True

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
        self.captured_at[deployment.deployment_id] = now
        # A failure here (the warehouse or the broker briefly away) is logged and tried again
        # at the next pass; it never stops a start or a heartbeat.
        try:
            held = self.broker_for(deployment.account_profile_id).held_tickers()
            written = self.produce(folder, package, held)
        except Exception:  # noqa: BLE001
            logger.exception("paper deployment %s: the capture job failed; tried again", deployment.deployment_id)
            return
        if written:
            logger.info("paper deployment %s: captured %s", deployment.deployment_id, ", ".join(written))
        if self.corrections is not None and self.corrections_checked.get(deployment.deployment_id) != now.date():
            # ADR 0099 rule 2 (amended): a table loaded again after a file was written is an
            # alert; the file stays, and a correction needs a new deployment.
            try:
                messages = self.corrections(folder)
            except Exception:  # noqa: BLE001
                logger.exception("paper deployment %s: the corrections check failed; tried again",
                                 deployment.deployment_id)
                return
            # Marked done only once it ran (#896 round 2, finding 7).
            self.corrections_checked[deployment.deployment_id] = now.date()
            for message in messages:
                logger.error("paper deployment %s alert: %s", deployment.deployment_id, message)


# ----- the production collaborators --------------------------------------------------------------


def produce_due(folder: project.DeploymentFolder, package: Mapping[str, Any], held: set[str], *,
                client_factory: Callable[[], Any], sessions: Callable[[Any, str], Iterable[str]] | None = None,
                producer: Callable[..., Any] | None = None) -> list[str]:
    """Write every loaded session's file the deployment doesn't have yet, in date order, from
    the session before its first decision. Stops at the first date that isn't loaded."""
    from sigmarail_spec.run_costs import ExpressionCosts, parse_run_costs

    from sigmarail.v3_session_capture import (
        NotLoaded,
        produce_session_capture,
        read_index,
    )

    produce = producer or produce_session_capture
    start = str(package["run_spec"]["start"])
    have = {line["date"] for line in read_index(folder.project)}
    costs = parse_run_costs(package["run_spec"]["costs"])
    cost_fields = list(costs.row_fields()) if isinstance(costs, ExpressionCosts) else []
    client = client_factory()
    try:
        listed = sorted(set((sessions or _sessions)(client, date.today().isoformat())))
        before = [s for s in listed if s < start]
        due = [s for s in listed if s >= (before[-1] if before else start) and s not in have]
        written = []
        for day in due:
            try:
                produce(folder.project, package["strategy"], package["params"], data_date=day, held=held,
                        client=client, cost_fields=cost_fields)
            except NotLoaded as exc:
                logger.info("paper capture %s waits: %s", day, exc)
                break
            written.append(day)
        return written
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


def _sessions(client: Any, through: str) -> list[str]:
    from sigmarail.universe import universe_session_dates

    return universe_session_dates(through=through, limit=10, client=client)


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
            container.stop(timeout=60)

    def remove(self, name: str) -> None:
        container = self._get(name)
        if container is not None:
            container.remove(force=True)

    def running_live(self) -> set[str]:
        return {c.name for c in self.client.containers.list(filters={"label": f"{lean_live.PURPOSE_LABEL}=live"})}


def _launch(command: list[str], env: Mapping[str, str]) -> int:
    # The output can name the config path but never its contents (no --verbose); it goes to the log.
    return subprocess.run(command, env=dict(env), check=False, timeout=900).returncode


def main() -> int:  # pragma: no cover - the service's entry point
    from sigmarail_lab.live.store import DjangoStore

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = Settings(
        root=Path(os.environ["SIGMARAIL_PAPER_ROOT"]), tmp_root=Path(os.environ["TMPDIR"]),
        repo_root=Path(os.environ.get("SIGMARAIL_REPO_ROOT", "/workspace")),
        lean_config=Path(os.environ["SIGMARAIL_PAPER_LEAN_CONFIG"]), image=os.environ["LEAN_IMAGE"],
        keys_file=Path(os.environ["SIGMARAIL_PAPER_BROKER_KEYS"]))

    def client_factory() -> Any:
        from sigmarail.database import get_client

        return get_client()

    runner = PaperRunner(
        store=DjangoStore(), docker=DockerSdk(), settings=settings,
        broker_for=lambda profile: AlpacaPaper(load_keys(profile, settings.keys_file)),
        launch=_launch,
        produce=lambda folder, package, held: produce_due(folder, package, held, client_factory=client_factory),
        corrections=lambda folder: check_corrections(folder, client_factory=client_factory))
    interval = float(os.environ.get("SIGMARAIL_PAPER_RUNNER_INTERVAL", "60"))
    while True:
        runner.tick()
        time.sleep(interval)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
