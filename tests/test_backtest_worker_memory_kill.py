"""A restarted backtest worker reads from Docker's events why its last process ended (#1331, #1235)."""

import pytest

from sigmarail_lab.run_failure import failure_reason
from sigmarail_studio_mcp.backtest_runner import worker


class DockerEvents:
    """Docker's API as the worker uses it: the container's events, oldest first."""

    def __init__(self, events):
        self._events = events
        self.asked = None
        self.closed = False

    def events(self, **kwargs):
        self.asked = kwargs
        if isinstance(self._events, Exception):
            raise self._events
        return iter(self._events)

    def close(self):
        self.closed = True


def _event(action, exit_code=None):
    return {"Action": action, "Actor": {"Attributes": {} if exit_code is None else {"exitCode": exit_code}}}


OOM, START, KILLED = _event("oom"), _event("start"), _event("die", "137")


@pytest.mark.parametrize("events, killed", [
    ([OOM, KILLED, START], True),
    ([KILLED, OOM, START], True),  # Docker doesn't promise the order of the two
    ([OOM, KILLED], True),  # this process's own start isn't listed yet
    ([KILLED, START], False),  # killed, but not for memory
    ([OOM, _event("die", "1"), START], False),  # a child was killed; the worker ended by itself
    ([_event("die", "0"), START], False),
    ([OOM, KILLED, START, _event("die", "0"), START], True),  # any process since then counts
    ([OOM, KILLED, START, _event("die", "2"), START], True),  # the next one stopped before it failed the job
    ([OOM, _event("die", "1"), START, KILLED, START], False),  # two processes: neither was killed for memory
    ([START], False),
    ([], False),
])
def test_a_memory_kill_of_any_process_since_the_last_update_counts(events, killed):
    docker = DockerEvents(events)

    assert worker._previous_process_killed_for_memory(1000.9, client=docker, container="ad04f61dd7d6",
                                                      now=1005.2) is killed

    assert docker.asked == {
        "decode": True, "since": 1000, "until": 1005,
        "filters": {"type": "container", "container": "ad04f61dd7d6", "event": ["oom", "die", "start"]},
    }


def test_docker_not_answering_is_not_a_memory_kill():
    docker = DockerEvents(ConnectionError("docker unavailable"))

    assert worker._previous_process_killed_for_memory(1000, client=docker, container="c", now=1005) is False


def test_the_memory_reason_is_read_as_out_of_memory_and_the_other_as_a_restart():
    memory = worker.OUT_OF_MEMORY_REASON.format(last="2026-12-19T22:14:45")
    restart = worker.ORPHAN_REASON.format(worker_id="w1", started="2026-12-19T22:14:53", last="2026-12-19T22:14:45")

    assert memory == (
        "The run was stopped because the backtest worker ran out of memory (the system reported an "
        "out-of-memory kill). The job's last update was 2026-12-19T22:14:45. Running it again unchanged may end "
        "the same way. Shorten the date range or narrow the universe to use less memory, then submit the backtest "
        "again."
    )
    reason = failure_reason("failed", memory)
    assert (reason["code"], reason["sentence"], reason["next_step"]) == (
        "out_of_memory", "The backtest ran out of memory and was stopped.",
        "Shorten the date range or narrow the universe, then run it again.")
    assert failure_reason("failed", restart)["code"] == "worker_restarted"
