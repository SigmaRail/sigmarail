#!/usr/bin/env bash
# Where things stand, in one read-only report: the work folder's branch, the promotion pull request,
# the staging containers and the revision each runs, any running data job, and the updater hold.
# It changes nothing: it only reads git, `docker ps`, the containers' process lists and GitHub.
#
#   scripts/status.sh
set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
HOLD_FILE="${SIGMARAIL_DATA_UPDATER_HOLD:-/tmp/sigmarail-data-updater.hold}"

echo "Work folder"
branch="$(git -C "$REPO_ROOT" branch --show-current)"
echo "  branch: ${branch:-detached} at $(git -C "$REPO_ROOT" rev-parse --short=8 HEAD)"
if git -C "$REPO_ROOT" rev-parse --quiet --verify origin/main >/dev/null; then
  echo "  against origin/main (last fetch): $(git -C "$REPO_ROOT" rev-list --count origin/main..HEAD) ahead, $(git -C "$REPO_ROOT" rev-list --count HEAD..origin/main) behind"
fi
changed="$(git -C "$REPO_ROOT" status --porcelain | wc -l | tr -d ' ')"
echo "  uncommitted or untracked paths: $changed"
# A branch is merged or closed within two days (ADR 0163 rule 8).
if git -C "$REPO_ROOT" rev-parse --quiet --verify refs/heads/staging >/dev/null; then
  cutoff=$(( $(date +%s) - 2 * 86400 ))
  old="$(git -C "$REPO_ROOT" for-each-ref --no-merged=refs/heads/staging \
         --format='%(committerdate:unix) %(refname:short)' refs/heads \
         | awk -v cutoff="$cutoff" '$1 < cutoff && $2 != "main"' | wc -l | tr -d ' ')"
  echo "  unmerged branches with no commit for two days: $old"
fi
# The work folder stays on `staging`, which has no pull request of its own; what matters is the
# open promotion pull request, `staging` to `main` (ADR 0163).
if command -v gh >/dev/null; then
  pr="$(cd "$REPO_ROOT" && gh pr list --head staging --base main --state open --limit 1 \
        --json number,state,url --template '{{range .}}#{{.number}} {{.state}} {{.url}}{{end}}' 2>/dev/null)"
  echo "  promotion pull request (staging to main): ${pr:-none open}"
fi

echo "Staging containers (name, service, state, revision)"
if ! command -v docker >/dev/null; then
  echo "  docker is not on the path"
else
  containers="$(docker ps -a --filter label=com.docker.compose.project=sigmarail \
      --format '{{.Names}}\t{{.Label "com.docker.compose.service"}}\t{{.Status}}\t{{.Label "org.sigmarail.source.revision"}}' 2>/dev/null | sort)"
  if [[ -n "$containers" ]]; then sed 's/^/  /' <<<"$containers"; else echo "  none"; fi

  echo "Running data jobs (service, pid, command)"
  jobs=""
  for service in data-dev data-updater data-rebuild; do
    for id in $(docker ps -q --filter label=com.docker.compose.project=sigmarail \
        --filter "label=com.docker.compose.service=$service" 2>/dev/null); do
      jobs+="$(docker exec "$id" python -c '
import os
import sys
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
        print(sys.argv[1], pid, cmd)
' "$service" 2>/dev/null)"$'\n'
    done
  done
  jobs="$(sed '/^$/d' <<<"$jobs")"
  if [[ -n "$jobs" ]]; then sed 's/^/  /' <<<"$jobs"; else echo "  none"; fi
fi

echo "Updater hold"
if [[ -f "$HOLD_FILE" ]]; then echo "  held: $(head -1 "$HOLD_FILE")"; else echo "  none"; fi
