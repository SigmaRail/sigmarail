#!/usr/bin/env python3
"""Show and update the work board that coordinates agent sessions.

The board is the private GitHub project "SigmaRail" (number 1 in the SigmaRail
organization). Each issue or draft item is one piece of work; the fields
Status, Session, Area, Cycle and "Waiting on" say who has it and where it
stands (AGENTS.md, "Development cycle").

    agent-board.py                      show work in flight
    agent-board.py show --all           also show Inbox, Ready and Todo
    agent-board.py claim 88 --session "Fix backend tests" --area backend
    agent-board.py status 88 Review
    agent-board.py wait 88 "owner: merge #120"
    agent-board.py release 88
    agent-board.py hook                 session-start output; never fails

It needs the GitHub CLI (`gh`), signed in with access to the project, and uses
only the standard library.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import subprocess
import sys
import time
from pathlib import Path

OWNER = "SigmaRail"
PROJECT = "1"
REPO = "SigmaRail/sigmarail"
IN_FLIGHT = ("In Progress", "Review", "Staging Acceptance", "Blocked")
QUEUED = ("Ready", "Todo", "Inbox")
# Reading the board costs GitHub API quota that every session shares, so the
# session-start hook reuses its last output for a few minutes.
HOOK_CACHE = Path.home() / ".cache" / "sigmarail" / "agent-board-hook.txt"
HOOK_CACHE_SECONDS = 300


def gh(*args: str, timeout: int = 30) -> str:
    result = subprocess.run(
        ["gh", *args], capture_output=True, text=True, timeout=timeout, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "gh failed: " + " ".join(args))
    return result.stdout


def items() -> list[dict]:
    out = gh("project", "item-list", PROJECT, "--owner", OWNER, "--limit", "200", "--format", "json")
    return json.loads(out)["items"]


@functools.cache
def fields() -> dict[str, dict]:
    out = gh("project", "field-list", PROJECT, "--owner", OWNER, "--format", "json")
    return {field["name"]: field for field in json.loads(out)["fields"]}


@functools.cache
def project_id() -> str:
    return gh("project", "view", PROJECT, "--owner", OWNER, "--format", "json", "-q", ".id").strip()


def number(item: dict) -> int | None:
    return (item.get("content") or {}).get("number")


def find(number_wanted: int) -> dict:
    for item in items():
        if number(item) == number_wanted:
            return item
    url = f"https://github.com/{REPO}/issues/{number_wanted}"
    out = gh("project", "item-add", PROJECT, "--owner", OWNER, "--url", url, "--format", "json")
    return json.loads(out)


def set_field(item_id: str, name: str, value: str | None) -> None:
    field = fields().get(name)
    if field is None:
        raise RuntimeError(f"the project has no field named {name!r}")
    base = ["project", "item-edit", "--id", item_id, "--project-id", project_id(), "--field-id", field["id"]]
    if value is None or value == "":
        gh(*base, "--clear")
    elif "options" in field:
        options = {option["name"].lower(): option["id"] for option in field["options"]}
        if value.lower() not in options:
            raise RuntimeError(f"{name} must be one of: " + ", ".join(o["name"] for o in field["options"]))
        gh(*base, "--single-select-option-id", options[value.lower()])
    else:
        gh(*base, "--text", value)


def row(item: dict) -> str:
    ref = f"#{number(item)}" if number(item) else "draft"
    kind = (item.get("content") or {}).get("type", "")
    if kind == "PullRequest":
        ref = "PR " + ref
    parts = [f"{ref:<8}", f"{item.get('status') or '-':<18}", f"[{item.get('area') or '-'}]"]
    parts.append((item.get("title") or "")[:70])
    line = " ".join(parts)
    extras = []
    if item.get("session"):
        extras.append("session: " + item["session"])
    if item.get("cycle"):
        extras.append("cycle: " + item["cycle"])
    if item.get("linked pull requests"):
        extras.append("PR: " + ", ".join(url.rsplit("/", 1)[-1] for url in item["linked pull requests"]))
    if item.get("waiting on"):
        extras.append("WAITING ON " + item["waiting on"])
    if extras:
        line += "\n" + " " * 9 + "; ".join(extras)
    return line


def show(include_queued: bool) -> str:
    all_items = items()
    lines = []
    flight = [item for item in all_items if item.get("status") in IN_FLIGHT]
    lines.append(f"In flight ({len(flight)}):")
    lines += [row(item) for item in sorted(flight, key=lambda i: IN_FLIGHT.index(i["status"]))] or ["  none"]
    if include_queued:
        queued = [item for item in all_items if item.get("status") in QUEUED]
        lines.append("")
        lines.append(f"Queued ({len(queued)}):")
        lines += [row(item) for item in sorted(queued, key=lambda i: QUEUED.index(i["status"]))]
    return "\n".join(lines)


def pull_requests() -> str:
    out = gh("pr", "list", "--repo", REPO, "--state", "open", "--limit", "50",
             "--json", "number,title,headRefName,isDraft")
    prs = json.loads(out)
    lines = [f"Open pull requests ({len(prs)}):"]
    for pr in sorted(prs, key=lambda p: p["number"]):
        draft = " (draft)" if pr["isDraft"] else ""
        lines.append(f"PR #{pr['number']:<5} {pr['headRefName']}{draft}: {pr['title'][:70]}")
    return "\n".join(lines if prs else lines + ["  none"])


def cached_hook() -> tuple[str, float] | None:
    try:
        return HOOK_CACHE.read_text(), time.time() - HOOK_CACHE.stat().st_mtime
    except OSError:
        return None


def hook() -> str:
    session = os.environ.get("CLAUDE_CODE_HOST_SESSION_ID") or os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    cached = cached_hook()
    note = ""
    if cached and cached[1] < HOOK_CACHE_SECONDS:
        board = cached[0]
    else:
        try:
            board = show(include_queued=False) + "\n\n" + pull_requests()
            HOOK_CACHE.parent.mkdir(parents=True, exist_ok=True)
            HOOK_CACHE.write_text(board)
        except (RuntimeError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
            # The hook must never block a session: fall back to the last copy.
            reason = str(error).splitlines()[0][:120]
            if not cached:
                return f"SigmaRail work board: unavailable ({reason}). Run scripts/agent-board.py to retry."
            board = cached[0]
            note = f"Could not refresh ({reason}); this copy is {int(cached[1] // 60)} minutes old."
    lines = [
        'SigmaRail work board (private GitHub project; AGENTS.md, "Development cycle").',
        "Before starting work, check whether an item below already covers it. If another session",
        "holds it, message that session instead of starting the same work. Otherwise claim your",
        'issue with scripts/agent-board.py claim <issue> --session "<this chat title>" --area <area>.',
        "",
        board,
    ]
    if note:
        lines += ["", note]
    if session:
        lines += ["", "This session's ID: " + session]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command")
    show_parser = commands.add_parser("show")
    show_parser.add_argument("--all", action="store_true")
    claim = commands.add_parser("claim")
    claim.add_argument("issue", type=int)
    claim.add_argument("--session", required=True)
    claim.add_argument("--area", required=True)
    claim.add_argument("--cycle")
    claim.add_argument("--force", action="store_true", help="take over an item another session holds")
    status = commands.add_parser("status")
    status.add_argument("issue", type=int)
    status.add_argument("value")
    wait = commands.add_parser("wait")
    wait.add_argument("issue", type=int)
    wait.add_argument("text", nargs="?", default="")
    release = commands.add_parser("release")
    release.add_argument("issue", type=int)
    commands.add_parser("hook")
    args = parser.parse_args()

    if args.command == "hook":
        print(hook())
        return 0
    if args.command in (None, "show"):
        print(show(include_queued=getattr(args, "all", False)))
        print()
        print(pull_requests())
        return 0

    item = find(args.issue)
    if args.command == "claim":
        holder = item.get("session")
        if holder and holder != args.session and not args.force:
            print(f"#{args.issue} is held by session {holder!r}. Message that session, or pass --force "
                  "if it has ended.", file=sys.stderr)
            return 1
        set_field(item["id"], "Area", args.area)  # first: an unknown area stops the claim
        set_field(item["id"], "Session", args.session)
        if args.cycle:
            set_field(item["id"], "Cycle", args.cycle)
        set_field(item["id"], "Status", "In Progress")
    elif args.command == "status":
        set_field(item["id"], "Status", args.value)
    elif args.command == "wait":
        set_field(item["id"], "Waiting on", args.text)
    elif args.command == "release":
        for name in ("Session", "Waiting on", "Cycle"):
            set_field(item["id"], name, None)
    print(f"#{args.issue}: updated")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        print(f"agent-board: {error}", file=sys.stderr)
        sys.exit(1)
