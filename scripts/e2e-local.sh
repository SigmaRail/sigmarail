#!/bin/sh
# Build this checkout's e2e stack, run the Playwright tests against it, tear it down.
#
#   scripts/e2e-local.sh [playwright args]
#
# The stack is Compose project sigmarail-test-e2e (deploy/compose.e2e.yml): its
# own images, a temporary Postgres, a ClickHouse holding the synthetic test database
# (built from this checkout, or restored from SIGMARAIL_TEST_DB_CACHE) and the UI
# on 127.0.0.1:${SIGMARAIL_E2E_PORT:-4310}. Needs Docker, python3.11 with SigmaRail's
# dependencies, and Node with the workspace installed.
# Set SIGMARAIL_E2E_KEEP=1 to leave it running after the tests.
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
COMPOSE="docker compose -f $ROOT/deploy/compose.e2e.yml"

BUSY=$(docker ps --filter label=org.sigmarail.purpose=test --format '{{.Names}}' | grep -v '^sigmarail-test-e2e-' || true)
if [ -n "$BUSY" ]; then
  echo "Docker busy; not starting. Running test containers:" >&2
  echo "$BUSY" >&2
  exit 3
fi

down() {
  if [ "${SIGMARAIL_E2E_KEEP:-0}" != 1 ]; then
    $COMPOSE down -v --remove-orphans >/dev/null 2>&1 || true
    rm -rf "${SIGMARAIL_TEST_FIXTURE_DIR:-/nonexistent}" 2>/dev/null || true
  fi
}
trap down EXIT INT TERM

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

$COMPOSE down -v --remove-orphans >/dev/null 2>&1 || true
SIGMARAIL_TEST_FIXTURE_DIR=$(mktemp -d "${TMPDIR:-/tmp}/sigmarail-e2e-fixture-XXXXXX")
export SIGMARAIL_TEST_FIXTURE_DIR
py sigmarail.testing.e2e_seed generate "$SIGMARAIL_TEST_FIXTURE_DIR"

$COMPOSE build
$COMPOSE up --wait --wait-timeout 120 clickhouse
CH=$($COMPOSE ps -q clickhouse)
HTTP_PORT=$($COMPOSE port clickhouse 8123 | sed 's/.*://')
NATIVE_PORT=$($COMPOSE port clickhouse 9000 | sed 's/.*://')
py sigmarail.testing.e2e_seed load "$SIGMARAIL_TEST_FIXTURE_DIR" \
  --container "$CH" --http-port "$HTTP_PORT" --native-port "$NATIVE_PORT"
$COMPOSE up --wait --wait-timeout 300

export SIGMARAIL_E2E_URL="http://127.0.0.1:${SIGMARAIL_E2E_PORT:-4310}"
cd packages/webapp
status=0
npx playwright test "$@" || status=$?
if [ "$status" -ne 0 ]; then
  mkdir -p e2e-results; $COMPOSE logs --no-color --tail 200 backend seed frontend > e2e-results/stack.log 2>&1 || true
fi
exit "$status"
