#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="$REPO_ROOT/deploy/compose.primary.yml"
# The Keychain reads and the settings Compose needs; shared with scripts/data-dev.sh.
# shellcheck source=scripts/data-secrets.sh
source "$SCRIPT_DIR/data-secrets.sh"
# A data job of several steps holds the updater between them (hold/release): while this
# file exists, up, stop and run refuse, and deploy-on-merge defers the updater.
HOLD_FILE="${SIGMARAIL_DATA_UPDATER_HOLD:-/tmp/sigmarail-data-updater.hold}"
# up and build use a clean export of origin/main, never this checkout (#708): the work folder
# holds the current goal's branch. A caller may name the revision it expects (deploy-on-merge
# does); it must be origin/main's commit.
REQUESTED_REVISION="${SIGMARAIL_BUILD_REVISION:-}"

usage() {
  cat <<EOF
SigmaRail Docker data updater

Usage: $0 {up|stop|status|logs|run|build|hold <reason>|release}

up      Build from a clean export of origin/main and start the single scheduled Docker
        updater (weekday 20:00 America/New_York).
stop    Stop and remove only the updater container; preserve its data volume.
status  Show the updater container state.
logs    Follow the updater's Docker logs.
run     Run one immediate update of staging (requires acknowledgement), in the image
        the scheduled updater runs, stamped with its revision.
hold    Keep the updater from being recreated, stopped or run until release (for a multi-step job).
release Remove the hold.
build   Build the updater image from a clean export of origin/main without starting it.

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

compose() {
  docker compose --project-directory "$REPO_ROOT/deploy" -f "$COMPOSE_FILE" --profile data-update "$@"
}

# Export origin/main's tracked files into a temporary folder and point MAIN_COMPOSE at its
# Compose file (#708). The image and the service definition then come from main whatever
# branch, uncommitted or untracked files this checkout holds. The file's `name: sigmarail`
# keeps the Compose project the same.
EXPORT_DIR=""
export_main() {
  if ! git -C "$REPO_ROOT" fetch --quiet origin main; then
    echo "Could not fetch origin/main; not building from a stale or local revision." >&2
    exit 1
  fi
  local rev requested
  rev="$(git -C "$REPO_ROOT" rev-parse --verify 'origin/main^{commit}')"
  if [[ -n "$REQUESTED_REVISION" ]]; then
    requested="$(git -C "$REPO_ROOT" rev-parse --verify --quiet "$REQUESTED_REVISION^{commit}" || true)"
    if [[ "$requested" != "$rev" ]]; then
      echo "SIGMARAIL_BUILD_REVISION=$REQUESTED_REVISION is not origin/main ($rev); the updater builds only from origin/main." >&2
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
  echo "Building the updater from origin/main $rev (clean export)."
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
keys = ("sigmarail.populate", "sigmarail-populate", "sigmarail.load", "sigmarail-load", "sigmarail.intraday_bars", "sigmarail.broker_sync", "sigmarail.exact_returns", "sigmarail-exact-returns", "sigmarail.component_fill", "daily-update.sh")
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

# A staging rebuild runs in its own container (scripts/data-rebuild.sh) for hours; the nightly
# load must not start under it. One writer at a time.
refuse_if_rebuilding() {
  local ids
  ids="$(docker ps -q \
      --filter label=com.docker.compose.project=sigmarail \
      --filter label=com.docker.compose.service=data-rebuild)"
  if [[ -n "$ids" ]]; then
    echo "A staging rebuild is running (scripts/data-rebuild.sh status); not going to $1 now." >&2
    exit 3
  fi
}

case "${1:-}" in
  up)
    refuse_if_busy "recreate the updater container"
    refuse_if_rebuilding "start the updater"
    export_main
    # Build while the old container keeps working, then check again: a job can start during
    # the build, and recreating the container would kill it.
    SIGMARAIL_DATA_UPDATER_CLICKHOUSE_PASSWORD=build-only SIGMARAIL_DATA_UPDATER_SHARADAR_API_KEY=build-only compose_main build data-updater
    load_keychain_secrets
    refuse_without_route compose_main data-updater
    refuse_if_busy "recreate the updater container"
    refuse_if_rebuilding "start the updater"
    # --no-deps: the route mounts its configuration from the folder it is started from, and this
    # export is deleted when the script ends.
    compose_main up -d --no-build --no-deps data-updater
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
    refuse_if_rebuilding "start another update"
    load_keychain_secrets
    refuse_without_route compose data-updater
    # run builds nothing: it uses the image `up` built from origin/main, so it takes that revision.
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
