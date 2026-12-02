#!/bin/sh
# Remove every SigmaRail test container, and the Compose networks they used.
#
# Test containers carry the label org.sigmarail.purpose=test and are named
# sigmarail-test-<suite>-... (AGENTS.md, "Test containers"). The live stack,
# Compose project `sigmarail`, never carries the label, so it is never touched.
set -eu

stale=$(docker ps -aq --filter label=org.sigmarail.purpose=test)
if [ -n "$stale" ]; then
  # shellcheck disable=SC2086
  docker rm -f -v $stale
fi
docker network ls --format '{{.Name}}' | grep '^sigmarail-test-' | xargs -r docker network rm >/dev/null || true
# A Docker slot a test run took and never gave back (scripts/docker-slot.sh, #197).
# A slot a live backtest holds is left alone.
if [ "$(docker network inspect sigmarail-lean-slot --format '{{index .Labels "org.sigmarail.slot.holder"}}' 2>/dev/null || true)" = test ]; then
  docker network rm sigmarail-lean-slot >/dev/null || true
fi
