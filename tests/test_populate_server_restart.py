"""A chunk survives a ClickHouse restart: populate waits for the server and runs it again (#379)."""

import pytest

from sigmarail.populate import DataPopulator

GONE = "HTTPConnectionPool(host='host.docker.internal', port=8123): ('Connection aborted.', RemoteDisconnected('Remote end closed connection without response'))"
REFUSED = "HTTPConnectionPool(host='host.docker.internal', port=8123): Max retries exceeded (Caused by NewConnectionError: Failed to establish a new connection: [Errno 111] Connection refused)"


class _RestartingClient:
    """Fails the first ``drops`` commands as a server abort; SELECT 1 fails while ``down``."""

    def __init__(self, drops, down_polls=0, then=None):
        self.drops = drops
        self.down_polls = down_polls
        self.then = then
        self.commands = 0
        self.polls = 0
        self.done = []

    def command(self, sql, parameters=None, settings=None):
        self.commands += 1
        if self.drops:
            self.drops -= 1
            raise ConnectionError(GONE)
        if self.then:
            raise RuntimeError(self.then)
        self.done.append(sql)

    def query(self, sql):
        self.polls += 1
        if self.down_polls:
            self.down_polls -= 1
            raise ConnectionError(REFUSED)
        return None

    def close(self):
        pass


def _populator(client, monkeypatch):
    monkeypatch.setattr("sigmarail.populate.time.sleep", lambda s: None)
    monkeypatch.setattr("sigmarail.populate.get_client", lambda: client)
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = client
    pop._work = None
    pop._chunk_sql_params = lambda spec, s, e: {}
    pop._transform_run_sql = lambda spec, params: "INSERT chunk"
    pop._transform_label = lambda spec: "xform_t"
    pop._populate_query_settings = lambda *a, **k: {}
    pop._pause_between_chunks = lambda merge_table=None: None
    pop._release_memory = lambda: None
    pop._server_is_darwin = lambda: False
    return pop


def test_a_chunk_runs_again_once_the_server_is_back(monkeypatch):
    client = _RestartingClient(drops=1, down_polls=2)
    pop = _populator(client, monkeypatch)

    assert pop._execute_transform_for_chunk_with_recovery(object(), "2024-01-01", "2024-06-28", 180)
    assert client.done == ["INSERT chunk"], "the chunk ran once it was back"
    assert client.polls == 3, "waited through two refused polls"


def test_repeated_restarts_on_one_chunk_give_up(monkeypatch):
    monkeypatch.setenv("SIGMARAIL_POPULATE_SERVER_RETRIES", "2")
    client = _RestartingClient(drops=5)
    pop = _populator(client, monkeypatch)

    assert not pop._execute_transform_for_chunk_with_recovery(object(), "2024-01-01", "2024-06-28", 180)
    assert client.commands == 3, "the first try and two retries"


def test_a_server_that_never_comes_back_gives_up(monkeypatch):
    monkeypatch.setenv("SIGMARAIL_POPULATE_SERVER_WAIT_SEC", "0")
    client = _RestartingClient(drops=1, down_polls=10**6)
    pop = _populator(client, monkeypatch)

    assert not pop._execute_transform_for_chunk_with_recovery(object(), "2024-01-01", "2024-06-28", 180)
    assert client.commands == 1


def test_a_different_error_after_the_restart_is_not_retried(monkeypatch):
    client = _RestartingClient(drops=1, then="Code: 62. DB::Exception: Syntax error")
    pop = _populator(client, monkeypatch)

    assert not pop._execute_transform_for_chunk_with_recovery(object(), "2024-01-01", "2024-06-28", 180)
    assert client.commands == 2


@pytest.mark.parametrize("message", [GONE, REFUSED, "Failed to refresh ClickHouse client", "[Errno 32] Broken pipe"])
def test_a_server_restart_is_recognised(message):
    assert DataPopulator.__new__(DataPopulator)._is_server_down_error(RuntimeError(message))


def test_a_memory_error_is_not_a_server_restart():
    assert not DataPopulator.__new__(DataPopulator)._is_server_down_error(
        RuntimeError("Code: 241. DB::Exception: Query memory limit exceeded")
    )


def test_a_memory_error_after_the_restart_still_splits_the_chunk(monkeypatch):
    client = _RestartingClient(drops=1, then="Code: 241. DB::Exception: Query memory limit exceeded")
    pop = _populator(client, monkeypatch)
    pop._ticker_separable = lambda spec: True
    pop._work = {"work_build": "1", "work_target": "t", "work_round": 2, "work_chunk": 1,
                 "work_parts": 1, "work_part": 0}
    pop._work_part_tickers = lambda: 2
    halves = []

    def split(spec, start, end, size, merge_table=None):
        halves.append(dict(pop._work))
        return True

    pop._execute_transform_in_hash_parts = split
    assert pop._execute_transform_for_chunk_with_recovery(object(), "2024-01-01", "2024-06-28", 180)
    assert [h["work_chunk"] for h in halves] == [1], "the rerun went through the memory recovery"


def test_settings_are_rebuilt_after_the_restart(monkeypatch):
    client = _RestartingClient(drops=1)
    pop = _populator(client, monkeypatch)
    built = []
    pop._populate_query_settings = lambda *a, **k: built.append(1) or {}

    assert pop._execute_transform_for_chunk_with_recovery(object(), "2024-01-01", "2024-06-28", 180)
    assert len(built) == 2


def test_no_client_while_the_server_restarts_is_waited_out(monkeypatch):
    client = _RestartingClient(drops=1)
    pop = _populator(client, monkeypatch)
    answers = iter([None, None, client])
    monkeypatch.setattr("sigmarail.populate.get_client", lambda: next(answers))

    assert pop._execute_transform_for_chunk_with_recovery(object(), "2024-01-01", "2024-06-28", 180)
    assert pop.client is client


def test_a_failed_refresh_keeps_the_old_client(monkeypatch):
    client = _RestartingClient(drops=0)
    pop = _populator(client, monkeypatch)
    monkeypatch.setattr("sigmarail.populate.get_client", lambda: None)

    with pytest.raises(RuntimeError):
        pop._refresh_client()
    assert pop.client is client


def test_a_server_side_refusal_is_not_a_restart():
    err = RuntimeError("Code: 279. DB::Exception: All connection tries failed. Connection refused (remote())")
    assert not DataPopulator.__new__(DataPopulator)._is_server_down_error(err)


def test_a_malformed_retry_setting_falls_back(monkeypatch):
    monkeypatch.setenv("SIGMARAIL_POPULATE_SERVER_RETRIES", "three")
    client = _RestartingClient(drops=10)
    pop = _populator(client, monkeypatch)

    assert not pop._execute_transform_for_chunk_with_recovery(object(), "2024-01-01", "2024-06-28", 180)
    assert client.commands == 4, "the default of 3 retries"


@pytest.mark.parametrize("value", ["nan", "inf", "-1"])
def test_a_non_finite_wait_falls_back(monkeypatch, value):
    from sigmarail.populate import _env_number
    monkeypatch.setenv("SIGMARAIL_POPULATE_SERVER_WAIT_SEC", value)
    assert _env_number("SIGMARAIL_POPULATE_SERVER_WAIT_SEC", 600.0) == 600.0
