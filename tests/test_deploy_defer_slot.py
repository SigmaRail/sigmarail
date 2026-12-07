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


def _busy_reason(tmp_path: Path, slot_status: str) -> str:
    # A stub docker-slot.sh that prints the given `status` line; no Docker is touched.
    slot = tmp_path / "docker-slot.sh"
    slot.write_text(f"#!/bin/sh\n[ \"$1\" = status ] && printf '%s\\n' '{slot_status}'\n")
    slot.chmod(0o755)
    program = f'SLOT="{slot}"\n{_function("busy_reason")}busy_reason backtest-worker\n'
    result = subprocess.run(["/bin/bash", "-c", program], capture_output=True, text=True, check=False)  # the script reads only stdout
    return result.stdout.strip()


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        ("held: 1|test|ci-123-lean-smoke|2026-12-07T17:10:00|-|1800|-", "a test run holds the Docker slot"),
        ("held: 2|live|worker|2026-12-07T17:10:00|lean_cli_1|1800|-", "a live backtest holds the Docker slot"),
        ("held: 3||someone|2026-12-07T17:10:00|-|1800|-", "the Docker slot is held"),
        ("free", ""),
    ],
)
def test_any_slot_holder_is_a_reason_to_defer_the_worker(tmp_path: Path, status: str, reason: str) -> None:
    assert _busy_reason(tmp_path, status) == reason


def test_the_reason_reads_the_same_whoever_owns_a_test_run(tmp_path: Path) -> None:
    # The deferral is printed only when its text changes, so it must not carry the owner.
    first = _busy_reason(tmp_path, "held: 1|test|ci-111-e2e-lean|2026-12-07T17:10:00|-|1800|-")
    second = _busy_reason(tmp_path, "held: 9|test|e2e-4242|2026-12-07T17:20:00|-|1800|-")
    assert first == second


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
