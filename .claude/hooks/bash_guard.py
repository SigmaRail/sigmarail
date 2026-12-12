#!/usr/bin/env python3
"""PreToolUse hook for Bash: the shared work folder's git rules and the live stack (#1062).

Reads the tool call's JSON on stdin. A refused command exits 2 with the rule and the way
through on stderr, which the agent reads; anything else exits 0 and prints nothing.

- A3, git in the shared folder (AGENTS.md, "Working and validation rules"): no `git add -A`,
  `--all` or `.`; no `git commit -a`; no `git stash` but `list` and `show`; no `git reset`;
  no `git checkout -- .`; no AI co-author or "Generated with" line in a commit message.
- A6, the live stack (AGENTS.md, "Test containers" and "Production and LEAN"): no
  `scripts/data-updater.sh up|build` unless the Lead sets SIGMARAIL_LEAD_DATA_STEP=1 on the
  command; no `docker compose` `down` of the live project `sigmarail`, nor `up` of it with no
  services named or with data-updater; no `docker rm|stop|kill` of `sigmarail-<service>-<n>`
  or `sigmarail-live-*` containers. Test containers (`sigmarail-test-*`) and other projects pass.

The command is split into simple commands the way a shell would (quotes, `&&`, `;`, `|`,
newlines, `$(...)`, `bash -c`), so text inside a quoted message or a heredoc never trips a rule.
Standard library only; runs on Python 3.9.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys

SHARED = 'Blocked by the shared-folder rule (AGENTS.md, "Working and validation rules"): '
OWN_PATHS = "Commit only your own paths: git commit -- <your files>"
ADD_ALL = SHARED + ("`git add -A`, `git add --all` and `git add .` stage other roles' changes too. "
                    + OWN_PATHS)
COMMIT_ALL = SHARED + "`git commit -a` commits other roles' changes too. " + OWN_PATHS
STASH = SHARED + ("`git stash` changes the one stash every worktree and session shares; only "
                  "`git stash list` and `git stash show` pass. Set your work aside with a commit of "
                  "your own paths: git commit -- <your files>")
RESET = SHARED + ("`git reset` moves the index or the branch under every role in the work folder. "
                  "Unstage your own files with git restore --staged -- <your files>; undo a commit "
                  "with a new commit")
CHECKOUT_ALL = SHARED + ("`git checkout -- .` discards every uncommitted change in the folder, other "
                         "roles' included. Restore only your own files: git restore -- <your files>")
ATTRIBUTION = ("Blocked by the no-attribution rule: Git artifacts carry no AI co-author or "
               "\"Generated with\" line. Remove that line from the message and commit again")

REBUILD = "docker compose -p sigmarail -f deploy/compose.primary.yml up -d --build --no-deps <services>"
DATA_UPDATER = ('Blocked by the live-stack rule (AGENTS.md, "Production and LEAN"): '
                "`scripts/data-updater.sh up` and `build` rebuild the data updater, and only the Lead "
                "runs them, during a data step. The Lead runs: "
                "SIGMARAIL_LEAD_DATA_STEP=1 scripts/data-updater.sh <up|build>")
COMPOSE_DOWN = ('Blocked by the live-stack rule (AGENTS.md, "Test containers"): '
                "`docker compose -p sigmarail down` takes the live stack down. Remove test containers "
                "with scripts/docker-test-cleanup.sh; the Lead rebuilds named services with: " + REBUILD)
COMPOSE_UP = ('Blocked by the live-stack rule (AGENTS.md, "Production and LEAN"): '
              "`docker compose -p sigmarail up` with no services named, or with data-updater, recreates "
              "the data updater from the work folder. Name the services, never data-updater: " + REBUILD)
DOCKER_STOP = ('Blocked by the live-stack rule (AGENTS.md, "Test containers"): '
               "`docker {verb} {name}` stops a live stack or paper deployment container. "
               "Remove test containers with scripts/docker-test-cleanup.sh")

LEAD_OVERRIDE = "SIGMARAIL_LEAD_DATA_STEP"
LIVE_PROJECT = "sigmarail"
LIVE_COMPOSE_FILE = "compose.primary.yml"  # its `name:` is sigmarail
LIVE_CONTAINER = re.compile(r"^sigmarail-live-|^sigmarail-(?!test-)[a-z0-9][a-z0-9_-]*-\d+$")

AI_NAMES = r"(?:claude|anthropic|codex|copilot|chatgpt|openai|gpt|gemini|cursor|ai)"
ATTRIBUTION_LINE = re.compile(
    r"co-authored-by:[^\n]*\b" + AI_NAMES + r"\b|generated (?:with|by)[^\n]*\b" + AI_NAMES + r"\b",
    re.IGNORECASE)

OPERATORS = set(";&|()\n")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
SHELLS = {"bash", "sh", "zsh"}
WRAPPERS = {"sudo", "command", "nohup", "time", "exec", "builtin"}

Command = tuple[dict[str, str], list[str]]  # (assignments before it, argv)


# --- Splitting a command line ---------------------------------------------------------------

def strip_heredocs(text: str) -> str:
    """Drop heredoc bodies: they are a command's input, not commands."""
    lines = text.split("\n")
    out: list[str] = []
    pending: list[str] = []
    for line in lines:
        if pending:
            if line.strip() == pending[0]:
                pending.pop(0)
            continue
        out.append(line)
        pending.extend(m.group(2) for m in HEREDOC.finditer(line))
    return "\n".join(out)


def tokens(text: str) -> list[str]:
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()<>\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:  # an unbalanced quote: fall back to words and operators
        return re.findall(r"[;&|()<>\n]+|[^\s;&|()<>]+", text)


def simple_commands(text: str, depth: int = 0) -> list[Command]:
    commands: list[Command] = []
    words: list[str] = []
    skip_next = False

    def flush() -> None:
        if words:
            commands.extend(unwrap(list(words), depth))
        words.clear()

    for tok in tokens(strip_heredocs(text)):
        if skip_next:
            skip_next = False
            continue
        if tok and set(tok) <= OPERATORS:
            flush()
        elif tok and set(tok) <= set("<>&"):
            skip_next = True  # a redirection and its target
        elif tok in ("$", "`"):
            continue
        else:
            words.append(tok)
    flush()
    return commands


def unwrap(words: list[str], depth: int) -> list[Command]:
    """Take off assignments and wrappers (env, sudo, bash -c ...) down to the real command."""
    env: dict[str, str] = {}
    i = 0
    while i < len(words):
        word = words[i]
        name = os.path.basename(word)
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", word):
            key, _, value = word.partition("=")
            env[key] = value
            i += 1
        elif name in WRAPPERS:
            i += 1
        elif name == "env":
            i += 1
            while i < len(words) and words[i].startswith("-"):
                i += 2 if words[i] in ("-u", "--unset", "-C", "--chdir", "-S") else 1
        elif name in SHELLS and "-c" in words[i + 1:] and depth < 3:
            script_at = words.index("-c", i + 1) + 1
            return simple_commands(words[script_at], depth + 1) if script_at < len(words) else []
        elif name == "eval" and depth < 3:
            return simple_commands(" ".join(words[i + 1:]), depth + 1)
        else:
            break
    return [(env, words[i:])] if i < len(words) else []


# --- A3: git ----------------------------------------------------------------------------------

GIT_GLOBAL_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix",
                         "--config-env", "--exec-path"}
COMMIT_WITH_VALUE = {"-m", "--message", "-F", "--file", "-c", "--reedit-message", "-C",
                     "--reuse-message", "-t", "--template", "--author", "--date", "--fixup",
                     "--squash", "--trailer", "--cleanup", "--pathspec-from-file"}
COMMIT_SHORT_VALUE = set("mFcCt")


def git_subcommand(argv: list[str]) -> tuple[str | None, list[str]]:
    i = 1
    while i < len(argv) and argv[i].startswith("-"):
        i += 2 if argv[i] in GIT_GLOBAL_WITH_VALUE else 1
    return (argv[i], argv[i + 1:]) if i < len(argv) else (None, [])


def commits_all(args: list[str]) -> bool:
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            return False
        if arg == "--all":
            return True
        if arg in COMMIT_WITH_VALUE:
            i += 2
            continue
        if arg.startswith("-") and not arg.startswith("--"):
            for flag in arg[1:]:
                if flag == "a":
                    return True
                if flag in COMMIT_SHORT_VALUE:
                    break  # the rest of the word is the option's value
        i += 1
    return False


def adds_all(args: list[str]) -> bool:
    for arg in args:
        if arg in ("--all", "--no-ignore-removal", ".", "./", ":/"):
            return True
        if arg.startswith("-") and not arg.startswith("--") and "A" in arg[1:]:
            return True
    return False


def git_rule(argv: list[str]) -> str | None:
    sub, args = git_subcommand(argv)
    if sub == "add" and adds_all(args):
        return ADD_ALL
    if sub == "commit" and commits_all(args):
        return COMMIT_ALL
    if sub == "stash":
        action = next((a for a in args if not a.startswith("-")), None)
        if action not in ("list", "show"):
            return STASH
    if sub == "reset":
        return RESET
    if sub == "checkout" and any(a in (".", "./", ":/") for a in args):
        return CHECKOUT_ALL
    return None


# --- A6: the live stack -----------------------------------------------------------------------

COMPOSE_GLOBAL_WITH_VALUE = {"-p", "--project-name", "-f", "--file", "--env-file", "--profile",
                             "--project-directory", "--ansi", "--progress", "--parallel"}
UP_WITH_VALUE = {"--scale", "-t", "--timeout", "--exit-code-from", "--pull", "--wait-timeout",
                 "--attach", "--no-attach", "--attach-dependencies"}
DOCKER_STOPS = {"rm", "stop", "kill"}
DOCKER_STOP_WITH_VALUE = {"-t", "--time", "-s", "--signal"}


def compose_rule(env: dict[str, str], argv: list[str]) -> str | None:
    project = env.get("COMPOSE_PROJECT_NAME")
    files: list[str] = []
    i = 0
    while i < len(argv) and argv[i].startswith("-"):
        opt, eq, value = argv[i].partition("=")
        if opt in COMPOSE_GLOBAL_WITH_VALUE and not eq:
            value = argv[i + 1] if i + 1 < len(argv) else ""
            i += 1
        if opt in ("-p", "--project-name"):
            project = value
        elif opt in ("-f", "--file"):
            files.append(value)
        i += 1
    if project is None and any(os.path.basename(f) == LIVE_COMPOSE_FILE for f in files):
        project = LIVE_PROJECT
    if project != LIVE_PROJECT or i >= len(argv):
        return None
    sub, args = argv[i], argv[i + 1:]
    if sub == "down":
        return COMPOSE_DOWN
    if sub == "up":
        services: list[str] = []
        j = 0
        while j < len(args):
            if args[j] in UP_WITH_VALUE:
                j += 2
                continue
            if not args[j].startswith("-"):
                services.append(args[j])
            j += 1
        if not services or "data-updater" in services:
            return COMPOSE_UP
    return None


def live_stack_rule(env: dict[str, str], argv: list[str]) -> str | None:
    name = os.path.basename(argv[0])
    if name in SHELLS and len(argv) > 1:
        argv = argv[1:]
        name = os.path.basename(argv[0])
    if name == "data-updater.sh":
        action = next((a for a in argv[1:] if not a.startswith("-")), None)
        if action in ("up", "build") and env.get(LEAD_OVERRIDE) != "1":
            return DATA_UPDATER
        return None
    if name == "docker-compose":
        return compose_rule(env, argv[1:])
    if name != "docker" or len(argv) < 2:
        return None
    if argv[1] == "compose":
        return compose_rule(env, argv[2:])
    verb_at = 2 if argv[1] == "container" else 1
    verb = argv[verb_at] if verb_at < len(argv) else None
    if verb not in DOCKER_STOPS:
        return None
    args = argv[verb_at + 1:]
    j = 0
    while j < len(args):
        if args[j] in DOCKER_STOP_WITH_VALUE:
            j += 2
            continue
        if not args[j].startswith("-") and LIVE_CONTAINER.match(args[j]):
            return DOCKER_STOP.format(verb=verb, name=args[j])
        j += 1
    return None


# --- The hook -----------------------------------------------------------------------------------

def check(command: str) -> str | None:
    commands = simple_commands(command)
    for env, argv in commands:
        if os.path.basename(argv[0]) == "git":
            found = git_rule(argv)
            if found:
                return found
        found = live_stack_rule(env, argv)
        if found:
            return found
    commits = any(os.path.basename(a[0]) == "git" and git_subcommand(a)[0] == "commit"
                  for _, a in commands)
    if commits and ATTRIBUTION_LINE.search(command):
        return ATTRIBUTION
    return None


def main() -> int:
    try:
        call = json.load(sys.stdin)
    except ValueError:
        return 0
    command = (call.get("tool_input") or {}).get("command") or ""
    found = check(command) if isinstance(command, str) else None
    if found:
        sys.stderr.write(found + "\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
