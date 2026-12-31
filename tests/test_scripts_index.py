"""`scripts/README.md` lists every script, and `scripts/status.sh` only reads."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"

# A stand-in for docker and gh: it records each call and answers the reads status.sh makes.
FAKE_TOOL = """#!/usr/bin/env bash
printf '%s %s\\n' "$(basename "$0")" "$1" >> "$TOOL_LOG"
case "$(basename "$0") $1" in
  "docker ps") printf 'sigmarail-data-dev-1\\tdata-dev\\tUp 2 hours\\tdev-abc1234\\n' ;;
  "docker exec") echo "populate 7 python -m sigmarail.populate --mode prod" ;;
  "gh pr") printf '#12 open https://example.invalid/pull/12\\n' ;;
esac
exit 0
"""


def _index_rows() -> dict[str, list[str]]:
    """The index table's rows by script name: | `name` | what | who | state |."""
    rows: dict[str, list[str]] = {}
    for line in (SCRIPTS / "README.md").read_text().splitlines():
        match = re.match(r"\|\s*`([^`]+)`\s*\|(.+)\|\s*$", line)
        if match:
            rows[match.group(1)] = [cell.strip() for cell in match.group(2).split("|")]
    return rows


def test_every_script_has_one_index_row_and_every_row_a_script():
    scripts = {path.name for path in SCRIPTS.iterdir() if path.is_file() and path.name != "README.md"}

    rows = _index_rows()

    assert set(rows) == scripts


def test_each_index_row_says_what_who_and_whether_it_is_live():
    for name, cells in _index_rows().items():
        assert len(cells) == 3 and all(cells), name
        assert cells[2].split()[0].rstrip(".,:;") in {"live", "paused"}, name


def test_status_reports_the_work_folder_containers_jobs_and_hold_and_changes_nothing(tmp_path: Path):
    work = tmp_path / "work"
    (work / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPTS / "status.sh", work / "scripts" / "status.sh")
    git = ["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t"]
    subprocess.run([*git, "init", "-q", "-b", "fix/7-thing"], cwd=work, check=True)
    subprocess.run([*git, "add", "."], cwd=work, check=True)
    subprocess.run([*git, "commit", "-qm", "script"], cwd=work, check=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("docker", "gh"):
        (bin_dir / tool).write_text(FAKE_TOOL)
        (bin_dir / tool).chmod(0o755)
    hold = tmp_path / "hold"
    hold.write_text("2026-01-01T00:00:00Z rebuild\n")
    log = tmp_path / "tool.log"
    log.write_text("")

    result = subprocess.run(
        ["bash", str(work / "scripts" / "status.sh")],
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "TOOL_LOG": str(log),
            "SIGMARAIL_DATA_UPDATER_HOLD": str(hold),
        },
    )

    assert result.returncode == 0, result.stderr
    assert "fix/7-thing" in result.stdout
    assert "#12 open" in result.stdout
    assert "sigmarail-data-dev-1" in result.stdout and "dev-abc1234" in result.stdout
    assert "python -m sigmarail.populate --mode prod" in result.stdout
    assert "2026-01-01T00:00:00Z rebuild" in result.stdout
    assert set(log.read_text().splitlines()) <= {"docker ps", "docker exec", "gh pr"}


def test_status_lists_a_job_running_in_the_rebuild_container(tmp_path: Path):
    work = tmp_path / "work"
    (work / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPTS / "status.sh", work / "scripts" / "status.sh")
    subprocess.run(["git", "init", "-q", "-b", "staging"], cwd=work, check=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    # Only the rebuild service has a container, and only that container has a job.
    (bin_dir / "docker").write_text("""#!/usr/bin/env bash
case "$1" in
  ps) [[ "$*" == *service=data-rebuild* ]] && echo rebuild-1 ;;
  exec) [[ "$2" == rebuild-1 ]] && echo "${@: -1} 9 python -m sigmarail.populate --mode prod --metrics" ;;
esac
exit 0
""")
    (bin_dir / "docker").chmod(0o755)

    result = subprocess.run(
        ["bash", str(work / "scripts" / "status.sh")], capture_output=True, text=True,
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path),
             "SIGMARAIL_DATA_UPDATER_HOLD": str(tmp_path / "no-hold")},
    )

    lines = result.stdout.splitlines()
    start = lines.index("Running data jobs (service, pid, command)")
    assert lines[start + 1:start + 3] == [
        "  data-rebuild 9 python -m sigmarail.populate --mode prod --metrics",
        "Updater hold",
    ]
