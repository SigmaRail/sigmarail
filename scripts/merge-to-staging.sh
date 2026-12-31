#!/usr/bin/env bash
# Merge finished branches into `staging`, push it, then remove each merged branch and its worktree
# (ADR 0163 rule 8). The Lead runs it, from the work folder.
#
#   scripts/merge-to-staging.sh <branch> [<branch> ...]
#
# It stops at the first conflict and leaves that merge open to resolve. A worktree with uncommitted or
# untracked files is kept, with its branch, and named.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

[[ $# -gt 0 ]] || { echo "Name at least one branch to merge." >&2; exit 2; }
[[ "$(git branch --show-current)" == staging ]] || { echo "The work folder is not on staging." >&2; exit 1; }
[[ -z "$(git status --porcelain --untracked-files=no)" ]] || {
  echo "The work folder has uncommitted changes; commit them first." >&2; exit 1; }

for branch in "$@"; do
  [[ "$branch" != staging && "$branch" != main ]] || { echo "$branch is not a work branch." >&2; exit 2; }
  git show-ref --verify --quiet "refs/heads/$branch" || { echo "No local branch $branch." >&2; exit 2; }
done

for branch in "$@"; do
  # Only a warning (#1688): neither a finding nor a failure of the check stops the merge.
  python3 "$REPO_ROOT/scripts/check_changed_lines.py" HEAD "$branch" ||
    echo "The Python check on $branch did not run; merging without it." >&2
  git merge --no-ff -q -m "Merge $branch into staging" "$branch" || {
    echo "Conflict in $branch:" >&2; git diff --name-only --diff-filter=U >&2; exit 1; }
  echo "Merged $branch."
done
git push -q origin staging
echo "Pushed staging at $(git rev-parse --short=8 HEAD)."

for branch in "$@"; do
  worktree="$(git worktree list --porcelain | awk -v ref="refs/heads/$branch" \
    '/^worktree /{path=substr($0,10)} $1=="branch" && $2==ref {print path}')"
  # Without --force, git keeps a worktree that holds uncommitted or untracked files.
  if [[ -n "$worktree" ]] && ! git worktree remove "$worktree" 2>/dev/null; then
    echo "Kept $branch: its worktree holds uncommitted files or is locked." >&2
    continue
  fi
  git branch -q -d "$branch" || { echo "Kept $branch: git reports it unmerged." >&2; continue; }
  # Delete the pushed copy only when staging holds its tip too.
  remote="$(git ls-remote --heads origin "refs/heads/$branch" | cut -f1)"
  if [[ -n "$remote" ]]; then
    if git merge-base --is-ancestor "$remote" HEAD 2>/dev/null; then
      git push -q origin --delete "$branch"
    else
      echo "Kept $branch on origin: it holds commits staging lacks." >&2
    fi
  fi
  echo "Removed $branch."
done
