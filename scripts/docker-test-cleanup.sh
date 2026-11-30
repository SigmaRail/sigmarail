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
