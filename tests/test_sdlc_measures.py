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
