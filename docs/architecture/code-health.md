# Code health

Status: Accepted (owner, 2026-12-11). Owner: the Architect (`AGENTS.md`, "Development cycle").

Code health means the code says each rule once, follows the records, does no needless work, carries no dead code, and has tests for what it changes. It is checked at three points.

## 1. At the end of every developer task (owner, 2026-12-11)

- **The developer** reports a task done to the Lead with the status block, and sends the Architect the task's commit SHAs at the same time.
- **The Architect** reviews those commits within the hour, for:
  - **drift from the records:** behaviour or text that differs from an accepted record or a ruling on the issue;
  - **duplication:** a rule, a list of names or a sentence that another layer already holds, such as status sets kept in the runner, backend and Studio, or refusal words copied from the backend;
  - **efficiency:** needless queries, loads, loops or polling, and oversized files or functions;
  - **dead code:** code no longer called, and leftovers such as new code in `studio/`;
  - **missing tests:** a changed path, status or refusal code with no focused test.
- **The verdict goes on the goal's pull request:** "clean", or a list of findings, each marked blocking or not. The Architect tells the developer and the Lead in one line.
  - **Blocking:** a defect, drift from a record, or a duplicate that has already diverged. It is fixed in the goal before the task is done.
  - **Not blocking:** filed as its own issue for the Lead to queue.
- **A task isn't done** until the Architect says "clean" or its blocking findings are fixed and re-checked.

## 2. At review, per pull request

The cycle skill's `reviewer` subagents: correctness or contract, and `efficiency` for the runtime, data loads and the backtest worker (#930).

## 3. Weekly, as the catch-all

A sweep of the whole repository finds what per-task reviews miss: slow growth, cross-goal duplication, `studio/` leftovers. The Architect triages its issue into one issue per real problem for the Lead (#932, #954).

## Standing checks

- **Generated and copied files:** CI fails on drift; the list is in [contracts.md](contracts.md), "Generated and copied files" (#928).
- **Backtest-vs-paper parity:** the parity test accepts only the differences the decision timeline names (#927, ADR 0101).
