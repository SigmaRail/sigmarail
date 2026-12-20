#!/bin/bash
# PAUSED: the agent is not installed and must not be (see scripts/deploy-on-merge.sh, ADR 0133).
#
# Install, reload or remove the production machine's coordinator (launchd agent
# org.sigmarail.operator), which runs scripts/deploy-on-merge.sh every two minutes.
#
#   scripts/install-operator-agent.sh [install|uninstall|status]
#
# Run it from the primary checkout only: the agent runs the primary checkout's copy of the
# script, never a worktree's. Its log is ~/Library/Logs/sigmarail-operator.log.

set -euo pipefail

LABEL=org.sigmarail.operator
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TEMPLATE="$REPO/deploy/launchd/$LABEL.plist"
TARGET="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"

case "$REPO" in
  */.worktrees/*) echo "Run this from the primary checkout, not a worktree ($REPO)." >&2; exit 2 ;;
esac

case "${1:-install}" in
  install)
    mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
    sed "s#__HOME__#$HOME#g" "$TEMPLATE" > "$TARGET"
    plutil -lint "$TARGET" >/dev/null
    launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
    launchctl bootstrap "$DOMAIN" "$TARGET"
    echo "Installed $LABEL; it runs every two minutes. Log: ~/Library/Logs/sigmarail-operator.log"
    ;;
  uninstall)
    launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
    rm -f "$TARGET"
    echo "Removed $LABEL."
    ;;
  status)
    launchctl print "$DOMAIN/$LABEL" 2>/dev/null | grep -E "state|last exit code|runs" || echo "$LABEL is not loaded."
    ;;
  *) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
