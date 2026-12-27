"""The agents' hooks in .claude/hooks/ (issue #1062; #1059 items A3, A4, A6 and A7).

Each test feeds a hook the JSON a tool call sends on stdin, as the agent harness does, and
checks the exit code and the exact message: a blocked call exits 2 with the rule and the way
through on stderr; an allowed call exits 0 and prints nothing.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT / ".claude" / "hooks"
BASH_GUARD = HOOKS / "bash_guard.py"
GENERATED = HOOKS / "generated_files.py"
E2E_TEXT = HOOKS / "e2e_text.py"


def run_hook(hook: Path, payload: dict) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(hook)], input=json.dumps(payload),
                          capture_output=True, text=True, timeout=10, check=False)


def bash_call(command: str) -> dict:
    return {"session_id": "test", "transcript_path": "/dev/null", "cwd": str(ROOT),
            "hook_event_name": "PreToolUse", "tool_name": "Bash",
            "tool_input": {"command": command, "description": "test"}}


def edit_call(path: Path, tool: str = "Edit") -> dict:
    tool_input = {"file_path": str(path), "old_string": "a", "new_string": "b"}
    if tool == "Write":
        tool_input = {"file_path": str(path), "content": "b"}
    return {"session_id": "test", "transcript_path": "/dev/null", "cwd": str(ROOT),
            "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input}


# --- A3: git in the shared work folder ------------------------------------------------------

ADD_ALL = ("Blocked by the shared-folder rule (AGENTS.md, \"Hard rules\"): "
           "`git add -A`, `git add --all`, `git add .` and `git add -u` with no paths stage other roles' "
           "changes too. Commit only your own paths: git commit -- <your files>")
COMMIT_ALL = ("Blocked by the shared-folder rule (AGENTS.md, \"Hard rules\"): "
              "`git commit -a` and `git commit -- .` commit other roles' changes too. "
              "Commit only your own paths: git commit -- <your files>")
STASH = ("Blocked by the shared-folder rule (AGENTS.md, \"Hard rules\"): "
         "`git stash` changes the one stash every worktree and session shares; only `git stash list` "
         "and `git stash show` pass. Set your work aside with a commit of your own paths: "
         "git commit -- <your files>")
RESET = ("Blocked by the shared-folder rule (AGENTS.md, \"Hard rules\"): "
         "`git reset` moves the index or the branch under every role in the work folder. "
         "Unstage your own files with git restore --staged -- <your files>; undo a commit with a new commit")
CHECKOUT_ALL = ("Blocked by the shared-folder rule (AGENTS.md, \"Hard rules\"): "
                "`git checkout -- .` discards every uncommitted change in the folder, other roles' included. "
                "Restore only your own files: git restore -- <your files>")
ATTRIBUTION = ("Blocked by the no-attribution rule (AGENTS.md, \"Hard rules\"): Git artifacts carry no AI co-author or "
               "\"Generated with\" line. Remove that line from the message and commit again")
AUTHOR = ("Blocked by the authorship rule (AGENTS.md, \"Hard rules\"): an agent's commits are authored by "
          "`sigmarail[bot]`, which the session sets. Commit again without --author")
CO_AUTHOR = ("Blocked by the authorship rule (AGENTS.md, \"Hard rules\"): an agent's commit has no co-author line, "
             "whoever it names. Remove that line from the message and commit again")


@pytest.mark.parametrize(("command", "message"), [
    ("git add -A", ADD_ALL),
    ("git add --all", ADD_ALL),
    ("git add .", ADD_ALL),
    ("git add -vA", ADD_ALL),
    # -u stages every tracked change in the folder when it names no paths (#1067).
    ("git add -u", ADD_ALL),
    ("git add --update", ADD_ALL),
    ("git add -uv", ADD_ALL),
    ("git add -v -u", ADD_ALL),
    ("git add -u --", ADD_ALL),
    ("git -C packages/webapp add -A", ADD_ALL),
    ("cd packages && git add .", ADD_ALL),
    ("git status\ngit add -A", ADD_ALL),
    ("bash -c 'git add -A'", ADD_ALL),
    ("git commit -a -m wip", COMMIT_ALL),
    ("git commit -am wip", COMMIT_ALL),
    ("git commit --all -m wip", COMMIT_ALL),
    # A pathspec of the whole folder commits every role's changes, as -a does.
    ("git commit -m wip -- .", COMMIT_ALL),
    ("git commit -m wip .", COMMIT_ALL),
    ("git commit -m wip -- ./", COMMIT_ALL),
    ("git commit -m wip -- :/", COMMIT_ALL),
    ("git stash", STASH),
    ("git stash -u", STASH),
    ("git stash push -u -m mine", STASH),
    ("git stash pop", STASH),
    ("git stash apply 1234abcd", STASH),
    ("git stash drop stash@{0}", STASH),
    ("echo $(git stash)", STASH),
    ("git reset", RESET),
    ("git reset --hard HEAD~1", RESET),
    ("git reset -- scripts/x.py", RESET),
    ("git checkout -- .", CHECKOUT_ALL),
    ("git checkout .", CHECKOUT_ALL),
    ('git commit -m "Add x\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" -- x.py', ATTRIBUTION),
    ("git commit -F - -- x.py <<'EOF'\nAdd x\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)\nEOF",
     ATTRIBUTION),
    # Heredoc tags with a hyphen, or quoted with a backslash.
    ("git commit -F - -- x.py <<'END-OF'\nAdd x\n\nCo-Authored-By: Claude <noreply@anthropic.com>\nEND-OF",
     ATTRIBUTION),
    ("git commit -F - -- x.py <<\\EOF\nAdd x\n\nGenerated by Codex\nEOF", ATTRIBUTION),
    ('git commit -m "Add x" -m "Co-authored-by: Helper <helper@openai.com>" -- x.py', ATTRIBUTION),
    # CI refuses another author or any co-author in the App's pull request (#1590).
    ("git commit --author='Pat Example <pat@example.com>' -m 'Add x' -- x.py", AUTHOR),
    ("git commit --author 'Pat Example <pat@example.com>' -m 'Add x' -- x.py", AUTHOR),
    ("git commit --amend --no-edit --author='Pat Example <pat@example.com>'", AUTHOR),
    ('git commit -m "Add x\n\nCo-Authored-By: Jane Doe <jane@example.com>" -- x.py', CO_AUTHOR),
    ("git commit -F - -- x.py <<'EOF'\nAdd x\n\nco-authored-by: Jane Doe <jane@example.com>\nEOF", CO_AUTHOR),
    ("git commit -m 'Add x' --trailer 'Co-authored-by: Jane Doe <jane@example.com>' -- x.py", CO_AUTHOR),
    ("git commit -m 'Add x' --trailer='Co-authored-by=Jane Doe <jane@example.com>' -- x.py", CO_AUTHOR),
    # A comment ends at the newline; the next line is a command.
    ("ls # try first\ngit reset", RESET),
    ("{ git stash; }", STASH),
    ("if git diff --quiet; then git stash; fi", STASH),
    ('echo "$(git reset --hard)"', RESET),
    ("echo `git stash`", STASH),
    ("bash -lc 'git add -A'", ADD_ALL),
])
def test_git_guard_blocks(command, message):
    result = run_hook(BASH_GUARD, bash_call(command))
    assert (result.returncode, result.stderr, result.stdout) == (2, message + "\n", "")


@pytest.mark.parametrize("command", [
    "git add scripts/sdlc-measures.py tests/test_sdlc_measures.py",
    "git add -p scripts/x.py",
    "git add -u -- scripts/x.py tests/test_x.py",
    "git add -u scripts/x.py",
    "git add --update -- docs/architecture/",
    "git commit -m 'Hooks: refuse git add -A' -- .claude/hooks/bash_guard.py",
    "git commit -m 'fix the -a flag' -- x.py",
    "git commit -m wip -- ./scripts/x.py docs/",
    "git commit -F - -- AGENTS.md <<'EOF'\nNever run git add -A or git reset\nEOF",
    "git commit -m 'Add x' --trailer 'Reviewed-by: Jane Doe <jane@example.com>' -- x.py",
    "git commit --amend --reset-author --no-edit",
    "git log --author='Pat Example'",
    "git commit -m 'Catalogs generated with build.py' -- x.json",
    "git stash list",
    "git stash show -p stash@{0}",
    "git checkout -b feat/1062-hooks",
    "git checkout main -- scripts/x.py",
    "git restore --staged -- scripts/x.py",
    "git log --grep reset --oneline",
    "echo 'git reset --hard'",
    "gh pr create --title 'Hooks' --body 'Blocks git add -A'",
    # A comment is not a command.
    "ls # try; git reset",
    "git commit -m 'Fix' -- x.py # then git reset",
    # -u takes its value in the same word: -uall is not -a.
    "git commit -uall -m wip -- x.py",
    # A quoted word that starts like an operator is still a word.
    'git commit -m "(#917 review) fix" -- x.py',
    # The attribution rule reads only the commit's own message, by whole line and tool name.
    'git commit -m "Ids are generated by the database cursor" -- x.py',
    'git commit -m "Hooks: a Co-Authored-By: Claude line is refused" -- x.py',
    "git commit -m 'Hooks' -- x.py && gh pr create --body 'Generated with [Claude Code](https://claude.com)'",
    # A heredoc's body is input, not commands.
    "cat > notes.md <<'END-OF'\ngit reset --hard\ngit add -A\nEND-OF",
])
def test_git_guard_allows(command):
    result = run_hook(BASH_GUARD, bash_call(command))
    assert (result.returncode, result.stderr, result.stdout) == (0, "", "")


def test_git_guard_reads_a_message_file(tmp_path):
    (tmp_path / "msg.txt").write_text("Add x\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n",
                                      encoding="utf-8")
    (tmp_path / "plain.txt").write_text("Add x\n\nReviewed-by: Jane Doe <jane@example.com>\n",
                                        encoding="utf-8")
    call = bash_call("git commit -F msg.txt -- x.py")
    plain = bash_call("git commit -F plain.txt -- x.py")
    call["cwd"] = plain["cwd"] = str(tmp_path)
    blocked, allowed = run_hook(BASH_GUARD, call), run_hook(BASH_GUARD, plain)
    assert (blocked.returncode, blocked.stderr) == (2, ATTRIBUTION + "\n")
    assert (allowed.returncode, allowed.stderr) == (0, "")


# --- A6: the live stack ---------------------------------------------------------------------

DATA_UPDATER = ("Blocked by the live-stack rule (docs/architecture/working-rules.md, \"Production and LEAN\"): "
                "`scripts/data-updater.sh up` and `build` rebuild the data updater, and only the Lead "
                "runs them, during a data step, as the cycle skill (step 4.1) says. Ask the Lead "
                "if the data updater needs a rebuild.")
COMPOSE_DOWN = ("Blocked by the live-stack rule (docs/architecture/working-rules.md, \"Test containers\"): "
                "`docker compose -p sigmarail down` takes the live stack down. Remove test containers "
                "with scripts/docker-test-cleanup.sh. The Lead rebuilds live services: ask the Lead.")
COMPOSE_UP = ("Blocked by the live-stack rule (docs/architecture/working-rules.md, \"Production and LEAN\"): "
              "`docker compose -p sigmarail up` with no services named, or with data-updater, recreates "
              "the data updater from the work folder. The Lead rebuilds named services "
              "(the cycle skill, step 4.1): ask the Lead.")


def docker_stop(verb: str, name: str) -> str:
    return ("Blocked by the live-stack rule (docs/architecture/working-rules.md, \"Test containers\"): "
            f"`docker {verb} {name}` stops a live stack or paper deployment container. "
            "Remove test containers with scripts/docker-test-cleanup.sh")


@pytest.mark.parametrize(("command", "message"), [
    ("scripts/data-updater.sh up", DATA_UPDATER),
    ("./scripts/data-updater.sh build", DATA_UPDATER),
    ("bash scripts/data-updater.sh up", DATA_UPDATER),
    ("SIGMARAIL_LEAD_DATA_STEP=0 scripts/data-updater.sh up", DATA_UPDATER),
    ("docker compose -p sigmarail down", COMPOSE_DOWN),
    ("docker compose -p sigmarail -f deploy/compose.primary.yml down --remove-orphans", COMPOSE_DOWN),
    # The file names the project sigmarail.
    ("docker compose -f deploy/compose.primary.yml down", COMPOSE_DOWN),
    ("docker-compose --project-name=sigmarail down", COMPOSE_DOWN),
    ("COMPOSE_PROJECT_NAME=sigmarail docker compose down", COMPOSE_DOWN),
    ("docker compose -p sigmarail up -d", COMPOSE_UP),
    ("docker compose -p sigmarail -f deploy/compose.primary.yml up -d --build --no-deps data-updater",
     COMPOSE_UP),
    ("docker compose -p sigmarail up -d --build --no-deps backend data-updater", COMPOSE_UP),
    ("docker rm -f sigmarail-backend-1", docker_stop("rm", "sigmarail-backend-1")),
    ("docker stop sigmarail-data-updater-1", docker_stop("stop", "sigmarail-data-updater-1")),
    ("docker container stop -t 5 sigmarail-live-1a2b3c4d", docker_stop("stop", "sigmarail-live-1a2b3c4d")),
    ("docker kill sigmarail-worker-1", docker_stop("kill", "sigmarail-worker-1")),
])
def test_live_stack_guard_blocks(command, message):
    result = run_hook(BASH_GUARD, bash_call(command))
    assert (result.returncode, result.stderr, result.stdout) == (2, message + "\n", "")


@pytest.mark.parametrize("command", [
    "SIGMARAIL_LEAD_DATA_STEP=1 scripts/data-updater.sh up",
    "scripts/data-updater.sh status",
    "scripts/docker-test-cleanup.sh",
    # The Lead's documented rebuild of named services.
    ("env -u SIGMARAIL_LEAN_IMAGE SIGMARAIL_BUILD_REVISION=96714ded docker compose -p sigmarail "
     "-f deploy/compose.primary.yml up -d --build --no-deps backend worker"),
    "docker compose -p sigmarail ps",
    "docker compose -p sigmarail logs -f backend",
    "docker compose -p sigmarail-test-e2e -f deploy/compose.e2e.yml down",
    "docker compose -f deploy/compose.e2e.yml down",
    "docker rm -f sigmarail-test-clickhouse-4242-clickhouse-1",
    "docker ps --filter label=org.sigmarail.purpose=test",
])
def test_live_stack_guard_allows(command):
    result = run_hook(BASH_GUARD, bash_call(command))
    assert (result.returncode, result.stderr, result.stdout) == (0, "", "")


# --- A4: generated and copied files ---------------------------------------------------------

def generated(path: str, made_from: str, regenerate: str) -> str:
    return ("Blocked by the generated-files rule (docs/architecture/contracts.md, \"Generated and copied files\"): "
            f"{path} is made from {made_from}. Change its source, then run: {regenerate}")


# One path per row of the table that names a command which regenerates it.
@pytest.mark.parametrize(("path", "message"), [
    ("packages/sigmarail-spec/src/sigmarail_spec/data/field_catalog.json", generated(
        "packages/sigmarail-spec/src/sigmarail_spec/data/field_catalog.json",
        "Spec sources, `glossary.json`, `examples/v3/manifest.json` and the examples it lists (ADR 0074), "
        "SigmaRail SQL and lineage",
        "`python packages/sigmarail-spec/tools/build.py`")),
    ("packages/sigmarail-spec/spec/sources.lock.json", generated(
        "packages/sigmarail-spec/spec/sources.lock.json", "hashes of the paths in `SOURCES`",
        "`python packages/sigmarail-spec/tools/build.py --write-lock`")),
    ("trading_lab/sigmarail_spec/lang/nodes.py", generated(
        "trading_lab/sigmarail_spec/lang/nodes.py", "the Spec runtime subset",
        "`python packages/sigmarail-spec/tools/sync_lean_vendor.py --destination trading_lab/sigmarail_spec --write`")),
    ("packages/sigmarail-spec/tests/fixtures/editing/build-liquid-rs-leaders.json", generated(
        "packages/sigmarail-spec/tests/fixtures/editing/build-liquid-rs-leaders.json",
        "`tools/editing_fixtures.py`", "`python packages/sigmarail-spec/tools/editing_fixtures.py`")),
    ("packages/webapp-libs/webapp-api-client/graphql/schema/api.graphql", generated(
        "packages/webapp-libs/webapp-api-client/graphql/schema/api.graphql",
        "the backend's GraphQL schema", "`pnpm nx run webapp-api-client:graphql:download-schema`")),
    ("packages/webapp-libs/webapp-api-client/src/graphql/__generated/gql/graphql.ts", generated(
        "packages/webapp-libs/webapp-api-client/src/graphql/__generated/gql/graphql.ts",
        "`api.graphql` and the webapp's operations",
        "`pnpm nx run webapp-api-client:graphql:generate-types`")),
    ("src/sigmarail/spec/module-manifest.json", generated(
        "src/sigmarail/spec/module-manifest.json",
        "`tools/generate_lineage_manifest.py` over `src/sigmarail/sql/schema`",
        "`python tools/generate_lineage_manifest.py`")),
    ("src/sigmarail/sql/extensions/etf/contract.json", generated(
        "src/sigmarail/sql/extensions/etf/contract.json",
        "`tools/generate_extension_contracts.py` over each module's `manifest.json` and SQL",
        "`python tools/generate_extension_contracts.py`")),
    ("packages/backend/uv.lock", generated(
        "packages/backend/uv.lock", "package manifests",
        "`pnpm install` for `pnpm-lock.yaml`; `uv lock` in `packages/backend` for `uv.lock`")),
])
@pytest.mark.parametrize("tool", ["Edit", "Write"])
def test_generated_files_refused(path, message, tool):
    result = run_hook(GENERATED, edit_call(ROOT / path, tool))
    assert (result.returncode, result.stderr, result.stdout) == (2, message + "\n", "")


@pytest.mark.parametrize("path", [
    # Rows written by hand: no command regenerates them.
    "packages/mcp-server/mutation-allowlist.txt",
    "deploy/compose.primary.yml",
    "packages/backend/apps/sigmarail_bridge/migrations/0042_example.py",
    # Sources and the table itself.
    "packages/sigmarail-spec/src/sigmarail_spec/document.py",
    "docs/architecture/contracts.md",
    "packages/sigmarail-spec/tools/build.py",
])
def test_generated_files_hand_written_pass(path):
    result = run_hook(GENERATED, edit_call(ROOT / path))
    assert (result.returncode, result.stderr, result.stdout) == (0, "", "")


def test_generated_files_outside_a_checkout_pass(tmp_path):
    result = run_hook(GENERATED, edit_call(tmp_path / "trading_lab" / "sigmarail_spec" / "x.py"))
    assert (result.returncode, result.stderr, result.stdout) == (0, "", "")


# --- A7: text the end-to-end tests look for -------------------------------------------------

@pytest.fixture
def webapp(tmp_path: Path) -> Path:
    e2e = tmp_path / "packages" / "webapp" / "e2e"
    e2e.mkdir(parents=True)
    (e2e / "studio.e2e.ts").write_text(
        "await page.getByRole('button', { name: 'Queue the backtest' }).click();\n"
        "await expect(page.getByText('No strategies yet')).toBeVisible();\n"
        "await page.getByRole('button', { name: 'Save' }).click();\n", encoding="utf-8")
    (e2e / "support.ts").write_text("export const title = 'Queue the backtest';\n", encoding="utf-8")
    (tmp_path / "packages" / "webapp" / "src").mkdir()
    return tmp_path


def post_edit(path: Path, old: str, new: str) -> dict:
    return {"session_id": "test", "transcript_path": "/dev/null", "cwd": str(path.parent),
            "hook_event_name": "PostToolUse", "tool_name": "Edit",
            "tool_input": {"file_path": str(path), "old_string": old, "new_string": new},
            "tool_response": {"filePath": str(path)}}


def e2e_context(lines: str) -> str:
    return json.dumps({"hookSpecificOutput": {
        "hookEventName": "PostToolUse",
        "additionalContext": "The edit removed text the end-to-end tests in packages/webapp/e2e/ still "
                             "look for. Change those tests in the same commit, or keep the text:\n" + lines,
    }}) + "\n"


def test_e2e_text_reports_a_removed_literal(webapp):
    src = webapp / "packages/webapp/src/sigmaRail/Run.tsx"
    result = run_hook(E2E_TEXT, post_edit(src, "<Button label={'Queue the backtest'} />",
                                          "<Button label={'Start the backtest'} />"))
    assert (result.returncode, result.stderr) == (0, "")
    assert result.stdout == e2e_context(
        "- \"Queue the backtest\": packages/webapp/e2e/studio.e2e.ts, packages/webapp/e2e/support.ts")


def test_e2e_text_reports_removed_jsx_text(webapp):
    src = webapp / "packages/webapp/src/sigmaRail/List.tsx"
    result = run_hook(E2E_TEXT, post_edit(src, "<p>\n  No strategies yet\n</p>", "<p>Nothing saved</p>"))
    assert (result.returncode, result.stderr) == (0, "")
    assert result.stdout == e2e_context("- \"No strategies yet\": packages/webapp/e2e/studio.e2e.ts")


@pytest.mark.parametrize(("old", "new"), [
    # A literal under 12 characters, though the tests use it.
    ("<Button label=\"Save\" />", "<Button label=\"Keep\" />"),
    # A removed literal no test looks for.
    ("const hint = 'Pick a universe first';", "const hint = 'Choose a universe';"),
    # The literal is still there after the edit.
    ("t('Queue the backtest', 1)", "t('Queue the backtest', 2)"),
])
def test_e2e_text_unrelated_edit_prints_nothing(webapp, old, new):
    src = webapp / "packages/webapp/src/sigmaRail/Run.tsx"
    result = run_hook(E2E_TEXT, post_edit(src, old, new))
    assert (result.returncode, result.stderr, result.stdout) == (0, "", "")


def post_multi_edit(path: Path, edits: list[tuple[str, str]]) -> dict:
    payload = post_edit(path, "", "")
    payload["tool_name"] = "MultiEdit"
    payload["tool_input"] = {"file_path": str(path),
                             "edits": [{"old_string": old, "new_string": new} for old, new in edits]}
    return payload


def test_e2e_text_reports_a_literal_one_multi_edit_removes(webapp):
    src = webapp / "packages/webapp/src/sigmaRail/Run.tsx"
    result = run_hook(E2E_TEXT, post_multi_edit(src, [
        ("const hint = 'Pick a universe first';", "const hint = 'Choose a universe';"),
        ("<Button label={'Queue the backtest'} />", "<Button label={'Start the backtest'} />"),
    ]))
    assert (result.returncode, result.stderr) == (0, "")
    assert result.stdout == e2e_context(
        "- \"Queue the backtest\": packages/webapp/e2e/studio.e2e.ts, packages/webapp/e2e/support.ts")


def test_e2e_text_multi_edit_removing_no_tested_text_prints_nothing(webapp):
    src = webapp / "packages/webapp/src/sigmaRail/Run.tsx"
    result = run_hook(E2E_TEXT, post_multi_edit(src, [
        ("const hint = 'Pick a universe first';", "const hint = 'Choose a universe';"),
        ("t('Queue the backtest', 1)", "t('Queue the backtest', 2)"),
    ]))
    assert (result.returncode, result.stderr, result.stdout) == (0, "", "")


def test_e2e_text_ignores_files_outside_webapp_src(webapp):
    doc = webapp / "docs/guide.md"
    result = run_hook(E2E_TEXT, post_edit(doc, "'Queue the backtest'", "'Start'"))
    assert (result.returncode, result.stderr, result.stdout) == (0, "", "")


# --- Wiring and speed -----------------------------------------------------------------------

def test_settings_run_each_hook_on_its_tool_calls():
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    hooks = settings["hooks"]
    command = 'f="$CLAUDE_PROJECT_DIR/.claude/hooks/{}"; [ ! -f "$f" ] || python3 "$f"'
    assert hooks["PreToolUse"] == [
        {"matcher": "Bash", "hooks": [{"type": "command", "command": command.format("bash_guard.py"),
                                       "timeout": 10}]},
        {"matcher": "Edit|Write|MultiEdit|NotebookEdit",
         "hooks": [{"type": "command", "command": command.format("generated_files.py"), "timeout": 10}]},
    ]
    assert hooks["PostToolUse"] == [
        {"matcher": "Edit|MultiEdit",
         "hooks": [{"type": "command", "command": command.format("e2e_text.py"), "timeout": 10}]},
    ]


def settings_command(event: str, index: int) -> str:
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    return settings["hooks"][event][index]["hooks"][0]["command"]


@pytest.mark.parametrize(("event", "index", "payload"), [
    ("PreToolUse", 0, bash_call("git add -A")),
    ("PreToolUse", 1, edit_call(ROOT / "pnpm-lock.yaml")),
])
def test_settings_command_runs_the_hook_when_its_file_exists(event, index, payload):
    result = subprocess.run(["sh", "-c", settings_command(event, index)], input=json.dumps(payload),
                            capture_output=True, text=True, timeout=10, check=False,
                            env={"PATH": os.environ["PATH"], "CLAUDE_PROJECT_DIR": str(ROOT)})
    assert (result.returncode, result.stderr.startswith("Blocked by the ")) == (2, True)


@pytest.mark.parametrize(("event", "index", "payload"), [
    ("PreToolUse", 0, bash_call("git add -A")),
    ("PreToolUse", 1, edit_call(ROOT / "pnpm-lock.yaml")),
    ("PostToolUse", 0, post_edit(ROOT / "packages/webapp/src/x.tsx", "'Queue the backtest'", "''")),
])
def test_settings_command_passes_on_a_branch_without_the_hook(tmp_path, event, index, payload):
    # A checkout without .claude/hooks/ must not lose Bash and Edit: exit 2 would block them.
    result = subprocess.run(["sh", "-c", settings_command(event, index)], input=json.dumps(payload),
                            capture_output=True, text=True, timeout=10, check=False,
                            env={"PATH": os.environ["PATH"], "CLAUDE_PROJECT_DIR": str(tmp_path)})
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.parametrize(("hook", "payload"), [
    (BASH_GUARD, bash_call("git add scripts/x.py && git commit -m x -- scripts/x.py")),
    (GENERATED, edit_call(ROOT / "packages/sigmarail-spec/src/sigmarail_spec/document.py")),
    (E2E_TEXT, post_edit(ROOT / "packages/webapp/src/sigmaRail/x.tsx",
                         "'A label the tests may use'", "'Another label'")),
])
def test_each_tool_calls_hooks_run_under_100_ms(hook, payload):
    # Best of three, so one slow start on a busy runner doesn't decide it.
    times = []
    for _ in range(3):
        start = time.perf_counter()
        result = run_hook(hook, payload)
        times.append(time.perf_counter() - start)
        assert result.returncode == 0
    assert min(times) < 0.100


CITATIONS = ROOT / "scripts" / "check_hook_citations.py"


def load_citations():
    spec = importlib.util.spec_from_file_location("check_hook_citations", CITATIONS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_each_cited_rule_is_a_heading_in_the_cited_file():
    # A blocked call names the rule by file and heading; a moved heading would point nowhere.
    # CI's changes job runs the same check on every pull request (#1067).
    citations = load_citations()
    assert citations.cited(ROOT) == {
        ("AGENTS.md", "Hard rules"),
        ("docs/architecture/working-rules.md", "Test containers"),
        ("docs/architecture/working-rules.md", "Production and LEAN"),
        ("docs/architecture/contracts.md", "Generated and copied files"),
    }
    assert citations.missing(ROOT) == []
    result = subprocess.run([sys.executable, str(CITATIONS)], capture_output=True, text=True,
                            timeout=10, check=False)
    assert (result.returncode, result.stderr, result.stdout) == (0, "", "")


def test_citation_check_names_a_moved_heading_and_a_missing_file(tmp_path):
    hooks = tmp_path / ".claude" / "hooks"
    hooks.mkdir(parents=True)
    (hooks / "guard.py").write_text(
        'RULE = \'Blocked by the rule (AGENTS.md, "Hard rules"): ...\'\n'
        'OTHER = \'Blocked (docs/rules.md, "Containers"): ...\'\n', encoding="utf-8")
    (tmp_path / "AGENTS.md").write_text("# Guidance\n\n## Rules that are hard\n", encoding="utf-8")
    result = subprocess.run([sys.executable, str(CITATIONS), str(tmp_path)], capture_output=True,
                            text=True, timeout=10, check=False)
    assert (result.returncode, result.stdout) == (1, "")
    assert result.stderr == (
        'AGENTS.md has no heading "## Hard rules", which a hook in .claude/hooks/ cites. '
        "Keep the heading, or change the hook's citation in the same pull request.\n"
        'docs/rules.md has no heading "## Containers", which a hook in .claude/hooks/ cites. '
        "Keep the heading, or change the hook's citation in the same pull request.\n")


# --- The session's GitHub identity (#1590, ADR 0151 rule 1) ---------------------------------

IDENTITY = ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL")

NOT_SIGNED_IN = ("This session is not signed in to GitHub as the SigmaRail App: don't open, change, push or merge "
                 "anything on SigmaRail's repositories (AGENTS.md, Hard rules).\n")


def start_session(tmp_path: Path, *, helper: bool, env_file_set: bool = True) -> tuple[Path, Path, str]:
    """Run the session-start command in an empty home. Returns the home, the env file and the output."""
    home = tmp_path / "a home"
    home.mkdir()
    if helper:
        folder = home / ".config" / "sigmarail-build" / "bin"
        folder.mkdir(parents=True)
        for name in ("gh", "git"):
            (folder / name).write_text("#!/bin/sh\n", encoding="utf-8")
            (folder / name).chmod(0o755)
    env_file = tmp_path / "session-env"
    env = {"PATH": os.environ["PATH"], "HOME": str(home)}
    if env_file_set:
        env["CLAUDE_ENV_FILE"] = str(env_file)
    result = subprocess.run(["sh", "-c", settings_command("SessionStart", 1)], capture_output=True, text=True,
                            env=env, cwd=tmp_path, timeout=10, check=True)
    return home, env_file, result.stdout


@pytest.mark.parametrize("shell", ["bash", pytest.param("zsh", marks=pytest.mark.skipif(
    shutil.which("zsh") is None, reason="zsh is not installed; CI's Linux runner has only bash"))])
def test_a_session_commits_as_the_app_without_changing_git_config(tmp_path, shell):
    home, env_file, output = start_session(tmp_path, helper=True)
    assert output == ""
    show = '. "$1"; printf "%s\\n" "${PATH%%:*}" ' + " ".join(f'"${name}"' for name in IDENTITY)
    result = subprocess.run([shell, "-c", show, shell, str(env_file)], capture_output=True, text=True,
                            env={"PATH": os.environ["PATH"], "HOME": str(home)}, timeout=10, check=True)
    email = "374387117+sigmarail[bot]@users.noreply.github.com"
    assert result.stdout.splitlines() == [
        str(home / ".config" / "sigmarail-build" / "bin"), "sigmarail[bot]", email, "sigmarail[bot]", email]
    # Every variable reaches the commands the session runs, git among them.
    exported = subprocess.run([shell, "-c", '. "$1"; env', shell, str(env_file)], capture_output=True, text=True,
                              env={"PATH": os.environ["PATH"], "HOME": str(home)}, timeout=10, check=True)
    assert set(IDENTITY) <= {line.split("=", 1)[0] for line in exported.stdout.splitlines()}
    assert sorted(path.name for path in home.iterdir()) == [".config"]
    assert [path.name for path in (home / ".config").iterdir()] == ["sigmarail-build"]


def test_a_session_without_the_app_keeps_its_own_author(tmp_path):
    # Anyone who clones this public repository runs this hook: their commits stay theirs.
    _, env_file, output = start_session(tmp_path, helper=False)
    assert output == NOT_SIGNED_IN
    assert not env_file.exists()


def test_a_session_with_no_env_file_is_told_it_is_not_signed_in(tmp_path):
    # With nowhere to write the settings, the helper being installed changes nothing.
    _, _, output = start_session(tmp_path, helper=True, env_file_set=False)
    assert output == NOT_SIGNED_IN
    assert [path.name for path in tmp_path.iterdir()] == ["a home"]


def test_git_records_the_app_as_author_and_committer(tmp_path):
    # The repository's own config names a person; the session's variables win over it.
    home, env_file, _ = start_session(tmp_path, helper=True)
    repo = tmp_path / "repo"
    script = """. "$1"; set -e
"$2" init -q "$3"; cd "$3"
"$2" config user.name "Pat Example"; "$2" config user.email pat@example.com
"$2" commit -q --allow-empty -m one
"$2" log -1 --format="%an <%ae>%n%cn <%ce>"
"""
    # git by its full path: the first one on the session's PATH is the test's stand-in helper.
    result = subprocess.run(["bash", "-c", script, "bash", str(env_file), shutil.which("git"), str(repo)],
                            capture_output=True, text=True, timeout=10, check=True,
                            env={"PATH": os.environ["PATH"], "HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1"})
    app = "sigmarail[bot] <374387117+sigmarail[bot]@users.noreply.github.com>"
    assert result.stdout.splitlines() == [app, app]
