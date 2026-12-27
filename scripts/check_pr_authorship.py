#!/usr/bin/env python3
"""A pull request the App opened holds only the App's commits (ADR 0151, rules 7 and 8; #1590).

    PR_NUMBER=... REPOSITORY=owner/name GITHUB_TOKEN=... python3 scripts/check_pr_authorship.py

CI's `authorship` job runs this on the merge commit GitHub builds for a pull request: HEAD^1 is the
base and HEAD^2 the pull request, so HEAD^1..HEAD^2 is what it adds. Commits already on main,
including those a merge from main brought in, are not in that range.

- Opened by the `sigmarail` App: passes when the App is the author of every commit and no message
  has a co-author line. GitHub may be the committer.
- Opened through the Claude app: fails and names the cloud hand-off job.
- Anyone else's: passes.

If GitHub can't be read, the check fails. Standard library only: the job installs nothing first.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

# The newest pull request when this check merged. It and all before it are not judged.
LAST_UNCHECKED_PR = 1599

APP_USER_ID = 374387117
# GitHub's own address for a user begins with the user id, which a rename keeps.
APP_EMAIL = re.compile(rf"{APP_USER_ID}\+[^@\s]+@users\.noreply\.github\.com")
CO_AUTHOR = re.compile(r"^\s*co-authored-by\s*:", re.IGNORECASE | re.MULTILINE)
TRIES = 3

CLAUDE_APP = (
    "This pull request was opened through the Claude app, under a person's login. A cloud session's work "
    "reaches GitHub only through the cloud hand-off job, which opens the pull request as the sigmarail App "
    "(ADR 0151, rule 2; https://github.com/SigmaRail/sigmarail/issues/1600). Close this one. Until that job "
    "works, cloud sessions change nothing on GitHub.")

REMEDY = (
    "Amending, rebasing or cherry-picking a commit keeps its old author. For a last commit that isn't pushed yet, "
    "run `git commit --amend --reset-author --no-edit` in an agent's session. Otherwise start a new branch from "
    "main, make each change again as a new commit there with `git cherry-pick --no-commit <commit>` and "
    "`git commit`, without co-author lines, and open a new pull request from it.")


class Unknown(Exception):
    """Something the check needs could not be read."""


def opened_by(repository: str, number: int, token: str) -> tuple[int, str | None]:
    """The opener's GitHub user id, and the slug of the app it was opened through, if any."""
    # Only the issue record says which app a person's login acted through.
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repository}/issues/{number}",
        headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}"})
    for attempt in range(1, TRIES + 1):
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                body = response.read()
            break
        except (OSError, http.client.HTTPException) as error:
            if attempt == TRIES:
                raise Unknown(f"GitHub answered {error}") from error
            time.sleep(2 * attempt)
    try:
        record = json.loads(body)
        app = record["performed_via_github_app"]
        return int(record["user"]["id"]), None if app is None else app["slug"]
    except (ValueError, KeyError, TypeError) as error:
        raise Unknown("GitHub's answer is not the expected record") from error


def commits() -> list[tuple[str, str, str, str]]:
    """(sha, author name, author email, message) of each commit the pull request adds."""
    result = subprocess.run(["git", "log", "-z", "--format=%H%n%an%n%ae%n%B", "HEAD^1..HEAD^2"],
                            capture_output=True, text=True, errors="replace", check=False)
    if result.returncode:
        raise Unknown("HEAD is not the merge commit GitHub builds for it, or its history was not fetched")
    return [tuple(entry.split("\n", 3)) for entry in result.stdout.split("\0") if entry]


def problems(added: list[tuple[str, str, str, str]]) -> list[str]:
    found = []
    for sha, name, email, message in added:
        if not APP_EMAIL.fullmatch(email):
            found.append(f"- {sha[:12]} is authored by {name}, not the App")
        if CO_AUTHOR.search(message):
            found.append(f"- {sha[:12]} has a co-author line")
    return found


def main() -> int:
    number = int(os.environ["PR_NUMBER"])
    if number <= LAST_UNCHECKED_PR:
        print(f"Pull requests up to #{LAST_UNCHECKED_PR} are not checked (ADR 0151, rule 8).")
        return 0
    try:
        user_id, app = opened_by(os.environ["REPOSITORY"], number, os.environ["GITHUB_TOKEN"])
    except Unknown as error:
        print(f"Can't tell who opened this pull request, so the check fails: {error}. "
              "Push a new commit to start it again.")
        return 1
    if app == "claude":
        print(CLAUDE_APP)
        return 1
    if user_id != APP_USER_ID:
        print("Not opened by the sigmarail App or through the Claude app: passes.")
        return 0
    try:
        added = commits()
    except Unknown as error:
        print(f"Can't list this pull request's commits, so the check fails: {error}.")
        return 1
    found = problems(added)
    if found:
        print("This pull request was opened by the sigmarail App, so the App must be the author of every commit "
              "and no message may have a co-author line (ADR 0151, rule 7):", *found, REMEDY, sep="\n")
        return 1
    print(f"Opened by the sigmarail App, which wrote all {len(added)} of its commits: passes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
