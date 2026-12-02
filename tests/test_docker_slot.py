"""The Docker slot live backtests and LEAN or end-to-end test runs share (#197)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from docker.errors import APIError, NotFound

from sigmarail_lab import docker_slot
from sigmarail_lab.container_watch import ContainerExit, ContainerWatch


class _Networks:
    def __init__(self, docker: "_Docker"):
        self.docker = docker

    def create(self, name, driver=None, labels=None, check_duplicate=None):
        if name in self.docker.networks_by_name:
            raise APIError("409 Conflict: network with name already exists")
        self.docker.serial += 1
        self.docker.networks_by_name[name] = (f"id{self.docker.serial}", labels)
        return SimpleNamespace(name=name)

    def get(self, key):
        docker = self.docker
        for name, (nid, labels) in docker.networks_by_name.items():
            if key in (name, nid):
                def remove(name=name, nid=nid):
                    if docker.networks_by_name.get(name, (None,))[0] != nid:
                        raise NotFound("gone")
                    docker.networks_by_name.pop(name)
                return SimpleNamespace(attrs={"Id": nid, "Labels": labels}, remove=remove)
        raise NotFound("no such network")


class _Containers:
    def __init__(self, docker: "_Docker"):
        self.docker = docker

    def list(self, filters=None):
        assert filters == {"label": "org.sigmarail.purpose=test"}
        return [SimpleNamespace(name=n) for n in self.docker.tests]

    def get(self, name):
        if name not in self.docker.running:
            raise NotFound("no such container")
        return SimpleNamespace(attrs={"State": {"Running": True}}, status="running")


class _Docker:
    def __init__(self):
        self.networks_by_name: dict[str, tuple[str, dict]] = {}
        self.tests: list[str] = []
        self.running: set[str] = set()
        self.serial = 0
        self.networks = _Networks(self)
        self.containers = _Containers(self)

    def close(self):
        pass

    def hold(self, **labels):
        self.serial += 1
        self.networks_by_name[docker_slot.SLOT_NETWORK] = (
            f"id{self.serial}", {f"org.sigmarail.slot.{k}": str(v) for k, v in labels.items()})


def test_a_free_slot_is_taken_and_only_its_owner_releases_it():
    docker = _Docker()
    docker_slot.acquire("backtest-a", "sigmarail-lean-a", wait_seconds=0, client=docker, now=lambda: 1000)

    holder = docker_slot.current_holder(docker)
    assert (holder.holder, holder.owner, holder.since, holder.container) == ("live", "backtest-a", 1000,
                                                                             "sigmarail-lean-a")
    assert docker_slot.release("backtest-b", client=docker) is False
    assert docker_slot.release("backtest-a", client=docker) is True
    assert docker_slot.current_holder(docker) is None


def test_a_backtest_waits_for_a_test_run_then_takes_the_slot():
    docker = _Docker()
    docker.hold(holder="test", owner="ci-1-lean-smoke", since=900, expires=5000)
    clock = {"t": 1000.0}
    waits: list[str] = []

    def sleep(seconds):
        clock["t"] += seconds
        if clock["t"] >= 1030:  # the test run ends
            docker.networks_by_name.clear()

    docker_slot.acquire("backtest-a", "sigmarail-lean-a", wait_seconds=600, client=docker, sleep=sleep,
                        now=lambda: clock["t"], on_wait=lambda reason, waited: waits.append(reason))

    assert waits and waits[0] == "slot held by test ci-1-lean-smoke"
    assert docker_slot.current_holder(docker).owner == "backtest-a"


def test_running_test_containers_keep_the_backtest_waiting():
    docker = _Docker()
    docker.tests = ["sigmarail-test-clickhouse-1-clickhouse-1"]
    clock = {"t": 0.0}

    def sleep(seconds):
        clock["t"] += seconds

    with pytest.raises(docker_slot.SlotBusy, match="test containers running: sigmarail-test-clickhouse"):
        docker_slot.acquire("backtest-a", "sigmarail-lean-a", wait_seconds=60, client=docker, sleep=sleep,
                            now=lambda: clock["t"])
    assert docker_slot.current_holder(docker) is None


def test_a_live_slot_is_held_while_its_container_runs_however_long():
    docker = _Docker()
    docker.hold(holder="live", owner="backtest-a", since=0, container="sigmarail-lean-a")
    docker.running.add("sigmarail-lean-a")
    holder = docker_slot.current_holder(docker)
    # Ten hours in: the backtest still runs, so the slot is not stale (review finding 2).
    assert docker_slot.is_stale(docker, holder, now=36_000) is False

    # Its container is gone (the worker was killed): stale after the start grace (finding 1).
    docker.running.clear()
    assert docker_slot.is_stale(docker, holder, now=docker_slot.LIVE_START_GRACE_SECONDS - 1) is False
    assert docker_slot.is_stale(docker, holder, now=docker_slot.LIVE_START_GRACE_SECONDS + 1) is True
    docker_slot.acquire("backtest-b", "sigmarail-lean-b", wait_seconds=0, client=docker, now=lambda: 36_000)
    assert docker_slot.current_holder(docker).owner == "backtest-b"


def test_an_unlabelled_or_expired_slot_is_stale_and_a_cancelled_job_stops_waiting():
    docker = _Docker()
    docker.hold()  # no labels (review finding 3)
    assert docker_slot.is_stale(docker, docker_slot.current_holder(docker), now=0) is True
    docker.hold(holder="test", owner="ci-9", since=0, expires=999)
    docker_slot.acquire("backtest-a", "sigmarail-lean-a", wait_seconds=0, client=docker, now=lambda: 1000)
    assert docker_slot.current_holder(docker).owner == "backtest-a"

    docker.running.add("sigmarail-lean-a")
    with pytest.raises(docker_slot.SlotWaitCancelled):
        docker_slot.acquire("backtest-b", "sigmarail-lean-b", wait_seconds=600, client=docker,
                            now=lambda: 1000, should_stop=lambda: True, sleep=lambda s: None)


def test_a_stale_slot_is_removed_by_the_id_that_was_inspected():
    docker = _Docker()
    docker.hold(holder="test", owner="ci-9", since=0, expires=1)
    stale = docker_slot.current_holder(docker)
    docker.hold(holder="test", owner="ci-10", since=0, expires=10**10)  # someone took it in between
    assert docker_slot._remove(docker, stale) is False  # review finding 4
    assert docker_slot.current_holder(docker).owner == "ci-10"


class _Stream:
    def __init__(self, events):
        self.events = events
        self.closed = False

    def __iter__(self):
        return iter(self.events)

    def close(self):
        self.closed = True


def _watch(events, state=None):
    def get(name):
        if state is None:
            raise NotFound("gone")
        return SimpleNamespace(attrs={"State": state})

    client = SimpleNamespace(events=lambda **kwargs: _Stream(events), close=lambda: None,
                             containers=SimpleNamespace(get=get))
    return ContainerWatch("sigmarail-lean-job", client=client).start()


DIED_137 = {"Action": "die", "Actor": {"Attributes": {"exitCode": "137"}}}


def test_the_watch_reads_oom_killed_from_the_container_when_it_dies():
    result = _watch([{"Action": "oom"}, DIED_137],
                    state={"Status": "exited", "OOMKilled": True, "ExitCode": 137}).result()
    assert result == ContainerExit(observed=True, oom_killed=True, exit_code=137, oom_event=True)
    assert result.as_record() == {"oom_killed": True, "oom_event": True, "exit_code": 137}


def test_an_oom_event_alone_is_not_an_oom_kill():
    # #204: a child process was killed, the container was not OOM-killed and exited normally.
    died_0 = {"Action": "die", "Actor": {"Attributes": {"exitCode": "0"}}}
    result = _watch([{"Action": "oom"}, died_0], state={"Status": "exited", "OOMKilled": False}).result()
    assert (result.oom_event, result.oom_killed, result.exit_code) == (True, False, 0)
    # The container already gone: the state is unknown, not "killed".
    gone = _watch([{"Action": "oom"}, DIED_137]).result()
    assert (gone.oom_event, gone.oom_killed, gone.exit_code) == (True, None, 137)


def test_the_watch_says_nothing_when_docker_said_nothing():
    result = _watch([]).result(timeout=0.1)
    assert result == ContainerExit(observed=False) and result.as_record() is None


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "docker-slot.sh"


def _docker_available() -> bool:
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@pytest.mark.skipif(not _docker_available(), reason="needs Docker")
def test_the_script_and_the_worker_share_one_slot():
    """scripts/docker-slot.sh and sigmarail_lab.docker_slot use the same network and labels."""
    import docker

    client = docker.from_env()
    if docker_slot.current_holder(client) is not None:
        pytest.skip("the Docker slot is in use")
    owner = "pytest-slot-check"
    try:
        assert subprocess.run(["sh", str(SCRIPT), "acquire", owner], capture_output=True).returncode == 0
        assert docker_slot.current_holder(client).owner == owner
        assert docker_slot.current_holder(client).holder == "test"
        # The lock alone (acquire also waits for other sessions' test containers).
        assert docker_slot.try_acquire(client, "backtest-check", "sigmarail-lean-check") is False
        subprocess.run(["sh", str(SCRIPT), "release", owner], check=True)
        assert docker_slot.try_acquire(client, "backtest-check", "sigmarail-lean-check") is True
        # Within the start grace a live slot counts as held even before its container runs.
        busy = subprocess.run(["sh", str(SCRIPT), "acquire", owner], capture_output=True, text=True)
        assert busy.returncode == 3 and "live backtest-check" in busy.stderr
    finally:
        subprocess.run(["sh", str(SCRIPT), "release", owner], capture_output=True)
        docker_slot.release("backtest-check", client=client)
        client.close()


def test_the_worker_takes_the_slot_only_when_configured(monkeypatch, tmp_path):
    from datetime import datetime

    from sigmarail_studio_mcp.backtest_runner import runner

    calls = []
    monkeypatch.setattr(docker_slot, "acquire",
                        lambda owner, container, **kw: calls.append((owner, container, kw["wait_seconds"])))
    args = dict(postgres_control=False, runner_id="r", started_at=datetime(2026, 12, 2), output_path=tmp_path)

    monkeypatch.delenv(runner.DOCKER_SLOT_WAIT_ENV, raising=False)
    assert runner._take_docker_slot("job1", **args) is None  # the e2e stack's worker
    assert calls == []

    monkeypatch.setenv(runner.DOCKER_SLOT_WAIT_ENV, "7200")
    assert runner._take_docker_slot("job1", **args) == "backtest-job1"
    assert calls == [("backtest-job1", "sigmarail-lean-job1", 7200)]

    def cancelled(owner, container, **kw):
        raise docker_slot.SlotWaitCancelled("slot held by test ci-1")

    monkeypatch.setattr(docker_slot, "acquire", cancelled)
    assert runner._take_docker_slot("job1", **args) is False


@pytest.mark.skipif(not _docker_available(), reason="needs Docker")
@pytest.mark.parametrize("labels", [
    # A live slot whose LEAN container is gone and older than the start grace (findings 1, 2).
    {"holder": "live", "owner": "backtest-dead", "since": "1", "container": "sigmarail-lean-no-such-job"},
    # No labels at all (finding 3).
    {},
])
def test_the_script_removes_a_slot_whose_holder_is_gone(labels):
    import docker

    client = docker.from_env()
    if docker_slot.current_holder(client) is not None:
        pytest.skip("the Docker slot is in use")
    owner = "pytest-stale-check"
    args = [f"--label=org.sigmarail.slot.{k}={v}" for k, v in labels.items()]
    try:
        subprocess.run(["docker", "network", "create", *args, docker_slot.SLOT_NETWORK], check=True, capture_output=True)
        taken = subprocess.run(["sh", str(SCRIPT), "acquire", owner], capture_output=True, text=True)
        assert taken.returncode == 0, taken.stderr
        assert "Removing the stale Docker slot" in taken.stderr
        assert docker_slot.current_holder(client).owner == owner
    finally:
        subprocess.run(["sh", str(SCRIPT), "release", owner], capture_output=True)
        holder = docker_slot.current_holder(client)
        if holder is not None and holder.owner in {"", "backtest-dead"}:
            subprocess.run(["docker", "network", "rm", docker_slot.SLOT_NETWORK], capture_output=True)
        client.close()


def _local_image() -> str | None:
    for image in ("python:3.11-slim-bookworm", "python:3.11.9-slim-bookworm", "busybox:1.36"):
        if subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode == 0:
            return image
    return None


@pytest.mark.skipif(not _docker_available(), reason="needs Docker")
def test_the_script_waits_for_a_live_slot_whose_container_runs():
    """A live slot has no expires label: the script must report it busy (exit 3), not crash (round 2, A)."""
    import docker

    image = _local_image()
    if image is None:
        pytest.skip("no small local image to run")
    client = docker.from_env()
    if docker_slot.current_holder(client) is not None:
        pytest.skip("the Docker slot is in use")
    name = f"sigmarail-test-slot-{os.getpid()}"
    try:
        subprocess.run(["docker", "run", "-d", "--rm", "--name", name, "--label", "org.sigmarail.purpose=test",
                        "--label", "org.sigmarail.suite=slot", image, "sleep", "120"], check=True, capture_output=True)
        assert docker_slot.try_acquire(client, "backtest-held", name)
        for shell in ("sh", "dash"):
            if shell == "dash" and not shutil.which("dash"):
                continue
            busy = subprocess.run([shell, str(SCRIPT), "acquire", "pytest-held-check"], capture_output=True, text=True)
            assert busy.returncode == 3, (shell, busy.stderr)
            assert "unbound" not in busy.stderr and "parameter not set" not in busy.stderr, (shell, busy.stderr)
            assert "Docker slot busy; held by: live backtest-held" in busy.stderr
        assert docker_slot.current_holder(client).owner == "backtest-held"
    finally:
        docker_slot.release("backtest-held", client=client)
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        client.close()


def test_the_worker_pulls_a_missing_image_before_the_slot(monkeypatch):
    import docker
    from docker.errors import ImageNotFound

    from sigmarail_studio_mcp.backtest_runner import runner

    pulled = []

    def get(image):
        raise ImageNotFound("missing")

    fake = SimpleNamespace(images=SimpleNamespace(get=get, pull=pulled.append), close=lambda: None)
    monkeypatch.setattr(docker, "from_env", lambda: fake)
    runner._ensure_lean_image("ghcr.io/sigmarail/lean/lean-clickhouse@sha256:abc")
    assert pulled == ["ghcr.io/sigmarail/lean/lean-clickhouse@sha256:abc"]


def test_a_legacy_job_reports_its_wait_and_can_be_cancelled(monkeypatch, tmp_path):
    # #204: on the ClickHouse job path the wait is written to the job row and cancellation is checked.
    from datetime import datetime

    from sigmarail_studio_mcp.backtest_runner import runner

    seen = {}

    def acquire(owner, container, *, wait_seconds, on_wait, should_stop):
        on_wait("slot held by test ci-1-lean-smoke", 15)
        seen["cancelled"] = should_stop()
        raise docker_slot.SlotWaitCancelled("slot held by test ci-1-lean-smoke")

    lines = []
    monkeypatch.setattr(docker_slot, "acquire", acquire)
    monkeypatch.setattr(runner, "_clickhouse_job_status", lambda job_id: "cancelled")
    monkeypatch.setenv(runner.DOCKER_SLOT_WAIT_ENV, "60")

    result = runner._take_docker_slot("job1", postgres_control=False, runner_id="r",
                                      started_at=datetime(2026, 12, 2), output_path=tmp_path,
                                      report_legacy=lines.append)
    assert result is False and seen["cancelled"] is True
    assert lines == ["Waiting for Docker: slot held by test ci-1-lean-smoke"]
