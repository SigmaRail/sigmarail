#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
case "$REPO_ROOT" in
  */.worktrees/*) WORKSPACE_ROOT="${REPO_ROOT%%/.worktrees/*}" ;;
  *) WORKSPACE_ROOT="$(cd "$REPO_ROOT/.." && pwd)" ;;
esac
COMPOSE_FILE="$REPO_ROOT/deploy/compose.primary.yml"
PYTHON_BIN="${SIGMARAIL_CREDENTIALS_PYTHON:-$REPO_ROOT/.venv/bin/python}"
# Optional five-minute bar inputs: the MarketParquet archive folder and the saved Alpaca profile.
ALPACA_PROFILE_FILE="${SIGMARAIL_ALPACA_PROFILE_FILE:-$HOME/Library/Application Support/sigmarail/alpaca-profile-id}"
EMPTY_JSON='{}'
# A production job of several steps holds the updater between them (hold/release): while this
# file exists, up, stop and run refuse, and deploy-on-merge defers the updater.
HOLD_FILE="${SIGMARAIL_DATA_UPDATER_HOLD:-/tmp/sigmarail-data-updater.hold}"
export SIGMARAIL_MARKETPARQUET_DIR="${SIGMARAIL_MARKETPARQUET_DIR:-$WORKSPACE_ROOT/data/marketparquet}"
export SIGMARAIL_DATA_UPDATER_ALPACA_CREDENTIALS="${SIGMARAIL_DATA_UPDATER_ALPACA_CREDENTIALS:-$EMPTY_JSON}"
# up and build use a clean export of a pushed branch, never this checkout's files (#708): the
# work folder holds uncommitted work. The branch is origin/main unless the Lead names the work
# folder's own branch, SIGMARAIL_DATA_UPDATER_BRANCH=checkout (ADR 0133): staging's updater
# runs the development track its tables were last built with. That branch must be pushed and
# must already hold everything on origin/main. A caller may name the revision it expects
# (deploy-on-merge does); it must be the build branch's commit.
REQUESTED_REVISION="${SIGMARAIL_BUILD_REVISION:-}"
BUILD_BRANCH="${SIGMARAIL_DATA_UPDATER_BRANCH:-main}"
case "$BUILD_BRANCH" in
  main) ;;
  checkout)
    BUILD_BRANCH="$(git -C "$REPO_ROOT" branch --show-current)"
    [[ -n "$BUILD_BRANCH" ]] || { echo "The work folder is on no branch; the updater builds from a pushed branch." >&2; exit 2; } ;;
  *) echo "SIGMARAIL_DATA_UPDATER_BRANCH=$BUILD_BRANCH: use 'checkout' for the work folder's branch, or leave it unset for origin/main." >&2; exit 2 ;;
esac

usage() {
  cat <<EOF
SigmaRail Docker data updater

Usage: $0 {up|stop|status|logs|run|build|hold <reason>|release}

up      Build from a clean export of origin/main (or of the work folder's pushed
        branch, when SIGMARAIL_DATA_UPDATER_BRANCH=checkout) and start the single scheduled Docker
        updater (weekday 20:00 America/New_York).
stop    Stop and remove only the updater container; preserve its data volume.
status  Show the updater container state.
logs    Follow the updater's Docker logs.
run     Run one immediate production update (requires acknowledgement), in the image
        the scheduled updater runs, stamped with its revision.
hold    Keep the updater from being recreated, stopped or run until release (for a multi-step job).
release Remove the hold.
build   Build the updater image from the same clean export without starting it.

The updater reads ClickHouse and Sharadar credentials from the macOS Keychain
when this helper invokes Docker Compose. Compose grants them to the updater
only as files under /run/secrets. It does not pass them as application env vars.

Five-minute bars are optional. The MarketParquet archive folder
(SIGMARAIL_MARKETPARQUET_DIR, default <workspace>/data/marketparquet) is mounted
read-only. If SIGMARAIL_ALPACA_PROFILE_ID is set, or
"$ALPACA_PROFILE_FILE"
holds a saved Studio Alpaca profile ID, that profile's key pair is read from the
Keychain and granted to the updater as a secret file in the same way.
EOF
}

if [[ ! -f "$COMPOSE_FILE" ]]; then
  echo "SigmaRail Compose file not found: $COMPOSE_FILE" >&2
  exit 1
fi

# hold and release need neither Docker nor credentials.
case "${1:-}" in
  hold)
    [[ -n "${2:-}" ]] || { echo "hold needs a reason, e.g. hold \"#337 backfill, Operator\"" >&2; exit 2; }
    printf '%s %s\n' "$(date -u +%FT%TZ)" "$2" > "$HOLD_FILE"
    echo "Held: $(cat "$HOLD_FILE")"
    exit 0
    ;;
  release)
    rm -f "$HOLD_FILE"
    echo "Released."
    exit 0
    ;;
esac

if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "Python environment not found at $PYTHON_BIN. Set SIGMARAIL_CREDENTIALS_PYTHON." >&2
  exit 1
fi

export PYTHONPATH="$REPO_ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
export SIGMARAIL_WORKSPACE_ROOT="$WORKSPACE_ROOT"

load_keychain_secrets() {
  local clickhouse_json
  clickhouse_json="$("$PYTHON_BIN" -c 'import json; from sigmarail.credentials import get_clickhouse_credentials; value=get_clickhouse_credentials(); print(json.dumps(value or {}))')"
  export SIGMARAIL_DATA_UPDATER_DATABASE_USER="$("$PYTHON_BIN" -c 'import json,sys; value=json.load(sys.stdin); print(value.get("user", ""))' <<<"$clickhouse_json")"
  export SIGMARAIL_DATA_UPDATER_CLICKHOUSE_PASSWORD="$("$PYTHON_BIN" -c 'import json,sys; value=json.load(sys.stdin); print(value.get("password", ""))' <<<"$clickhouse_json")"
  export SIGMARAIL_DATA_UPDATER_SHARADAR_API_KEY="$("$PYTHON_BIN" -c 'from sigmarail.credentials import get_sharadar_api_key; print(get_sharadar_api_key() or "")')"
  unset clickhouse_json

  if [[ -z "$SIGMARAIL_DATA_UPDATER_DATABASE_USER" || -z "$SIGMARAIL_DATA_UPDATER_CLICKHOUSE_PASSWORD" ]]; then
    echo "ClickHouse credentials are missing from the SigmaRail Keychain entry." >&2
    echo "Store them with: $PYTHON_BIN -m sigmarail.credentials set-clickhouse" >&2
    exit 2
  fi
  if [[ -z "$SIGMARAIL_DATA_UPDATER_SHARADAR_API_KEY" ]]; then
    echo "Sharadar API key is missing from the SigmaRail Keychain." >&2
    echo "Store it with: $PYTHON_BIN -m sigmarail.credentials set-sharadar" >&2
    exit 2
  fi

  local alpaca_profile="${SIGMARAIL_ALPACA_PROFILE_ID:-}"
  if [[ -z "$alpaca_profile" && -f "$ALPACA_PROFILE_FILE" ]]; then
    alpaca_profile="$(tr -d '[:space:]' < "$ALPACA_PROFILE_FILE")"
  fi
  if [[ -n "$alpaca_profile" ]]; then
    SIGMARAIL_DATA_UPDATER_ALPACA_CREDENTIALS="$("$PYTHON_BIN" -c 'import sys; from sigmarail.credentials import get_studio_alpaca_credentials_json; print(get_studio_alpaca_credentials_json(sys.argv[1]))' "$alpaca_profile")"
    export SIGMARAIL_DATA_UPDATER_ALPACA_CREDENTIALS
    if [[ "$SIGMARAIL_DATA_UPDATER_ALPACA_CREDENTIALS" == "$EMPTY_JSON" ]]; then
      echo "No Alpaca credentials are saved for the configured Studio profile; five-minute updates will be skipped." >&2
    fi
  fi
}

compose() {
  docker compose --project-directory "$REPO_ROOT/deploy" -f "$COMPOSE_FILE" --profile data-update "$@"
}

# Export the build branch's tracked files (origin/main, or origin/primary when named) into a temporary folder and point MAIN_COMPOSE at its
# Compose file (#708). The image and the service definition then come from that pushed branch whatever
# branch, uncommitted or untracked files this checkout holds. The file's `name: sigmarail`
# keeps the Compose project the same.
EXPORT_DIR=""
export_main() {
  if ! git -C "$REPO_ROOT" fetch --quiet origin "$BUILD_BRANCH"; then
    echo "Could not fetch origin/$BUILD_BRANCH; not building from a stale or local revision." >&2
    exit 1
  fi
  local rev requested
  rev="$(git -C "$REPO_ROOT" rev-parse --verify "origin/$BUILD_BRANCH^{commit}")"
  if [[ "$BUILD_BRANCH" != main ]]; then
    if [[ "$(git -C "$REPO_ROOT" rev-parse HEAD)" != "$rev" ]]; then
      echo "The work folder's $BUILD_BRANCH is not what origin/$BUILD_BRANCH holds ($rev); push it first." >&2
      exit 2
    fi
    if ! git -C "$REPO_ROOT" fetch --quiet origin main; then
      echo "Could not fetch origin/main to check that $BUILD_BRANCH holds it." >&2
      exit 1
    fi
    if ! git -C "$REPO_ROOT" merge-base --is-ancestor origin/main "$rev"; then
      echo "origin/main has work that $BUILD_BRANCH lacks; merge origin/main into it and push first." >&2
      exit 2
    fi
  fi
  if [[ -n "$REQUESTED_REVISION" ]]; then
    requested="$(git -C "$REPO_ROOT" rev-parse --verify --quiet "$REQUESTED_REVISION^{commit}" || true)"
    if [[ "$requested" != "$rev" ]]; then
      echo "SIGMARAIL_BUILD_REVISION=$REQUESTED_REVISION is not origin/$BUILD_BRANCH ($rev); the updater builds only from origin/$BUILD_BRANCH." >&2
      exit 2
    fi
  fi
  EXPORT_DIR="$(mktemp -d "${TMPDIR:-/tmp}/sigmarail-data-updater-main.XXXXXX")"
  trap 'rm -rf "$EXPORT_DIR"' EXIT
  git -C "$REPO_ROOT" archive --format=tar "$rev" | tar -x -C "$EXPORT_DIR"
  # The short form, as deploy-on-merge labels every service. Assigned apart from the export
  # so that a failed rev-parse stops the script (set -e) instead of stamping an empty revision.
  local short
  short="$(git -C "$REPO_ROOT" rev-parse --short=7 "$rev")"
  export SIGMARAIL_BUILD_REVISION="$short"
  MAIN_COMPOSE="$EXPORT_DIR/deploy/compose.primary.yml"
  echo "Building the updater from origin/$BUILD_BRANCH $rev (clean export)."
}

compose_main() {
  docker compose --project-directory "$EXPORT_DIR/deploy" -f "$MAIN_COMPOSE" --profile data-update "$@"
}

# The revision of the image the scheduled updater runs, from its container label; `run` starts
# its one-off container from that image, so it carries the same stamp. "unknown" without one.
running_revision() {
  local id rev=""
  id="$(docker ps -q \
      --filter label=com.docker.compose.project=sigmarail \
      --filter label=com.docker.compose.service=data-updater \
      --filter label=com.docker.compose.oneoff=False | head -1)"
  if [[ -n "$id" ]]; then
    rev="$(docker inspect "$id" --format '{{index .Config.Labels "org.sigmarail.source.revision"}}' 2>/dev/null || true)"
  fi
  echo "${rev:-unknown}"
}

# List SigmaRail load/populate processes in any data-updater container (the scheduler or
# a one-off `run`), including ones started with `docker exec`. Prints one line per process.
updates_in_progress() {
  local id
  [[ -f "$HOLD_FILE" ]] && echo "held ($HOLD_FILE): $(head -1 "$HOLD_FILE")"
  for id in $(docker ps -q \
      --filter label=com.docker.compose.project=sigmarail \
      --filter label=com.docker.compose.service=data-updater); do
    docker exec "$id" python -c '
import os
me = os.getpid()
keys = ("sigmarail.populate", "sigmarail-populate", "sigmarail.load", "sigmarail-load", "sigmarail.intraday_bars", "daily-update.sh")
for pid in os.listdir("/proc"):
    if not pid.isdigit() or int(pid) == me:
        continue
    try:
        cmd = open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\0", b" ").decode().strip()
    except OSError:
        continue
    if any(key in cmd for key in keys):
        print(pid, cmd)
' 2>/dev/null | sed "s/^/$id /"
  done
}

refuse_if_busy() {
  local busy
  busy="$(updates_in_progress)"
  if [[ -n "$busy" ]]; then
    echo "A SigmaRail data update is running; not going to $1 now:" >&2
    sed 's/^/  /' <<<"$busy" >&2
    exit 3
  fi
}

case "${1:-}" in
  up)
    refuse_if_busy "recreate the updater container"
    export_main
    # Build while the old container keeps working, then check again: a job can start during
    # the build, and recreating the container would kill it.
    SIGMARAIL_DATA_UPDATER_CLICKHOUSE_PASSWORD=build-only SIGMARAIL_DATA_UPDATER_SHARADAR_API_KEY=build-only compose_main build data-updater
    load_keychain_secrets
    refuse_if_busy "recreate the updater container"
    compose_main up -d --no-build data-updater
    ;;
  stop)
    refuse_if_busy "stop the updater"
    SIGMARAIL_DATA_UPDATER_CLICKHOUSE_PASSWORD=unused SIGMARAIL_DATA_UPDATER_SHARADAR_API_KEY=unused compose stop data-updater
    SIGMARAIL_DATA_UPDATER_CLICKHOUSE_PASSWORD=unused SIGMARAIL_DATA_UPDATER_SHARADAR_API_KEY=unused compose rm -f data-updater
    ;;
  status)
    SIGMARAIL_DATA_UPDATER_CLICKHOUSE_PASSWORD=unused SIGMARAIL_DATA_UPDATER_SHARADAR_API_KEY=unused compose ps data-updater
    ;;
  logs)
    SIGMARAIL_DATA_UPDATER_CLICKHOUSE_PASSWORD=unused SIGMARAIL_DATA_UPDATER_SHARADAR_API_KEY=unused compose logs -f --tail=100 data-updater
    ;;
  run)
    refuse_if_busy "start another update"
    load_keychain_secrets
    # run builds nothing: it uses the image `up` built, so it takes that revision.
    SIGMARAIL_BUILD_REVISION="$(running_revision)"
    export SIGMARAIL_BUILD_REVISION
    compose run --rm --no-deps data-updater /app/scripts/daily-update.sh
    ;;
  build)
    refuse_if_busy "rebuild the updater image"
    export_main
    SIGMARAIL_DATA_UPDATER_CLICKHOUSE_PASSWORD=build-only SIGMARAIL_DATA_UPDATER_SHARADAR_API_KEY=build-only compose_main build data-updater
    ;;
  *) usage; exit 2 ;;
esac
