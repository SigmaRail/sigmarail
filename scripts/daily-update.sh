#!/usr/bin/env bash
set -u
set -o pipefail

# Run the SigmaRail Sharadar load and derived-table population in order.
# This runner deliberately does not start, stop, optimize, or migrate ClickHouse.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
LOG_DIR="${SIGMARAIL_LOG_DIR:-$PROJECT_ROOT/logs}"
VENV_PATH="${SIGMARAIL_VENV:-$PROJECT_ROOT/.venv}"
PYTHON_BIN="${SIGMARAIL_PYTHON:-$VENV_PATH/bin/python}"
RUN_LOG="$LOG_DIR/sigmarail-daily-update.log"
ERROR_LOG="$LOG_DIR/sigmarail-daily-update-error.log"
LOCK_FILE="${SIGMARAIL_UPDATE_LOCK_FILE:-$LOG_DIR/.sigmarail-daily-update.lock}"

mkdir -p "$LOG_DIR" || exit 1

log() {
  local line="[$(date '+%Y-%m-%d %H:%M:%S %z')] $*"
  printf '%s\n' "$line" | tee -a "$RUN_LOG"
}

log_error() {
  local line="[$(date '+%Y-%m-%d %H:%M:%S %z')] ERROR: $*"
  printf '%s\n' "$line" | tee -a "$ERROR_LOG" "$RUN_LOG" >&2
}

notify() {
  local title="$1" message="$2"
  if [[ "$(uname -s)" == "Darwin" ]] && command -v osascript >/dev/null 2>&1; then
    osascript -e "display notification \"$message\" with title \"$title\"" >/dev/null 2>&1 || true
  fi
}

if ! command -v flock >/dev/null 2>&1; then
  log_error "flock is required to prevent overlapping SigmaRail data updates."
  exit 1
fi
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  log "Another SigmaRail daily update is already running (lock: $LOCK_FILE); exiting."
  exit 0
fi

if [[ ! -x "$PYTHON_BIN" ]]; then
  PYTHON_BIN="$(command -v python || command -v python3 || true)"
fi
if [[ -z "$PYTHON_BIN" || ! -x "$PYTHON_BIN" ]]; then
  log_error "Python was not found; install SigmaRail in a virtual environment or container image."
  notify "SigmaRail update failed" "Python environment not found"
  exit 1
fi

if [[ -x "$VENV_PATH/bin/python" ]]; then
  export VIRTUAL_ENV="$VENV_PATH"
  export PATH="$VENV_PATH/bin:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
fi
export PYTHONPATH="$PROJECT_ROOT/src${PYTHONPATH:+:$PYTHONPATH}"

LOAD_COMMAND=("$(command -v sigmarail-load || true)")
if [[ -z "${LOAD_COMMAND[0]}" ]]; then
  LOAD_COMMAND=("$PYTHON_BIN" -m sigmarail.load)
fi
POPULATE_COMMAND=("$(command -v sigmarail-populate || true)")
if [[ -z "${POPULATE_COMMAND[0]}" ]]; then
  POPULATE_COMMAND=("$PYTHON_BIN" -m sigmarail.populate)
fi

if ! "$PYTHON_BIN" -c 'import sigmarail.load, sigmarail.populate' >/dev/null 2>&1; then
  log_error "SigmaRail modules unavailable; install dependencies in the selected Python environment."
  notify "SigmaRail update failed" "SigmaRail modules unavailable"
  exit 1
fi

cd "$PROJECT_ROOT" || {
  log_error "Cannot enter SigmaRail project directory: $PROJECT_ROOT"
  exit 1
}

# sigmarail-populate exits 75 when another populate holds its lock: a skip, not a failure.
POPULATE_LOCK_HELD=75
# It exits 76 when the history run needs the owner's approval: it would pass its limit, an earlier hold
# stands, or the run records cannot be read.
HISTORY_HELD=76

# run_step [--lock-held-skips] LABEL COMMAND...: with --lock-held-skips (the populate steps only),
# exits 75 and 76 are logged as skips; for any other step they are failures like any other exit code.
run_step() {
  local skips_on_lock=0
  if [[ "$1" == "--lock-held-skips" ]]; then
    skips_on_lock=1
    shift
  fi
  local label="$1"
  shift
  log "Starting: $label"
  # Log only the executable basename and arguments; configuration secrets are never printed.
  log "Command: $(basename "$1") ${*:2}"
  "$@" 2>&1 | tee -a "$RUN_LOG"
  local status=${PIPESTATUS[0]}
  if [[ $status -eq 0 ]]; then
    log "Completed: $label"
    return 0
  fi
  if [[ $skips_on_lock -eq 1 && $status -eq $POPULATE_LOCK_HELD ]]; then
    log "Skipped: $label, because another populate holds the lock."
    return "$status"
  fi
  if [[ $skips_on_lock -eq 1 && $status -eq $HISTORY_HELD ]]; then
    log "Held: $label, because it needs the owner's approval. The reason and the counts are above."
    return "$status"
  fi
  log_error "Failed: $label (exit $status)"
  return "$status"
}

log "=== Starting SigmaRail daily update ==="
log "Project root: $PROJECT_ROOT"
log "Configured environment: $VENV_PATH"
log "Production database target is resolved from SigmaRail configuration."

# The load goes on when a ticker's prices need a person, and says so in one line. The night's final
# summary repeats that line, whatever the later steps did; it never changes the exit code.
log_lines_before_load=$(wc -l < "$RUN_LOG")
report_price_check() {
  local found
  found="$(tail -n "+$((log_lines_before_load + 1))" "$RUN_LOG" | sed -n 's/^PRICE CHECK SUMMARY: //p' | tail -n 1)"
  if [[ -n "$found" ]]; then
    log "Price check: $found"
    notify "SigmaRail price check" "${found%%:*}. The log has the details."
  fi
}

# Stop on partial load failure so populate never republishes stale inputs as success.
if ! run_step "Sharadar download and load" "${LOAD_COMMAND[@]}" --download --backup --mode prod --apply-renames; then
  notify "SigmaRail update failed" "Sharadar load failed; populate was not started"
  exit 1
fi

# Recent dates first: every table's stale pieces from the first recent session not yet complete.
# The history run, at the end, rebuilds the rest. A populate that fails or is skipped does not stop
# the rates and bars below, which read only loaded data: the script reports it at the end (exit 2
# failed, exit 3 skipped).
run_step --lock-held-skips "Derived metrics population" "${POPULATE_COMMAND[@]}" --recent --metrics all --mode prod
populate_status=$?

# Weekly lineage audit (ADR 0068 rule 10). Off until its production cost is measured and
# reported on #411; set SIGMARAIL_LINEAGE_AUDIT_WEEKDAY to an ISO weekday (1 = Monday) to enable.
# Exit 3 means pieces failed and their state rows were deleted; the next populate rebuilds them.
# It runs only after a populate that finished: it would check pieces another run is writing.
if [[ $populate_status -eq 0 && -n "${SIGMARAIL_LINEAGE_AUDIT_WEEKDAY:-}" \
    && "$(date +%u)" == "${SIGMARAIL_LINEAGE_AUDIT_WEEKDAY}" ]]; then
  run_step "Lineage audit" "${POPULATE_COMMAND[@]}" --audit --mode prod
  audit_status=$?
  if [[ $audit_status -eq 3 ]]; then
    notify "SigmaRail lineage audit" "Pieces failed the audit; the next populate rebuilds them"
  elif [[ $audit_status -ne 0 ]]; then
    notify "SigmaRail update warning" "Lineage audit failed (exit $audit_status); data is updated"
  fi
fi

# FRED rate series (macro module, ext_macro_rates_daily; SIGMARAIL_FRED_SERIES, default DGS2).
# A failure is reported but does not fail the Sharadar update; the next run refetches from a few
# days before the latest stored date, so a missed night fills itself.
if ! run_step "FRED rates" "$PYTHON_BIN" -m sigmarail.features.macro rates --mode prod --write; then
  notify "SigmaRail update warning" "FRED rates failed to load; Sharadar data is updated"
fi

# Five-minute bars are an optional extension. A failure here is reported but does not
# fail the Sharadar update that has already completed.
if [[ -s "${SIGMARAIL_ALPACA_CREDENTIALS_FILE:-}" ]]; then
  if ! run_step "Alpaca five-minute bars" "$PYTHON_BIN" -m sigmarail.intraday_bars alpaca \
      --mode prod --recent-days 7 --skip-if-unconfigured --write; then
    notify "SigmaRail update warning" "Alpaca five-minute bars failed; Sharadar data is updated"
  fi
fi

if [[ $populate_status -eq $POPULATE_LOCK_HELD ]]; then
  report_price_check
  log "=== SigmaRail daily update finished; metrics population was skipped because another populate is running ==="
  notify "SigmaRail update skipped" "Metrics population skipped: another populate is running."
  exit 3
fi
if [[ $populate_status -ne 0 ]]; then
  report_price_check
  log_error "=== SigmaRail daily update finished; metrics population failed (exit $populate_status) ==="
  notify "SigmaRail update failed" "Metrics population failed. Rates and five-minute bars still ran; the log names the cause."
  exit 2
fi

# History last, and only after a recent run that finished, so nothing above waits for it. A
# rebuild held for the owner's approval does not make the night a failure.
log "Recent dates are up to date; starting the history run."
run_step --lock-held-skips "Derived history rebuild" "${POPULATE_COMMAND[@]}" --history --metrics all --mode prod
history_status=$?
if [[ $history_status -eq $POPULATE_LOCK_HELD ]]; then
  report_price_check
  log "=== SigmaRail daily update finished; recent dates are updated and the history rebuild was skipped because another populate is running ==="
  notify "SigmaRail history rebuild skipped" "Recent dates are updated. The history rebuild was skipped: another populate is running."
  exit 3
fi
if [[ $history_status -ne 0 && $history_status -ne $HISTORY_HELD ]]; then
  report_price_check
  log_error "=== SigmaRail daily update finished; recent dates are updated but the history rebuild failed (exit $history_status) ==="
  notify "SigmaRail history rebuild failed" "Recent dates are updated, but the history rebuild failed. The log names the cause."
  exit 2
fi

report_price_check
log "=== SigmaRail daily update completed successfully ==="
if [[ $history_status -eq $HISTORY_HELD ]]; then
  notify "SigmaRail history rebuild needs approval" "Recent dates are updated. The history rebuild is held and needs the owner's approval; the log gives the reason."
else
  notify "SigmaRail update complete" "Sharadar data and metrics updated"
fi
exit 0
