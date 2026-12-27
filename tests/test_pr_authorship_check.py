"""Who wrote a pull request (scripts/check_pr_authorship.py; ADR 0151 rules 7 and 8, issue #1590).

Each test builds a small repository shaped like the merge commit CI checks out, HEAD^1 the base and
HEAD^2 the pull request, and answers the one GitHub request with a synthetic issue.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import urllib.error
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("check_pr_authorship", ROOT / "scripts" / "check_pr_authorship.py")
check = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(check)

BOT = ("sigmarail[bot]", "374387117+sigmarail[bot]@users.noreply.github.com")
PERSON = ("Pat Example", "pat@example.com")
WEB_FLOW = ("GitHub", "noreply@github.com")
NUMBER = check.LAST_UNCHECKED_PR + 1


def git(repo: Path, *args: str, author=PERSON, committer=None) -> str:
    committer = committer or author
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": author[0], "GIT_AUTHOR_EMAIL": author[1],
           "GIT_COMMITTER_NAME": committer[0], "GIT_COMMITTER_EMAIL": committer[1]}
    return subprocess.run(["git", *args], cwd=repo, env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


def commit(repo: Path, message: str, author, committer=None) -> str:
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=author, committer=committer)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A repository on the pull request's branch, `change`, cut from a person's commit on `main`."""
    git(tmp_path, "init", "-q", "-b", "main")
    commit(tmp_path, "base\n\nCo-authored-by: Sam <sam@example.com>", PERSON)
    git(tmp_path, "checkout", "-q", "-b", "change")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def build_merge_ref(repo: Path) -> None:
    git(repo, "checkout", "-q", "--detach", "main")
    git(repo, "merge", "-q", "--no-ff", "-m", "merge ref", "change", author=WEB_FLOW)


def run(monkeypatch, *, user_id=374387117, app=None, number=NUMBER, answer=None) -> list[str]:
    """Run the check as CI does. Returns the requests it made, each as "METHOD url"."""
    requests: list[str] = []
    body = json.dumps({"user": {"id": user_id}, "performed_via_github_app": app}) if answer is None else answer

    def urlopen(request, timeout):
        requests.append(f"{request.get_method()} {request.full_url}")
        if isinstance(body, Exception):
            raise body
        return io.BytesIO(body.encode())

    monkeypatch.setattr(check.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(check.time, "sleep", lambda seconds: None)
    monkeypatch.setenv("PR_NUMBER", str(number))
    monkeypatch.setenv("REPOSITORY", "SigmaRail/sigmarail")
    monkeypatch.setenv("GITHUB_TOKEN", "synthetic")
    run.exit_code = check.main()
    return requests


def test_a_persons_pull_request_passes_whoever_wrote_its_commits(repo, monkeypatch, capsys):
    commit(repo, "mine\n\nCo-authored-by: Sam <sam@example.com>", PERSON)
    commit(repo, "the bot's", BOT)
    build_merge_ref(repo)
    requests = run(monkeypatch, user_id=755549)
    assert run.exit_code == 0
    assert capsys.readouterr().out == "Not opened by the sigmarail App or through the Claude app: passes.\n"
    assert requests == [f"GET https://api.github.com/repos/SigmaRail/sigmarail/issues/{NUMBER}"]


def test_the_apps_pull_request_passes_when_it_wrote_every_commit(repo, monkeypatch, capsys):
    commit(repo, "one", BOT)
    commit(repo, "two, made on the website", BOT, committer=WEB_FLOW)
    build_merge_ref(repo)
    run(monkeypatch)
    assert run.exit_code == 0
    assert capsys.readouterr().out == "Opened by the sigmarail App, which wrote all 2 of its commits: passes.\n"


REMEDY = (
    "Amending, rebasing or cherry-picking a commit keeps its old author. For a last commit that isn't pushed yet, "
    "run `git commit --amend --reset-author --no-edit` in an agent's session. Otherwise start a new branch from "
    "main, make each change again as a new commit there with `git cherry-pick --no-commit <commit>` and "
    "`git commit`, without co-author lines, and open a new pull request from it.\n")


def test_the_apps_pull_request_fails_on_a_persons_commit(repo, monkeypatch, capsys):
    commit(repo, "one", BOT)
    # The author decides: the App as committer does not make the commit the App's.
    sha = commit(repo, "two", PERSON, committer=BOT)
    build_merge_ref(repo)
    run(monkeypatch)
    assert run.exit_code == 1
    assert capsys.readouterr().out == (
        "This pull request was opened by the sigmarail App, so the App must be the author of every commit "
        "and no message may have a co-author line (ADR 0151, rule 7):\n"
        f"- {sha[:12]} is authored by Pat Example, not the App\n"
        + REMEDY)


@pytest.mark.parametrize("email", [
    "1374387117+sigmarail[bot]@users.noreply.github.com",
    "374387117+sigmarail[bot]@users.noreply.github.com.example.com",
    "sigmarail[bot]@users.noreply.github.com",
])
def test_the_apps_name_with_another_address_is_not_the_app(repo, monkeypatch, capsys, email):
    sha = commit(repo, "one", ("sigmarail[bot]", email))
    build_merge_ref(repo)
    run(monkeypatch)
    assert run.exit_code == 1
    assert capsys.readouterr().out.splitlines()[1:-1] == [
        f"- {sha[:12]} is authored by sigmarail[bot], not the App"]


@pytest.mark.parametrize("line", ["Co-Authored-By: Helper <helper@example.com>",
                                  "co-authored-by: Sam <sam@example.com>"])
def test_the_apps_pull_request_fails_on_a_co_author_line(repo, monkeypatch, capsys, line):
    sha = commit(repo, f"one\n\nWhy.\n\n{line}", BOT)
    commit(repo, "Explain why a Co-authored-by: line is refused", BOT)
    build_merge_ref(repo)
    run(monkeypatch)
    assert run.exit_code == 1
    assert capsys.readouterr().out.splitlines()[1:-1] == [f"- {sha[:12]} has a co-author line"]


def test_a_pull_request_opened_through_the_claude_app_fails(repo, monkeypatch, capsys):
    commit(repo, "one", BOT)
    build_merge_ref(repo)
    run(monkeypatch, user_id=755549, app={"slug": "claude"})
    assert run.exit_code == 1
    assert capsys.readouterr().out == (
        "This pull request was opened through the Claude app, under a person's login. A cloud session's work "
        "reaches GitHub only through the cloud hand-off job, which opens the pull request as the sigmarail "
        "App (ADR 0151, rule 2; https://github.com/SigmaRail/sigmarail/issues/1600). Close this one. "
        "Until that job works, cloud sessions change nothing on GitHub.\n")


def test_an_old_pull_request_is_skipped_without_asking_github(repo, monkeypatch, capsys):
    # Rule 8: the fixed number itself is skipped, and the next one is judged.
    commit(repo, "one", PERSON)
    build_merge_ref(repo)
    last = check.LAST_UNCHECKED_PR
    assert run(monkeypatch, number=last) == []
    assert run.exit_code == 0
    assert capsys.readouterr().out == f"Pull requests up to #{last} are not checked (ADR 0151, rule 8).\n"
    run(monkeypatch, number=last + 1)
    assert run.exit_code == 1


UNREADABLE = "Can't tell who opened this pull request, so the check fails: {}. Push a new commit to start it again.\n"


@pytest.mark.parametrize(("answer", "reason", "tries"), [
    (urllib.error.HTTPError("u", 403, "Forbidden", {}, None), "GitHub answered HTTP Error 403: Forbidden", 3),
    (urllib.error.URLError("no route"), "GitHub answered <urlopen error no route>", 3),
    ("<html>", "GitHub's answer is not the expected record", 1),
    # A missing field is unknown, not "no app" or "a person".
    ('{"user": {"id": 755549}}', "GitHub's answer is not the expected record", 1),
    ('{"user": null, "performed_via_github_app": null}', "GitHub's answer is not the expected record", 1),
    ('{"user": {"id": 755549}, "performed_via_github_app": {}}', "GitHub's answer is not the expected record", 1),
])
def test_an_unreadable_answer_fails(repo, monkeypatch, capsys, answer, reason, tries):
    commit(repo, "one", BOT)
    build_merge_ref(repo)
    requests = run(monkeypatch, answer=answer)
    assert run.exit_code == 1
    assert capsys.readouterr().out == UNREADABLE.format(reason)
    assert len(requests) == tries


def test_main_merged_in_by_the_app_passes(repo, monkeypatch, capsys):
    commit(repo, "one", BOT)
    git(repo, "checkout", "-q", "main")
    commit(repo, "a person's work on main\n\nCo-authored-by: Sam <sam@example.com>", PERSON)
    git(repo, "checkout", "-q", "change")
    git(repo, "merge", "-q", "--no-ff", "-m", "Merge main", "main", author=BOT)
    build_merge_ref(repo)
    run(monkeypatch)
    assert run.exit_code == 0
    # Its own commit and the merge; the person's commit is already on main.
    assert capsys.readouterr().out == "Opened by the sigmarail App, which wrote all 2 of its commits: passes.\n"


def test_a_checkout_that_is_not_the_merge_commit_fails(repo, monkeypatch, capsys):
    commit(repo, "one", BOT)
    run(monkeypatch)
    assert run.exit_code == 1
    assert capsys.readouterr().out == (
        "Can't list this pull request's commits, so the check fails: HEAD is not the merge commit "
        "GitHub builds for it, or its history was not fetched.\n")


def test_ci_runs_the_check_on_pull_requests_with_a_read_only_token():
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    jobs = workflow["jobs"]
    # A job of its own: when it fails, ci-ok fails and the test jobs still run.
    assert [name for name, job in jobs.items() if "authorship" in job.get("needs", [])] == ["ci-ok"]
    job = jobs["authorship"]
    assert job["if"] == "github.event_name == 'pull_request'"
    assert "needs" not in job
    assert job["permissions"] == {"contents": "read", "issues": "read"}
    # The merge commit with its whole history: a `ref` would replace it.
    checkout, step = job["steps"]
    assert checkout["with"] == {"fetch-depth": 0, "persist-credentials": False}
    # The exact step: values arrive as environment variables, none inside the shell text.
    assert step == {
        "name": "The App wrote what it opened",
        "env": {"PR_NUMBER": "${{ github.event.pull_request.number }}",
                "REPOSITORY": "${{ github.repository }}",
                "GITHUB_TOKEN": "${{ github.token }}"},
        "run": "python3 scripts/check_pr_authorship.py",
    }


def test_a_manual_run_does_not_report_the_required_check():
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    assert workflow["jobs"]["ci-ok"]["name"] == (
        "${{ github.event_name == 'workflow_dispatch' && 'ci-ok (manual run)' || 'ci-ok' }}")
