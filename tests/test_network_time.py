"""The paper runner's time server (ADR 0100 rule 4, ADR 0150). No network."""

from __future__ import annotations

import struct
from datetime import datetime, timezone

import pytest

from sigmarail_lab.live.network_time import network_time

# 2026-12-11 23:00:00 UTC: 1797030000 seconds after 1970, and 2208988800 more after 1900.
SECONDS = 1797030000 + 2208988800


def _server(*, first=0x24, stratum=1, seconds=SECONDS, fraction=2**31, echo=True, length=48):
    """A server's answer: version 4, mode 4, its time half a second past the second."""
    def exchange(server, packet):
        assert server == "time.test" and len(packet) == 48 and packet[0] == 0x23
        nonce = packet[40:48] if echo else bytes(8)
        return (bytes([first, stratum]) + bytes(22) + nonce + bytes(8)
                + struct.pack("!II", seconds, fraction))[:length]
    return exchange


def test_the_time_is_the_servers_plus_half_the_round_trip():
    ticks = iter([10.0, 10.5])
    at = network_time("time.test", exchange=_server(), monotonic=lambda: next(ticks))
    assert at == datetime(2026, 12, 11, 23, 0, 0, 750000, tzinfo=timezone.utc)


@pytest.mark.parametrize("answer", [{"echo": False}, {"length": 40}])
def test_an_answer_to_no_request_of_ours_is_refused(answer):
    with pytest.raises(ValueError, match="time.test sent an answer that isn't to this request"):
        network_time("time.test", exchange=_server(**answer))


@pytest.mark.parametrize("answer", [{"stratum": 0}, {"stratum": 16}, {"first": 0xE4}, {"first": 0x23}, {"seconds": 0}])
def test_a_server_with_no_reliable_time_is_refused(answer):
    with pytest.raises(ValueError, match="time.test answered that it has no reliable time"):
        network_time("time.test", exchange=_server(**answer))


def test_a_server_that_doesnt_answer_is_an_error():
    def exchange(server, packet):
        raise TimeoutError("timed out")

    with pytest.raises(OSError, match="timed out"):
        network_time("time.test", exchange=exchange)
