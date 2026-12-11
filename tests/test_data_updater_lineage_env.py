"""The data updater populates by recorded lineage (ADR 0068, #413 step 5)."""

from __future__ import annotations

from pathlib import Path

import yaml

from sigmarail.populate import DataPopulator

ROOT = Path(__file__).resolve().parents[1]


def test_data_updater_turns_on_the_lineage_populate():
    service = yaml.safe_load((ROOT / "deploy" / "compose.primary.yml").read_text())["services"]["data-updater"]
    assert service["environment"]["SIGMARAIL_POPULATE_LINEAGE"] == "${SIGMARAIL_POPULATE_LINEAGE:-1}"


def test_only_the_populate_reads_the_lineage_switch():
    readers = sorted(
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "src").rglob("*.py")
        if "SIGMARAIL_POPULATE_LINEAGE" in path.read_text()
    )
    assert readers == ["src/sigmarail/populate.py"]
    assert "SIGMARAIL_POPULATE_LINEAGE" not in (ROOT / "scripts" / "daily-update.sh").read_text()


def test_the_switch_turns_the_driver_on_unless_a_run_says_otherwise(monkeypatch):
    monkeypatch.setenv("SIGMARAIL_POPULATE_LINEAGE", "1")
    assert DataPopulator._lineage_enabled(None) is True
    assert DataPopulator._lineage_enabled(False) is False
    monkeypatch.setenv("SIGMARAIL_POPULATE_LINEAGE", "0")
    assert DataPopulator._lineage_enabled(None) is False
