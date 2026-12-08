"""deploy-on-merge prunes the Docker build cache when due and idle, after its deploys (#657).

Synthetic: docker, gh and docker-slot.sh are stubs that log their calls. Nothing is pruned and
neither the live deploy lock nor the live Docker slot is touched.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "scripts" / "deploy-on-merge.sh").read_text(encoding="utf-8")
FUNCTIONS = (
    "say",
    "note",
    "log_issue",
    "take_slot",
    "give_slot",
    "prune_wait",
    "prune_blocker",
    "reclaimed",
    "prune_build_cache",
)


def _function(name: str) -> str:
    one_line = re.search(rf"^{name}\(\) {{ .*}}\n", SCRIPT, re.MULTILINE)
    if one_line:
        return one_line.group(0)
    match = re.search(rf"^{name}\(\) {{\n.*?^}}\n", SCRIPT, re.DOTALL | re.MULTILINE)
    assert match, name
    return match.group(0)


def _setting(name: str) -> str:
    match = re.search(rf"^{name}=.*\n", SCRIPT, re.MULTILINE)
    assert match, name
    return match.group(0)


DOCKER = """#!/bin/sh
echo "docker $*" >> "$CALLS"
case "$1 $2" in
  "ps --filter")
    [ "${PS_RC:-0}" = 0 ] || exit "$PS_RC"
    case "$3" in
      label=org.sigmarail.purpose=test) [ -n "$TEST_CONTAINERS" ] && printf '%s\\n' "$TEST_CONTAINERS" ;;
      name=lean_cli_) [ -n "$LEAN_CONTAINERS" ] && printf '%s\\n' "$LEAN_CONTAINERS" ;;
    esac
    exit 0 ;;
  "builder prune")
    printf 'ID\\tRECLAIMABLE\\tSIZE\\tLAST ACCESSED\\nabc\\ttrue\\t1GB\\t2 days ago\\nTotal:\\t12.5GB\\n'
    exit "${BUILDER_RC:-0}" ;;
  "image prune")
    printf 'Deleted Images:\\ndeleted: sha256:1\\n\\nTotal reclaimed space: 1.2GB\\n'
    exit "${IMAGE_RC:-0}" ;;
esac
exit 0
"""

SLOT = """#!/bin/sh
echo "slot $*" >> "$CALLS"
case "$1" in
  acquire) exit "${ACQUIRE_RC:-0}" ;;
  status) printf '%s\\n' "${SLOT_STATUS:-free}" ;;
esac
exit 0
"""

GH = """#!/bin/sh
echo "gh $*" >> "$CALLS"
"""


@dataclass
class Run:
    stdout: str
    calls: list[str]
    stamp: Path

    def ran(self, command: str) -> bool:
        return any(call.startswith(command) for call in self.calls)


def _prune(
    tmp_path: Path,
    *,
    last_prune: int | None = None,
    acquire_rc: int = 0,
    slot_status: str = "free",
    test_containers: str = "",
    lean_containers: str = "",
    ps_rc: int = 0,
    builder_rc: int = 0,
    image_rc: int = 0,
    dry_run: int = 0,
    cap: str | None = None,
) -> Run:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("docker", DOCKER), ("gh", GH), ("docker-slot.sh", SLOT)):
        path = bin_dir / name
        path.write_text(body)
        path.chmod(0o755)
    calls = tmp_path / "calls.log"
    stamp = tmp_path / "pruned"
    if last_prune is not None:
        stamp.write_text(f"{last_prune}\n")
    settings = "".join(_setting(name) for name in ("PRUNE_STAMP", "PRUNE_INTERVAL", "BUILD_CACHE_CAP"))
    program = (
        f'SLOT="{bin_dir}/docker-slot.sh"\nDRY_RUN={dry_run}\nVERBOSE={dry_run}\n'
        'OPERATOR_ISSUE=121\nGH_REPO=example/repo\nSLOT_OWNER=""\n'
        f"{settings}"
        f'PRUNE_STAMP="{stamp}"\n'
        + "".join(_function(name) for name in FUNCTIONS)
        + "prune_build_cache\n"
    )
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "CALLS": str(calls),
        "ACQUIRE_RC": str(acquire_rc),
        "SLOT_STATUS": slot_status,
        "TEST_CONTAINERS": test_containers,
        "LEAN_CONTAINERS": lean_containers,
        "PS_RC": str(ps_rc),
        "BUILDER_RC": str(builder_rc),
        "IMAGE_RC": str(image_rc),
    }
    if cap is not None:
        env["SIGMARAIL_BUILD_CACHE_CAP"] = cap
    result = subprocess.run(
        ["/bin/bash", "-c", "set -uo pipefail\n" + program], capture_output=True, text=True, env=env, check=False
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    return Run(result.stdout, calls.read_text().splitlines() if calls.exists() else [], stamp)


HOURS = 3600


def test_a_due_idle_run_prunes_the_cache_to_the_cap_and_dangling_images(tmp_path: Path) -> None:
    before = int(time.time())
    run = _prune(tmp_path)
    assert run.calls == [
        "slot acquire deploy-prune 0 7200",
        "docker ps --filter label=org.sigmarail.purpose=test --format {{.Names}}",
        "docker ps --filter name=lean_cli_ --format {{.Names}}",
        "docker builder prune -f --max-used-space 60GB",
        "docker image prune -f",
        "slot release deploy-prune",
    ]
    lines = run.stdout.splitlines()
    assert len(lines) == 1, "one line in the operator log"
    assert "build cache reclaimed 12.5GB (cap 60GB)" in lines[0]
    assert "dangling images reclaimed 1.2GB" in lines[0]
    assert not run.ran("gh"), "nothing goes on the Operator issue when the prune succeeds"
    assert before <= int(run.stamp.read_text()) <= int(time.time())


def test_the_cap_can_be_set_from_the_environment(tmp_path: Path) -> None:
    run = _prune(tmp_path, cap="40GB")
    assert "docker builder prune -f --max-used-space 40GB" in run.calls
    assert "(cap 40GB)" in run.stdout


def test_a_prune_due_after_six_hours_runs(tmp_path: Path) -> None:
    run = _prune(tmp_path, last_prune=int(time.time()) - 6 * HOURS - 5)
    assert run.ran("docker builder prune")


def test_a_prune_under_six_hours_old_runs_nothing(tmp_path: Path) -> None:
    last = int(time.time()) - 6 * HOURS + 120
    run = _prune(tmp_path, last_prune=last)
    assert run.calls == []
    assert run.stdout == ""
    assert run.stamp.read_text().strip() == str(last)


@pytest.mark.parametrize("stamp", ["garbage", str(int(time.time()) + 10 * HOURS)])
def test_an_unreadable_or_future_stamp_counts_as_due(tmp_path: Path, stamp: str) -> None:
    (tmp_path / "pruned").write_text(stamp)
    run = _prune(tmp_path)
    assert run.ran("docker builder prune")


def test_a_held_slot_skips_the_prune_and_retries_next_run(tmp_path: Path) -> None:
    run = _prune(tmp_path, acquire_rc=3)
    assert run.calls == ["slot acquire deploy-prune 0 7200"]
    assert not run.stamp.exists(), "not stamped, so the next run tries again"
    assert run.stdout == "", "a skip is not logged every two minutes"


@pytest.mark.parametrize(
    ("containers", "kind"),
    [
        ({"test_containers": "sigmarail-test-clickhouse-123-clickhouse-1"}, "test"),
        ({"lean_containers": "lean_cli_abc123"}, "lean"),
    ],
)
def test_a_running_test_or_lean_container_skips_the_prune(tmp_path: Path, containers: dict, kind: str) -> None:
    run = _prune(tmp_path, **containers)
    assert not run.ran("docker builder prune")
    assert not run.ran("docker image prune")
    assert run.calls[-1] == "slot release deploy-prune", f"the slot is given back after a {kind} skip"
    assert not run.stamp.exists()


def test_only_names_starting_lean_cli_count_as_lean_containers(tmp_path: Path) -> None:
    # Docker's name filter matches anywhere in the name.
    run = _prune(tmp_path, lean_containers="sigmarail-not_lean_cli_x")
    assert run.ran("docker builder prune")


def test_containers_that_cant_be_listed_skip_the_prune(tmp_path: Path) -> None:
    run = _prune(tmp_path, ps_rc=1)
    assert not run.ran("docker builder prune")
    assert run.calls[-1] == "slot release deploy-prune"


def test_a_failed_prune_is_reported_once_and_retried_after_the_interval(tmp_path: Path) -> None:
    run = _prune(tmp_path, builder_rc=1)
    assert not run.ran("docker image prune")
    reports = [call for call in run.calls if call.startswith("gh issue comment 121")]
    assert len(reports) == 1 and "Build-cache prune failed (exit 1)" in reports[0]
    assert run.calls.index("slot release deploy-prune") < run.calls.index(reports[0])
    assert run.stamp.exists(), "stamped, so a failing prune is not reported every two minutes"


def test_a_failed_image_prune_is_reported(tmp_path: Path) -> None:
    run = _prune(tmp_path, image_rc=1)
    reports = [call for call in run.calls if call.startswith("gh issue comment 121")]
    assert len(reports) == 1 and "Dangling-image prune failed (exit 1)" in reports[0]
    assert "build cache reclaimed 12.5GB" in run.stdout


def test_a_dry_run_prints_what_it_would_do_and_runs_nothing(tmp_path: Path) -> None:
    run = _prune(tmp_path, dry_run=1)
    assert "would run docker builder prune -f --max-used-space 60GB; docker image prune -f" in run.stdout
    assert not run.ran("slot acquire")
    assert not run.ran("docker builder") and not run.ran("docker image")
    assert not run.stamp.exists()


def test_a_dry_run_says_why_it_would_skip(tmp_path: Path) -> None:
    (tmp_path / "held").mkdir()
    (tmp_path / "lean").mkdir()
    held = _prune(tmp_path / "held", dry_run=1, slot_status="held: 1|test|ci-1|1765127400|-|1765129200|end")
    assert "would skip, the Docker slot is held" in held.stdout
    lean = _prune(tmp_path / "lean", dry_run=1, lean_containers="lean_cli_1")
    assert "would skip, a LEAN container is running" in lean.stdout
    for run in (held, lean):
        assert not any(call.startswith(("slot acquire", "docker builder", "docker image")) for call in run.calls)


def test_prunes_never_take_all_images_containers_or_volumes() -> None:
    body = _function("prune_build_cache")
    assert "docker builder prune -f --max-used-space" in body
    assert "docker image prune -f" in body
    for forbidden in (" -a", "--all", "container prune", "volume prune", "system prune"):
        assert forbidden not in body, forbidden


def test_the_defaults_are_six_hours_and_sixty_gigabytes_next_to_the_lock() -> None:
    assert _setting("PRUNE_INTERVAL").strip() == "PRUNE_INTERVAL=21600"
    assert _setting("BUILD_CACHE_CAP").strip() == 'BUILD_CACHE_CAP="${SIGMARAIL_BUILD_CACHE_CAP:-60GB}"'
    stamp = _setting("PRUNE_STAMP").strip().split("=", 1)[1].strip('"')
    lock = _setting("LOCK_DIR").strip().split("=", 1)[1].strip('"')
    assert os.path.dirname(stamp) == os.path.dirname(lock) == "/tmp"


def test_the_prune_runs_once_after_every_deploy_and_while_the_lock_is_held() -> None:
    calls = [m.start() for m in re.finditer(r"^prune_build_cache$", SCRIPT, re.MULTILINE)]
    assert len(calls) == 1, "called once, at the top level of the script"
    call = calls[0]
    lock = SCRIPT.index('if ! mkdir "$LOCK_DIR"')
    trap = SCRIPT.index("trap 'give_slot; rm -rf \"$LOCK_DIR\"")
    loop = SCRIPT.index("for svc in $SERVICES; do")
    loop_end = SCRIPT.index("\ndone\n", loop)
    deploy_log = SCRIPT.index('log_issue "Deployed $NEW')
    first_exit = SCRIPT.index('[ "$failed" = 1 ] && exit 1')
    assert lock < trap < loop < loop_end < deploy_log < call < first_exit
    # Nothing after the loop rebuilds or recreates a service.
    after = SCRIPT[loop_end:]
    for build in ("compose_build", "compose_up", "data-updater.sh up"):
        assert build not in after, build
    # The run's own slot is given back first, so it never blocks its own prune.
    assert SCRIPT.rindex("\ngive_slot\n", 0, call) > deploy_log
