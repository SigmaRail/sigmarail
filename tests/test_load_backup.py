"""The CSV backup never replaces an existing zip (#915).

A refill on 2026-12-10 whose downloads failed ran ``--backup`` and overwrote that morning's
``SHARADAR_20261210.zip`` with an empty one. A backup now never writes over a zip that exists,
and writes no zip at all when there are no rows to keep.
"""

from __future__ import annotations

import zipfile
from datetime import datetime

import pytest

from sigmarail import load
from sigmarail.load import DataLoader


class _FixedNow(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 10, 21, 30, 5)


@pytest.fixture
def loader(tmp_path, monkeypatch):
    monkeypatch.setattr(load, "datetime", _FixedNow)
    instance = DataLoader.__new__(DataLoader)  # no ClickHouse client: the backup only touches files
    instance.data_dir = tmp_path
    (tmp_path / "backup").mkdir()
    return instance


def _morning_zip(tmp_path):
    path = tmp_path / "backup" / "SHARADAR_20261210.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("SHARADAR_SEP_2026-12-09.csv", "ticker,date,close\nAAPL,2026-12-09,1.0\nMSFT,2026-12-09,2.0\n")
    return path, path.read_bytes()


def test_a_backup_of_failed_downloads_leaves_the_existing_zip_alone(loader, tmp_path):
    existing, before = _morning_zip(tmp_path)
    # A failed download leaves header-only (or zero-byte) CSVs behind.
    (tmp_path / "SHARADAR_SEP_2026-12-10.csv").write_text("ticker,date,close\n", encoding="utf-8")
    (tmp_path / "SHARADAR_SFP_2026-12-10.csv").write_text("", encoding="utf-8")

    assert loader.backup_csv_files() is True

    assert existing.read_bytes() == before
    assert sorted(p.name for p in (tmp_path / "backup").iterdir()) == ["SHARADAR_20261210.zip"]


def test_a_second_backup_on_the_same_day_is_written_beside_the_first(loader, tmp_path):
    existing, before = _morning_zip(tmp_path)
    (tmp_path / "SHARADAR_SEP_2026-12-10.csv").write_text(
        "ticker,date,close\nAAPL,2026-12-10,3.0\n", encoding="utf-8")

    assert loader.backup_csv_files() is True

    assert existing.read_bytes() == before
    second = tmp_path / "backup" / "SHARADAR_20261210_213005.zip"
    with zipfile.ZipFile(second) as zf:
        assert zf.namelist() == ["SHARADAR_SEP_2026-12-10.csv"]
        assert "AAPL,2026-12-10,3.0" in zf.read("SHARADAR_SEP_2026-12-10.csv").decode()
    assert not (tmp_path / "SHARADAR_SEP_2026-12-10.csv").exists()
    assert not any(p.is_dir() for p in (tmp_path / "backup").iterdir())


def test_the_first_backup_of_the_day_keeps_the_dated_name(loader, tmp_path):
    (tmp_path / "SHARADAR_SEP_2026-12-10.csv").write_text(
        "ticker,date,close\nAAPL,2026-12-10,3.0\n", encoding="utf-8")

    assert loader.backup_csv_files() is True

    with zipfile.ZipFile(tmp_path / "backup" / "SHARADAR_20261210.zip") as zf:
        assert zf.namelist() == ["SHARADAR_SEP_2026-12-10.csv"]
