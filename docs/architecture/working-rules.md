# Working rules

- **Status:** Reference. Moved verbatim from `AGENTS.md` on 2026-12-12 (#1061), so the always-loaded file stays one page. `AGENTS.md` keeps the ownership map, the commands and the hard rules; the Lead's procedure is the `cycle` skill.
- **Who reads what:** every standing role reads "Working and validation rules" and "Development cycle" before its first item. Open "Test containers" before you start, stop or clean up a container, and "Production and LEAN" before you touch production, the staging stack or the LEAN fork.

## Design records

- Decisions are in `docs/adr/` and living design in `docs/architecture/`; each folder's `README.md` is the index.
- Every contract change is checked against [`docs/architecture/principles.md`](principles.md), which only the owner changes. [`docs/architecture/contracts.md`](contracts.md) lists each contract surface and its records ([ADR 0066](../adr/0066-contract-changes-and-principles.md)).
- Adding to a contract surface needs an accepted record with an M3-path Need. Removing, renaming or redefining an existing part needs the owner's yes. A build never reopens an accepted record: it stops and reports.
- Before changing a strategy, expression, metric, query, rule, slot or run contract, read only the records the index lists for that area. Accepted records are binding.
- A change that conflicts with an accepted record needs a new record first. Use the `$sigmarail-design-record` skill to propose or update decisions and to brief subagents with minimal context.

## Contract-first changes

The five fixed slots paragraph is in `AGENTS.md`.

The root `spec/` contains SigmaRail implementation manifests. The package's `packages/sigmarail-spec/spec/` contains Spec package inputs and schemas; keep those roles distinct.

## Working and validation rules

The rest of this section is in `AGENTS.md`, "Hard rules" and "Commands".

- This Mac is staging, not production. The main checkout (`~/FinanceProjects/sigmarail`) is the one shared work folder: it holds the current goal's branch, and the staging stack and port 4300 run from it ([ADR 0085](../adr/0085-standing-team-and-live-review.md) rule 7). Only the Lead switches its branch. When a goal needs it, the Lead may give a developer an individual branch, merged into the goal branch; that agent runs in its own worktree (`isolation: worktree`), and the main checkout stays the default work folder.
- **Studio test account** (owner, 2026-12-09): to sign in to the local staging Studio for a live review or test, read the email and password from `~/FinanceProjects/.netid` (mode 600, outside the repository). The owner approves every role using it, on `localhost:4300` or `localhost:3000` only. Never use it on another host, and never copy its values into the repository, GitHub or messages.

## Development cycle

A small standing team, each role a background agent the Lead launches from its chat with the role's `.claude/agents/` file; a separate or nested session only when the owner asks (owner, 2026-12-12; [ADR 0085](../adr/0085-standing-team-and-live-review.md), amending [ADR 0065](../adr/0065-two-issue-threads-and-owner-approvals.md)):

- **Lead:** holds the only queue, runs the `cycle` and `research-cycle` skills, gives each role its next item, owns the goal's branch, the work folder and the pull request, pushes, merges and rebuilds staging. Never builds.
- **Area developers:** one per code area, never two in one area: UI (`packages/webapp/`); Spec and backend (`packages/sigmarail-spec/`, `packages/backend/apps/sigmarail_bridge/`); MCP (`packages/mcp-server/`); data (`src/sigmarail/`); Python runtime (`src/sigmarail_lab/`, `trading_lab/` apart from its generated `sigmarail_spec/` subset); LEAN fork and image (the `SigmaRail/Lean` repository: its C# and ClickHouse support, and the container image it publishes, with this repository's image pin). A path listed in `SOURCES` (`packages/sigmarail-spec/tools/build.py`) stays with the area that holds it; a change to one also refreshes the Spec lock (`build.py --write-lock`) and the generated documents in the same commit. The Lead starts one when that area has queued work, paced to the Mac's load. Each follows the `quant-developer` or `data-engineer` playbook.
- **Product designer:** UI quality; reviews on 4300.
- **Learning designer:** teaching quality of the Learn sidecar, intro and tours: order, one idea per topic, plain words, worked examples; proposes text and UI cleanup. Never edits code.
- **Architect:** one design record at a time, process changes, and domain truth: teaching text says what the runtime really does (checked with a `lean-quant-expert` subagent when in doubt). Also owns code health (owner, 2026-12-11): the backtest-vs-paper parity test (#927), CI drift checks for generated and copied files (#928), a code-health review of every developer task's commits (owner, 2026-12-11), and triage of the weekly code-health sweep's issue (duplication, inefficiency, dead code, leftovers such as `studio/`) into issues for the Lead.
- **Operator:** production only.

Fresh subagents do the independent checks: reviewer, spec-checker, scope-critic, verifier, ci-triage, focused-test, repo-search. The research desk (researcher, risk, execution-analyst, validator) is dormant until the Lead runs a research cycle or asks for a text review of Learn content (their text review mode). In flight at once: one design record and one goal. Every role follows these rules:

- **One goal at a time** (ADR 0085 rule 7). The Lead picks one issue, or a group that lands as one pull request, claims its first issue (which creates the goal branch), switches the work folder `~/FinanceProjects/sigmarail` to it, and opens the draft pull request at its first push. Developers on the goal work in that folder, each only in its own area's files. Commit only your own paths (`git commit -- <your files>`; never `git add -A` or `git commit -a`). Developers never push, merge or touch the pull request; the Lead pushes at review checkpoints and when CI is needed, and squash-merges when the sign-off checklist is complete.
- **One item, end to end.** Its done criteria are the contract. Anything found outside them becomes a new issue for the Lead to queue, not extra work. Don't start work or open a design record the Lead didn't give you.
- **Role files are playbooks.** Follow your `.claude/agents/` file for the step you are on. Run checks as fresh subagents given only their brief; never check your own work in your own context.
- **Review live on port 4300, the primary Studio build.** It always serves the work folder's Vite dev server, on the current goal's branch, against the staging backend, at turnip:8445 on the tailnet (#690), so the owner and every role see one build. There is no Studio container. When a change has something to see, the developer reports it to the Lead, which launches the reviewers (the Product designer always, the Architect for Spec or record text) and passes their findings back; fix live and report again. The pull request's sign-off checklist: the designer's usable, the Architect's record and domain truth, the reviewer subagent, `ci-ok`.
- **Roles reach each other through the Lead.** A role reports only to the Lead, in its final report, with links; the Lead launches the next role and passes findings back, continuing the same agent when it can. Decisions go on the issue or pull request. Owner feedback goes to the Lead, who routes it to the owning role within minutes; the Lead never builds.
- **Status goes to the Lead.** Every role ends with the four-line status block from the `cycle` skill: ready for review, blocked or done (owner, 2026-12-08; reworded 2026-12-12, #1061, #1059). An agreement with another role that changes the plan is recorded on the issue instead.
- **No one waits on the owner.** Decide, act, and report what you did. Never end a turn waiting: record what is held and why, and carry on.
- **Deliver to the goal.** A developer is done with its part when focused tests pass locally, its paths are committed, its reviewers say usable, and the Architect's code-health review of its commits says "clean" or its blocking findings are fixed (owner, 2026-12-11; [`docs/architecture/code-health.md`](code-health.md)). Its report gives the Lead the status block and the commit range, which the Lead sends to the Architect for review. Tests follow the owner's Test quality standard (2026-12-11; [`code-health.md`](code-health.md#test-quality-owner-2026-12-11)): fails first, exact values, mock only the outside world, no silent skips. The goal's pull request says `Closes #<n>` for each issue. Post status blocks on it with links, never retold content.
- **Hard stop** at 3 attempts on one failure or 2 hours: stop and report with the status block.
- **Production** belongs to the Operator. It snapshots the tables a write rewrites first, and logs every production action as one line on the Operator issue (#121).
- **Done means verified live**: merged, deployed, and the behaviour observed on the running stack.
- **Nothing only in an agent's context** (owner, 2026-12-12; [ADR 0085](../adr/0085-standing-team-and-live-review.md), amended): a background agent may not survive an app restart, so commit your own paths as you go and leave a short handoff on the issue: state, open items, and anything learned that the issue and your role file don't say. The Lead continues an agent within a goal when it can, starts a fresh one for the role's next goal, and keeps each goal's branch, pull request and running agents in its state file. Reviews happen once per step (the `cycle` skill, "Pace and agents").

## Test containers

This Mac's Docker runs the live stack, CI's self-hosted runner and local test runs, so test containers must be recognisable and removable without touching the live stack.

- The live stack is Compose project `sigmarail` (`deploy/compose.primary.yml`), plus the paper runner's deployment containers ([ADR 0100](../adr/0100-paper-deployment-hosting.md)). Its containers are named `sigmarail-<service>-1`, and deployments `sigmarail-live-<id8>` with the label `org.sigmarail.purpose=live`. None carries the test label, and test cleanup and the local test scripts never stop them.
- Every test container is named `sigmarail-test-<suite>-...` and carries the label `org.sigmarail.purpose=test` (with `org.sigmarail.suite=<suite>`). Today's suites: `clickhouse` (pytest's ClickHouse, project `sigmarail-test-clickhouse-<pid>`) and `e2e` (project `sigmarail-test-e2e`, `deploy/compose.e2e.yml`).
- Test stacks are temporary: no named volumes, no fixed host ports except the e2e UI (4310), and they are torn down when the run ends.
- One test stack at a time. Local runs (`scripts/e2e-local.sh`, `scripts/lean-smoke-local.sh`) refuse to start while a test or LEAN container runs; CI's e2e jobs wait for the slot instead (`SIGMARAIL_TEST_SLOT_WAIT`), up to 15 minutes.
- Check for running test containers with `docker ps --filter label=org.sigmarail.purpose=test`; remove leftovers with `scripts/docker-test-cleanup.sh`. Never remove containers by name pattern or image.
- LEAN backtest containers are named by the LEAN CLI (`lean_cli_*`) and can't be labelled; check for them separately.
- Live backtests and the LEAN and e2e test runs share one Docker slot, the network `sigmarail-lean-slot` ([#197](https://github.com/SigmaRail/sigmarail/issues/197)). The worker takes it before each LEAN container, and `scripts/e2e-local.sh`, `scripts/lean-smoke-local.sh` and CI's lean-smoke take it through `scripts/docker-slot.sh`. `scripts/docker-slot.sh status` says who holds it.

## Production and LEAN

- Read production ClickHouse only through the data-updater container's own connection: `docker exec sigmarail-data-updater-1 python -c "from sigmarail.database import get_client; ..."`. Never use stored credentials. Production also holds views defined in no source file; audit `system.tables` as well as the repository.
- This Mac runs staging; production will run later on another host. The deploy-on-merge agent (`org.sigmarail.operator`, [`docs/PRODUCTION_COORDINATOR.md`](../PRODUCTION_COORDINATOR.md)) is paused, and staging has no automatic deploy. The Lead rebuilds the staging services from the work folder when a goal changes backend code, after checking that no backtest is running: `env -u SIGMARAIL_LEAN_IMAGE SIGMARAIL_BUILD_REVISION=<sha> docker compose -p sigmarail -f deploy/compose.primary.yml up -d --build --no-deps <services>`. Never the data updater.
- Data loads and populates run apart from development: the data-updater container runs its own scheduler from a built image and mounts no source. Its image is rebuilt only from `origin/main`, never from the work folder and never while a job runs; only the Lead runs `scripts/data-updater.sh up` or `build`, during a data step (#708, #1062). The Bash hook refuses it unless the command carries the Lead's data-step variable; the hook cannot tell who set it.
- CI runs the lean-smoke tests. `scripts/lean-smoke-local.sh [image]` runs CI's exact command locally, only when the Lead asks for it to reproduce a CI failure; it refuses to start while a test container or LEAN container is running.
- The LEAN runtime is the fork `SigmaRail/Lean`. Its working branch is `SigmaRail/master`; `master` mirrors upstream QuantConnect. Upstream workflows there need QuantConnect runners and never run. Merging to `SigmaRail/master` publishes `ghcr.io/sigmarail/lean/lean-clickhouse:<sha12>`; test a branch first in CI, or, when the Lead asks, with `scripts/lean-smoke-local.sh lean-local:<sha>`.
- Source data semantics are in [`docs/architecture/data-sources.md`](data-sources.md).
