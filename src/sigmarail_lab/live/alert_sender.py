"""Send a paper deployment's alerts to a person, each one once (#1523, part A).

The engine appends its alerts to ``alerts.jsonl`` and the paper runner appends its own to
``runner-alerts.jsonl``, both in the deployment's monitor folder (ADR 0100, ADR 0150). Neither
file is ever rewritten, so an alert is known by its file and the byte position its line starts at.

``send_new_alerts`` reads both files, passes each alert it hasn't tried yet to one ``send``
function, and appends what happened to ``alert-sends.jsonl`` in the same folder. Only this module
writes that file. Its lines:

- ``{"at", "state": "seen_not_sent", "through": {file: position}}``: the first line. The alerts
  already written when the sender first ran are before these positions, and were not sent.
- ``{"at", "file", "offset", "state": "sent"}``: ``send`` returned.
- ``{"at", "file", "offset", "state": "failed", "code", "message"}``: the alert was not sent.
- ``{"at", "file", "offset", "state": "unknown", "code", "message"}``: it isn't known whether the
  alert was sent.

A client decides by ``state`` and ``code`` and shows ``message`` as written (ADR 0103 rule 5).
Each alert is tried once: a failed or unknown send is not tried again here. An alert is sent
before its line is written, so a crash between the two sends that one alert again.

``send_nothing`` is the only ``send`` so far: it reaches no network and no service, and says so.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from sigmarail_lab.v3.durable_files import append_line

logger = logging.getLogger(__name__)

#: The engine's alerts (``ALERTS_FILE`` in ``v3/lean_algorithm.py``) and the paper runner's
#: (``RUNNER_ALERTS_FILE`` in ``paper_runner.py``), in the order they are read.
ALERT_FILES = ("alerts.jsonl", "runner-alerts.jsonl")
#: What the sender did with each alert. One writer: this module.
SENDS_FILE = "alert-sends.jsonl"

SEEN_NOT_SENT = "seen_not_sent"
SENT = "sent"
FAILED = "failed"
UNKNOWN = "unknown"

#: No way to send is set up: ``send_nothing`` is in use.
NO_CHANNEL = "no_channel"
NO_CHANNEL_MESSAGE = "This alert wasn't sent, because no way to send alerts is set up yet."
#: ``send`` stopped with an error that doesn't say whether the alert went out.
OUTCOME_UNKNOWN = "outcome_unknown"
OUTCOME_UNKNOWN_MESSAGE = "It isn't known whether this alert was sent, because the send stopped with an error. It won't be tried again."


@dataclass(frozen=True)
class Alert:
    """One line of an alert file. ``file`` and ``offset`` (the byte its line starts at) name it;
    a value the line doesn't carry as text is None."""

    file: str
    offset: int
    message: str
    at: str | None = None
    source: str | None = None
    kind: str | None = None
    ticker: str | None = None
    session: str | None = None


class AlertFileShorter(Exception):
    """An alert file ends before the position the sender had reached in it: it was replaced or cut,
    so the sender can't tell which of its alerts are new. Nothing from that file is sent."""


class SendFailed(Exception):
    """The alert was not sent. ``code`` is what a client decides by; ``message`` is what a person reads."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


class SendUnknown(SendFailed):
    """It isn't known whether the alert was sent (for example, the service never answered)."""


Send = Callable[[Alert], None]


def send_nothing(alert: Alert) -> None:
    """The ``send`` until a service is chosen: nothing leaves this computer, so the alert is not sent."""
    raise SendFailed(NO_CHANNEL, NO_CHANNEL_MESSAGE)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _complete_lines(path: Path, start: int = 0) -> tuple[list[tuple[int, bytes]], int]:
    """The complete lines of ``path`` from byte ``start``, each with the byte it starts at, and the
    position after the last of them. A last line without its newline is still being written, or
    was cut short by a crash: it isn't a line yet."""
    try:
        with path.open("rb") as handle:
            handle.seek(start)
            content = handle.read()
    except FileNotFoundError:
        return [], start
    lines, position = [], start
    for raw in content.split(b"\n")[:-1]:
        lines.append((position, raw))
        position += len(raw) + 1
    return lines, position


def _object(raw: bytes) -> dict | None:
    try:
        value = json.loads(raw)
    except ValueError:  # also bytes that aren't UTF-8
        return None
    return value if isinstance(value, dict) else None


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _next_positions(folder: Path) -> dict[str, tuple[int, int]] | None:
    """For each alert file, the byte to read from and the last line start already tried (-1: none
    from there on); None when the sender has never recorded anything here."""
    lines = [line for _, raw in _complete_lines(folder / SENDS_FILE)[0] if (line := _object(raw)) is not None]
    if not lines:
        return None
    positions = dict.fromkeys(ALERT_FILES, (0, -1))
    for line in lines:
        if line.get("state") == SEEN_NOT_SENT:
            for name, through in (line.get("through") or {}).items():
                if name in positions and isinstance(through, int):
                    positions[name] = max(positions[name], (through, -1))
        elif line.get("file") in positions and isinstance(line.get("offset"), int):
            # Alerts are tried in file order, so the one after this is the next to try.
            positions[line["file"]] = max(positions[line["file"]], (line["offset"], line["offset"]))
    return positions


def send_new_alerts(folder: Path, send: Send = send_nothing, *,
                    now: Callable[[], datetime] = _utc_now) -> list[dict]:
    """Try each alert in ``folder`` that hasn't been tried, in each file's own order, and return
    the lines this call appended to ``alert-sends.jsonl``.

    The first call in a folder sends nothing: it records the alerts already there as seen and
    not sent. An error writing ``alert-sends.jsonl`` is raised, and the alerts after it wait for
    the next call. An alert file shorter than the position reached in it raises
    ``AlertFileShorter``, after the other file's alerts are tried."""
    folder = Path(folder)
    written: list[dict] = []

    def record(line: dict) -> None:
        line = {"at": now().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **line}
        append_line(folder / SENDS_FILE, json.dumps(line, sort_keys=True).encode("utf-8"))
        written.append(line)

    positions = _next_positions(folder)
    if positions is None:
        record({"state": SEEN_NOT_SENT,
                "through": {name: _complete_lines(folder / name)[1] for name in ALERT_FILES}})
        return written
    shorter: list[str] = []
    for name in ALERT_FILES:
        start, tried = positions[name]
        try:
            size = (folder / name).stat().st_size
        except FileNotFoundError:
            size = 0
        if size < start:
            shorter.append(f"{name} is {size} bytes long, but the sender had reached byte {start} of it: "
                           "the file was replaced or cut, so none of its alerts are sent")
            continue
        for offset, raw in _complete_lines(folder / name, start)[0]:
            if offset <= tried:
                continue
            line = _object(raw)
            message = None if line is None else _text(line.get("message"))
            if message is None:
                # Not an alert: nothing to send, and nothing to record.
                logger.warning("%s at byte %s: the line has no message, so it isn't sent", name, offset)
                continue
            alert = Alert(file=name, offset=offset, message=message,
                          **{key: _text(line.get(key)) for key in ("at", "source", "kind", "ticker", "session")})
            about = {"file": name, "offset": offset}
            try:
                send(alert)
            except SendUnknown as error:
                record({**about, "state": UNKNOWN, "code": error.code, "message": error.message})
            except SendFailed as error:
                record({**about, "state": FAILED, "code": error.code, "message": error.message})
            except Exception:  # noqa: BLE001 - any other error leaves the outcome unknown
                logger.exception("alert %s at byte %s: the send stopped with an error", name, offset)
                record({**about, "state": UNKNOWN, "code": OUTCOME_UNKNOWN, "message": OUTCOME_UNKNOWN_MESSAGE})
            else:
                record({**about, "state": SENT})
    if shorter:
        raise AlertFileShorter("; ".join(shorter))
    return written


__all__ = [
    "ALERT_FILES", "AlertFileShorter", "FAILED", "NO_CHANNEL", "OUTCOME_UNKNOWN", "SEEN_NOT_SENT", "SENDS_FILE", "SENT", "UNKNOWN",
    "Alert", "Send", "SendFailed", "SendUnknown", "send_new_alerts", "send_nothing",
]
