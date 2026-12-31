"""LEAN's market hours and symbol files come with the backtest worker, not from a download (#1541)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = {
    "symbol-properties/symbol-properties-database.csv":
        "44dc6576f3e888fed52187a10484af2dafe630d0f11f50f01ea6aa40861a8c9e",
    "market-hours/market-hours-database.json":
        "4a3ae2ce060a3e80baa29adc6675266732b522438ae185ae0a925073aba56ad1",
}


def _start_worker(tmp_path: Path) -> tuple[Path, Path]:
    """Run the real entrypoint with the image's folder in ``tmp_path`` and ``python`` stubbed out.

    Returns the LEAN workspace and the home folder.
    """
    image, workspace, home, bin_folder = (tmp_path / name for name in ("image", "workspace", "home", "bin"))
    for relative in FILES:
        source = image / "data" / relative
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(f"committed {relative}")
    (image / "lean.json").write_text('{"data-folder": "data"}')
    home.mkdir(exist_ok=True)
    bin_folder.mkdir(exist_ok=True)
    python = bin_folder / "python"
    python.write_text("#!/bin/sh\nexit 0\n")
    python.chmod(0o755)
    script = (ROOT / "packages/backtest-worker/entrypoint.sh").read_text()
    assert "/app/lean-workspace/" in script
    entrypoint = tmp_path / "entrypoint.sh"
    entrypoint.write_text(script.replace("/app/lean-workspace/", f"{image}/"))
    subprocess.run(["sh", str(entrypoint)], check=True, env={
        "PATH": f"{bin_folder}{os.pathsep}{os.environ['PATH']}", "HOME": str(home), "TMPDIR": str(tmp_path / "tmp"),
        "SIGMARAIL_CLICKHOUSE_USER": "u", "SIGMARAIL_CLICKHOUSE_PASSWORD": "",
        "SIGMARAIL_LEAN_WORKSPACE_ROOT": str(workspace),
    })
    return workspace, home


def test_starting_the_worker_fills_a_new_workspace(tmp_path):
    workspace, _ = _start_worker(tmp_path)
    found = {str(p.relative_to(workspace / "data")): p.read_text() for p in (workspace / "data").rglob("*") if p.is_file()}
    assert found == {relative: f"committed {relative}" for relative in FILES}


def test_starting_the_worker_replaces_the_files_there_and_leaves_other_data(tmp_path):
    data = tmp_path / "workspace" / "data"
    for relative in (*FILES, "equity/keep.csv"):
        (data / relative).parent.mkdir(parents=True, exist_ok=True)
        (data / relative).write_text("downloaded by an earlier run, and longer than the committed file")

    _start_worker(tmp_path)

    assert {relative: (data / relative).read_text() for relative in FILES} == {
        relative: f"committed {relative}" for relative in FILES}
    assert (data / "equity/keep.csv").read_text() == "downloaded by an earlier run, and longer than the committed file"


def test_starting_the_worker_switches_off_the_lean_cli_download(tmp_path):
    """LEAN CLI 1.0.229 reads ``~/.lean/config`` and skips its download for a value that is not a time."""
    _, home = _start_worker(tmp_path)
    assert json.loads((home / ".lean" / "config").read_text()) == {"database-update-frequency": "_"}


def test_the_image_holds_the_committed_files_where_the_entrypoint_reads_them():
    dockerfile = (ROOT / "packages/backtest-worker/Dockerfile").read_text()
    assert "\nCOPY deploy/lean/data/ /app/lean-workspace/data/\n" in dockerfile
    # The setting's behaviour was read in this version of the CLI.
    assert "lean==1.0.229" in dockerfile


def test_the_committed_files_match_the_checksums_in_their_note():
    data = ROOT / "deploy/lean/data"
    assert {relative: hashlib.sha256((data / relative).read_bytes()).hexdigest() for relative in FILES} == FILES
    note = (data / "README.md").read_text()
    assert re.findall(r"\b[0-9a-f]{64}\b", note) == list(FILES.values())
