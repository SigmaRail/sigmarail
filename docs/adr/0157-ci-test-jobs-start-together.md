# 0157. CI's test jobs start together; none waits for the unit tests

- **Status:** Accepted (owner, 2026-12-28, [#1635](https://github.com/SigmaRail/sigmarail/pull/1635))
- **Date:** 2026-12-28
- **Context doc:** [Working rules](../architecture/working-rules.md), "Working and validation rules"
- **Need:** the owner, 2026-12-26: a pull request should not wait over half an hour for CI. On 2026-12-28 the owner chose to have this drafted ([#1634](https://github.com/SigmaRail/sigmarail/issues/1634)).
- **Cost:** more jobs at once. The peak of 28 would have been 36, so some runs may queue. No new job, test or runner type.

## Decision

1. No test job waits for another. Each starts once the `changes` job has decided which areas the pull request touches, and keeps its own area check.
2. Every test still runs on the pull request. None goes nightly.
3. `ci-ok` still waits for every job, and a failure in any of them still blocks the merge.
4. Jobs run on GitHub's standard hosted runners only.

## Why

The heavy jobs waited for the unit tests, and the unit job grew from about 7 to 23 minutes. The median full pull request run was 37 minutes (99 runs, December 22 to 26) and is 52 (22 runs, December 27 and 28). Started together, those same runs work out to 26 and 29 minutes.

Rejected:

- **Nightly tests.** A break would reach `main` unnoticed.
- **Splitting the long jobs first.** It saves more once they no longer wait.
- **Self-hosted or larger runners.** The owner wants the free ones.

## Consequences

- After a failed unit test the other jobs run to their end.
- `integration (rest)`, about 27 minutes, then sets the time. Splitting it is the next step.
- `tests/test_ci_cancel.py` fails if a test job is made to wait for another.
