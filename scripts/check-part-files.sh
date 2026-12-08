#!/bin/sh
# Read-only check that every active ClickHouse part has the files its checksums.txt names
# (#618). Prints one line per table and the missing entries; exits 0 when none are missing,
# 1 when some are, 2 when a part could not be checked or the scan failed.
#
#   scripts/check-part-files.sh                  # production, over ssh to the ClickHouse host
#   scripts/check-part-files.sh --local          # the ClickHouse container runs on this machine
#   scripts/check-part-files.sh --database sigmarail
#
# It runs one SELECT on system.parts, then lists each part directory and reads its
# checksums.txt. It writes nothing. Run it after every schema migration
# (docs/PRODUCTION_COORDINATOR.md, "After a ClickHouse migration").
set -eu
repo=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
python=${SIGMARAIL_PYTHON:-python3}
PYTHONPATH="$repo/src${PYTHONPATH:+:$PYTHONPATH}" exec "$python" -m sigmarail.part_files "$@"
