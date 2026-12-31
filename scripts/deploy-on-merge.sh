#!/bin/bash
# PAUSED: nothing runs this script. The Lead rebuilds staging by hand, and this script moves the
# work folder to main, which the work folder rule (ADR 0133) does not allow. Do not start it.
#
# Deploy what merged: rebuild only the live services whose source changed since the revision
# they run, verify each one, roll back a failed one, and log the result on the Operator issue.
#
#   scripts/deploy-on-merge.sh [--dry-run] [--verbose] [--force] [service ...]
#
# --force redeploys the named services even when their source hasn't changed; the busy
# checks still apply.
#
# Runs from the primary checkout (~/FinanceProjects/sigmarail), which it fast-forwards to
# origin/main first. With no services named, it checks every live service. A service that is
# busy (a live backtest in the worker, any job besides the scheduler in the data updater, or
# the nightly's start window) is deferred, not forced: the next run picks it up.
#
# The launchd agent org.sigmarail.operator (deploy/launchd/, installed by
# scripts/install-operator-agent.sh) runs this every two minutes on the production machine.
# Run it by hand the same way; the lock keeps two deploys from overlapping. It prints only
# when it does or defers something, unless given --verbose.
#
# At the end of a run, still holding the lock, it prunes the Docker build cache to
# SIGMARAIL_BUILD_CACHE_CAP (default 60GB) and removes dangling images, at most once every
# 6 hours and never while the Docker slot is held or a test or LEAN container runs (#657).
#
# Exit codes: 0 deployed or nothing to do, 1 a service failed verification, 2 usage or
# checkout problem, 3 some services were deferred because they were busy.

set -uo pipefail

# The App's gh and git: this script posts as the App, never with a person's login (#1590).
APP_BIN="$HOME/.config/sigmarail-build/bin"
if [ ! -x "$APP_BIN/gh" ] || [ ! -x "$APP_BIN/git" ]; then
  echo "deploy: the SigmaRail App's gh and git are not in $APP_BIN; refusing to run with a person's login" >&2
  exit 2
fi

# Run from a private copy: the fast-forward below may rewrite this file while bash reads it.
if [ -z "${SIGMARAIL_DEPLOY_COPY:-}" ]; then
  copy="$(mktemp /tmp/sigmarail-deploy-on-merge.XXXXXX)" || exit 2
  cp "$0" "$copy" && chmod +x "$copy" || exit 2
  SIGMARAIL_DEPLOY_COPY="$copy" exec /bin/bash "$copy" "$@"
fi
export PATH="$APP_BIN:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"

REPO="${SIGMARAIL_PRIMARY_CHECKOUT:-$HOME/FinanceProjects/sigmarail}"
COMPOSE_FILE="$REPO/deploy/compose.primary.yml"
OPERATOR_ISSUE="${SIGMARAIL_OPERATOR_ISSUE:-121}"
GH_REPO="${SIGMARAIL_GH_REPO:-SigmaRail/sigmarail}"
# /tmp, not $TMPDIR: launchd and a login shell must see the same lock.
LOCK_DIR="/tmp/sigmarail-deploy.lock"
SLOT="$REPO/scripts/docker-slot.sh"
ALL_SERVICES="backend backtest-worker mcp-server mcp-gateway data-updater"

DRY_RUN=0
VERBOSE=0
FORCE=0
REQUESTED=""
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1; VERBOSE=1 ;;
    --verbose) VERBOSE=1 ;;
    --force) FORCE=1 ;;
    -h|--help) sed -n '2,25p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) echo "unknown option: $arg" >&2; exit 2 ;;
    *) REQUESTED="$REQUESTED $arg" ;;
  esac
done
SERVICES="${REQUESTED:-$ALL_SERVICES}"

say() { echo "$(date '+%Y-%m-%d %H:%M:%S') deploy: $*"; }
DEFER_NOTES=""
# A deferral is printed when it first happens, not again every run while it lasts.
defer() { DEFER_NOTES="$DEFER_NOTES$*
"; deferred=1; deferred_list="$deferred_list $svc"; }
note() { [ "$VERBOSE" = 1 ] && say "$@"; return 0; }

# The paths each image is built from: its Dockerfile's COPY sources, plus the Compose file.
service_paths() {
  case "$1" in
    backend) echo "packages/backend packages/sigmarail-spec src/sigmarail src/sigmarail_lab studio/api studio/screens studio/sigmarail_studio_mcp packages/webapp-libs packages/webapp/package.json packages/workers/package.json packages/contentful/package.json packages/infra packages/internal patches pnpm-lock.yaml pnpm-workspace.yaml package.json nx.json tsconfig.base.json" ;;
    backtest-worker) echo "packages/backtest-worker packages/backend packages/sigmarail-spec src/sigmarail src/sigmarail_lab studio/api studio/screens studio/sigmarail_studio_mcp trading_lab deploy/lean" ;;
    mcp-server) echo "packages/mcp-server packages/webapp-libs/webapp-api-client/graphql/schema" ;;
    mcp-gateway) echo "packages/mcp-gateway" ;;
    data-updater) echo "deploy/data-updater.Dockerfile packages/sigmarail-spec src pyproject.toml README.md scripts/daily-update.sh" ;;
    *) return 1 ;;
  esac
}

image_of() { echo "sigmarail/$([ "$1" = mcp-server ] && echo apollo-mcp || echo "$1"):main"; }
container_of() { echo "sigmarail-$1-1"; }
running_revision() {
  docker inspect "$(container_of "$1")" --format '{{index .Config.Labels "org.sigmarail.source.revision"}}' 2>/dev/null
}

# Why a service can't be recreated now, or nothing.
busy_reason() {
  case "$1" in
    backtest-worker)
      # Defer the worker before its image is built while anyone holds the Docker slot: a
      # live backtest, or a CI or local test run (#503). The probe takes the slot the way
      # take_slot does, so a stale holder is cleared rather than deferring forever, and
      # gives it straight back. take_slot is still the real check before the recreate. The
      # reason names only the holder's kind, so it reads the same every run and the
      # deferral is printed once. A kill between the probe's acquire and release leaves the
      # slot held for at most its 60 s hold, after which the next acquirer clears it. A dry
      # run only reads the slot's status and changes nothing.
      local rc holder
      if [ "$DRY_RUN" = 1 ]; then
        case "$("$SLOT" status 2>/dev/null)" in held:*) rc=3 ;; *) rc=0 ;; esac
      else
        "$SLOT" acquire deploy-probe 0 60 >/dev/null 2>&1
        rc=$?
      fi
      if [ "$rc" = 0 ] && [ "$DRY_RUN" != 1 ]; then
        "$SLOT" release deploy-probe >/dev/null 2>&1
      elif [ "$rc" = 3 ]; then
        holder="$("$SLOT" status 2>/dev/null | sed -n 's/^held: [^|]*|\([^|]*\)|.*/\1/p')"
        case "$holder" in
          live) echo "a live backtest holds the Docker slot" ;;
          "") echo "the Docker slot is held" ;;
          *) echo "a $holder run holds the Docker slot" ;;
        esac
      fi
      ;;
    data-updater)
      local top procs hold="${SIGMARAIL_DATA_UPDATER_HOLD:-/tmp/sigmarail-data-updater.hold}"
      [ -f "$hold" ] && echo "a job holds the data updater: $(head -1 "$hold")"
      # docker top needs a pid column; anything besides the scheduler is a job in progress.
      if ! top="$(docker top "$(container_of data-updater)" -eo pid,args 2>/dev/null)"; then
        echo "can't list the data updater's processes"; return
      fi
      procs="$(printf '%s\n' "$top" | sed 1d | sed 's/^ *[0-9][0-9]* *//' | grep -v 'sigmarail.scheduler' | grep -v '^$')"
      [ -n "$procs" ] && echo "the data updater is running: $(printf '%s' "$procs" | head -1)"
      local hhmm dow
      hhmm="$(TZ=America/New_York date +%H%M)"; dow="$(TZ=America/New_York date +%u)"
      if [ "$dow" -le 5 ] && [ "$hhmm" -ge 1945 ] && [ "$hhmm" -le 2015 ]; then
        echo "the nightly update starts at 20:00 America/New_York"
      fi
      ;;
  esac
}

http_ok() {
  local code
  code="$(curl -s -o /dev/null -m 10 -w '%{http_code}' "$1" || true)"
  [ -n "$code" ] && [ "$code" != 000 ] && [ "$code" -lt 500 ]
}

# Running, not restarting, on the expected revision, and answering where it publishes a port.
verify() {
  local svc="$1" rev="$2" c state restarts label i
  c="$(container_of "$svc")"
  for i in 1 2 3 4 5 6 7 8 9 10 11 12; do
    state="$(docker inspect "$c" --format '{{.State.Status}}' 2>/dev/null)"
    restarts="$(docker inspect "$c" --format '{{.RestartCount}}' 2>/dev/null)"
    label="$(running_revision "$svc")"
    if [ "$state" = running ] && [ "$restarts" = 0 ] && [ "$label" = "$rev" ]; then
      case "$svc" in
        backend) http_ok http://127.0.0.1:5001/ && return 0 ;;
        mcp-gateway) http_ok http://127.0.0.1:8003/health && return 0 ;;
        *) return 0 ;;
      esac
    fi
    sleep 10
  done
  echo "state=$state restarts=$restarts revision=$label"
  return 1
}

# The worker starts a LEAN container only while it holds the Docker slot (#197), so holding
# the slot while the worker is recreated means no backtest can start or be cut off mid-deploy.
# The second argument is how long the slot is held at most (default 1800 s); after that,
# the next acquirer may clear it as stale.
SLOT_OWNER=""
take_slot() {
  SLOT_OWNER="deploy-$1"
  "$SLOT" acquire "$SLOT_OWNER" 0 "${2:-1800}" 2>/dev/null || { SLOT_OWNER=""; return 1; }
}
give_slot() { [ -n "$SLOT_OWNER" ] && "$SLOT" release "$SLOT_OWNER" >/dev/null 2>&1; SLOT_OWNER=""; }

# Backtest runs the worker has claimed in Postgres; anything but a number counts as busy.
claimed_runs() {
  docker exec "$(container_of backend)" python manage.py shell -c \
    "from apps.sigmarail_bridge.models import WorkspaceBacktestReference as W; print(W.objects.filter(status='running').count())" \
    2>/dev/null | tail -1 | grep -E '^[0-9]+$' || echo unknown
}

compose_build() {
  local rev="$1"; shift
  ( cd "$REPO" && env -u SIGMARAIL_LEAN_IMAGE SIGMARAIL_BUILD_REVISION="$rev" \
      docker compose -p sigmarail -f "$COMPOSE_FILE" build "$@" )
}

compose_up() {
  local rev="$1"; shift
  ( cd "$REPO" && env -u SIGMARAIL_LEAN_IMAGE SIGMARAIL_BUILD_REVISION="$rev" \
      docker compose -p sigmarail -f "$COMPOSE_FILE" up -d "$@" )
}

route_running() {
  [ -n "$(docker ps -q --filter status=running \
      --filter label=com.docker.compose.project=sigmarail \
      --filter label=com.docker.compose.service=clickhouse-route \
      --filter label=com.docker.compose.oneoff=False)" ]
}

# Services are recreated with --no-deps, so their route to ClickHouse is started here if it is
# down (#1269). A running one is left alone: recreating it cuts every query.
ensure_route() {
  route_running && return 0
  compose_up "$1" --no-deps --no-recreate clickhouse-route || return 1
  sleep 3  # long enough for a bad configuration to stop it
  route_running
}

log_issue() {
  [ "$DRY_RUN" = 1 ] && { say "(dry run, not posted) $1"; return; }
  gh issue comment "$OPERATOR_ISSUE" --repo "$GH_REPO" --body "$1" >/dev/null 2>&1 \
    || say "could not post to #$OPERATOR_ISSUE: $1"
}

# Build-cache cleanup (#657). The Docker build cache grows without limit, and a prune by hand
# during a deploy left a recreated container Dead. So this script prunes, at the end of a run
# and still holding the deploy lock, at most once every PRUNE_INTERVAL seconds. It keeps
# BUILD_CACHE_CAP of build cache and removes dangling images only: never `-a` on images,
# never containers or volumes.
PRUNE_STAMP="/tmp/sigmarail-deploy.pruned"
PRUNE_INTERVAL=21600
BUILD_CACHE_CAP="${SIGMARAIL_BUILD_CACHE_CAP:-60GB}"

# Seconds until the next prune is due; 0 when it is due now.
prune_wait() {
  local last now
  last="$(head -1 "$PRUNE_STAMP" 2>/dev/null)"
  case "$last" in ''|*[!0-9]*) echo 0; return ;; esac
  now="$(date +%s)"
  if [ $((now - last)) -ge "$PRUNE_INTERVAL" ] || [ "$last" -gt "$now" ]; then echo 0
  else echo $((PRUNE_INTERVAL - (now - last))); fi
}

# Why the build cache can't be pruned now, or nothing: a test or LEAN container runs.
prune_blocker() {
  local names
  if ! names="$(docker ps --filter label=org.sigmarail.purpose=test --format '{{.Names}}' 2>/dev/null)"; then
    echo "can't list containers"; return
  fi
  [ -n "$names" ] && { echo "a test container is running"; return; }
  if ! names="$(docker ps --filter name=lean_cli_ --format '{{.Names}}' 2>/dev/null)"; then
    echo "can't list containers"; return
  fi
  printf '%s\n' "$names" | grep '^lean_cli_' >/dev/null && echo "a LEAN container is running"
}

# The size from the last "Total" line of a prune's output, or 0B.
reclaimed() { printf '%s\n' "$1" | sed -n 's/^Total[^:]*:[[:space:]]*//p' | tail -1 | grep . || echo 0B; }

prune_build_cache() {
  local left reason out rc cache images
  left="$(prune_wait)"
  if [ "$left" != 0 ]; then note "prune: not due for $((left / 60)) min"; return 0; fi
  if [ "$DRY_RUN" = 1 ]; then
    case "$("$SLOT" status 2>/dev/null)" in held:*) reason="the Docker slot is held" ;; *) reason="" ;; esac
    [ -n "$reason" ] || reason="$(prune_blocker)"
    if [ -n "$reason" ]; then say "prune: would skip, $reason"
    else say "prune: would run docker builder prune -f --max-used-space $BUILD_CACHE_CAP; docker image prune -f"; fi
    return 0
  fi
  # Hold the Docker slot while pruning, so no backtest or slot-taking test run starts during
  # it. Taking the slot clears a stale holder; a live one makes this skip until a later run.
  # The 2 h hold outlasts a large first prune; the slot is given back as soon as it ends.
  if ! take_slot prune 7200; then note "prune: skipped, the Docker slot is held"; return 0; fi
  reason="$(prune_blocker)"
  if [ -n "$reason" ]; then give_slot; note "prune: skipped, $reason"; return 0; fi
  # Stamped before running, so a failing prune is retried, and reported, once per interval.
  date +%s > "$PRUNE_STAMP"
  out="$(docker builder prune -f --max-used-space "$BUILD_CACHE_CAP" 2>&1)"; rc=$?
  if [ "$rc" != 0 ]; then
    give_slot
    log_issue "Build-cache prune failed (exit $rc): $(printf '%s\n' "$out" | grep . | tail -1)"
    return 0
  fi
  cache="$(reclaimed "$out")"
  out="$(docker image prune -f 2>&1)"; rc=$?
  give_slot
  if [ "$rc" != 0 ]; then
    say "prune: build cache reclaimed $cache (cap $BUILD_CACHE_CAP)"
    log_issue "Dangling-image prune failed (exit $rc): $(printf '%s\n' "$out" | grep . | tail -1)"
    return 0
  fi
  images="$(reclaimed "$out")"
  say "prune: build cache reclaimed $cache (cap $BUILD_CACHE_CAP), dangling images reclaimed $images"
}

# One deploy at a time, across the workflow and hand runs.
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  holder="$(cat "$LOCK_DIR/pid" 2>/dev/null)"
  if [ -n "$holder" ] && kill -0 "$holder" 2>/dev/null; then
    note "another deploy (pid $holder) is running; leaving this to it"
    exit 3
  fi
  rm -rf "$LOCK_DIR" && mkdir "$LOCK_DIR" || exit 2
fi
echo $$ > "$LOCK_DIR/pid"
trap 'give_slot; rm -rf "$LOCK_DIR"; rm -f "${SIGMARAIL_DEPLOY_COPY:-}"' EXIT

# Bring the primary checkout to origin/main; never anything but a fast-forward.
if [ "$(git -C "$REPO" rev-parse --abbrev-ref HEAD)" != main ]; then
  say "the primary checkout is not on main; refusing"; exit 2
fi
git -C "$REPO" fetch -q origin main || { say "git fetch failed"; exit 2; }
if [ "$DRY_RUN" = 0 ]; then
  git -C "$REPO" merge --ff-only -q origin/main || { say "the primary checkout can't fast-forward to origin/main"; exit 2; }
fi
NEW="$(git -C "$REPO" rev-parse --short=7 origin/main)"
note "origin/main is $NEW"

failed=0; deferred=0; done_list=""; deferred_list=""; failed_list=""
for svc in $SERVICES; do
  paths="$(service_paths "$svc")" || { say "unknown service: $svc"; exit 2; }
  docker inspect "$(container_of "$svc")" >/dev/null 2>&1 || { note "$svc: not running here; skipped"; continue; }
  old="$(running_revision "$svc")"
  if [ -n "$old" ] && git -C "$REPO" cat-file -e "$old^{commit}" 2>/dev/null; then
    # shellcheck disable=SC2086
    changed="$(git -C "$REPO" diff --name-only "$old" origin/main -- $paths deploy/compose.primary.yml | head -5)"
    if [ -z "$changed" ]; then
      [ "$FORCE" = 1 ] || { note "$svc: up to date at $old"; continue; }
      changed="(forced)"
    fi
  else
    changed="(running revision '${old:-none}' unknown)"
  fi
  # One line, however many reasons there are.
  reason="$(busy_reason "$svc" | sed '/^$/d' | paste -sd ';' - | sed 's/;/; /g')"
  if [ -n "$reason" ]; then
    defer "$svc: deferred, $reason"; continue
  fi
  say "$svc: $old -> $NEW; changed: $(echo $changed)"
  [ "$DRY_RUN" = 1 ] && { done_list="$done_list $svc"; continue; }

  if ! ensure_route "$NEW"; then
    failed=1; failed_list="$failed_list $svc"
    log_issue "Deploy $NEW: \`clickhouse-route\` is not running; \`$svc\` still runs $old."
    continue
  fi

  image="$(image_of "$svc")"
  before="$(docker inspect "$(container_of "$svc")" --format '{{.Image}}' 2>/dev/null)"

  if [ "$svc" = data-updater ]; then
    # data-updater.sh builds, then checks again right before it recreates the container, and
    # refuses (exit 3) when an update runs or a job holds the updater.
    ( cd "$REPO" && SIGMARAIL_BUILD_REVISION="$NEW" scripts/data-updater.sh up )
    rc=$?
    if [ "$rc" = 3 ]; then
      defer "$svc: deferred, an update started"; continue
    elif [ "$rc" != 0 ]; then
      failed=1; failed_list="$failed_list $svc"
      log_issue "Deploy $NEW: \`data-updater.sh up\` exited $rc; the updater still runs $old."
      continue
    fi
  else
    # Build first, while the old container keeps serving; a failed build changes nothing.
    if ! compose_build "$NEW" "$svc"; then
      failed=1; failed_list="$failed_list $svc"
      log_issue "Deploy $NEW: building \`$svc\` failed; it still runs $old."
      continue
    fi
    if [ "$svc" = backtest-worker ]; then
      # Hold the slot so no LEAN container can start, then make sure no run is claimed:
      # a claimed run would be failed as an orphan when the worker restarts.
      if ! take_slot "$NEW"; then
        defer "$svc: deferred, the Docker slot is held"; continue
      fi
      claimed="$(claimed_runs)"
      if [ "$claimed" != 0 ]; then
        give_slot
        defer "$svc: deferred, ${claimed:-an unknown number of} backtest run(s) claimed"; continue
      fi
    fi
    compose_up "$NEW" --no-build --no-deps "$svc"
  fi

  if detail="$(verify "$svc" "$NEW")"; then
    done_list="$done_list $svc"
  else
    failed=1; failed_list="$failed_list $svc"
    say "$svc: failed verification ($detail)"
    after="$(docker inspect "$(container_of "$svc")" --format '{{.Image}}' 2>/dev/null)"
    if [ "$svc" != data-updater ] && [ -n "$old" ] && [ -n "$before" ] && [ "$after" != "$before" ]; then
      docker image tag "$before" "$image"
      compose_up "$old" --no-build --no-deps "$svc"
      if verify "$svc" "$old" >/dev/null; then
        log_issue "Deploy $NEW: \`$svc\` failed verification ($detail) and was rolled back to $old, which verifies."
      else
        log_issue "Deploy $NEW: \`$svc\` failed verification ($detail); the rollback to $old also failed. Needs a person."
      fi
    else
      log_issue "Deploy $NEW: \`$svc\` failed verification ($detail); not rolled back automatically."
    fi
  fi
  [ "$svc" = backtest-worker ] && give_slot
done

if [ -n "$done_list" ]; then
  prs="$(git -C "$REPO" log --merges --format=%s "$NEW~20..$NEW" 2>/dev/null | sed -n 's/^Merge pull request \(#[0-9]*\).*/\1/p' | head -8 | tr '\n' ' ')"
  names=""; for s in $done_list; do names="$names \`$s\`"; done
  log_issue "Deployed $NEW to$names — verified running on the new revision. Recent merges: ${prs:-none}."
fi
DEFER_STATE=/tmp/sigmarail-deploy.deferred
if [ -n "$DEFER_NOTES" ]; then
  if [ "$VERBOSE" = 1 ] || [ "$DEFER_NOTES" != "$(cat "$DEFER_STATE" 2>/dev/null)
" ]; then
    printf '%s' "$DEFER_NOTES" | while IFS= read -r line; do [ -n "$line" ] && say "$line (retrying every run)"; done
  fi
  [ "$DRY_RUN" = 0 ] && printf '%s' "$DEFER_NOTES" > "$DEFER_STATE"
else
  rm -f "$DEFER_STATE"
fi
# Every build and recreate above has finished; the lock is still held until exit.
give_slot
prune_build_cache
[ "$failed" = 1 ] && exit 1
[ "$deferred" = 1 ] && exit 3
exit 0
