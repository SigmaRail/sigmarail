"""The agents' hooks in .claude/hooks/ (issue #1062; #1059 items A3, A4, A6 and A7).

Each test feeds a hook the JSON a tool call sends on stdin, as the agent harness does, and
checks the exit code and the exact message: a blocked call exits 2 with the rule and the way
through on stderr; an allowed call exits 0 and prints nothing.
"""

from __future__ import annotations

import json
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

ADD_ALL = ("Blocked by the shared-folder rule (AGENTS.md, \"Working and validation rules\"): "
           "`git add -A`, `git add --all` and `git add .` stage other roles' changes too. "
           "Commit only your own paths: git commit -- <your files>")
COMMIT_ALL = ("Blocked by the shared-folder rule (AGENTS.md, \"Working and validation rules\"): "
              "`git commit -a` commits other roles' changes too. "
              "Commit only your own paths: git commit -- <your files>")
STASH = ("Blocked by the shared-folder rule (AGENTS.md, \"Working and validation rules\"): "
         "`git stash` changes the one stash every worktree and session shares; only `git stash list` "
         "and `git stash show` pass. Set your work aside with a commit of your own paths: "
         "git commit -- <your files>")
RESET = ("Blocked by the shared-folder rule (AGENTS.md, \"Working and validation rules\"): "
         "`git reset` moves the index or the branch under every role in the work folder. "
         "Unstage your own files with git restore --staged -- <your files>; undo a commit with a new commit")
CHECKOUT_ALL = ("Blocked by the shared-folder rule (AGENTS.md, \"Working and validation rules\"): "
                "`git checkout -- .` discards every uncommitted change in the folder, other roles' included. "
                "Restore only your own files: git restore -- <your files>")
ATTRIBUTION = ("Blocked by the no-attribution rule: Git artifacts carry no AI co-author or "
               "\"Generated with\" line. Remove that line from the message and commit again")


@pytest.mark.parametrize(("command", "message"), [
    ("git add -A", ADD_ALL),
    ("git add --all", ADD_ALL),
    ("git add .", ADD_ALL),
    ("git add -vA", ADD_ALL),
    ("git -C packages/webapp add -A", ADD_ALL),
    ("cd packages && git add .", ADD_ALL),
    ("git status\ngit add -A", ADD_ALL),
    ("bash -c 'git add -A'", ADD_ALL),
    ("git commit -a -m wip", COMMIT_ALL),
    ("git commit -am wip", COMMIT_ALL),
    ("git commit --all -m wip", COMMIT_ALL),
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
])
def test_git_guard_blocks(command, message):
    result = run_hook(BASH_GUARD, bash_call(command))
    assert (result.returncode, result.stderr, result.stdout) == (2, message + "\n", "")


@pytest.mark.parametrize("command", [
    "git add scripts/sdlc-measures.py tests/test_sdlc_measures.py",
    "git add -p scripts/x.py",
    "git commit -m 'Hooks: refuse git add -A' -- .claude/hooks/bash_guard.py",
    "git commit -m 'fix the -a flag' -- x.py",
    "git commit -m wip -- .",
    "git commit -F - -- AGENTS.md <<'EOF'\nNever run git add -A or git reset\nEOF",
    'git commit -m "Add x\n\nCo-Authored-By: Jane Doe <jane@example.com>" -- x.py',
    "git commit -m 'Catalogs generated with build.py' -- x.json",
    "git stash list",
    "git stash show -p stash@{0}",
    "git checkout -b feat/1062-hooks",
    "git checkout main -- scripts/x.py",
    "git restore --staged -- scripts/x.py",
    "git log --grep reset --oneline",
    "echo 'git reset --hard'",
    "gh pr create --title 'Hooks' --body 'Blocks git add -A'",
])
def test_git_guard_allows(command):
    result = run_hook(BASH_GUARD, bash_call(command))
    assert (result.returncode, result.stderr, result.stdout) == (0, "", "")


# --- A6: the live stack ---------------------------------------------------------------------

DATA_UPDATER = ("Blocked by the live-stack rule (AGENTS.md, \"Production and LEAN\"): "
                "`scripts/data-updater.sh up` and `build` rebuild the data updater, and only the Lead "
                "runs them, during a data step. The Lead runs: "
                "SIGMARAIL_LEAD_DATA_STEP=1 scripts/data-updater.sh <up|build>")
COMPOSE_DOWN = ("Blocked by the live-stack rule (AGENTS.md, \"Test containers\"): "
                "`docker compose -p sigmarail down` takes the live stack down. Remove test containers "
                "with scripts/docker-test-cleanup.sh; the Lead rebuilds named services with: "
                "docker compose -p sigmarail -f deploy/compose.primary.yml up -d --build --no-deps <services>")
COMPOSE_UP = ("Blocked by the live-stack rule (AGENTS.md, \"Production and LEAN\"): "
              "`docker compose -p sigmarail up` with no services named, or with data-updater, recreates "
              "the data updater from the work folder. Name the services, never data-updater: "
              "docker compose -p sigmarail -f deploy/compose.primary.yml up -d --build --no-deps <services>")


def docker_stop(verb: str, name: str) -> str:
    return ("Blocked by the live-stack rule (AGENTS.md, \"Test containers\"): "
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
        "Spec sources, `glossary.json`, SigmaRail SQL and lineage",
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


def test_e2e_text_ignores_files_outside_webapp_src(webapp):
    doc = webapp / "docs/guide.md"
    result = run_hook(E2E_TEXT, post_edit(doc, "'Queue the backtest'", "'Start'"))
    assert (result.returncode, result.stderr, result.stdout) == (0, "", "")


# --- Wiring and speed -----------------------------------------------------------------------

def test_settings_run_each_hook_on_its_tool_calls():
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    hooks = settings["hooks"]
    command = 'python3 "$CLAUDE_PROJECT_DIR/.claude/hooks/{}"'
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
