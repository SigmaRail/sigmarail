"""The real-LEAN tests start from the committed market hours and symbol files and download nothing (#1568).

These run without LEAN: a small Python program stands in for the LEAN CLI.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tests.support.lean_v3 import lean_workspace, run_lean

ROOT = Path(__file__).resolve().parents[1]
FILES = ("market-hours/market-hours-database.json", "symbol-properties/symbol-properties-database.csv")

#: Records what a LEAN CLI would find in its home folder, and leaves a session artifact.
STAND_IN = f"""
import json, os, pathlib, sys
sys.path.insert(0, {str(ROOT / "src")!r})
from sigmarail_lab.v3.session_record_file import write_record
settings = pathlib.Path("~/.lean").expanduser()
output = pathlib.Path(sys.argv[2])
output.mkdir(parents=True)
with open(output / "sigmarail-v3-sessions.json", "wb") as file:
    write_record(file, {{
        "home": os.environ["HOME"], "docker": os.environ["DOCKER_CONFIG"],
        "config": json.loads((settings / "config").read_text()),
        "checked": sorted(json.loads((settings / "cache").read_text())),
    }})
"""


@pytest.fixture
def developer_home(tmp_path, monkeypatch) -> Path:
    home = tmp_path / "developer"
    (home / ".lean").mkdir(parents=True)
    (home / ".lean" / "config").write_text('{"default-language": "python"}')
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("DOCKER_CONFIG", raising=False)
    return home


def _run(tmp_path: Path, program: str):
    workspace = lean_workspace(tmp_path, "job-1")
    return run_lean([sys.executable, "-c", program, "--output", "backtests/job-1"], workspace, tmp_path)


def test_a_new_workspace_holds_the_committed_files(tmp_path):
    workspace = lean_workspace(tmp_path, "job-1")
    data = workspace / "data"
    assert {str(p.relative_to(data)): p.read_bytes() for p in data.rglob("*") if p.is_file()} == {
        name: (ROOT / "deploy/lean/data" / name).read_bytes() for name in FILES}
    assert json.loads((workspace / "lean.json").read_text()) == {
        "organization-id": "00000000000000000000000000000000", "data-folder": "data", "id": "job-1"}


def test_lean_runs_with_its_downloads_off_in_a_home_of_its_own(tmp_path, developer_home):
    assert _run(tmp_path, STAND_IN).artifact == {
        "home": str(tmp_path / "home"),
        "docker": str(developer_home / ".docker"),
        "config": {"database-update-frequency": "_"},
        "checked": ["last-update-check-announcements", "last-update-check-cli"],
    }
    assert {str(p.relative_to(developer_home)): p.read_text() for p in developer_home.rglob("*") if p.is_file()} == {
        ".lean/config": '{"default-language": "python"}'}


def test_a_docker_config_already_set_is_kept(tmp_path, developer_home, monkeypatch):
    monkeypatch.setenv("DOCKER_CONFIG", "/etc/docker-login")
    assert _run(tmp_path, STAND_IN).artifact["docker"] == "/etc/docker-login"


@pytest.mark.parametrize(("download", "message"), [
    # A failed download: the CLI prints the address and carries on.
    ("print('503 for https://raw.githubusercontent.com/QuantConnect/Lean/master/Data/x')", "raw.githubusercontent.com"),
    # One that worked prints nothing; the CLI wrote its time into the config file first.
    ("pathlib.Path('lean.json').write_text('{\"file-database-last-update\": \"12/27/2026 10:00:00\"}')",
     r"downloaded its market hours and symbol files: \['lean.json'\]"),
])
def test_a_download_fails_the_run(tmp_path, developer_home, download, message):
    with pytest.raises(AssertionError, match=message):
        _run(tmp_path, STAND_IN + download)
