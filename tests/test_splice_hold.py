"""A heal that stops part-way is held, never re-applied, and finished exactly once (#394)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from sigmarail.heal_price_breaks import resume_held
from sigmarail.splice_price_history import (
    HOLD_DIR,
    SpliceError,
    SpliceFactor,
    SpliceHeldError,
    apply_factors_with_hold,
    held_splices,
    month_windows,
)

FACTORS = [SpliceFactor("LAB", "2021-12-20", px_factor=35.0, tr_factor=35.0)]
ALL = month_windows(date(1998, 1, 2), date(2021, 12, 19))


class _Client:
    def __init__(self, fail_at=None):
        self.fail_at, self.commands = fail_at, []

    def query(self, sql, parameters=None):
        assert "min(date)" in sql
        return SimpleNamespace(result_rows=[(date(1998, 1, 2),)])

    def command(self, sql):
        if self.fail_at is not None and len(self.commands) == self.fail_at:
            self.fail_at = None
            raise RuntimeError("Code: 241. MEMORY_LIMIT_EXCEEDED")
        self.commands.append(sql)


def _windows(commands):
    out = []
    for sql in commands:
        start = sql.split("p.date >= toDate('")[1][:10]
        end = sql.split("p.date < toDate('")[1][:10]
        out.append((date.fromisoformat(start), date.fromisoformat(end)))
    return out


def test_a_partial_heal_is_held_refused_again_and_resumed_exactly_once(tmp_path):
    client, hold = _Client(fail_at=2), tmp_path / HOLD_DIR
    with pytest.raises(SpliceError, match="stopped after 2 of"):
        apply_factors_with_hold(client, "sep", FACTORS, hold_dir=hold)
    assert _windows(client.commands) == ALL[:2]
    (marker,) = held_splices(hold)

    # The next load's heal is refused while the marker is held: nothing is scaled twice.
    with pytest.raises(SpliceHeldError, match="--resume-held --apply"):
        apply_factors_with_hold(client, "sep", FACTORS, hold_dir=hold)
    assert len(client.commands) == 2

    assert "2 of" in resume_held(client, hold, apply=False)[0]
    assert len(client.commands) == 2, "listing writes nothing"
    resume_held(client, hold, apply=True)
    assert _windows(client.commands) == ALL, "every window written exactly once"
    assert held_splices(hold) == []


def test_a_failure_before_any_window_is_written_is_not_held(tmp_path):
    client, hold = _Client(fail_at=0), tmp_path / HOLD_DIR
    with pytest.raises(SpliceError, match="MEMORY_LIMIT_EXCEEDED"):
        apply_factors_with_hold(client, "sep", FACTORS, hold_dir=hold)
    assert held_splices(hold) == []
    assert apply_factors_with_hold(client, "sep", FACTORS, hold_dir=hold) == len(ALL), "a rerun is safe"
    assert _windows(client.commands) == ALL


def test_a_failed_resume_keeps_the_hold_and_retries_only_the_unwritten_windows(tmp_path):
    client, hold = _Client(fail_at=1), tmp_path / HOLD_DIR
    with pytest.raises(SpliceError):
        apply_factors_with_hold(client, "sep", FACTORS, hold_dir=hold)
    client.fail_at = 3
    with pytest.raises(SpliceError):
        resume_held(client, hold, apply=True)
    assert len(held_splices(hold)) == 1, "the marker stays until every window is written"
    assert _windows(client.commands) == ALL[:3]
    resume_held(client, hold, apply=True)
    assert _windows(client.commands) == ALL, "the retry writes only the windows not yet written"
    assert held_splices(hold) == []
