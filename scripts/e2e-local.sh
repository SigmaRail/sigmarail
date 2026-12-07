#!/bin/sh
# Build this checkout's e2e stack, run the Playwright tests against it, tear it down.
#
#   scripts/e2e-local.sh [--lean] [playwright args]
#   scripts/e2e-local.sh --serve
#
# --serve builds and starts the same stack without running the tests, prints the UI address
# and the seeded test user's sign-in, and keeps it up until Ctrl-C, which tears it down. It
# is for clicking through a branch's UI signed in (#480). The stack holds the Docker test slot
# while it runs, so CI's e2e jobs wait for it: stop it when the click-through is done. Its
# test user is local-only, created by packages/backend/scripts/e2e/seed_user.py in the
# stack's throwaway Postgres; the defaults are in deploy/e2e.env.example.
#
# The stack is Compose project sigmarail-test-e2e (deploy/compose.e2e.yml): its
# own images, a temporary Postgres, a ClickHouse holding the synthetic test database
# (built from this checkout, or restored from SIGMARAIL_TEST_DB_CACHE) and the UI
# on 127.0.0.1:${SIGMARAIL_E2E_PORT:-4310}. Needs Docker, python3.11 with SigmaRail's
# dependencies, and Node with the workspace installed.
# Set SIGMARAIL_E2E_KEEP=1 to leave it running after the tests.
#
# While another test stack or a LEAN container holds Docker, a local run refuses (exit 3).
# CI sets SIGMARAIL_TEST_SLOT_WAIT to a number of seconds: the run then waits for the slot,
# logging what holds it, and exits 3 only if the slot is still busy when the time is up.
#
# Without --lean the stack has no backtest worker and the tests tagged @lean are skipped.
# --lean adds the worker (Compose profile `lean`) and runs only the @lean tests, which run
# backtests in the custom LEAN image: SIGMARAIL_LEAN_IMAGE, or the image pinned in
# .github/workflows/ci.yml. Like scripts/lean-smoke-local.sh, it refuses to start while a
# LEAN container is running.
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
COMPOSE="docker compose -f $ROOT/deploy/compose.e2e.yml"

LEAN=0
SERVE=0
case "${1:-}" in
  --lean) LEAN=1; shift ;;
  --serve) SERVE=1; shift ;;
esac
if [ "$SERVE" = 1 ] && [ "$#" -gt 0 ]; then
  echo "--serve takes no other arguments" >&2
  exit 2
fi

# Every run uses the one Compose project sigmarail-test-e2e, so a second run would tear
# down the first one's stack. Refuse while any test container runs, e2e ones included;
# remove a cancelled run's leftovers with scripts/docker-test-cleanup.sh.
busy() {
  docker ps --filter label=org.sigmarail.purpose=test --format '{{.Names}}' || true
  if [ "$LEAN" = 1 ]; then
    docker ps --format '{{.Names}}' | grep '^lean_cli_' || true
  fi
}
WAIT=${SIGMARAIL_TEST_SLOT_WAIT:-0}
case "$WAIT" in
  ''|*[!0-9]*) echo "SIGMARAIL_TEST_SLOT_WAIT must be a number of seconds" >&2; exit 2 ;;
esac
STEP=30
WAITED=0
BUSY=$(busy)
while [ -n "$BUSY" ] && [ "$WAITED" -lt "$WAIT" ]; do
  echo "Docker test slot busy; waited ${WAITED}s of ${WAIT}s. Held by: $(echo "$BUSY" | tr '\n' ' ')" >&2
  sleep "$STEP"
  WAITED=$((WAITED + STEP))
  BUSY=$(busy)
done
if [ -n "$BUSY" ]; then
  if [ "$WAIT" -gt 0 ]; then
    echo "Docker test slot still busy after ${WAIT}s; not starting. Running test containers:" >&2
  else
    echo "Docker busy; not starting. Running test containers:" >&2
  fi
  echo "$BUSY" >&2
  exit 3
fi
if [ "$WAITED" -gt 0 ]; then
  echo "Docker test slot free after ${WAITED}s; starting." >&2
fi
# #197: take the slot live backtests share, so neither this stack nor its LEAN runs
# overlap a live LEAN container (scripts/docker-slot.sh). The wait left is what remains.
SLOT_OWNER="${GITHUB_RUN_ID:+ci-$GITHUB_RUN_ID-}e2e-$$"
"$ROOT/scripts/docker-slot.sh" acquire "$SLOT_OWNER" $((WAIT > WAITED ? WAIT - WAITED : 0))

down() {
  [ -n "${SLEEP_PID:-}" ] && kill "$SLEEP_PID" 2>/dev/null || true
  "$ROOT/scripts/docker-slot.sh" release "$SLOT_OWNER" || true
  if [ "${SIGMARAIL_E2E_KEEP:-0}" != 1 ]; then
    COMPOSE_PROFILES=lean $COMPOSE down -v --remove-orphans >/dev/null 2>&1 || true
    rm -rf "${SIGMARAIL_TEST_FIXTURE_DIR:-/nonexistent}" 2>/dev/null || true
    [ -n "${SIGMARAIL_E2E_LEAN_DIR:-}" ] && rm -rf "$SIGMARAIL_E2E_LEAN_DIR" 2>/dev/null || true
  fi
}
# Tear down on exit; a signal exits (running the EXIT trap) instead of resuming the script.
trap down EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Python for the ClickHouse seed: this checkout first, ahead of any editable installs.
PY=${SIGMARAIL_E2E_PYTHON:-$(command -v python3.11)}
py() {
  "$PY" -c '
import runpy, sys, pathlib
r = pathlib.Path.cwd()
sys.meta_path[:] = [f for f in sys.meta_path if "editable" not in type(f).__name__.lower() and "editable" not in type(f).__module__.lower()]
sys.path[:0] = [str(r / "packages/sigmarail-spec/src"), str(r / "src"), str(r), str(r / "studio")]
sys.argv = sys.argv[1:]
runpy.run_module(sys.argv[0], run_name="__main__")
' "$@"
}

# The lean profile, so a worker a cancelled --lean run left behind goes too.
SIGMARAIL_TEST_FIXTURE_DIR=/nonexistent COMPOSE_PROFILES=lean $COMPOSE down -v --remove-orphans >/dev/null 2>&1 || true
SIGMARAIL_TEST_FIXTURE_DIR=$(mktemp -d "${TMPDIR:-/tmp}/sigmarail-e2e-fixture-XXXXXX")
export SIGMARAIL_TEST_FIXTURE_DIR
py sigmarail.testing.e2e_seed generate "$SIGMARAIL_TEST_FIXTURE_DIR"

if [ "$LEAN" = 1 ]; then
  PINNED=$(sed -n 's/^ *LEAN_IMAGE: *//p' .github/workflows/ci.yml | head -n 1 | tr -d "\"'")
  SIGMARAIL_LEAN_IMAGE=${SIGMARAIL_LEAN_IMAGE:-$PINNED}
  # Under the run's temporary directory, which Docker can mount into LEAN's containers.
  SIGMARAIL_E2E_LEAN_DIR=$(mktemp -d "${TMPDIR:-/tmp}/sigmarail-e2e-lean-XXXXXX")
  mkdir -p "$SIGMARAIL_E2E_LEAN_DIR/docker-tmp"
  COMPOSE_PROFILES=lean
  export SIGMARAIL_LEAN_IMAGE SIGMARAIL_E2E_LEAN_DIR COMPOSE_PROFILES
  echo "LEAN image: $SIGMARAIL_LEAN_IMAGE" >&2
  set -- --grep @lean "$@"
else
  set -- --grep-invert @lean "$@"
fi

$COMPOSE build
$COMPOSE up --wait --wait-timeout 120 clickhouse
CH=$($COMPOSE ps -q clickhouse)
# Docker can report a published port as 0 or nothing for a moment after the container starts,
# and the seed then waited on 127.0.0.1:0 until it timed out (#226). Retry briefly, then stop.
published_port() {
  _tries=0
  while :; do
    _port=$($COMPOSE port clickhouse "$1" 2>/dev/null | sed -n '1s/.*://p')
    case "$_port" in
      ''|0|*[!0-9]*) ;;
      *) echo "$_port"; return 0 ;;
    esac
    _tries=$((_tries + 1))
    if [ "$_tries" -ge 15 ]; then
      echo "ClickHouse container port $1 has no published host port after 30s (docker compose port gave '${_port}'); not seeding." >&2
      return 1
    fi
    sleep 2
  done
}
HTTP_PORT=$(published_port 8123)
NATIVE_PORT=$(published_port 9000)
py sigmarail.testing.e2e_seed load "$SIGMARAIL_TEST_FIXTURE_DIR" \
  --container "$CH" --http-port "$HTTP_PORT" --native-port "$NATIVE_PORT"
$COMPOSE up --wait --wait-timeout 300

export SIGMARAIL_E2E_URL="http://127.0.0.1:${SIGMARAIL_E2E_PORT:-4310}"
if [ "$SERVE" = 1 ]; then
  echo "Studio test stack is up: $SIGMARAIL_E2E_URL"
  echo "Sign in as ${SIGMARAIL_E2E_EMAIL:-e2e@example.com} / ${SIGMARAIL_E2E_PASSWORD:-e2e-Password-1} (local test user, synthetic data)."
  echo "Ctrl-C stops and removes the stack."
  # Wait in the background so a signal to this shell alone (kill <pid>) runs the trap at once.
  while :; do
    sleep 3600 &
    SLEEP_PID=$!
    wait "$SLEEP_PID" || true
  done
fi
cd packages/webapp
status=0
npx playwright test "$@" || status=$?
if [ "$status" -ne 0 ]; then
  mkdir -p e2e-results; $COMPOSE logs --no-color --tail 200 backend seed frontend > e2e-results/stack.log 2>&1 || true
  if [ "$LEAN" = 1 ]; then
    $COMPOSE logs --no-color --tail 400 backtest-worker > e2e-results/backtest-worker.log 2>&1 || true
    find "$SIGMARAIL_E2E_LEAN_DIR" -name log.txt -exec cp {} e2e-results/ \; 2>/dev/null || true
  fi
fi
exit "$status"
