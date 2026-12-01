#!/usr/bin/env python3
"""Claim work and see what other agent sessions hold (AGENTS.md, "Development cycle").

A claim is a branch on `origin` named `<type>/<issue>-<slug>`, for example
`fix/88-backend-known-failures`. Git refuses to create a branch that already
exists, so two sessions cannot take the same branch, and any session, on this
machine or in the cloud, can see the claims with `git ls-remote`. Who holds a
claim and what it waits for is kept in this repository's local Git config,
which every worktree on this machine shares and which is never pushed.

    agent-board.py                       show claims and open pull requests
    agent-board.py claim 88 fix/88-backend-known-failures --session "<chat title>" --area backend
    agent-board.py wait 88 "owner: merge #119"      (no text clears it)
    agent-board.py release 88            drop the local record; delete an unused branch
    agent-board.py hook                  session-start output; never fails
    agent-board.py project 88 --status Review [--waiting "owner: ..."]

`claim` creates the branch on `origin` at `origin/main` and a worktree for it.
`project` updates the private GitHub project "SigmaRail", the owner's planning
view. Only the lead session runs it: the project's API quota is small and is
shared by every session, so nothing else here depends on it.

Needs `git` and the GitHub CLI (`gh`); standard library only.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

OWNER = "SigmaRail"
REPO = "SigmaRail/sigmarail"
PROJECT = "1"
AREAS = ("spec", "data", "lean", "backend", "mcp", "webapp", "ci", "docs")
CLAIM_REF = re.compile(r"^refs/heads/([a-z]+/(\d+)-[a-z0-9][a-z0-9._-]*)$")
BRANCH = re.compile(r"^[a-z]+/(\d+)-[a-z0-9][a-z0-9._-]*$")
HOOK_CACHE = Path.home() / ".cache" / "sigmarail" / "agent-board-hook.txt"
HOOK_CACHE_SECONDS = 60
FAILURES = (RuntimeError, OSError, ValueError, KeyError, subprocess.TimeoutExpired)


def run(*args: str, timeout: int = 30, check: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(list(args), capture_output=True, text=True, timeout=timeout, check=False)
    if check and result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "failed: " + " ".join(args))
    return result


def git(*args: str, check: bool = True) -> str:
    return run("git", *args, check=check).stdout.strip()


def rest(path: str):
    """One call to GitHub's REST API, which has its own, larger quota."""
    return json.loads(run("gh", "api", path).stdout)


# --- claims ---------------------------------------------------------------


def remote_claims() -> dict[int, str]:
    """Issue number -> branch, for every claim branch on origin."""
    claims: dict[int, str] = {}
    for line in git("ls-remote", "--heads", "origin").splitlines():
        match = CLAIM_REF.match(line.split("\t")[-1])
        if match:
            claims[int(match.group(2))] = match.group(1)
    return claims


def note(issue: int, key: str) -> str:
    return git("config", "--local", "--get", f"claim.{issue}.{key}", check=False)


def set_note(issue: int, key: str, value: str | None) -> None:
    if value:
        git("config", "--local", f"claim.{issue}.{key}", value)
    else:
        git("config", "--local", "--unset", f"claim.{issue}.{key}", check=False)


def primary_checkout() -> Path:
    return Path(git("worktree", "list", "--porcelain").splitlines()[0].split(" ", 1)[1])


def worktree_path(branch: str) -> Path:
    primary = primary_checkout()
    return primary.parent / ".worktrees" / f"{primary.name}-{branch.replace('/', '-')}"


def claim(issue: int, branch: str, session: str, area: str, cycle: str | None) -> int:
    match = BRANCH.match(branch)
    if not match or int(match.group(1)) != issue:
        raise RuntimeError(f"the branch must be named <type>/{issue}-<slug>, in lower case")
    if area not in AREAS:
        raise RuntimeError("area must be one of: " + ", ".join(AREAS))
    held = remote_claims().get(issue)
    if held and held != branch:
        print(f"#{issue} is already claimed by branch {held}" + holder_text(issue) + ".", file=sys.stderr)
        return 1
    holder = note(issue, "session")
    if held and holder and holder != session:
        print(f"#{issue} is held by session {holder!r} on {held}. Message that session.", file=sys.stderr)
        return 1
    if not held:
        git("fetch", "--quiet", "origin", "main")
        base = git("rev-parse", "origin/main")
        # Creating the branch is the lock. The lease says "only if the branch does not
        # exist", and the report must say the branch is new ("*"): a branch that already
        # exists at the same commit reports "=" and is someone else's claim.
        push = run("git", "push", "--porcelain", f"--force-with-lease=refs/heads/{branch}:",
                   "origin", f"{base}:refs/heads/{branch}", check=False)
        created = any(line.startswith("*\t") for line in push.stdout.splitlines())
        if push.returncode != 0 or not created:
            print(f"#{issue}: another session created {branch} first. Run the board again and "
                  "message the holder.", file=sys.stderr)
            return 1
    for key, value in (("session", session), ("area", area), ("cycle", cycle), ("branch", branch)):
        set_note(issue, key, value)
    path = worktree_path(branch)
    if not path.exists():
        git("fetch", "--quiet", "origin", branch)
        git("worktree", "add", "--quiet", "-B", branch, str(path), f"origin/{branch}")
        git("-C", str(path), "branch", "--quiet", f"--set-upstream-to=origin/{branch}")
    print(f"#{issue} claimed on {branch}\nworktree: {path}")
    return 0


def release(issue: int) -> int:
    branch = remote_claims().get(issue)
    if branch:
        git("fetch", "--quiet", "origin", "main", branch)
        if git("rev-parse", f"origin/{branch}") == git("merge-base", f"origin/{branch}", "origin/main"):
            pulls = rest(f"repos/{REPO}/pulls?state=all&head={OWNER}:{branch}")
            if not pulls:
                git("push", "--quiet", "origin", "--delete", branch)
                path = worktree_path(branch)
                if path.exists():
                    git("worktree", "remove", str(path))  # refuses if it holds changes
                git("branch", "--quiet", "-D", branch, check=False)
                print(f"#{issue}: deleted the unused branch {branch} and its worktree")
        else:
            print(f"#{issue}: {branch} has commits, so it stays on origin")
    git("config", "--local", "--remove-section", f"claim.{issue}", check=False)
    print(f"#{issue}: released")
    return 0


def holder_text(issue: int) -> str:
    holder = note(issue, "session")
    return f" (session {holder!r})" if holder else ""


# --- board ----------------------------------------------------------------


def board() -> str:
    claims = remote_claims()
    pulls = rest(f"repos/{REPO}/pulls?state=open&per_page=100")
    by_branch = {pull["head"]["ref"]: pull for pull in pulls}
    lines = []
    rows = []
    for issue, branch in sorted(claims.items()):
        pull = by_branch.pop(branch, None)
        if pull is None and merged(branch):
            continue  # finished work whose branch was not deleted
        try:
            title = rest(f"repos/{REPO}/issues/{issue}")["title"]
        except FAILURES:
            title = "(issue title unavailable)"
        if pull is None:
            state = "building"
        else:
            state = f"PR #{pull['number']}" + (" (draft)" if pull["draft"] else "")
        row = f"#{issue:<5} {state:<16} [{note(issue, 'area') or '-'}] {title[:64]}\n         branch: {branch}"
        extras = [f"{label}: {note(issue, key)}" for key, label in (("session", "session"), ("cycle", "cycle"))
                  if note(issue, key)]
        if not note(issue, "session"):
            extras.append("session: not on this machine")
        if note(issue, "waiting"):
            extras.append("WAITING ON " + note(issue, "waiting"))
        rows.append(row + "\n         " + "; ".join(extras))
    lines.append(f"Claimed issues ({len(rows)}):")
    lines += rows or ["  none"]
    lines.append("")
    lines.append(f"Other open pull requests ({len(by_branch)}):")
    for pull in sorted(by_branch.values(), key=lambda p: p["number"]):
        draft = " (draft)" if pull["draft"] else ""
        lines.append(f"PR #{pull['number']:<5} {pull['head']['ref']}{draft}: {pull['title'][:64]}")
    if not by_branch:
        lines.append("  none")
    return "\n".join(lines)


def merged(branch: str) -> bool:
    """True when the branch's pull request was merged, so the claim is over."""
    pulls = rest(f"repos/{REPO}/pulls?state=closed&head={OWNER}:{branch}")
    return any(pull.get("merged_at") for pull in pulls)


def hook() -> str:
    session = os.environ.get("CLAUDE_CODE_HOST_SESSION_ID") or os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    try:
        cached = (HOOK_CACHE.read_text(), time.time() - HOOK_CACHE.stat().st_mtime)
    except OSError:
        cached = None
    stale = ""
    if cached and cached[1] < HOOK_CACHE_SECONDS:
        text = cached[0]
    else:
        try:
            text = board()
            HOOK_CACHE.parent.mkdir(parents=True, exist_ok=True)
            HOOK_CACHE.write_text(text)
        except FAILURES as error:
            # The hook must never block a session: fall back to the last copy.
            reason = str(error).splitlines()[0][:120]
            if not cached:
                return f"SigmaRail work board: unavailable ({reason}). Run scripts/agent-board.py to retry."
            text = cached[0]
            stale = f"Could not refresh ({reason}); this copy is {int(cached[1] // 60)} minutes old."
    lines = [
        'SigmaRail work in flight (AGENTS.md, "Development cycle").',
        "Before starting work, check whether an issue below already covers it. If it is claimed,",
        "message the session that holds it instead of starting the same work. Otherwise claim it:",
        'scripts/agent-board.py claim <issue> <type>/<issue>-<slug> --session "<chat title>" --area <area>',
        "",
        text,
    ]
    if stale:
        lines += ["", stale]
    if session:
        lines += ["", "This session's ID: " + session]
    return "\n".join(lines)


# --- the owner's project view (lead session only) ---------------------------


@functools.cache
def project_fields() -> dict[str, dict]:
    out = run("gh", "project", "field-list", PROJECT, "--owner", OWNER, "--format", "json").stdout
    return {field["name"]: field for field in json.loads(out)["fields"]}


@functools.cache
def project_id() -> str:
    return run("gh", "project", "view", PROJECT, "--owner", OWNER, "--format", "json", "-q", ".id").stdout.strip()


def project_set(item_id: str, name: str, value: str) -> None:
    field = project_fields()[name]
    base = ["gh", "project", "item-edit", "--id", item_id, "--project-id", project_id(), "--field-id", field["id"]]
    if not value:
        run(*base, "--clear")
    elif "options" in field:
        options = {option["name"].lower(): option["id"] for option in field["options"]}
        if value.lower() not in options:
            raise RuntimeError(f"{name} must be one of: " + ", ".join(o["name"] for o in field["options"]))
        run(*base, "--single-select-option-id", options[value.lower()])
    else:
        run(*base, "--text", value)


def project(issue: int, status: str | None, waiting: str | None) -> int:
    url = f"https://github.com/{REPO}/issues/{issue}"
    # Adding an item that is already on the project returns the existing one.
    added = run("gh", "project", "item-add", PROJECT, "--owner", OWNER, "--url", url, "--format", "json")
    item_id = json.loads(added.stdout)["id"]
    if status is not None:
        project_set(item_id, "Status", status)
    if waiting is not None:
        project_set(item_id, "Waiting on", waiting)
    for key, name in (("area", "Area"), ("cycle", "Cycle")):
        if note(issue, key):
            project_set(item_id, name, note(issue, key))
    print(f"#{issue}: project updated")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("show")
    commands.add_parser("hook")
    claim_parser = commands.add_parser("claim")
    claim_parser.add_argument("issue", type=int)
    claim_parser.add_argument("branch")
    claim_parser.add_argument("--session", required=True)
    claim_parser.add_argument("--area", required=True)
    claim_parser.add_argument("--cycle")
    wait_parser = commands.add_parser("wait")
    wait_parser.add_argument("issue", type=int)
    wait_parser.add_argument("text", nargs="?", default="")
    release_parser = commands.add_parser("release")
    release_parser.add_argument("issue", type=int)
    project_parser = commands.add_parser("project")
    project_parser.add_argument("issue", type=int)
    project_parser.add_argument("--status")
    project_parser.add_argument("--waiting")
    args = parser.parse_args()

    if args.command == "hook":
        print(hook())
        return 0
    if args.command in (None, "show"):
        print(board())
        return 0
    if args.command == "claim":
        return claim(args.issue, args.branch, args.session, args.area, args.cycle)
    if args.command == "wait":
        set_note(args.issue, "waiting", args.text)
        print(f"#{args.issue}: " + (f"waiting on {args.text}" if args.text else "no longer waiting"))
        return 0
    if args.command == "release":
        return release(args.issue)
    return project(args.issue, args.status, args.waiting)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except FAILURES as error:
        print(f"agent-board: {error}", file=sys.stderr)
        sys.exit(1)
