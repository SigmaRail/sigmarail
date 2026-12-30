from __future__ import annotations

import os
import subprocess
from datetime import datetime
from pathlib import Path

import pytest


def _fake_command(path: Path, body: str) -> None:
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)


def _run_daily_update(
    tmp_path: Path,
    *,
    fail_load: bool = False,
    alpaca_credentials: str | None = None,
    fail_intraday: int = 0,
    fail_fred: int = 0,
    populate_exit: int = 0,
    history_exit: int = 0,
    audit: bool = False,
    load_says: str = "",
) -> subprocess.CompletedProcess[str]:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _fake_command(
        fake_bin / "python",
        'case "$*" in *sigmarail.intraday_bars*) echo "intraday $*" >> "$SIGMARAIL_UPDATE_CALL_LOG"; '
        'exit "${FAIL_INTRADAY:-0}";; '
        '*sigmarail.features.macro*) echo "fred $*" >> "$SIGMARAIL_UPDATE_CALL_LOG"; '
        'exit "${FAIL_FRED:-0}";; esac; exit 0',
    )
    _fake_command(fake_bin / "flock", "exit 0")
    # Record notifications as the Mac would show them, on any host, without showing them.
    _fake_command(fake_bin / "uname", "echo Darwin")
    _fake_command(fake_bin / "osascript", 'echo "$2" >> "$SIGMARAIL_UPDATE_NOTIFY_LOG"')
    _fake_command(
        fake_bin / "sigmarail-load",
        'echo load >> "$SIGMARAIL_UPDATE_CALL_LOG"; echo "$*" >> "$SIGMARAIL_UPDATE_LOAD_ARGS"; '
        'printf "%s" "$LOAD_SAYS"; '
        '[ "${FAIL_LOAD:-0}" = 0 ]',
    )
    _fake_command(
        fake_bin / "sigmarail-populate",
        'case "$*" in *--audit*) echo audit >> "$SIGMARAIL_UPDATE_CALL_LOG"; exit 0;; esac; '
        'echo "populate $*" >> "$SIGMARAIL_UPDATE_CALL_LOG"; '
        'case "$*" in *--history*) exit "${HISTORY_EXIT:-0}";; esac; exit "${POPULATE_EXIT:-0}"',
    )
    calls = tmp_path / "calls.log"
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{fake_bin}:{env['PATH']}",
            # Keep daily-update.sh from switching PATH back to the real repo venv.
            # That would resolve the actual load/populate entry points and can write production.
            "SIGMARAIL_VENV": str(tmp_path / "no-venv"),
            "SIGMARAIL_LOG_DIR": str(tmp_path / "logs"),
            "SIGMARAIL_UPDATE_CALL_LOG": str(calls),
            "SIGMARAIL_UPDATE_LOAD_ARGS": str(tmp_path / "load-args.log"),
            "SIGMARAIL_UPDATE_NOTIFY_LOG": str(tmp_path / "notifications.log"),
            "LOAD_SAYS": load_says,
            "FAIL_LOAD": "1" if fail_load else "0",
            "FAIL_INTRADAY": str(int(fail_intraday)),
            "FAIL_FRED": str(int(fail_fred)),
            "SIGMARAIL_ALPACA_CREDENTIALS_FILE": "",
            "POPULATE_EXIT": str(populate_exit),
            "HISTORY_EXIT": str(history_exit),
            # The weekly audit runs today when asked for, else on no day.
            "SIGMARAIL_LINEAGE_AUDIT_WEEKDAY": str(datetime.now().isoweekday()) if audit else "",
        }
    )
    if alpaca_credentials is not None:
        secret = tmp_path / "alpaca_credentials"
        secret.write_text(alpaca_credentials, encoding="utf-8")
        env["SIGMARAIL_ALPACA_CREDENTIALS_FILE"] = str(secret)
    script = Path(__file__).parents[1] / "scripts" / "daily-update.sh"
    return subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, check=False)


RECENT_CALL = "populate --recent --metrics all --mode prod"
HISTORY_CALL = "populate --history --metrics all --mode prod"
FRED_CALL = "fred -m sigmarail.features.macro rates --mode prod --write"


def test_daily_update_runs_recent_dates_then_rates_then_history(tmp_path):
    result = _run_daily_update(tmp_path)

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "calls.log").read_text(encoding="utf-8").splitlines() == [
        "load", RECENT_CALL, FRED_CALL, HISTORY_CALL,
    ]
    assert "Completed: FRED rates" in result.stdout


def test_daily_update_applies_new_renames(tmp_path):
    """ADR 0024 rule 3: the daily load moves a renamed company's stored rows, not only reports them."""
    result = _run_daily_update(tmp_path)

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "load-args.log").read_text(encoding="utf-8").split() == [
        "--download", "--backup", "--mode", "prod", "--apply-renames",
    ]


def test_daily_update_skips_populate_after_load_failure(tmp_path):
    result = _run_daily_update(tmp_path, fail_load=True)

    assert result.returncode != 0
    assert (tmp_path / "calls.log").read_text(encoding="utf-8").splitlines() == ["load"]


def test_daily_update_loads_alpaca_bars_before_history_when_credentials_are_granted(tmp_path):
    result = _run_daily_update(tmp_path, alpaca_credentials="{}")

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "calls.log").read_text(encoding="utf-8").splitlines() == [
        "load",
        RECENT_CALL,
        FRED_CALL,
        "intraday -m sigmarail.intraday_bars alpaca --mode prod --recent-days 7 --skip-if-unconfigured --write",
        HISTORY_CALL,
    ]


def test_alpaca_failure_is_reported_without_failing_the_sharadar_update(tmp_path):
    result = _run_daily_update(tmp_path, alpaca_credentials="{}", fail_intraday=True)

    assert result.returncode == 0, result.stderr
    assert "Failed: Alpaca five-minute bars" in result.stderr
    assert "completed successfully" in result.stdout


def test_fred_rates_failure_warns_without_failing_the_sharadar_update(tmp_path):
    result = _run_daily_update(tmp_path, alpaca_credentials="{}", fail_fred=True)

    assert result.returncode == 0, result.stderr
    assert "Failed: FRED rates (exit 1)" in result.stderr
    assert "completed successfully" in result.stdout
    # The later Alpaca step still runs.
    assert (tmp_path / "calls.log").read_text(encoding="utf-8").splitlines()[-2:] == [
        INTRADAY_CALL, HISTORY_CALL,
    ]
    assert (tmp_path / "notifications.log").read_text(encoding="utf-8").splitlines() == [
        'display notification "FRED rates failed to load; Sharadar data is updated" '
        'with title "SigmaRail update warning"',
        'display notification "Sharadar data and metrics updated" with title "SigmaRail update complete"',
    ]


INTRADAY_CALL = "intraday -m sigmarail.intraday_bars alpaca --mode prod --recent-days 7 --skip-if-unconfigured --write"


def test_the_audit_runs_after_a_populate_that_succeeded(tmp_path):
    result = _run_daily_update(tmp_path, audit=True)

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "calls.log").read_text(encoding="utf-8").splitlines() == [
        "load", RECENT_CALL, "audit", FRED_CALL, HISTORY_CALL,
    ]


def test_a_failed_populate_still_loads_rates_and_bars_then_exits_2(tmp_path):
    result = _run_daily_update(tmp_path, alpaca_credentials="{}", populate_exit=1, audit=True)

    assert result.returncode == 2
    assert (tmp_path / "calls.log").read_text(encoding="utf-8").splitlines() == [
        "load", RECENT_CALL, FRED_CALL, INTRADAY_CALL,
    ], "no audit and no history run after a failed recent run"
    assert "Failed: Derived metrics population (exit 1)" in result.stderr
    assert "completed successfully" not in result.stdout
    assert (tmp_path / "notifications.log").read_text(encoding="utf-8").splitlines() == [
        'display notification "Metrics population failed. Rates and five-minute bars still ran; '
        'the log names the cause." with title "SigmaRail update failed"',
    ]


def test_a_populate_that_finds_the_lock_held_is_skipped_and_exits_3(tmp_path):
    result = _run_daily_update(tmp_path, alpaca_credentials="{}", populate_exit=75, audit=True)

    assert result.returncode == 3
    assert (tmp_path / "calls.log").read_text(encoding="utf-8").splitlines() == [
        "load", RECENT_CALL, FRED_CALL, INTRADAY_CALL,
    ], "no audit and no history run while another populate writes"
    assert "Skipped: Derived metrics population, because another populate holds the lock." in result.stdout
    assert "Failed: Derived metrics population" not in result.stderr
    assert "completed successfully" not in result.stdout
    assert (tmp_path / "notifications.log").read_text(encoding="utf-8").splitlines() == [
        'display notification "Metrics population skipped: another populate is running." '
        'with title "SigmaRail update skipped"',
    ]


def test_exit_75_from_another_step_is_a_failure_not_a_skip(tmp_path):
    """Only the populate step's exit 75 means another populate holds the lock."""
    result = _run_daily_update(tmp_path, alpaca_credentials="{}", fail_fred=75, fail_intraday=75)

    assert result.returncode == 0, result.stderr
    assert "Failed: FRED rates (exit 75)" in result.stderr
    assert "Failed: Alpaca five-minute bars (exit 75)" in result.stderr
    assert "Skipped:" not in result.stdout
    assert (tmp_path / "notifications.log").read_text(encoding="utf-8").splitlines() == [
        'display notification "FRED rates failed to load; Sharadar data is updated" '
        'with title "SigmaRail update warning"',
        'display notification "Alpaca five-minute bars failed; Sharadar data is updated" '
        'with title "SigmaRail update warning"',
        'display notification "Sharadar data and metrics updated" with title "SigmaRail update complete"',
    ]


ALL_CALLS = ["load", RECENT_CALL, FRED_CALL, INTRADAY_CALL, HISTORY_CALL]


def test_a_history_run_held_for_approval_does_not_fail_the_night(tmp_path):
    result = _run_daily_update(tmp_path, alpaca_credentials="{}", history_exit=76)

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "calls.log").read_text(encoding="utf-8").splitlines() == ALL_CALLS
    assert "Held: Derived history rebuild, because it needs the owner's approval." in result.stdout
    assert "Failed:" not in result.stderr
    assert "completed successfully" in result.stdout
    assert (tmp_path / "notifications.log").read_text(encoding="utf-8").splitlines() == [
        'display notification "Recent dates are updated. The history rebuild is held and needs the owner\'s '
        'approval; the log gives the reason." with title "SigmaRail history rebuild needs approval"',
    ]


def test_a_failed_history_run_says_that_recent_dates_are_updated_and_exits_2(tmp_path):
    result = _run_daily_update(tmp_path, alpaca_credentials="{}", history_exit=1)

    assert result.returncode == 2
    assert (tmp_path / "calls.log").read_text(encoding="utf-8").splitlines() == ALL_CALLS
    assert "Failed: Derived history rebuild (exit 1)" in result.stderr
    assert "completed successfully" not in result.stdout
    assert (tmp_path / "notifications.log").read_text(encoding="utf-8").splitlines() == [
        'display notification "Recent dates are updated, but the history rebuild failed. The log names the cause." '
        'with title "SigmaRail history rebuild failed"',
    ]


def test_a_history_run_that_finds_the_lock_held_is_skipped_and_exits_3(tmp_path):
    result = _run_daily_update(tmp_path, history_exit=75)

    assert result.returncode == 3
    assert "Skipped: Derived history rebuild, because another populate holds the lock." in result.stdout
    assert (tmp_path / "notifications.log").read_text(encoding="utf-8").splitlines() == [
        'display notification "Recent dates are updated. The history rebuild was skipped: another populate is '
        'running." with title "SigmaRail history rebuild skipped"',
    ]


@pytest.mark.parametrize("exits, code, last", [
    ({}, 0, "=== SigmaRail daily update completed successfully ==="),
    ({"populate_exit": 1}, 2, "=== SigmaRail daily update finished; metrics population failed (exit 1) ==="),
    ({"populate_exit": 75}, 3, "=== SigmaRail daily update finished; metrics population was skipped because another "
                               "populate is running ==="),
    ({"history_exit": 1}, 2, "=== SigmaRail daily update finished; recent dates are updated but the history rebuild "
                             "failed (exit 1) ==="),
    ({"history_exit": 75}, 3, "=== SigmaRail daily update finished; recent dates are updated and the history rebuild "
                              "was skipped because another populate is running ==="),
])
def test_the_final_summary_names_the_tickers_of_the_price_check(tmp_path, exits, code, last):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "sigmarail-daily-update.log").write_text("PRICE CHECK SUMMARY: 1 ticker(s) need a person: LASTNIGHT\n")
    said = "2 ticker(s) need a person: ABC, XYZ"
    result = _run_daily_update(tmp_path, load_says=f"PRICE CHECK SUMMARY: {said}\n", **exits)

    assert result.returncode == code
    lines = (logs / "sigmarail-daily-update.log").read_text(encoding="utf-8").splitlines()
    assert lines[-2].endswith(f"] Price check: {said}")
    assert lines[-1].endswith(last)
    assert ('display notification "2 ticker(s) need a person. The log has the details." with title "SigmaRail price check"'
            in (tmp_path / "notifications.log").read_text(encoding="utf-8").splitlines())


def test_a_night_without_price_problems_does_not_repeat_the_last_ones(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "sigmarail-daily-update.log").write_text("PRICE CHECK SUMMARY: 1 ticker(s) need a person: LASTNIGHT\n")
    result = _run_daily_update(tmp_path)

    assert result.returncode == 0
    assert "Price check:" not in result.stdout
