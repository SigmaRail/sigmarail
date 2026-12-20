#!/usr/bin/env bash
# Run the work folder's data code against the staging database, without rebuilding the updater
# image (ADR 0133). It copies src/sigmarail (and the Spec package source) into the running
# data-updater container beside the installed package and runs one module with the copy first
# on the import path. The container's own connection and secrets are used; its installed
# package, and so the scheduled nightly, are untouched.
#
#   SIGMARAIL_LEAD_DATA_STEP=1 scripts/data-dev.sh run sigmarail.populate --mode prod --plan
#   SIGMARAIL_LEAD_DATA_STEP=1 scripts/data-dev.sh sync      # copy only
#   scripts/data-dev.sh status                                # what the copy holds
#
# Only the Lead runs it, one job at a time: `run` refuses while another load or populate runs
# in the container. Rows it writes are stamped dev-<commit>, with -dirty for uncommitted work.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEV_ROOT=/tmp/primary

container() {
  local id
  id="$(docker ps -q \
      --filter label=com.docker.compose.project=sigmarail \
      --filter label=com.docker.compose.service=data-updater \
      --filter label=com.docker.compose.oneoff=False | head -1)"
  [[ -n "$id" ]] || { echo "The data-updater container is not running." >&2; exit 1; }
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
    echo "Only the Lead runs checkout code against staging: set SIGMARAIL_LEAD_DATA_STEP=1 (ADR 0133)." >&2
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

sync() {
  local id="$1" rev
  rev="$(revision)"
  # As root: docker cp leaves the last copy owned by root, which the job's user cannot remove.
  docker exec -u 0 "$id" sh -c "rm -rf $DEV_ROOT && mkdir -p $DEV_ROOT"
  docker cp -q "$REPO_ROOT/src/sigmarail" "$id:$DEV_ROOT/sigmarail"
  docker cp -q "$REPO_ROOT/packages/sigmarail-spec/src/sigmarail_spec" "$id:$DEV_ROOT/sigmarail_spec"
  docker exec -u 0 "$id" sh -c "echo $rev > $DEV_ROOT/REVISION"
  echo "Copied the checkout into the updater at $DEV_ROOT as $rev." >&2
}

# The branch stays close to main: work on origin/main that this branch lacks is merged in first.
refuse_if_behind_main() {
  git -C "$REPO_ROOT" fetch --quiet origin main || echo "Could not fetch origin/main; checking against the last fetch." >&2
  if ! git -C "$REPO_ROOT" merge-base --is-ancestor origin/main HEAD; then
    echo "origin/main has work this branch lacks; merge origin/main in first (ADR 0133)." >&2
    exit 2
  fi
}

refuse_if_busy() {
  local busy
  busy="$(docker exec "$1" python -c '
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
')"
  if [[ -n "$busy" ]]; then
    echo "A data job is running in the updater; one writer at a time:" >&2
    sed 's/^/  /' <<<"$busy" >&2
    exit 3
  fi
}

case "${1:-}" in
  sync)
    lead_only
    work_folder_only
    sync "$(container)"
    ;;
  run)
    lead_only
    [[ -n "${2:-}" ]] || { echo "run needs a module, e.g. run sigmarail.populate --mode prod --plan" >&2; exit 2; }
    shift
    work_folder_only
    refuse_if_behind_main
    id="$(container)"
    refuse_if_busy "$id"
    sync "$id"
    exec docker exec -e "PYTHONPATH=$DEV_ROOT" -e "SIGMARAIL_BUILD_REVISION=$(revision)" "$id" python -m "$@"
    ;;
  status)
    docker exec "$(container)" sh -c "cat $DEV_ROOT/REVISION 2>/dev/null || echo 'no checkout copy in the updater'"
    ;;
  *)
    sed -n '2,13p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
