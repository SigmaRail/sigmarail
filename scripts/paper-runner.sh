#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="$REPO_ROOT/deploy/compose.primary.yml"
# The Keychain reads and the settings Compose needs; shared with the data scripts.
# shellcheck source=scripts/data-secrets.sh
source "$SCRIPT_DIR/data-secrets.sh"

usage() {
  cat <<EOF
SigmaRail paper runner

Usage: $0 {up|status}

up      Start the paper runner, or replace its container, with the price key read from the
        macOS Keychain. Only the runner's own container is replaced: paper deployments
        (sigmarail-live-*) keep running and the new runner takes them up again.
status  Show the runner's container and the paper deployments' containers.

The runner's one key is the data updater's Alpaca key pair, for prices. It is read from the
Keychain for the saved Studio Alpaca profile (SIGMARAIL_ALPACA_PROFILE_ID, or the ID saved in
"$ALPACA_PROFILE_FILE")
and Compose grants it to the runner only as a file under /run/secrets. This script never
prints it. The runner starts from the image the backtest worker runs; it builds nothing.
EOF
}

if [[ ! -f "$COMPOSE_FILE" ]]; then
  echo "SigmaRail Compose file not found: $COMPOSE_FILE" >&2
  exit 1
fi

compose() {
  docker compose --project-directory "$REPO_ROOT/deploy" -f "$COMPOSE_FILE" --profile paper "$@"
}

case "${1:-}" in
  up)
    if [[ ! -x "$PYTHON_BIN" ]]; then
      echo "Python environment not found at $PYTHON_BIN. Set SIGMARAIL_CREDENTIALS_PYTHON." >&2
      exit 1
    fi
    load_keychain_secrets
    if [[ "$SIGMARAIL_DATA_UPDATER_ALPACA_CREDENTIALS" == "$EMPTY_JSON" ]]; then
      echo "The paper runner needs the Alpaca price key, and none is saved for a Studio Alpaca profile." >&2
      echo "Set SIGMARAIL_ALPACA_PROFILE_ID, or save the profile ID in $ALPACA_PROFILE_FILE, then run up again." >&2
      exit 2
    fi
    refuse_without_route compose paper-runner
    # --force-recreate: without it Compose keeps a running container whose secret has changed.
    # --no-deps and the one service name: no other service is recreated. Orphans are left alone
    # and nothing else is stopped, so paper deployments' containers are never touched here.
    compose up -d --no-build --no-deps --force-recreate paper-runner
    ;;
  status)
    SIGMARAIL_DATA_UPDATER_CLICKHOUSE_PASSWORD=unused SIGMARAIL_DATA_UPDATER_SHARADAR_API_KEY=unused compose ps paper-runner
    echo
    echo "Paper deployments:"
    docker ps --filter label=org.sigmarail.purpose=live --format '{{.Names}}\t{{.Status}}'
    ;;
  *) usage; exit 2 ;;
esac
