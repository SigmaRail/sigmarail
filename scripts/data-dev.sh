#!/usr/bin/env bash
# Run the work folder's data code against the staging database (ADR 0133), in the development
# container: the `data-dev` service in deploy/compose.primary.yml. It is the data updater's
# image, settings and secrets with no scheduler, and it mounts this folder's src/sigmarail and
# Spec package source read-only, first on the import path. A job there runs exactly what the
# work folder holds, with nothing copied. The nightly updater is a separate container, always
# built from main, and is never used for development.
#
#   SIGMARAIL_LEAD_DATA_STEP=1 scripts/data-dev.sh up        # start the container
#   SIGMARAIL_LEAD_DATA_STEP=1 scripts/data-dev.sh run sigmarail.populate --mode prod --plan
#   SIGMARAIL_LEAD_DATA_STEP=1 scripts/data-dev.sh stop      # remove it; the volume stays
#   scripts/data-dev.sh status                                # is it up, and what would run
#
# Only the Lead runs it, from the work folder, one job at a time: `run` refuses while a load or
# populate runs in this container or in the nightly updater. Rows it writes are stamped
# dev-<commit>, with -dirty for uncommitted work. The image holds the installed dependencies;
# after a dependency change on main, rebuild it (scripts/data-updater.sh build) and `up` again.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="$REPO_ROOT/deploy/compose.primary.yml"
IMAGE=sigmarail/data-updater:main

compose() {
  docker compose --project-directory "$REPO_ROOT/deploy" -f "$COMPOSE_FILE" --profile data-dev "$@"
}

# The running container of one Compose service, or nothing.
service_container() {
  docker ps -q \
      --filter label=com.docker.compose.project=sigmarail \
      --filter "label=com.docker.compose.service=$1" \
      --filter label=com.docker.compose.oneoff=False | head -1
}

# The container reaches ClickHouse through the clickhouse-route service (#1269) unless
# SIGMARAIL_CLICKHOUSE_ADDR names another address. `up` starts one service only, so the route
# has to be running already. Compose is asked for the address, because the override may come
# from this shell or from Compose's own .env file.
refuse_without_route() {
  local config
  config="$(compose config data-dev)"
  grep -Eq '^ *SIGMARAIL_DATABASE_HOST: "?clickhouse-route"?$' <<<"$config" || return 0
  [[ -n "$(service_container clickhouse-route)" ]] || {
    echo "clickhouse-route is not running, so the development container could not reach ClickHouse (#1269)." >&2
    echo "Start it first: docker compose -f deploy/compose.primary.yml up -d --no-deps clickhouse-route" >&2
    echo "Or set SIGMARAIL_CLICKHOUSE_ADDR to an address the container can reach." >&2
    exit 1
  }
}

container() {
  local id
  id="$(service_container data-dev)"
  [[ -n "$id" ]] || { echo "The development container is not running: scripts/data-dev.sh up" >&2; exit 1; }
  echo "$id"
}

revision() {
  local rev
  rev="dev-$(git -C "$REPO_ROOT" rev-parse --short=7 HEAD)"
  if [[ -n "$(git -C "$REPO_ROOT" status --porcelain -- src packages/sigmarail-spec/src)" ]]; then
    rev="$rev-dirty"
  fi
  echo "$rev"
}

lead_only() {
  [[ "${SIGMARAIL_LEAD_DATA_STEP:-}" == 1 ]] || {
    echo "Only the Lead runs work-folder code against staging: set SIGMARAIL_LEAD_DATA_STEP=1 (ADR 0133)." >&2
    exit 2
  }
}

# The work folder is the one channel that writes to staging; a secondary worktree is not it.
work_folder_only() {
  if [[ "$(git -C "$REPO_ROOT" rev-parse --absolute-git-dir)" != "$(git -C "$REPO_ROOT" rev-parse --path-format=absolute --git-common-dir)" ]]; then
    echo "This is a secondary worktree; only the work folder writes to staging (ADR 0133). Write to a test ClickHouse here." >&2
    exit 2
  fi
}

# The branch stays close to main: work on origin/main that this branch lacks is merged in first.
refuse_if_behind_main() {
  git -C "$REPO_ROOT" fetch --quiet origin main || echo "Could not fetch origin/main; checking against the last fetch." >&2
  if ! git -C "$REPO_ROOT" merge-base --is-ancestor origin/main HEAD; then
    echo "origin/main has work this branch lacks; merge origin/main in first (ADR 0133)." >&2
    exit 2
  fi
}

# One writer at a time. Every container of the named services is checked, one-off ones too:
# `scripts/data-updater.sh run` does its work in a one-off data-updater container.
refuse_if_busy() {
  local service id busy=""
  for service in "$@"; do
    for id in $(docker ps -q \
        --filter label=com.docker.compose.project=sigmarail \
        --filter "label=com.docker.compose.service=$service"); do
    busy+="$(docker exec "$id" python -c '
import os
import sys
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
        print(sys.argv[1], pid, cmd)
' "$service")"$'\n'
    done
  done
  busy="$(sed '/^$/d' <<<"$busy")"
  if [[ -n "$busy" ]]; then
    echo "A data job is running; one writer at a time:" >&2
    sed 's/^/  /' <<<"$busy" >&2
    exit 3
  fi
}

case "${1:-}" in
  up)
    lead_only
    work_folder_only
    docker image inspect "$IMAGE" >/dev/null 2>&1 || {
      echo "No $IMAGE image; build it from main first: scripts/data-updater.sh build" >&2
      exit 1
    }
    # shellcheck source=scripts/data-secrets.sh
    source "$SCRIPT_DIR/data-secrets.sh"
    [[ -x "$PYTHON_BIN" ]] || { echo "Python environment not found at $PYTHON_BIN. Set SIGMARAIL_CREDENTIALS_PYTHON." >&2; exit 1; }
    load_keychain_secrets
    refuse_without_route
    # A changed setting or secret recreates the container, which would kill a job in it.
    refuse_if_busy data-dev
    # Only this service: the nightly updater and every other container are left as they are.
    compose up -d --no-build --no-deps data-dev
    ;;
  stop)
    lead_only
    refuse_if_busy data-dev
    export SIGMARAIL_DATA_UPDATER_CLICKHOUSE_PASSWORD=unused SIGMARAIL_DATA_UPDATER_SHARADAR_API_KEY=unused SIGMARAIL_DATA_UPDATER_ALPACA_CREDENTIALS=unused
    compose stop data-dev
    compose rm -f data-dev
    ;;
  run)
    lead_only
    [[ -n "${2:-}" ]] || { echo "run needs a module, e.g. run sigmarail.populate --mode prod --plan" >&2; exit 2; }
    shift
    work_folder_only
    refuse_if_behind_main
    id="$(container)"
    refuse_if_busy data-dev data-updater
    echo "Running the work folder's code as $(revision)." >&2
    exec docker exec -e "SIGMARAIL_BUILD_REVISION=$(revision)" "$id" python -m "$@"
    ;;
  status)
    id="$(service_container data-dev)"
    if [[ -n "$id" ]]; then
      echo "The development container is up; a run now would be stamped $(revision)."
    else
      echo "The development container is not running."
    fi
    ;;
  *)
    sed -n '2,17p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
