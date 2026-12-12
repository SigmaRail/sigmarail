"""Rework and CI measures from GitHub data (scripts/sdlc-measures.py; issue #1063, #1059 A5).

The script runs on a fixed fixture of two pull requests, read as `gh api` would return them,
and the counts below are worked out by hand from it:

- #10: eight commits, one a merge (left out). Corrections: the review and wording fix, the
  revert and the Architect's corrections. "Preview", "reverts on main" and "Reviewer" are not.
  Runs before the merge, in time order: failure, cancelled, green (3). The issue #12 is cited
  twice after the pull request opened; #5 was opened before it and #13 is a pull request.
- #11 repeats two of #10's commits; the totals count each SHA once. "Sentences" is not
  "sentence". No run is green.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "sdlc-measures.py"
FIXTURE = ROOT / "tests" / "fixtures" / "sdlc_measures.json"

EXPECTED = """\
#10 Data: a thing
  7 commits (1 merge commit left out), 3 corrections, 3 CI runs to the first green ci-ok, \
2.6 days from the first commit to merge, follow-up issues: #12
  111111111111     Data: the thing (#9)
  222222222222     MCP: PreviewSigmaRailQuery previews a query (#9)
  333333333333  C  Studio: the thing's wording (#10 review)  [review, wording]
  555555555555  C  Revert "Data: the thing (#9)"  [revert]
  666666666666     The restore reverts on main before the snapshots
  777777777777     Reviewer notes are kept
  888888888888  C  Glossary: the Architect's corrections  [Architect's]

#11 Spec: more
  6 commits, 4 corrections, no green ci-ok in 2 CI runs, \
3.5 days from the first commit to merge, follow-up issues: none
  111111111111     Data: the thing (#9)  (also in #10)
  888888888888  C  Glossary: the Architect's corrections  [Architect's]  (also in #10)
  aaaaaaaaaaaa  C  Spec: a refused field reads as a sentence for a person (#11 design check)  [design check, sentence]
  bbbbbbbbbbbb     Spec: rules read as sentences (#11)
  cccccccccccc  C  Deploy: the designer's words (#11)  [designer]
  dddddddddddd  C  Spec and backend: fixes from the #11 review  [review, fixes from]

Total: 6 corrections in 11 distinct non-merge commits (54.5%)
"""


def test_measures_from_a_fixture():
    result = subprocess.run([sys.executable, str(SCRIPT), "--from-json", str(FIXTURE), "10", "11"],
                            capture_output=True, text=True, timeout=30, check=False)
    assert (result.returncode, result.stderr) == (0, "")
    assert result.stdout == EXPECTED


def test_correction_patterns_are_word_bounded():
    spec = importlib.util.spec_from_file_location("sdlc_measures", SCRIPT)
    measures = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(measures)
    assert [measures.corrections(t) for t in (
        "Studio: preview the query",
        "Design checks pass",
        "Wordings",
        "Architect: notes",
        "The #983 restore reverts on main",
        "Review fixes for #983",
        "Gate: the Architect’s nit",
        "Gate: the designer nit (#942 design check)",
    )] == [[], [], [], [], [], ["review"], ["Architect's"], ["design check", "designer"]]


# --- Reading GitHub: `gh` is the outside world, so a fake `gh` on PATH serves REST pages -------

FAKE_GH = """\
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
    log.write(" ".join(args) + "\\n")
answers = json.load(open(os.environ["FAKE_GH_ANSWERS"], encoding="utf-8"))
if args[:3] != ["api", "--paginate", "--slurp"] or args[3] not in answers:
    sys.exit("fake gh: no answer for " + " ".join(args))
print(json.dumps(answers[args[3]]))
"""


def rest_answers(pull: dict) -> dict:
    """The REST pages GitHub would send for one pull request of the fixture, split over pages."""
    repo, n = "example/repo", pull["number"]
    commits = [{"sha": c["sha"], "parents": [{"sha": "p"}] * c["parents"],
                "commit": {"message": c["title"] + "\n\nBody text.", "author": {"date": c["date"]},
                           "committer": {"date": "2026-12-05T00:00:00Z"}}} for c in pull["commits"]]
    runs = [{"id": r["id"], "created_at": r["created_at"], "conclusion": r["conclusion"],
             "name": "SigmaRail CI"} for r in pull["ci_runs"]]
    jobs = {r["id"]: [{"name": "unit", "conclusion": "success"},
                      {"name": "ci-ok", "conclusion": r["ci_ok"]}]
            for r in pull["ci_runs"] if r["ci_ok"] is not None}
    timeline = [{"event": "labeled", "label": {"name": "goal"}}]
    for ref in pull["cross_references"]:
        issue = {"number": ref["number"], "created_at": ref["created_at"]}
        if ref["is_pull_request"]:
            issue["pull_request"] = {"url": "https://example.invalid"}
        timeline.append({"event": "cross-referenced", "source": {"type": "issue", "issue": issue}})
    answers = {
        f"repos/{repo}/pulls/{n}": [{"number": n, "title": pull["title"], "created_at": pull["created_at"],
                                     "merged_at": pull["merged_at"], "head": {"ref": pull["head_ref"]}}],
        f"repos/{repo}/pulls/{n}/commits?per_page=100": [commits[:5], commits[5:]],
        f"repos/{repo}/actions/workflows/ci.yml/runs?per_page=100&branch={pull['head_ref']}":
            [{"total_count": len(runs), "workflow_runs": runs[:2]}, {"total_count": len(runs), "workflow_runs": runs[2:]}],
        f"repos/{repo}/issues/{n}/timeline?per_page=100": [timeline],
    }
    for run_id, run_jobs in jobs.items():
        answers[f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100"] = [{"total_count": 2, "jobs": run_jobs}]
    return answers


def test_fetch_reads_github_pages(tmp_path):
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    pull = fixture["pulls"][0]
    (tmp_path / "bin").mkdir()
    gh = tmp_path / "bin" / "gh"
    gh.write_text(f"#!{sys.executable}\n" + FAKE_GH, encoding="utf-8")
    gh.chmod(0o755)
    answers, log, saved = tmp_path / "answers.json", tmp_path / "gh.log", tmp_path / "saved.json"
    answers.write_text(json.dumps(rest_answers(pull)), encoding="utf-8")
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}",
           "FAKE_GH_ANSWERS": str(answers), "FAKE_GH_LOG": str(log)}
    result = subprocess.run([sys.executable, str(SCRIPT), "--repo", "example/repo", "--save-json", str(saved), "10"],
                            capture_output=True, text=True, timeout=30, check=False, env=env)
    assert (result.returncode, result.stderr) == (0, "")
    # What it read is what the fixture holds, so the report is the fixture's.
    assert json.loads(saved.read_text(encoding="utf-8")) == {"repo": "example/repo", "pulls": [pull]}
    assert result.stdout == EXPECTED.split("\n\n#11")[0] + "\n\nTotal: 3 corrections in 7 distinct non-merge commits (42.9%)\n"
    # Jobs are read in run order up to the first green ci-ok (101, 102, 103), not for 104 or 105.
    assert log.read_text(encoding="utf-8").splitlines() == [
        f"api --paginate --slurp {path}" for path in (
            "repos/example/repo/pulls/10",
            "repos/example/repo/pulls/10/commits?per_page=100",
            "repos/example/repo/actions/workflows/ci.yml/runs?per_page=100&branch=feat/10-thing",
            "repos/example/repo/actions/runs/101/jobs?per_page=100",
            "repos/example/repo/actions/runs/102/jobs?per_page=100",
            "repos/example/repo/actions/runs/103/jobs?per_page=100",
            "repos/example/repo/issues/10/timeline?per_page=100",
        )]


# --- Tokens per goal, from local Claude Code transcripts (#1059) --------------------------------

def assistant(branch: str, message_id: str, usage: dict) -> str:
    return json.dumps({"type": "assistant", "gitBranch": branch,
                       "message": {"id": message_id, "role": "assistant", "usage": usage}})


def test_tokens_per_goal_from_transcripts(tmp_path):
    """#10's branch: message m1 is written twice (one line per content block) and counted once;
    m2 is in a subagent's transcript one folder down. m3 is on another branch, the user line
    carries no usage, and a torn line is skipped. #11's branch has no transcript lines."""
    usage1 = {"input_tokens": 10, "cache_creation_input_tokens": 2000, "cache_read_input_tokens": 50000,
              "output_tokens": 300}
    usage2 = {"input_tokens": 5, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": 20000,
              "output_tokens": 700}
    session = tmp_path / "-repo"
    (session / "s1" / "subagents").mkdir(parents=True)
    (session / "s1.jsonl").write_text("\n".join([
        assistant("feat/10-thing", "m1", usage1),
        assistant("feat/10-thing", "m1", usage1),
        assistant("main", "m3", usage2),
        json.dumps({"type": "user", "gitBranch": "feat/10-thing", "message": {"role": "user"}}),
        '{"type": "assistant", "gitBranch": "feat/10-thing", "mess',
    ]) + "\n", encoding="utf-8")
    (session / "s1" / "subagents" / "agent-1.jsonl").write_text(
        assistant("feat/10-thing", "m2", usage2) + "\n", encoding="utf-8")
    result = subprocess.run([sys.executable, str(SCRIPT), "--from-json", str(FIXTURE),
                             "--tokens", "--transcripts", str(tmp_path), "10", "11"],
                            capture_output=True, text=True, timeout=30, check=False)
    assert (result.returncode, result.stderr) == (0, "")
    expected = EXPECTED.replace(
        "follow-up issues: #12\n",
        "follow-up issues: #12\n  tokens on feat/10-thing: 2 model calls; 15 input, 3,000 cache write, "
        "70,000 cache read, 1,000 output\n").replace(
        "follow-up issues: none\n",
        "follow-up issues: none\n  tokens on feat/11-more: no model calls in the transcripts\n")
    assert result.stdout == expected
