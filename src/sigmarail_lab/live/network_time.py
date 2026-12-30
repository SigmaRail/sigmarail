"""The time from a public time server, for the paper runner's clock check (ADR 0100 rule 4, ADR 0150).

One SNTP request (RFC 4330) over UDP: no account and no key. The caller compares the answer with
the host's clock. A server that doesn't answer, or whose answer can't be trusted, is an error;
the host's own clock never stands in for it.
"""

from __future__ import annotations

import os
import socket
import struct
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

NTP_PORT = 123
_NTP_EPOCH = datetime(1900, 1, 1, tzinfo=timezone.utc)
#: Version 4, mode 3 (client).
_CLIENT = 0x23
_PACKET = 48
#: The longest round trip whose answer is used, in seconds. The answer's age is taken as half the
#: round trip, so the time is wrong by at most half of this: a quarter of a second, against the
#: two seconds the check allows.
MAX_ROUND_TRIP = 0.5

#: Finds a server's address by its name.
Resolve = Callable[[str], str]
#: Sends one packet to an address and returns its answer.
Exchange = Callable[[str, bytes], bytes]


def _resolve(server: str) -> str:
    return socket.getaddrinfo(server, NTP_PORT, socket.AF_INET, socket.SOCK_DGRAM)[0][4][0]


def _exchange(address: str, packet: bytes) -> bytes:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(MAX_ROUND_TRIP)
        sock.connect((address, NTP_PORT))  # only this server's answers are read
        sock.send(packet)
        return sock.recv(512)


def network_time(server: str, *, resolve: Resolve = _resolve, exchange: Exchange = _exchange,
                 monotonic: Callable[[], float] = time.monotonic) -> datetime:
    """The server's time when its answer arrived. ``OSError`` when it can't be reached,
    ``ValueError`` when its answer isn't a usable time or took longer than :data:`MAX_ROUND_TRIP`."""
    address = resolve(server)  # before the clock is read: a slow lookup isn't part of the answer's age
    nonce = os.urandom(8)  # the server sends it back, which ties the answer to this request
    sent = monotonic()
    answer = exchange(address, bytes([_CLIENT]) + bytes(39) + nonce)
    round_trip = monotonic() - sent
    if round_trip > MAX_ROUND_TRIP:
        raise ValueError(f"{server} took {round_trip:.1f} seconds to answer, too long to tell the time by")
    if len(answer) < _PACKET or answer[24:32] != nonce:
        raise ValueError(f"{server} sent an answer that isn't to this request")
    leap, mode, stratum = answer[0] >> 6, answer[0] & 7, answer[1]
    seconds, fraction = struct.unpack("!II", answer[40:48])
    if mode != 4 or leap == 3 or not 1 <= stratum <= 15 or seconds == 0:
        raise ValueError(f"{server} answered that it has no reliable time")
    return _NTP_EPOCH + timedelta(seconds=seconds + fraction / 2**32 + round_trip / 2)


__all__ = ["network_time"]
