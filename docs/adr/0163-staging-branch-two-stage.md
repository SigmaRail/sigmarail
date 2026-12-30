# 0163. The work folder stays on `staging`, merged and deployed without CI; `main` is reached by a promotion pull request

- **Status:** Proposed
- **Date:** 2026-12-30
- **Context doc:** [`working-rules.md`](../architecture/working-rules.md), "Working and validation rules", "Development cycle" and "Production and LEAN"; the `cycle` skill. Amends [0133](0133-work-folder-staging-channel.md) rules 1, 2, 3 (for the rebuild container only), 7, 8 and 9, and [0085](0085-standing-team-and-live-review.md) rules 1, 3, 4 and 7.
- **Need:** owner request, 2026-12-30, in chat: "our local primary worktree should be on a \"staging\" branch off of main that does not need to pass CI to be merged. we should create a two stage CI and make it the case the GitHub CI passing is a separate job from fast fail merging and deployment on the local primary worktree. We need to be able to bring everything together more quickly, CI cleanup can be a secondary loop." Earlier the same day: get the work "deployed and pushed into main and available and then if the CI fails, have a side track that's responsible for fixing failed CI", and "I want you to start asking me for permission to do a database rebuild, its too costly and there has to be a good reason."
- **Cost:** none in tables or rows; one long-lived branch, `staging`, to keep in step with `main`

## Decision

1. **The work folder stays on `staging`.** `staging` is a long-lived branch off `main`. It takes merges without CI. This replaces 0133 rule 1's "no long-lived development branch" and rule 2's one issue branch at a time in the work folder.
2. **Builders work in secondary worktrees.** Each works on a branch named for its issue, cut from `staging`. It runs focused tests, commits its own paths and reports. It opens no pull request and never pushes or merges.
3. **First stage: merge and deploy at once.** The Lead merges each finished branch into `staging` with a merge commit, pushes it, and deploys backend, backtest worker and MCP from `staging` straight away. A failure shows on the running stack, not hours later in CI.
4. **Second stage: promote to `main`.** `staging` reaches `main` through one pull request at a time, merged with a merge commit once `ci-ok` is green. Never a squash: the two branches must share history. `main` still changes only through a pull request and still requires `ci-ok`; it is never bypassed.
5. **Failed CI is a side track.** One agent fixes a failed run while other work goes on. Its fix goes to `staging` and to the promotion branch.
6. **A full database rebuild or a full populate needs the owner's yes for that run,** with the reason. A retry after a failure is a new ask. This adds to 0133 rule 9. The rebuild runs in its own container (`data-rebuild`, started by `scripts/data-rebuild.sh`, which refuses without the reason and prints it first in the log). Its code is a git worktree outside the work folder, on a branch cut from `staging`, or from a named branch, when the rebuild starts. A branch switch, merge or deploy in the work folder therefore does not change a running rebuild. It is still one writer at a time: the Lead starts it from the work folder, it does not start while the nightly container or a development data job runs, and development writes to staging are refused until it finishes. This amends 0133 rule 3 for the rebuild only.
7. **Three or four subagents at once,** where 0133 rule 7 said two.
8. **Branches are short.** (Owner, 2026-12-30.) A branch is merged into `staging` or closed, with its notes on the issue, within two days. Unfinished work that does no harm merges switched off; no draft pull request is a place to park work, and the promotion is the only pull request. `staging` is promoted every day it has something new. The merge step removes the branch and its worktree, and the status report counts branches past two days. Branches older than this rule are kept as `archive/<branch>` tags and removed; one with unmerged work goes to the owner to merge or close.

Unchanged from 0133, but for the rebuild container in rule 6: only the work folder writes to staging ClickHouse, by the Lead (rules 3 and 4); the nightly container is built from `main` (rule 5); a secondary worktree may read staging and writes only to a test ClickHouse (rule 6).

## Why

One pull request per goal, each waiting for a full CI run, held finished work apart for hours and let branches drift from each other. Merging into one deployed branch first brings the work together and shows a real failure quickly. `main` keeps its gate, so the nightly load and any later production host still build from a branch that passed CI.

## Consequences

- `staging` can hold and run work that has not passed CI. A person explaining what is deployed reads `staging`, not `main`.
- The nightly load runs `main`'s definitions, so it stays stopped while `staging` holds an unpromoted change to the tables it writes (0133 rule 5).
- A goal has no pull request of its own (0085 rules 1 and 4, and 0151's "goal's draft pull request"). Its sign-off checklist and status blocks go on its issue; the promotion pull request closes the issues it carries.
- The rebuild ask joins the owner's list in 0065 rule 8.
- Live review on port 4300 serves `staging` (0085 rule 3) and shows a builder's change only after the Lead has merged it into `staging`.
- `AGENTS.md`, `working-rules.md`, the `cycle` skill and the `quant-developer` and `data-engineer` playbooks describe this. `scripts/deploy-on-merge.sh` stays paused. `scripts/agent-board.py claim` cuts branches from `staging`.
