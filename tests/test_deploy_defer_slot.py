"""deploy-on-merge defers the backtest-worker before building while anyone holds the slot (#503)."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "scripts" / "deploy-on-merge.sh").read_text(encoding="utf-8")


def _function(name: str) -> str:
    match = re.search(rf"^{name}\(\) {{\n.*?^}}\n", SCRIPT, re.S | re.M)
    assert match, name
    return match.group(0)


def _busy_reason(tmp_path: Path, acquire_rc: int, status: str, dry_run: int = 0) -> tuple[str, list[str]]:
    """Run busy_reason against a stub docker-slot.sh; no Docker is touched.

    The stub's acquire exits with acquire_rc (0 free, or a stale holder it cleared; 3 a real
    holder), status prints the given line, and every call is logged.
    """
    log = tmp_path / "calls.log"
    slot = tmp_path / "docker-slot.sh"
    slot.write_text(
        "#!/bin/sh\n"
        f'echo "$*" >> "{log}"\n'
        'case "$1" in\n'
        f"  acquire) exit {acquire_rc} ;;\n"
        f"  status) printf '%s\\n' '{status}' ;;\n"
        "esac\n"
    )
    slot.chmod(0o755)
    program = f'SLOT="{slot}"\nDRY_RUN={dry_run}\n{_function("busy_reason")}busy_reason backtest-worker\n'
    # The deploy script reads only the reason it prints, never the exit status.
    result = subprocess.run(["/bin/bash", "-c", program], capture_output=True, text=True, check=False)
    calls = log.read_text().splitlines() if log.exists() else []
    return result.stdout.strip(), calls


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        ("held: 1|test|ci-123-lean-smoke|1765127400|-|1765129200|end", "a test run holds the Docker slot"),
        ("held: 2|live|worker|1765127400|lean_cli_1||end", "a live backtest holds the Docker slot"),
        ("held: 3||someone|1765127400|||end", "the Docker slot is held"),
    ],
)
def test_a_held_slot_defers_the_worker_whoever_holds_it(tmp_path: Path, status: str, reason: str) -> None:
    got, calls = _busy_reason(tmp_path, 3, status)
    assert got == reason
    assert not any(call.startswith("release") for call in calls), "the probe took nothing to give back"


def test_a_free_or_stale_slot_is_given_straight_back_and_defers_nothing(tmp_path: Path) -> None:
    # acquire clears a stale holder itself, so a crashed run's slot never defers forever.
    got, calls = _busy_reason(tmp_path, 0, "free")
    assert got == ""
    assert calls == ["acquire deploy-probe 0 60", "release deploy-probe"]


def test_a_slot_error_leaves_the_decision_to_take_slot(tmp_path: Path) -> None:
    got, calls = _busy_reason(tmp_path, 2, "free")
    assert got == ""
    assert not any(call.startswith("release") for call in calls)


def test_a_dry_run_only_reads_the_slot(tmp_path: Path) -> None:
    # The probe would acquire and release the slot; a dry run never does either.
    (tmp_path / "held").mkdir()
    (tmp_path / "free").mkdir()
    got, calls = _busy_reason(tmp_path / "held", 0, "held: 1|test|ci-1|1765127400|-|1765129200|end", dry_run=1)
    assert got == "a test run holds the Docker slot"
    assert set(calls) == {"status"}
    got, calls = _busy_reason(tmp_path / "free", 0, "free", dry_run=1)
    assert got == ""
    assert set(calls) == {"status"}


def test_the_reason_reads_the_same_whoever_owns_a_test_run(tmp_path: Path) -> None:
    # A deferral is printed only when its text changes, so it must not carry the owner.
    first, _ = _busy_reason(tmp_path, 3, "held: 1|test|ci-111-e2e-lean|1765127400|-|1765129200|end")
    second, _ = _busy_reason(tmp_path, 3, "held: 9|test|e2e-4242|1765128000|-|1765135200|end")
    assert first == second != ""


def test_a_busy_service_is_deferred_before_any_build_or_recreate() -> None:
    loop = SCRIPT[SCRIPT.index("for svc in $SERVICES; do"):]
    busy = loop.index('reason="$(busy_reason "$svc"')
    defer = loop.index('defer "$svc: deferred, $reason"; continue')
    announce = loop.index('say "$svc: $old -> $NEW')
    build = loop.index('compose_build "$NEW" "$svc"')
    assert busy < defer < announce < build


def test_the_slot_is_still_taken_before_the_worker_is_recreated() -> None:
    loop = SCRIPT[SCRIPT.index("for svc in $SERVICES; do"):]
    build = loop.index('compose_build "$NEW" "$svc"')
    take = loop.index('take_slot "$NEW"')
    recreate = loop.index('compose_up "$NEW" --no-build --no-deps "$svc"')
    assert build < take < recreate
