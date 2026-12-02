#!/bin/sh
# The Docker slot that live LEAN backtests and LEAN or end-to-end test runs share (#197).
#
#   scripts/docker-slot.sh acquire <owner> [wait-seconds] [hold-seconds]
#   scripts/docker-slot.sh release <owner>
#   scripts/docker-slot.sh status
#
# The slot is the Docker network sigmarail-lean-slot: creating a network whose name exists
# fails, so taking it is atomic for every process on this Docker, the backtest worker's
# container included. Labels record the holder (live or test), the owner and when a waiter
# may treat it as abandoned. src/sigmarail_lab/docker_slot.py is the worker's side of the
# same protocol.
#
# acquire waits up to wait-seconds (default 0) and exits 3 if the slot stays busy. A test
# run holds the slot for at most hold-seconds (default 7200). release removes the slot only
# if <owner> holds it.
set -eu

NET=sigmarail-lean-slot
L=org.sigmarail.slot

holder() {
  docker network inspect "$NET" --format \
    "{{index .Labels \"$L.holder\"}} {{index .Labels \"$L.owner\"}} {{index .Labels \"$L.expires\"}}" 2>/dev/null || true
}

case "${1:-}" in
  acquire)
    OWNER=${2:?owner required}
    WAIT=${3:-0}
    HOLD=${4:-7200}
    case "$WAIT$HOLD" in *[!0-9]*) echo "wait and hold must be seconds" >&2; exit 2 ;; esac
    case "$OWNER" in *" "*) echo "owner must not contain spaces" >&2; exit 2 ;; esac
    WAITED=0
    MISSES=0
    while :; do
      if docker network create --label "$L.holder=test" --label "$L.owner=$OWNER" \
          --label "$L.expires=$(( $(date +%s) + HOLD ))" "$NET" >/dev/null 2>&1; then
        [ "$WAITED" -gt 0 ] && echo "Docker slot free after ${WAITED}s; taken by $OWNER." >&2
        exit 0
      fi
      H=$(holder)
      if [ -z "$H" ]; then
        # Released between create and inspect, or Docker itself refuses: don't spin.
        MISSES=$((MISSES + 1))
        if [ "$MISSES" -ge 3 ]; then echo "Could not create or inspect the Docker slot network $NET" >&2; exit 2; fi
        continue
      fi
      MISSES=0
      EXPIRES=${H##* }
      case "$EXPIRES" in ''|*[!0-9]*) EXPIRES=0 ;; esac
      if [ "$EXPIRES" -gt 0 ] && [ "$EXPIRES" -lt "$(date +%s)" ]; then
        echo "Removing the expired Docker slot held by: ${H% *}" >&2
        docker network rm "$NET" >/dev/null 2>&1 || true
        continue
      fi
      if [ "$WAITED" -ge "$WAIT" ]; then
        echo "Docker slot busy; held by: ${H% *}" >&2
        exit 3
      fi
      echo "Docker slot held by ${H% *}; waited ${WAITED}s of ${WAIT}s." >&2
      sleep 15
      WAITED=$((WAITED + 15))
    done
    ;;
  release)
    OWNER=${2:?owner required}
    H=$(holder)
    OWNED=${H#* }; OWNED=${OWNED% *}
    if [ -n "$H" ] && [ "$OWNED" = "$OWNER" ]; then
      docker network rm "$NET" >/dev/null 2>&1 || true
    fi
    ;;
  status)
    H=$(holder)
    if [ -n "$H" ]; then echo "held: $H"; else echo "free"; fi
    ;;
  *)
    sed -n '2,16p' "$0" >&2
    exit 2
    ;;
esac
