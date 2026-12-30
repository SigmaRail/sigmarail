"""The paper runner's time server (ADR 0100 rule 4, ADR 0150). No network."""

from __future__ import annotations

import struct
from datetime import datetime, timezone

import pytest

from sigmarail_lab.live.network_time import network_time

# 2026-12-11 23:00:00 UTC: 1797030000 seconds after 1970, and 2208988800 more after 1900.
SECONDS = 1797030000 + 2208988800
ADDRESS = "192.0.2.1"


def _ask(exchange, *, resolve=lambda server: ADDRESS, **kwargs):
    return network_time("time.test", resolve=resolve, exchange=exchange, **kwargs)


def _server(*, first=0x24, stratum=1, seconds=SECONDS, fraction=2**31, echo=True, length=48):
    """A server's answer: version 4, mode 4, its time half a second past the second."""
    def exchange(address, packet):
        assert address == ADDRESS and len(packet) == 48 and packet[0] == 0x23
        nonce = packet[40:48] if echo else bytes(8)
        return (bytes([first, stratum]) + bytes(22) + nonce + bytes(8)
                + struct.pack("!II", seconds, fraction))[:length]
    return exchange


def test_the_time_is_the_servers_plus_half_the_round_trip():
    ticks = iter([10.0, 10.5])
    at = _ask(_server(), monotonic=lambda: next(ticks))
    assert at == datetime(2026, 12, 11, 23, 0, 0, 750000, tzinfo=timezone.utc)


@pytest.mark.parametrize("answer", [{"echo": False}, {"length": 40}])
def test_an_answer_to_no_request_of_ours_is_refused(answer):
    with pytest.raises(ValueError, match="time.test sent an answer that isn't to this request"):
        _ask(_server(**answer))


@pytest.mark.parametrize("answer", [{"stratum": 0}, {"stratum": 16}, {"first": 0xE4}, {"first": 0x23}, {"seconds": 0}])
def test_a_server_with_no_reliable_time_is_refused(answer):
    with pytest.raises(ValueError, match="time.test answered that it has no reliable time"):
        _ask(_server(**answer))


def test_a_server_that_doesnt_answer_is_an_error():
    def exchange(address, packet):
        raise TimeoutError("timed out")

    with pytest.raises(OSError, match="timed out"):
        _ask(exchange)


class _Clock:
    """A clock that ``wait`` moves; it starts at 10 seconds."""

    def __init__(self):
        self.at = 10.0

    def __call__(self):
        return self.at

    def wait(self, seconds, then):
        def waited(*args):
            self.at += seconds
            return then(*args)
        return waited


class _Socket:
    """The network under the real request: a name costs ``clock`` 6 seconds to look up, a reply 0.25."""

    def __init__(self, clock):
        self.clock, self.connected = clock, None

    def __call__(self, *args):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def getaddrinfo(self, server, port, *args):
        assert (server, port) == ("time.test", 123)
        self.clock.at += 6.0
        return [(2, 2, 17, "", (ADDRESS, port))]

    def settimeout(self, seconds):
        pass

    def connect(self, where):
        if where[0] != ADDRESS:  # as a real socket does, a name is looked up here
            self.getaddrinfo(*where)
        self.connected = (ADDRESS, where[1])

    def send(self, packet):
        self.packet = packet

    def recv(self, size):
        self.clock.at += 0.25
        return _server()(ADDRESS, self.packet)


def test_a_slow_name_lookup_isnt_part_of_the_answers_age(monkeypatch):
    # 6 seconds of it moved the time by 3, past the 2 seconds the check allows.
    clock = _Clock()
    network = _Socket(clock)
    monkeypatch.setattr("socket.socket", network)
    monkeypatch.setattr("socket.getaddrinfo", network.getaddrinfo)
    at = network_time("time.test", monotonic=clock)
    assert at == datetime(2026, 12, 11, 23, 0, 0, 625000, tzinfo=timezone.utc)
    assert (clock.at, network.connected) == (16.25, (ADDRESS, 123))


def test_a_reply_too_slow_to_tell_the_time_by_is_refused():
    # Half of 0.6 seconds could be wrong by 0.3; at 0.5 the answer still counts (the test above).
    clock = _Clock()
    with pytest.raises(ValueError, match=r"time\.test took 0\.6 seconds to answer"):
        _ask(clock.wait(0.6, _server()), monotonic=clock)


def test_a_name_that_cant_be_found_is_an_error():
    def resolve(server):
        raise OSError(f"{server} isn't known")

    with pytest.raises(OSError, match="time.test isn't known"):
        _ask(_server(), resolve=resolve)
