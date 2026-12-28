#!/bin/sh
# Run CI's lean-smoke tests on this checkout against a local LEAN image.
#
#   scripts/lean-smoke-local.sh [LEAN_IMAGE] [extra pytest args]
#
# LEAN_IMAGE defaults to the image pinned in .github/workflows/ci.yml. Use a
# locally built image (lean-local:<sha>) to test a Lean fork branch before it
# is merged and published.
#
# CI's workstation runner shares this Mac's Docker, and a second test
# ClickHouse, end-to-end stack or LEAN container causes out-of-memory errors and dropped
# connections, so the script refuses to start while either is running. It also takes the
# Docker slot that live backtests share (scripts/docker-slot.sh, #197), so it never runs
# beside a live LEAN backtest.
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

PINNED=$(sed -n 's/^ *LEAN_IMAGE: *//p' .github/workflows/ci.yml | head -n 1 | tr -d "\"'")
IMAGE=${1:-$PINNED}
[ $# -gt 0 ] && shift

BUSY=$( (docker ps --filter label=org.sigmarail.purpose=test --format '{{.Names}} {{.Image}}'
        docker ps --format '{{.Names}} {{.Image}}' | grep '^lean_cli_') || true)
if [ -n "$BUSY" ]; then
  echo "Docker busy; not starting. Running test containers:" >&2
  echo "$BUSY" >&2
  exit 3
fi

SLOT_OWNER="lean-smoke-local-$$"
"$ROOT/scripts/docker-slot.sh" acquire "$SLOT_OWNER" "${SIGMARAIL_TEST_SLOT_WAIT:-0}"
trap '"$ROOT/scripts/docker-slot.sh" release "$SLOT_OWNER" || true' EXIT
# A signal exits, and exit runs the EXIT trap above once (#204).
trap 'exit 130' INT
trap 'exit 143' TERM

PY=$(command -v python3.11)
export SIGMARAIL_LEAN_SMOKE=1
export SIGMARAIL_TRADING_LAB_SOURCE="$ROOT/trading_lab"
export SIGMARAIL_SPEC_SOURCE="$ROOT/packages/sigmarail-spec/src"
export SIGMARAIL_STUDIO_PYTHON="$PY"
export SIGMARAIL_LEAN_PYTHON="$PY"
export SIGMARAIL_LEAN_IMAGE="$IMAGE"
BASETEMP=${TMPDIR:-/tmp}/sigmarail-lean-smoke-$$
TESTS=""
for t in tests/test_v3_lean_spy_reference.py tests/test_v3_lean_corporate_actions.py tests/test_v3_lean_trend_breakout.py tests/test_v3_lean_resting_orders.py tests/test_v3_lean_expression_costs.py tests/test_v3_lean_paper_broker.py; do
  if [ -f "$t" ]; then TESTS="$TESTS $t"; fi
done

echo "LEAN image: $IMAGE" >&2
# Homebrew python3.11 has editable installs pointing at the CI runner's checkout;
# drop those finders and import this checkout first.
"$PY" -c '
import sys, pathlib
r = pathlib.Path.cwd()
sys.meta_path[:] = [f for f in sys.meta_path if "editable" not in type(f).__name__.lower() and "editable" not in type(f).__module__.lower()]
sys.path[:0] = [str(r / "packages/sigmarail-spec/src"), str(r / "src"), str(r), str(r / "studio")]
import pytest
sys.exit(pytest.main(sys.argv[1:]))
' -q $TESTS --sigmarail-clickhouse --basetemp="$BASETEMP" "$@"
