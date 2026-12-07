"""A splice that stops part-way is held, never re-applied, and finished exactly once (#394)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

import sigmarail.repair_price_splice as repair_mod
from sigmarail.splice_price_history import (
    HOLD_DIR,
    SpliceHeldError,
    SpliceStepError,
    held_splices,
    month_windows,
    splice_downloaded_price_csvs,
)

CSV = "ticker,date,open,high,low,close,volume,closeadj,closeunadj,lastupdated\n" \
      "LAB,2021-12-06,700,700,700,700,10,700,20,2026-12-04\nLAB,2021-12-07,701,701,701,701,10,701,20.03,2026-12-04\n"
ALL = month_windows(date(1998, 1, 2), date(2021, 12, 6))


class _Client:
    """Stored LAB is on the old basis (close 20) at the overlap date until the window is loaded."""

    def __init__(self, fail_at=None):
        self.fail_at, self.commands, self.stored_close = fail_at, [], 20.0

    def query(self, sql, parameters=None):
        if "min(date)" in sql:
            return SimpleNamespace(result_rows=[(date(1998, 1, 2),)])
        assert "(ticker, date) IN" in sql
        return SimpleNamespace(result_rows=[("LAB", date(2021, 12, 6), self.stored_close, self.stored_close)])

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


def test_a_rerun_after_a_partial_splice_does_not_scale_again_and_resume_finishes_once(tmp_path, monkeypatch):
    client = _Client(fail_at=2)
    night1 = tmp_path / "SHARADAR_SEP_2026-12-04.csv"
    night1.write_text(CSV, encoding="utf-8")

    with pytest.raises(SpliceStepError, match="stopped after 2 of"):
        splice_downloaded_price_csvs(client, tmp_path, tables=["sep"])
    assert _windows(client.commands) == ALL[:2]
    assert not night1.exists(), "the download leaves the nightly's glob"
    (marker,) = held_splices(tmp_path / HOLD_DIR)
    assert (tmp_path / HOLD_DIR / night1.name).exists()

    # The next unattended nightly brings the same restatement again: refused, nothing written.
    night2 = tmp_path / "SHARADAR_SEP_2026-12-07.csv"
    night2.write_text(CSV, encoding="utf-8")
    with pytest.raises(SpliceStepError) as err:
        splice_downloaded_price_csvs(client, tmp_path, tables=["sep"])
    assert isinstance(err.value.__cause__, SpliceHeldError)
    assert "--resume-held --apply" in str(err.value)
    assert len(client.commands) == 2, "no window is scaled a second time"

    # The Operator finishes it: only the unwritten windows, then the held download loads.
    loaded = []

    def load(path, data_dir, table):
        loaded.append((path.name, table))
        client.stored_close = 700.0  # the window's overlap row is now on the new basis
        return True

    monkeypatch.setattr(repair_mod, "_load", load)
    loader = SimpleNamespace(client=client, data_dir=tmp_path)
    assert "2 of" in repair_mod.resume_held(loader, apply=False)[0]
    assert len(client.commands) == 2, "listing writes nothing"
    repair_mod.resume_held(loader, apply=True)
    assert _windows(client.commands) == ALL, "every window written exactly once"
    assert loaded == [(night1.name, "sep")]
    assert held_splices(tmp_path / HOLD_DIR) == []

    # With the hold cleared the next nightly splices again, and finds nothing left to scale.
    assert splice_downloaded_price_csvs(client, tmp_path, tables=["sep"]) == {"sep": 0}
    assert len(client.commands) == len(ALL)


def test_a_failure_before_any_window_is_written_is_not_held(tmp_path):
    client = _Client(fail_at=0)
    csv = tmp_path / "SHARADAR_SEP_2026-12-04.csv"
    csv.write_text(CSV, encoding="utf-8")
    with pytest.raises(SpliceStepError, match="MEMORY_LIMIT_EXCEEDED"):
        splice_downloaded_price_csvs(client, tmp_path, tables=["sep"])
    assert csv.exists() and held_splices(tmp_path / HOLD_DIR) == []
    assert splice_downloaded_price_csvs(client, tmp_path, tables=["sep"]) == {"sep": 1}, "a rerun is safe"
    assert _windows(client.commands) == ALL


def test_a_failed_resume_load_keeps_the_hold_and_retries_without_writing_again(tmp_path, monkeypatch):
    client = _Client(fail_at=1)
    (tmp_path / "SHARADAR_SEP_2026-12-04.csv").write_text(CSV, encoding="utf-8")
    with pytest.raises(SpliceStepError):
        splice_downloaded_price_csvs(client, tmp_path, tables=["sep"])
    loader = SimpleNamespace(client=client, data_dir=tmp_path)
    monkeypatch.setattr(repair_mod, "_load", lambda *a: False)
    with pytest.raises(RuntimeError, match="did not load"):
        repair_mod.resume_held(loader, apply=True)
    assert _windows(client.commands) == ALL
    monkeypatch.setattr(repair_mod, "_load", lambda *a: True)
    repair_mod.resume_held(loader, apply=True)
    assert _windows(client.commands) == ALL, "the retry only loads"
    assert held_splices(tmp_path / HOLD_DIR) == []
