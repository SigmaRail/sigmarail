"""The Docker slot live backtests and LEAN or end-to-end test runs share (#197)."""

from __future__ import annotations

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
        self.docker.networks_by_name[name] = labels
        return SimpleNamespace(name=name)

    def get(self, name):
        if name not in self.docker.networks_by_name:
            raise NotFound("no such network")
        docker = self.docker
        return SimpleNamespace(attrs={"Labels": docker.networks_by_name[name]},
                               remove=lambda: docker.networks_by_name.pop(name))


class _Containers:
    def __init__(self, docker: "_Docker"):
        self.docker = docker

    def list(self, filters=None):
        assert filters == {"label": "org.sigmarail.purpose=test"}
        return [SimpleNamespace(name=n) for n in self.docker.tests]


class _Docker:
    def __init__(self):
        self.networks_by_name: dict[str, dict] = {}
        self.tests: list[str] = []
        self.networks = _Networks(self)
        self.containers = _Containers(self)

    def close(self):
        pass


def test_a_free_slot_is_taken_and_only_its_owner_releases_it():
    docker = _Docker()
    docker_slot.acquire("backtest-a", wait_seconds=0, client=docker, now=lambda: 1000)

    holder = docker_slot.current_holder(docker)
    assert holder == docker_slot.Holder("live", "backtest-a", 1000 + docker_slot.LIVE_HOLD_SECONDS)
    assert docker_slot.release("backtest-b", client=docker) is False
    assert docker_slot.release("backtest-a", client=docker) is True
    assert docker_slot.current_holder(docker) is None


def test_a_backtest_waits_for_a_test_run_then_takes_the_slot():
    docker = _Docker()
    docker.networks_by_name[docker_slot.SLOT_NETWORK] = {
        docker_slot.LABEL_HOLDER: "test", docker_slot.LABEL_OWNER: "ci-1-lean-smoke", docker_slot.LABEL_EXPIRES: "5000"}
    clock = {"t": 1000.0}
    waits: list[str] = []

    def sleep(seconds):
        clock["t"] += seconds
        if clock["t"] >= 1030:  # the test run ends
            docker.networks_by_name.clear()

    docker_slot.acquire("backtest-a", wait_seconds=600, client=docker, sleep=sleep, now=lambda: clock["t"],
                        on_wait=lambda reason, waited: waits.append(reason))

    assert waits and waits[0] == "slot held by test ci-1-lean-smoke"
    assert docker_slot.current_holder(docker).owner == "backtest-a"


def test_running_test_containers_keep_the_backtest_waiting():
    docker = _Docker()
    docker.tests = ["sigmarail-test-clickhouse-1-clickhouse-1"]
    clock = {"t": 0.0}

    def sleep(seconds):
        clock["t"] += seconds

    with pytest.raises(docker_slot.SlotBusy, match="test containers running: sigmarail-test-clickhouse"):
        docker_slot.acquire("backtest-a", wait_seconds=60, client=docker, sleep=sleep, now=lambda: clock["t"])
    assert docker_slot.current_holder(docker) is None


def test_an_expired_slot_is_removed_and_a_cancelled_job_stops_waiting():
    docker = _Docker()
    docker.networks_by_name[docker_slot.SLOT_NETWORK] = {
        docker_slot.LABEL_HOLDER: "test", docker_slot.LABEL_OWNER: "ci-9", docker_slot.LABEL_EXPIRES: "999"}
    docker_slot.acquire("backtest-a", wait_seconds=0, client=docker, now=lambda: 1000)
    assert docker_slot.current_holder(docker).owner == "backtest-a"

    with pytest.raises(docker_slot.SlotWaitCancelled):
        docker_slot.acquire("backtest-b", wait_seconds=600, client=docker, now=lambda: 1000,
                            should_stop=lambda: True, sleep=lambda s: None)


class _Stream:
    def __init__(self, events):
        self.events = events
        self.closed = False

    def __iter__(self):
        return iter(self.events)

    def close(self):
        self.closed = True


def _watch(events):
    client = SimpleNamespace(events=lambda **kwargs: _Stream(events), close=lambda: None,
                             containers=SimpleNamespace(get=lambda name: (_ for _ in ()).throw(NotFound("gone"))))
    return ContainerWatch("sigmarail-lean-job", client=client).start()


def test_the_watch_records_an_oom_kill_and_the_exit_code():
    result = _watch([{"Action": "oom"}, {"Action": "die", "Actor": {"Attributes": {"exitCode": "137"}}}]).result()
    assert result == ContainerExit(observed=True, oom_killed=True, exit_code=137)
    assert result.as_record() == {"oom_killed": True, "exit_code": 137}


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
        assert docker_slot.try_acquire(client, "backtest-check") is False
        subprocess.run(["sh", str(SCRIPT), "release", owner], check=True)
        assert docker_slot.try_acquire(client, "backtest-check") is True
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
    monkeypatch.setattr(docker_slot, "acquire", lambda owner, **kw: calls.append((owner, kw["wait_seconds"])))
    args = dict(postgres_control=False, runner_id="r", started_at=datetime(2026, 12, 2), output_path=tmp_path)

    monkeypatch.delenv(runner.DOCKER_SLOT_WAIT_ENV, raising=False)
    assert runner._take_docker_slot("job1", **args) is None  # the e2e stack's worker
    assert calls == []

    monkeypatch.setenv(runner.DOCKER_SLOT_WAIT_ENV, "7200")
    assert runner._take_docker_slot("job1", **args) == "backtest-job1"
    assert calls == [("backtest-job1", 7200)]

    def cancelled(owner, **kw):
        raise docker_slot.SlotWaitCancelled("slot held by test ci-1")

    monkeypatch.setattr(docker_slot, "acquire", cancelled)
    assert runner._take_docker_slot("job1", **args) is False
