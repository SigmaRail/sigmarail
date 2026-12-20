# 0133. The work folder's branch is the one channel that writes to staging, and is validated there before `main`

- **Status:** Accepted (2026-12-20), the owner's decision
- **Date:** 2026-12-20
- **Context doc:** [`working-rules.md`](../architecture/working-rules.md), "Working and validation rules", "Development cycle" and "Production and LEAN"; the `cycle` skill. Amends [0085](0085-standing-team-and-live-review.md) rules 1, 6 and 7.
- **Need:** owner request, 2026-12-20 (#1316): "I want to treat the staging database as our local development database, I also want us to only be working on one main channel of work when it comes to working on code improvements and fixes that impact writing to the database. … Then I want you to be able to validate that work directly against the staging database so that we can rapidly fail fast develop against it … not having to wait for the CI process to complete to get a PR merged into the main branch." And, the same day: "\"primary\" is whatever branch we are working in the default worktree of the git repository … The branch is named based on the PR/Issue we are working on, same naming for branches as previously used. We only work on one PR at a time on the default \"primary\" work tree and the staging database. If we need to work on other PR/Branches at the same time, they should be on secondary worktrees and if they are working writes, that should happen on a secondary \"test\" db env. If they are just read work, then they can be done still on the staging db."
- **Cost:** none in tables or rows; one small script (`scripts/data-dev.sh`) and one option on `scripts/data-updater.sh`

## Decision

1. **"Primary" is a place, not a branch.** It is the repository's default work folder, `~/FinanceProjects/sigmarail`, and whatever branch it holds. Branches are named for their issue as before (`<type>/<issue>-<slug>`), each with its own pull request to `main`. `main` is the stable branch and changes only through a pull request with `ci-ok`. There is no long-lived development branch.
2. **One pull request at a time in the work folder.** The work folder holds one issue's branch until that work is done, then moves to the next. It stays close to `main`: the Lead merges `origin/main` into it at the start of a session and after every merge to `main`.
3. **The work folder is the one channel that writes to staging.** A change to schema, loaders, transforms or populate that is run against staging ClickHouse, and any other staging write, is done in the work folder, by the Lead itself. Nothing else writes to staging.
4. **Staging ClickHouse is the development database.** The Lead runs the work folder's code against it and reads the result (correctness, memory, duration) before CI and before any merge: `scripts/data-dev.sh` copies the work folder into the running data-updater container and runs one module there, one job at a time. A failure is fixed in the work folder and run again. The script refuses to run from a secondary worktree.
5. **The staging updater can run the work folder's branch.** Its image is built from `origin/main`, or from the branch the work folder holds (`SIGMARAIL_DATA_UPDATER_BRANCH=checkout scripts/data-updater.sh up`): the pushed commit, as a clean export, never while a job runs. The script refuses a branch that is not pushed or that lacks work on `origin/main`: merge `origin/main` in first. `scripts/data-dev.sh run` refuses the same way. So the nightly run can use the definitions the tables were last built with. Production, when it exists, builds from `main`.
6. **Other work at the same time goes in secondary worktrees.** A second branch lives in its own worktree, never in the work folder. It may read staging. Anything it writes goes to a test ClickHouse, never to staging.
7. **Few agents, no tangents.** The Lead keeps to the current objective until it is done. At most two subagents run at once, each on a bounded piece of work; the Lead tells the owner what each one is doing when it starts and what it returned. Anything found outside the objective becomes an issue, not work.
8. **CI gates `main`, not the work.** The branch's pull request is opened early; CI and review run in the background while the work is validated on staging. It merges to `main` as before, once `ci-ok` is green. `ci-ok` is never bypassed.
9. **Data safety is unchanged in kind.** One writer at a time. Deleting stored price history stays the owner's call (0065 rule 8). A write that rewrites loaded source data (prices, fundamentals, vendor tables) keeps a copy of each table first and is logged as one line on #121. A derived table can be rebuilt from source: `sigmarail-populate --rebuild` keeps the previous table, and no further copy is needed.

## Why

Every fix to the data waited for CI and a merge before it could run on real data, so a wrong fix was found hours later. Several branches writing to the same tables each assumed a different state of them, which risks conflict and corruption. Subagents working at length on their own branches also left the owner unable to see what was being done. One branch in one folder, run directly against staging, finds a failure in minutes and keeps the work visible. `main` keeps its gate, so a stable branch still exists to build production from.

## Consequences

- 0085 rule 1 and rule 6: the Lead builds database work itself. Other areas (UI, Spec and backend, MCP, runtime) may still go to an area developer, within rule 7's limit here.
- 0085 rule 7 stands: one goal, one branch named for its issue, one pull request, in the work folder.
- Staging tables can hold work that is not yet on `main`. A person reading `main` to explain a staging value reads the work folder's branch instead.
- A secondary worktree that must write needs a test ClickHouse. Today that is the test container the tests use; a standing second database is not built.
- `working-rules.md`, `AGENTS.md`, the `cycle` skill and the `data-engineer` and `operator` playbooks describe this.
- The Bash hook is unchanged: `scripts/data-updater.sh up|build` and `scripts/data-dev.sh run|sync` both need the Lead's data-step variable.
