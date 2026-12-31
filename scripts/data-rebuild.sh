#!/usr/bin/env bash
# Run a long staging rebuild (a full populate) in its own container, apart from the work folder
# (ADR 0163): the `data-rebuild` service in deploy/compose.primary.yml. It is the data updater's
# image, settings, secrets and volume with no scheduler. Its code is not the work folder's: `start`
# cuts a new branch, rebuild/<UTC time>, from `staging` (or from the branch named) into a git
# worktree beside the repository, and the container mounts that checkout read-only. A branch
# switch, merge or deploy in the work folder therefore does not touch a running rebuild.
#
#   SIGMARAIL_LEAD_DATA_STEP=1 SIGMARAIL_OWNER_APPROVED_REBUILD="<the owner's reason>" \
#     scripts/data-rebuild.sh start [--branch NAME] -- --mode prod --metrics
#   scripts/data-rebuild.sh status     # branch, commit, reason, how long, the log's last line
#   scripts/data-rebuild.sh logs       # follow the rebuild's log
#   SIGMARAIL_LEAD_DATA_STEP=1 scripts/data-rebuild.sh stop   # stop only the rebuild container
#
# A rebuild needs the owner's yes for that run, with the reason: `start` refuses without it and
# prints it as the log's first line. A retry is a new ask. Only the Lead starts one, from the work
# folder, and only when nothing else writes: `start` refuses while a rebuild container or any
# nightly updater container is running, or a data job runs in the development container. While a
# rebuild runs, scripts/data-dev.sh refuses `run`, and scripts/data-updater.sh refuses up and
# run; merges, deploys, reads and code work go on. The checkout is SIGMARAIL_REBUILD_CHECKOUT, by
# default `sigmarail-rebuild` beside the repository; leave it alone while a rebuild runs. Rows
# are stamped rebuild-<commit>.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="$REPO_ROOT/deploy/compose.primary.yml"
IMAGE=sigmarail/data-updater:main

compose() {
  docker compose --project-directory "$REPO_ROOT/deploy" -f "$COMPOSE_FILE" --profile data-rebuild "$@"
}

# The containers of one Compose service; extra arguments go to `docker ps` (-a, a status filter).
service_containers() {
  local service="$1"
  shift
  docker ps -q "$@" \
      --filter label=com.docker.compose.project=sigmarail \
      --filter "label=com.docker.compose.service=$service"
}

lead_only() {
  [[ "${SIGMARAIL_LEAD_DATA_STEP:-}" == 1 ]] || {
    echo "Only the Lead starts or stops a staging rebuild: set SIGMARAIL_LEAD_DATA_STEP=1 (ADR 0133)." >&2
    exit 2
  }
}

# A rebuild is started from the work folder, the one channel to staging; its code is a checkout of its own.
work_folder_only() {
  if [[ "$(git -C "$REPO_ROOT" rev-parse --absolute-git-dir)" != "$(git -C "$REPO_ROOT" rev-parse --path-format=absolute --git-common-dir)" ]]; then
    echo "This is a secondary worktree; a staging rebuild is started from the work folder (ADR 0133)." >&2
    exit 2
  fi
}

# One writer at a time. A rebuild runs for hours, so a nightly updater container that is only
# waiting for its schedule counts as well: it would start its load in the middle of the rebuild.
refuse_if_another_writer() {
  local id jobs=""
  if [[ -n "$(service_containers data-rebuild)" ]]; then
    echo "A rebuild is already running: scripts/data-rebuild.sh status" >&2
    exit 3
  fi
  if [[ -n "$(service_containers data-updater)" ]]; then
    echo "The nightly updater is running; stop it first (scripts/data-updater.sh stop), one writer at a time." >&2
    exit 3
  fi
  for id in $(service_containers data-dev); do
    jobs+="$(docker exec "$id" python -c '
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
        print("data-dev", pid, cmd)
')"$'\n'
  done
  jobs="$(sed '/^$/d' <<<"$jobs")"
  if [[ -n "$jobs" ]]; then
    echo "A data job is running in the development container; one writer at a time:" >&2
    sed 's/^/  /' <<<"$jobs" >&2
    exit 3
  fi
}

# Put the checkout on a new branch cut from $1 and print that branch. The folder is created on
# first use and reused afterwards; it is never the work folder or a folder inside it.
prepare_checkout() {
  local base="$1" commit branch
  commit="$(git -C "$REPO_ROOT" rev-parse --verify --quiet "$base^{commit}")" || {
    echo "No branch or commit named $base to cut the rebuild from." >&2
    exit 2
  }
  # As scripts/data-dev.sh run: the code that writes staging holds everything on origin/main.
  git -C "$REPO_ROOT" fetch --quiet origin main || echo "Could not fetch origin/main; checking against the last fetch." >&2
  if ! git -C "$REPO_ROOT" merge-base --is-ancestor origin/main "$commit"; then
    echo "origin/main has work $base lacks; merge origin/main in first (ADR 0133)." >&2
    exit 2
  fi
  [[ "$CHECKOUT" == /* ]] || { echo "SIGMARAIL_REBUILD_CHECKOUT must be an absolute path." >&2; exit 2; }
  case "$CHECKOUT/" in
    "$REPO_ROOT"/*)
      echo "SIGMARAIL_REBUILD_CHECKOUT is the work folder or inside it; a rebuild runs from a folder of its own." >&2
      exit 2
      ;;
  esac
  branch="rebuild/$(date -u +%Y%m%dT%H%M%SZ)"
  if [[ ! -e "$CHECKOUT" ]]; then
    git -C "$REPO_ROOT" worktree add --quiet -b "$branch" "$CHECKOUT" "$commit" >&2
  else
    if [[ "$(git -C "$CHECKOUT" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" != "$(git -C "$REPO_ROOT" rev-parse --path-format=absolute --git-common-dir)" ]]; then
      echo "$CHECKOUT exists and is not a worktree of this repository; name another folder in SIGMARAIL_REBUILD_CHECKOUT." >&2
      exit 2
    fi
    if [[ -n "$(git -C "$CHECKOUT" status --porcelain)" ]]; then
      echo "$CHECKOUT has uncommitted or untracked files; a rebuild runs committed code only." >&2
      exit 2
    fi
    git -C "$CHECKOUT" switch --quiet -c "$branch" "$commit" >&2
  fi
  echo "$branch"
}

# The newest rebuild container, running or finished, or nothing.
latest() {
  service_containers data-rebuild -a | head -1
}

case "${1:-}" in
  start)
    shift
    base=staging
    if [[ "${1:-}" == --branch ]]; then
      [[ -n "${2:-}" ]] || { echo "--branch needs a branch name." >&2; exit 2; }
      base="$2"
      shift 2
    fi
    if [[ "${1:-}" != -- || $# -lt 2 ]]; then
      echo "start needs the populate arguments after --, e.g. start -- --mode prod --metrics" >&2
      exit 2
    fi
    shift
    owner_reason="${SIGMARAIL_OWNER_APPROVED_REBUILD:-}"
    [[ -n "${owner_reason//[[:space:]]/}" ]] || {
      echo "A database rebuild needs the owner's yes for this run, with the reason (ADR 0163): set SIGMARAIL_OWNER_APPROVED_REBUILD to the owner's reason. A retry is a new ask." >&2
      exit 2
    }
    lead_only
    work_folder_only
    refuse_if_another_writer
    docker image inspect "$IMAGE" >/dev/null 2>&1 || {
      echo "No $IMAGE image; build it from main first: scripts/data-updater.sh build" >&2
      exit 1
    }
    # shellcheck source=scripts/data-secrets.sh
    source "$SCRIPT_DIR/data-secrets.sh"
    [[ -x "$PYTHON_BIN" ]] || { echo "Python environment not found at $PYTHON_BIN. Set SIGMARAIL_CREDENTIALS_PYTHON." >&2; exit 1; }
    CHECKOUT="${SIGMARAIL_REBUILD_CHECKOUT:-$WORKSPACE_ROOT/sigmarail-rebuild}"
    load_keychain_secrets
    refuse_without_route compose data-rebuild
    branch="$(prepare_checkout "$base")"
    export SIGMARAIL_REBUILD_CHECKOUT="$CHECKOUT"
    export SIGMARAIL_BUILD_BRANCH="$branch"
    SIGMARAIL_BUILD_REVISION="rebuild-$(git -C "$CHECKOUT" rev-parse --short=7 HEAD)"
    export SIGMARAIL_BUILD_REVISION SIGMARAIL_OWNER_APPROVED_REBUILD
    # A finished rebuild's container is kept for its log until the next one starts.
    finished="$(service_containers data-rebuild -a --filter status=exited --filter status=created)"
    # shellcheck disable=SC2086
    [[ -z "$finished" ]] || docker rm $finished >/dev/null
    # The secrets step takes a while; check once more that nothing started meanwhile.
    refuse_if_another_writer
    echo "Starting the rebuild from $base as $branch ($SIGMARAIL_BUILD_REVISION) in $CHECKOUT." >&2
    # Only this service, detached: no other container is started, stopped or recreated.
    compose run -d --no-deps data-rebuild "$@"
    ;;
  status)
    id="$(latest)"
    [[ -n "$id" ]] || { echo "No rebuild container."; exit 0; }
    docker inspect "$id" --format 'branch {{index .Config.Labels "org.sigmarail.source.branch"}} at {{index .Config.Labels "org.sigmarail.source.revision"}}{{"\n"}}reason: {{index .Config.Labels "org.sigmarail.rebuild.reason"}}{{"\n"}}started {{.State.StartedAt}}'
    docker ps -a --filter "id=$id" --format 'state: {{.Status}}'
    echo "last log line: $(docker logs --tail 1 "$id" 2>&1)"
    ;;
  logs)
    id="$(latest)"
    [[ -n "$id" ]] || { echo "No rebuild container." >&2; exit 1; }
    docker logs -f --tail=100 "$id"
    ;;
  stop)
    lead_only
    running="$(service_containers data-rebuild)"
    [[ -n "$running" ]] || { echo "No rebuild is running."; exit 0; }
    # Stopped, not removed: its log stays until the next start. No other container is named.
    # shellcheck disable=SC2086
    docker stop $running
    ;;
  *)
    sed -n '2,23p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
