# Code health

Status: Accepted (owner, 2026-12-11). Owner: the Architect ([working-rules.md](working-rules.md), "Development cycle").

Code health means the code says each rule once, follows the records, does no needless work, carries no dead code, and has tests for what it changes. It is checked at three points.

## 1. At the end of every developer task (owner, 2026-12-11)

A developer task is one step. Its review happens once per step, not per commit (owner, 2026-12-12; the `cycle` skill, "Pace and agents").

- **The developer** reports a task done to the Lead with the status block and the task's commits as one commit range; the Lead launches the Architect with that range.
- **The Architect** reviews that range once and returns every blocking finding in one report. It checks for:
  - **drift from the records:** behaviour or text that differs from an accepted record or a ruling on the issue;
  - **duplication:** a rule, a list of names or a sentence that another layer already holds, such as status sets kept in the runner, backend and Studio, or refusal words copied from the backend;
  - **efficiency:** needless queries, loads, loops or polling, and oversized files or functions;
  - **dead code:** code no longer called, and leftovers such as new code in `studio/`;
  - **test quality:** "Test quality" rules 1–6 below. That covers a test not shown failing first, an assertion weaker than the exact value, a mocked ClickHouse client, a record rule with no test, a skip with no reason or a test CI doesn't run, and a deleted or loosened test with no yes.
- **The verdict goes on the goal's pull request:** "clean", or a list of findings, each marked blocking or not. The Architect tells the developer and the Lead in one line.
  - **Blocking:** a defect, drift from a record, or a duplicate that has already diverged. It is fixed in the goal before the task is done.
  - **Not blocking:** filed as its own issue for the Lead to queue.
- **A task isn't done** until the Architect says "clean" or its blocking findings are fixed and re-checked. The re-check covers only what was sent back.

## 2. At review, per pull request

The cycle skill's `reviewer` subagents: correctness or contract; `efficiency` for the runtime, data loads and the backtest worker (#930); and `tests` for every pull request that changes runtime or data code (Test quality, rule 7). They report to one standard, in `.claude/agents/reviewer.md`, "What not to report": no generated files, nothing CI enforces, no style; every finding with its severity, which the review panel's report step shortens (#1059); and a finding repeated from an earlier pull request names the `AGENTS.md` line or hook to add.

## 3. Weekly, as the catch-all

A sweep of the whole repository finds what per-task reviews miss: slow growth, cross-goal duplication, `studio/` leftovers. The Architect triages its issue into one issue per real problem for the Lead (#932, #954). The sweep quotes that week's output of `scripts/sdlc-measures.py` (#1063): per merged goal, the post-build correction commits and the CI runs to the first green `ci-ok`, so the effect of a process change shows.

## Test quality (owner, 2026-12-11)

The owner adopted this standard on 2026-12-11: "adopt these changes to support better testing in the project."

1. **Fails first.** Every test for a fix or a new behaviour is shown failing on the code before the change. The developer says so in the status block, with the test's name.
2. **Assert the value.** Expect exact results, worked out by hand from small cases. Never assert only "not empty", "no error" or "returns something".
3. **Mock only the outside world:** brokers, the network, the clock. SQL runs on a real ClickHouse with synthetic tables, never a mocked client.
4. **Edge cases come from the record.** Each rule in the governing record gets a test, including unknown or null values, boundaries and empty inputs.
5. **No silent skips.** A skip states its reason. CI must run every test the change relies on (#1030, #1032).
6. **Deleting or loosening a test needs the Architect's yes.** The yes names what still covers that behaviour.
7. **A `tests`-angle reviewer runs on every pull request that changes runtime or data code**, alongside the correctness reviewer.

## Standing checks

- **Generated and copied files:** CI fails on drift; the list is in [contracts.md](contracts.md), "Generated and copied files" (#928).
- **Backtest-vs-paper parity:** the parity test accepts only the differences the decision timeline names (#927, ADR 0101).
- **Text-only changes spend no CI time** (owner, 2026-12-12, #1067): a pull request that changes only Markdown runs CI's `changes`, `authorship` and `ci-ok` jobs and no test job. The exceptions are Markdown a test reads (`MARKDOWN_READ_BY_TESTS` in `scripts/ci_changed_areas.py`) and Markdown generated from source (the rows of contracts.md, "Generated and copied files", that name a command). The `changes` job itself checks that each heading a hook cites still exists (`scripts/check_hook_citations.py`). Record statuses that tests require are not checked there yet (#1073).
