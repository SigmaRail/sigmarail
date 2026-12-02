#!/bin/sh
# The Docker slot that live LEAN backtests and LEAN or end-to-end test runs share (#197).
#
#   scripts/docker-slot.sh acquire <owner> [wait-seconds] [hold-seconds]
#   scripts/docker-slot.sh release <owner>
#   scripts/docker-slot.sh status
#
# The slot is the Docker network sigmarail-lean-slot: creating a network whose name exists
# fails, so taking it is atomic for every process on this Docker, the backtest worker's
# container included. src/sigmarail_lab/docker_slot.py is the worker's side of the same
# protocol and describes it.
#
# acquire waits up to wait-seconds (default 0) and exits 3 if the slot stays busy. A test
# run's slot is held until hold-seconds (default 7200) after it was taken. A live backtest's
# slot is held while its LEAN container runs. A slot whose holder is gone, or that has no
# labels, is removed by the network ID that was inspected. release removes the slot only if
# <owner> holds it.
set -eu

NET=sigmarail-lean-slot
L=org.sigmarail.slot
# Matches LIVE_START_GRACE_SECONDS in src/sigmarail_lab/docker_slot.py.
LIVE_START_GRACE=600

# One line: id|holder|owner|since|container|expires|end, or nothing when the slot is free.
# The trailing "end" keeps empty label fields from being dropped when the line is split.
inspect_slot() {
  docker network inspect "$NET" --format \
    "{{.Id}}|{{index .Labels \"$L.holder\"}}|{{index .Labels \"$L.owner\"}}|{{index .Labels \"$L.since\"}}|{{index .Labels \"$L.container\"}}|{{index .Labels \"$L.expires\"}}|end" \
    2>/dev/null | sed 's/<no value>//g' || true
}

num() { case "$1" in ''|*[!0-9]*) echo 0 ;; *) echo "$1" ;; esac; }

# Exit status 0 when the slot described by "$@" (id holder owner since container expires)
# has no live holder any more.
stale() {
  _holder=${2:-} _since=$(num "${4:-}") _container=${5:-} _expires=$(num "${6:-}") _now=$(date +%s)
  case "$_holder" in
    live)
      if [ -n "$_container" ] && [ "$(docker inspect -f '{{.State.Running}}' "$_container" 2>/dev/null || true)" = true ]; then
        return 1
      fi
      [ $((_now - _since)) -gt "$LIVE_START_GRACE" ]
      ;;
    test) [ "$_expires" -lt "$_now" ] ;;
    *) return 0 ;;  # no or unknown labels
  esac
}

case "${1:-}" in
  acquire)
    OWNER=${2:?owner required}
    WAIT=${3:-0}
    HOLD=${4:-7200}
    case "$WAIT$HOLD" in *[!0-9]*) echo "wait and hold must be seconds" >&2; exit 2 ;; esac
    case "$OWNER" in *" "*|*"|"*) echo "owner must not contain spaces or |" >&2; exit 2 ;; esac
    WAITED=0
    MISSES=0
    while :; do
      NOW=$(date +%s)
      if docker network create --label "$L.holder=test" --label "$L.owner=$OWNER" \
          --label "$L.since=$NOW" --label "$L.expires=$((NOW + HOLD))" "$NET" >/dev/null 2>&1; then
        if [ "$WAITED" -gt 0 ]; then echo "Docker slot free after ${WAITED}s; taken by $OWNER." >&2; fi
        exit 0
      fi
      S=$(inspect_slot)
      if [ -z "$S" ]; then
        # Released between create and inspect, or Docker itself refuses: don't spin.
        MISSES=$((MISSES + 1))
        if [ "$MISSES" -ge 3 ]; then echo "Could not create or inspect the Docker slot network $NET" >&2; exit 2; fi
        continue
      fi
      MISSES=0
      OLDIFS=$IFS; IFS='|'
      # shellcheck disable=SC2086
      set -- $S
      IFS=$OLDIFS
      ID=${1:-} WHO="${2:-unlabelled} ${3:-?}"
      if stale "$@"; then
        echo "Removing the stale Docker slot held by: $WHO" >&2
        docker network rm "$ID" >/dev/null 2>&1 || true
        continue
      fi
      if [ "$WAITED" -ge "$WAIT" ]; then
        echo "Docker slot busy; held by: $WHO" >&2
        exit 3
      fi
      echo "Docker slot held by $WHO; waited ${WAITED}s of ${WAIT}s." >&2
      sleep 15
      WAITED=$((WAITED + 15))
    done
    ;;
  release)
    OWNER=${2:?owner required}
    S=$(inspect_slot)
    if [ -n "$S" ]; then
      OLDIFS=$IFS; IFS='|'
      # shellcheck disable=SC2086
      set -- $S
      IFS=$OLDIFS
      if [ "${3:-}" = "$OWNER" ]; then docker network rm "${1:-}" >/dev/null 2>&1 || true; fi
    fi
    ;;
  status)
    S=$(inspect_slot)
    if [ -n "$S" ]; then echo "held: $S"; else echo "free"; fi
    ;;
  *)
    sed -n '2,17p' "$0" >&2
    exit 2
    ;;
esac
