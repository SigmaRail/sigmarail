---
name: review-panel
description: Review one SigmaRail pull request with several independent reviewers who then challenge each other's findings. Use when asked for a review panel, a debated or multi-reviewer review, or as the review step of a development cycle.
---

# Review panel

Give it a pull request number. It needs the issue the pull request closes and the design records for the area (from `docs/adr/README.md`).

## Round 1: independent review

Start four `reviewer` agents at the same time, one per angle: `correctness`, `contract`, `tests`, `challenge`. Give each only the pull request number, the issue number, its angle, the 1–3 record paths, and the checkout to read. Do not tell a reviewer what the others are looking for.

For a change of only documentation or design records, run `contract` and `challenge` only.

## Round 2: rebuttal

Number every finding. Send each reviewer the others' findings (not its own) and ask for `confirm`, `rebut` or `no view` on each, with the code that supports a rebuttal. Continue the same reviewer agents so they keep their context; do not start new ones.

## Decide

- Keep a finding that another reviewer confirmed, or that nobody rebutted and you verified yourself in the code.
- Drop a finding that was rebutted with evidence you checked.
- Where reviewers still disagree after one rebuttal round, read the code and decide. Say that you decided, and why. Do not run a third round.

## Report

List the surviving findings, blocking first, each with `path:line`, the defect, and the case that shows it. State how many were raised and how many were dropped. If none survive, say so.

Post the findings to the pull request as one comment only when the owner or the cycle's lead asked for that. Never approve, request changes through GitHub's review state, or merge.
