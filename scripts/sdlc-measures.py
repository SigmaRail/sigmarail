#!/usr/bin/env python3
"""Rework and CI measures for merged goal pull requests, from GitHub data (#1063, #1059 A5).

    python3 scripts/sdlc-measures.py 917 947 966 970 985 1021
    python3 scripts/sdlc-measures.py --save-json measures.json 1021   # also keep what was read
    python3 scripts/sdlc-measures.py --from-json measures.json 1021   # no GitHub calls
    python3 scripts/sdlc-measures.py --tokens 1021                    # with tokens per goal

For each pull request it prints:

- its commits, merge commits left out, each with its SHA and title, so a reader can check
  every count by hand;
- post-build corrections: commits whose title matches one of CORRECTION_PATTERNS below,
  marked C with the patterns that matched;
- CI runs until the first green ci-ok: runs of the CI workflow on the pull request's branch,
  in time order up to the merge, counted up to and including the first whose `ci-ok` job
  succeeded;
- days from its first commit (author date) to the merge;
- follow-up issues: issues opened after the pull request that mention it;
- with --tokens, the model tokens spent on its branch: every model call in the local Claude Code
  transcripts (sessions and their subagents) whose working branch was the pull request's
  branch, each call counted once. Work done on other branches, such as reviews in a worktree,
  isn't counted.

The total counts each SHA once: a pull request whose branch repeats another's commits adds
only its own. It reads GitHub through `gh api` (REST) and uses no model tokens. The Lead runs
it once a week; the Architect's weekly sweep quotes it.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from typing import Any

# What counts as a correction: one name and one word-bounded, case-insensitive pattern each,
# matched against a commit's title (its first line).
CORRECTION_PATTERNS: dict[str, str] = {
    "design check": r"\bdesign check\b",
    "designer": r"\bdesigner\b",
    "Architect's": r"\bArchitect['’]s\b",
    "review": r"\breview\b",
    "wording": r"\bwording\b",
    "sentence": r"\bsentence\b",
    "fixes from": r"\bfixes from\b",
    "revert": r"^Revert\b",
}
_COMPILED = {name: re.compile(p, re.IGNORECASE) for name, p in CORRECTION_PATTERNS.items()}

DEFAULT_REPO = "SigmaRail/sigmarail"
CI_WORKFLOW = "ci.yml"
CI_OK_JOB = "ci-ok"
TRANSCRIPTS = os.path.join(os.path.expanduser("~"), ".claude", "projects")


def corrections(title: str) -> list[str]:
    return [name for name, pattern in _COMPILED.items() if pattern.search(title)]


def when(stamp: str) -> datetime:
    return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")


def runs_before_merge(pull: dict[str, Any]) -> list[dict[str, Any]]:
    merged = when(pull["merged_at"])
    runs = [r for r in pull["ci_runs"] if when(r["created_at"]) <= merged]
    return sorted(runs, key=lambda r: (r["created_at"], r["id"]))


# --- Reading GitHub ---------------------------------------------------------------------------

def gh_pages(path: str) -> list[Any]:
    """Every page of a REST answer, as `gh api --paginate --slurp` returns them."""
    out = subprocess.run(["gh", "api", "--paginate", "--slurp", path],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def gh_items(path: str, key: str | None = None) -> list[Any]:
    """The items of a list answer, over all pages; `key` names the list in an object answer."""
    return [item for page in gh_pages(path) for item in (page[key] if key else page)]


def fetch(repo: str, number: int) -> dict[str, Any]:
    answer = gh_pages(f"repos/{repo}/pulls/{number}")[0]
    if not answer["merged_at"]:
        raise SystemExit(f"#{number} is not merged")
    pull: dict[str, Any] = {key: answer[key] for key in ("number", "title", "created_at", "merged_at")}
    pull["head_ref"] = answer["head"]["ref"]
    pull["commits"] = [
        {"sha": c["sha"], "parents": len(c["parents"]), "title": c["commit"]["message"].split("\n")[0],
         "date": c["commit"]["author"]["date"]}
        for c in gh_items(f"repos/{repo}/pulls/{number}/commits?per_page=100")]
    pull["ci_runs"] = [
        {"id": r["id"], "created_at": r["created_at"], "conclusion": r["conclusion"], "ci_ok": None}
        for r in gh_items(f"repos/{repo}/actions/workflows/{CI_WORKFLOW}/runs"
                          f"?per_page=100&branch={pull['head_ref']}", "workflow_runs")]
    for run in runs_before_merge(pull):  # read each run's jobs only up to the first green ci-ok
        jobs = [j for j in gh_items(f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100", "jobs")
                if j["name"] == CI_OK_JOB]
        run["ci_ok"] = jobs[-1]["conclusion"] if jobs else None
        if run["ci_ok"] == "success":
            break
    pull["cross_references"] = [
        {"number": e["source"]["issue"]["number"], "created_at": e["source"]["issue"]["created_at"],
         "is_pull_request": "pull_request" in e["source"]["issue"]}
        for e in gh_items(f"repos/{repo}/issues/{number}/timeline?per_page=100")
        if e.get("event") == "cross-referenced" and "issue" in e.get("source", {})]
    return pull


# --- Reading local transcripts --------------------------------------------------------------------

def goal_tokens(transcripts: str, branch: str) -> dict[str, int]:
    """Model calls and their tokens on `branch`, over every transcript under `transcripts`.

    A transcript writes one line per content block of a model call, each with the call's usage,
    so a call is counted once by its message id. Lines that aren't JSON are skipped."""
    totals = {"calls": 0, "input": 0, "cache write": 0, "cache read": 0, "output": 0}
    seen: set[str] = set()
    marker = json.dumps(branch)
    for path in sorted(glob.glob(os.path.join(transcripts, "**", "*.jsonl"), recursive=True)):
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if marker not in line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                message = entry.get("message")
                if (entry.get("type") != "assistant" or entry.get("gitBranch") != branch
                        or not isinstance(message, dict) or not message.get("usage")
                        or message.get("id") in seen):
                    continue
                seen.add(message.get("id"))
                usage = message["usage"]
                totals["calls"] += 1
                totals["input"] += usage.get("input_tokens", 0)
                totals["cache write"] += usage.get("cache_creation_input_tokens", 0)
                totals["cache read"] += usage.get("cache_read_input_tokens", 0)
                totals["output"] += usage.get("output_tokens", 0)
    return totals


def tokens_text(branch: str, totals: dict[str, int]) -> str:
    if not totals["calls"]:
        return f"tokens on {branch}: no model calls in the transcripts"
    calls = totals["calls"]
    return (f"tokens on {branch}: {calls} model call{'s' if calls != 1 else ''}; "
            + ", ".join(f"{totals[k]:,} {k}" for k in ("input", "cache write", "cache read", "output")))


# --- The measures ---------------------------------------------------------------------------------

def ci_runs_text(pull: dict[str, Any]) -> str:
    runs = runs_before_merge(pull)
    for count, run in enumerate(runs, start=1):
        if run["ci_ok"] == "success":
            return f"{count} CI run{'s' if count != 1 else ''} to the first green ci-ok"
    return f"no green ci-ok in {len(runs)} CI runs"


def follow_ups(pull: dict[str, Any]) -> list[int]:
    opened = when(pull["created_at"])
    return sorted({ref["number"] for ref in pull["cross_references"]
                   if not ref["is_pull_request"] and when(ref["created_at"]) > opened})


def report(pulls: list[dict[str, Any]], transcripts: str | None = None) -> str:
    out: list[str] = []
    first_seen: dict[str, int] = {}
    total_corrections = set()
    for pull in pulls:
        commits = [c for c in pull["commits"] if c["parents"] <= 1]
        merges = len(pull["commits"]) - len(commits)
        fixes = [c for c in commits if corrections(c["title"])]
        first = min(when(c["date"]) for c in pull["commits"])
        days = (when(pull["merged_at"]) - first).total_seconds() / 86400
        cited = follow_ups(pull)
        merge_text = f" ({merges} merge commit{'s' if merges != 1 else ''} left out)" if merges else ""
        out.append(f"#{pull['number']} {pull['title']}")
        out.append(f"  {len(commits)} commits{merge_text}, {len(fixes)} corrections, {ci_runs_text(pull)}, "
                   f"{days:.1f} days from the first commit to merge, follow-up issues: "
                   + (", ".join(f"#{n}" for n in cited) if cited else "none"))
        if transcripts:
            out.append("  " + tokens_text(pull["head_ref"], goal_tokens(transcripts, pull["head_ref"])))
        for c in commits:
            matched = corrections(c["title"])
            line = f"  {c['sha'][:12]}  {'C' if matched else ' '}  {c['title']}"
            if matched:
                line += f"  [{', '.join(matched)}]"
                total_corrections.add(c["sha"])
            if c["sha"] in first_seen:
                line += f"  (also in #{first_seen[c['sha']]})"
            else:
                first_seen[c["sha"]] = pull["number"]
            out.append(line)
        out.append("")
    share = 100 * len(total_corrections) / len(first_seen) if first_seen else 0.0
    out.append(f"Total: {len(total_corrections)} corrections in {len(first_seen)} distinct "
               f"non-merge commits ({share:.1f}%)")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("pulls", nargs="+", type=int, help="merged pull request numbers")
    parser.add_argument("--repo", default=DEFAULT_REPO)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--from-json", help="read the pull requests from a file --save-json wrote")
    source.add_argument("--save-json", help="also write what was read from GitHub to this file")
    parser.add_argument("--tokens", action="store_true",
                        help="also print the model tokens spent on each pull request's branch")
    parser.add_argument("--transcripts", default=TRANSCRIPTS,
                        help="where the Claude Code transcripts are (default: %(default)s)")
    args = parser.parse_args(argv)
    if args.from_json:
        with open(args.from_json, encoding="utf-8") as fh:
            saved = {p["number"]: p for p in json.load(fh)["pulls"]}
        pulls = [saved[n] for n in args.pulls]
    else:
        pulls = [fetch(args.repo, n) for n in args.pulls]
        if args.save_json:
            with open(args.save_json, "w", encoding="utf-8") as fh:
                json.dump({"repo": args.repo, "pulls": pulls}, fh, indent=2)
                fh.write("\n")
    sys.stdout.write(report(pulls, args.transcripts if args.tokens else None))
    return 0


if __name__ == "__main__":
    sys.exit(main())
