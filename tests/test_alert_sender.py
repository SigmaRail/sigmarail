"""The alert sender sends each of a paper deployment's alerts once, and records what happened (#1523, part A)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from sigmarail_lab.live import alert_sender, paper_runner
from sigmarail_lab.live.alert_sender import Alert, SendFailed, SendUnknown, send_new_alerts

NOW = datetime(2026, 12, 29, 14, 0, 5, tzinfo=timezone.utc)
AT = "2026-12-29T14:00:05Z"
# Each of these lines is 15 bytes and its newline, so lines start at bytes 0, 16, 32, ...
A, B, C, D = (b'{"message":"a"}\n', b'{"message":"b"}\n', b'{"message":"c"}\n', b'{"message":"d"}\n')


class Channel:
    """A fake way to send: keeps what it was given, and fails as told for a message."""

    def __init__(self, errors: dict[str, Exception] | None = None) -> None:
        self.sent: list[Alert] = []
        self.errors = errors or {}

    def __call__(self, alert: Alert) -> None:
        self.sent.append(alert)
        if alert.message in self.errors:
            raise self.errors[alert.message]


def _send(folder: Path, channel) -> list[dict]:
    return send_new_alerts(folder, channel, now=lambda: NOW)


def _sends(folder: Path) -> list[dict]:
    return [json.loads(line) for line in (folder / "alert-sends.jsonl").read_text().splitlines()]


def _started(folder: Path) -> Channel:
    """A folder whose sender has run once, with no alerts yet."""
    channel = Channel()
    assert _send(folder, channel) == [
        {"at": AT, "state": "seen_not_sent", "through": {"alerts.jsonl": 0, "runner-alerts.jsonl": 0}}]
    return channel


def _append(path: Path, content: bytes) -> None:
    with path.open("ab") as handle:
        handle.write(content)


def test_the_sender_reads_the_files_the_engine_and_the_runner_write():
    assert alert_sender.ALERT_FILES == ("alerts.jsonl", paper_runner.RUNNER_ALERTS_FILE)
    engine_source = Path(paper_runner.__file__).parents[1] / "v3" / "lean_algorithm.py"
    assert 'ALERTS_FILE = "alerts.jsonl"\n' in engine_source.read_text(encoding="utf-8")


def test_the_first_run_records_the_alerts_already_there_as_seen_and_sends_none(tmp_path):
    (tmp_path / "alerts.jsonl").write_bytes(A + B)
    (tmp_path / "runner-alerts.jsonl").write_bytes(C)
    channel = Channel()

    written = _send(tmp_path, channel)

    assert channel.sent == []
    assert written == _sends(tmp_path) == [
        {"at": AT, "state": "seen_not_sent", "through": {"alerts.jsonl": 32, "runner-alerts.jsonl": 16}}]
    # The next run still sends none of them, and writes nothing.
    assert _send(tmp_path, channel) == []
    assert channel.sent == []
    assert len(_sends(tmp_path)) == 1


def test_an_alert_written_after_the_first_run_is_sent_once_with_what_its_line_says(tmp_path):
    (tmp_path / "alerts.jsonl").write_bytes(A)
    channel = Channel()
    _send(tmp_path, channel)
    _append(tmp_path / "alerts.jsonl", b'{"at":"2026-12-29T14:00:00Z","source":"engine","kind":"halt",'
                                       b'"message":"Trading is halted.","ticker":"ABC","session":"2026-12-29"}\n')
    _append(tmp_path / "runner-alerts.jsonl", C)

    written = _send(tmp_path, channel)

    assert channel.sent == [
        Alert(file="alerts.jsonl", offset=16, message="Trading is halted.", at="2026-12-29T14:00:00Z",
              source="engine", kind="halt", ticker="ABC", session="2026-12-29"),
        Alert(file="runner-alerts.jsonl", offset=0, message="c"),
    ]
    assert written == _sends(tmp_path)[1:] == [
        {"at": AT, "file": "alerts.jsonl", "offset": 16, "state": "sent"},
        {"at": AT, "file": "runner-alerts.jsonl", "offset": 0, "state": "sent"},
    ]
    # A sender started again reads its own file and sends nothing twice.
    again = Channel()
    assert _send(tmp_path, again) == []
    assert again.sent == []
    # Only the alert after the last one sent goes out. The halt line is 130 bytes and its newline: 16 + 131 = 147.
    _append(tmp_path / "alerts.jsonl", D)
    assert _send(tmp_path, again) == [{"at": AT, "file": "alerts.jsonl", "offset": 147, "state": "sent"}]
    assert [alert.message for alert in again.sent] == ["d"]


def test_a_failed_send_is_recorded_with_its_code_and_message_and_never_as_sent(tmp_path):
    channel = _started(tmp_path)
    channel.errors = {"a": SendFailed("service_refused", "The service refused this alert.")}
    (tmp_path / "alerts.jsonl").write_bytes(A + B)

    written = _send(tmp_path, channel)

    assert written == [
        {"at": AT, "file": "alerts.jsonl", "offset": 0, "state": "failed", "code": "service_refused",
         "message": "The service refused this alert."},
        {"at": AT, "file": "alerts.jsonl", "offset": 16, "state": "sent"},  # the alert after it still goes
    ]
    # It is not tried again, and no later line calls it sent.
    assert _send(tmp_path, channel) == []
    assert [alert.message for alert in channel.sent] == ["a", "b"]
    assert [line["state"] for line in _sends(tmp_path) if line.get("offset") == 0] == ["failed"]


def test_a_send_whose_outcome_is_not_known_is_recorded_as_unknown(tmp_path):
    channel = _started(tmp_path)
    channel.errors = {"a": SendUnknown("no_answer", "The service didn't answer."), "b": RuntimeError("boom")}
    (tmp_path / "runner-alerts.jsonl").write_bytes(A + B)

    assert _send(tmp_path, channel) == [
        {"at": AT, "file": "runner-alerts.jsonl", "offset": 0, "state": "unknown", "code": "no_answer",
         "message": "The service didn't answer."},
        {"at": AT, "file": "runner-alerts.jsonl", "offset": 16, "state": "unknown", "code": "outcome_unknown",
         "message": "It isn't known whether this alert was sent, because the send stopped before it answered."},
    ]
    assert _send(tmp_path, channel) == []
    assert "sent" not in [line["state"] for line in _sends(tmp_path)]


def test_without_a_way_to_send_an_alert_is_recorded_as_not_sent(tmp_path):
    _started(tmp_path)
    (tmp_path / "alerts.jsonl").write_bytes(A)

    assert send_new_alerts(tmp_path, now=lambda: NOW) == [
        {"at": AT, "file": "alerts.jsonl", "offset": 0, "state": "failed", "code": "no_channel",
         "message": "This alert wasn't sent, because no way to send alerts is set up yet."}]


def test_a_crash_between_the_send_and_its_record_sends_that_alert_again(tmp_path, monkeypatch):
    channel = _started(tmp_path)
    (tmp_path / "alerts.jsonl").write_bytes(A + B)

    def crash(path, line):
        raise OSError("the disk is gone")

    with monkeypatch.context() as patched:
        patched.setattr(alert_sender, "append_line", crash)
        with pytest.raises(OSError, match="the disk is gone"):
            _send(tmp_path, channel)
    assert [alert.message for alert in channel.sent] == ["a"]  # b waits: nothing is sent unrecorded after a

    assert [line["offset"] for line in _send(tmp_path, channel)] == [0, 16]
    assert [alert.message for alert in channel.sent] == ["a", "a", "b"]


def test_a_last_line_cut_short_is_not_an_alert_until_it_is_complete(tmp_path):
    channel = _started(tmp_path)
    (tmp_path / "alerts.jsonl").write_bytes(A + B[:9])

    assert _send(tmp_path, channel) == [{"at": AT, "file": "alerts.jsonl", "offset": 0, "state": "sent"}]
    assert [alert.message for alert in channel.sent] == ["a"]

    _append(tmp_path / "alerts.jsonl", B[9:])
    assert _send(tmp_path, channel) == [{"at": AT, "file": "alerts.jsonl", "offset": 16, "state": "sent"}]
    assert [alert.message for alert in channel.sent] == ["a", "b"]


def test_a_line_cut_short_at_the_first_run_is_sent_once_it_is_complete(tmp_path):
    (tmp_path / "alerts.jsonl").write_bytes(A + B[:9])
    channel = Channel()

    assert _send(tmp_path, channel) == [
        {"at": AT, "state": "seen_not_sent", "through": {"alerts.jsonl": 16, "runner-alerts.jsonl": 0}}]
    _append(tmp_path / "alerts.jsonl", B[9:])
    assert _send(tmp_path, channel) == [{"at": AT, "file": "alerts.jsonl", "offset": 16, "state": "sent"}]
    assert channel.sent == [Alert(file="alerts.jsonl", offset=16, message="b")]


def test_a_line_that_is_not_an_alert_is_passed_over_without_a_record(tmp_path):
    channel = _started(tmp_path)
    # 9 bytes of text that isn't JSON, 10 of an object with no message, 3 of a list: 10 + 11 + 4 = 25.
    (tmp_path / "alerts.jsonl").write_bytes(b'not json!\n{"kind":1}\n[1]\n' + A)

    assert _send(tmp_path, channel) == [{"at": AT, "file": "alerts.jsonl", "offset": 25, "state": "sent"}]
    assert channel.sent == [Alert(file="alerts.jsonl", offset=25, message="a")]


def test_a_first_record_cut_short_by_a_crash_is_a_first_run_again(tmp_path):
    (tmp_path / "alerts.jsonl").write_bytes(A + B)
    (tmp_path / "alert-sends.jsonl").write_bytes(b'{"at": "2026-12-29T13:00:00Z", "state": "seen_not_')
    channel = Channel()

    assert _send(tmp_path, channel) == [
        {"at": AT, "state": "seen_not_sent", "through": {"alerts.jsonl": 32, "runner-alerts.jsonl": 0}}]
    assert channel.sent == []
    assert (tmp_path / "alert-sends.jsonl").read_bytes() == (
        b'{"at": "2026-12-29T14:00:05Z", "state": "seen_not_sent", '
        b'"through": {"alerts.jsonl": 32, "runner-alerts.jsonl": 0}}\n')
