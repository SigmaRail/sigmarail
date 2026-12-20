# 0133. One development track, `primary`, is built and validated on staging before it reaches `main`

- **Status:** Accepted (2026-12-20), the owner's decision
- **Date:** 2026-12-20
- **Context doc:** [`working-rules.md`](../architecture/working-rules.md), "Working and validation rules", "Development cycle" and "Production and LEAN"; the `cycle` skill. Amends [0085](0085-standing-team-and-live-review.md) rules 1, 6 and 7.
- **Need:** owner request, 2026-12-20: "I want to treat the staging database as our local development database, I also want us to only be working on one main channel of work when it comes to working on code improvements and fixes that impact writing to the database. … I want that work to be in the primary checkout. It doesn't have to be main, but it has to be in the primary checkout, and it has to be pretty close to main. Then I want you to be able to validate that work directly against the staging database so that we can rapidly fail fast develop against it … not having to wait for the CI process to complete to get a PR merged into the main branch. Think of main as the final stable production branch. Think of primary as our primary development track going forward. I don't want you to spin off large numbers of agents doing tangent development."
- **Cost:** none in tables or rows; one long-lived branch, one small script (`scripts/data-dev.sh`) and one option on `scripts/data-updater.sh`

## Decision

1. **Two branches.** `main` is the stable branch: it changes only through a pull request with `ci-ok`. `primary` is the development track. The work folder `~/FinanceProjects/sigmarail` (the primary checkout) holds `primary`, or a short-lived branch cut from it for the current objective. Either stays close to `main`: the Lead merges `origin/main` into it at the start of a session and after every merge to `main`.
2. **One channel for work that writes to the database.** A change to schema, loaders, transforms or populate, and any write to staging ClickHouse, is done in the work folder on the development track, by the Lead itself, one objective at a time. No subagent, worktree or other branch runs code that writes to staging.
3. **Staging ClickHouse is the development database.** The Lead runs the work folder's code against it and reads the result (correctness, memory, duration) before CI and before any merge: `scripts/data-dev.sh` copies the checkout into the running data-updater container and runs one module there, one job at a time. A failure is fixed in the work folder and run again.
4. **The staging updater runs the development track.** Its image is built from whatever branch the work folder holds (`SIGMARAIL_DATA_UPDATER_BRANCH=checkout scripts/data-updater.sh up`): the pushed commit, as a clean export, never while a job runs. The script refuses a branch that is not pushed or that lacks work on `origin/main`: merge `origin/main` in first. `scripts/data-dev.sh run` refuses the same way, so the nightly run uses the definitions the tables were last built with. Production, when it exists, builds from `main`.
5. **Side branches never touch staging.** The Lead may give a subagent a side branch in its own worktree only for work that needs no staging write. It runs focused unit tests, the test ClickHouse and CI. The Lead reads its diff and merges it into the development track.
6. **Few agents, no tangents.** The Lead keeps to the current objective until it is done. At most two subagents run at once, each on a bounded piece of that objective; the Lead tells the owner what each one is doing when it starts and what it returned. Anything found outside the objective becomes an issue, not work.
7. **`primary` reaches `main` in batches.** When a batch is validated on staging, the Lead opens one pull request from `primary` to `main`; CI and review run there, in the background, and do not hold up the next piece of work. It merges with a merge commit, not a squash, so the two branches don't diverge. `ci-ok` is never bypassed.
8. **Data safety is unchanged in kind.** One writer at a time. Deleting stored price history stays the owner's call (0065 rule 8). A write that rewrites loaded source data (prices, fundamentals, vendor tables) keeps a copy of each table first and is logged as one line on #121. A derived table can be rebuilt from source: `sigmarail-populate --rebuild` keeps the previous table, and no further copy is needed.

## Why

Every fix to the data waited for CI and a merge before it could run on real data, so a wrong fix was found hours later, and several branches building at once each assumed a different state of the same tables. Subagents working at length on their own branches also left the owner unable to see what was being done. One track in one folder, run directly against staging, finds a failure in minutes and keeps the work visible. `main` keeps its gate, so a stable branch still exists to build production from.

## Consequences

- 0085 rule 1 and rule 6: the Lead builds database work itself. Other areas (UI, Spec and backend, MCP, runtime) may still go to an area developer, within rule 6's limit.
- 0085 rule 7: the goal branch is `primary`, or a short-lived branch cut from it; the pull request to `main` merges with a merge commit.
- Staging tables can hold work that is not yet on `main`. A person reading `main` to explain a staging value reads `primary` instead.
- `working-rules.md`, `AGENTS.md`, the `cycle` skill and the `data-engineer` and `operator` playbooks describe this.
- The Bash hook is unchanged: `scripts/data-updater.sh up|build` and `scripts/data-dev.sh run|sync` both need the Lead's data-step variable.
