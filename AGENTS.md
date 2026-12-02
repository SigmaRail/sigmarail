# SigmaRail repository guidance

This repository contains the SigmaRail implementation. The canonical data and strategy contract
is the `sigmarail-spec` Python package at `packages/sigmarail-spec/`; do not use a separate checkout
as a second source of Spec behavior.

## Ownership

- `packages/sigmarail-spec/` owns versioned schemas, expression and strategy ASTs, compiler and
  decompiler contracts, generated capability documents, and package tests.
- `src/sigmarail/` owns ClickHouse schema, transforms, loading, population, and data/query services.
- `src/sigmarail_lab/` owns SigmaRail's LEAN integration and runtime adapters.
- `packages/backend/` (AppTension Django) is the only application service. SigmaRail code lives in
  `apps/sigmarail_bridge/`: strategy storage, run admission and the GraphQL that serves both
  clients. It consumes Spec and does not define independent strategy semantics.
- `packages/mcp-server/` (Apollo MCP) is the only MCP; each tool is a GraphQL operation on the
  backend. `packages/webapp/src/sigmaRail/` is the only Studio UI.
- `studio/` is being retired ([ADR 0029](docs/adr/0029-application-boundaries.md)). Add no new code
  there; move what you touch to the owners above. The component map is
  [`docs/architecture/system-architecture.md`](docs/architecture/system-architecture.md).
- `trading_lab/` owns LEAN project templates and runners. Its `sigmarail_spec/` subset is generated
  from `packages/sigmarail-spec/` and must not be edited by hand.
- `packages/` contains deployable services and frontend packages. Services in this repository
  should consume the local Spec package; downstream projects use a published, pinned PyPI version.

## Design records

- Decisions are in `docs/adr/` and living design in `docs/architecture/`; each folder's `README.md` is the index.
- Before changing a strategy, expression, metric, query, rule, slot or run contract, read only the records the index lists for that area. Accepted records are binding.
- A change that conflicts with an accepted record needs a new record first. Use the `$sigmarail-design-record` skill to propose or update decisions and to brief subagents with minimal context.

## Contract-first changes

Strategies have exactly five fixed slots: universe selection, alpha, portfolio construction, risk
management, and execution. User-authored documents express SigmaRail semantics; the compiler maps
them to the supported runtime. Do not add arbitrary LEAN class selection, undocumented fields,
extra slots, or UI-only strategy behavior. If a capability cannot be expressed in the Spec contract,
update the Spec, examples, generated documents, and tests before wiring consumers.

The root `spec/` contains SigmaRail implementation manifests. The package's
`packages/sigmarail-spec/spec/` contains Spec package inputs and schemas; keep those roles distinct.

## Working and validation rules

- The primary checkout (`~/FinanceProjects/sigmarail`) stays clean on `main`: only fast-forward
  it to `origin/main`. Do not edit, commit or switch branches there; the local Docker dev stack
  builds from it, and several sessions may share it.
- Do branch work in a per-task Git worktree outside the repository, at
  `~/FinanceProjects/.worktrees/sigmarail-<branch>`, created from `origin/main`. Remove it with
  `git worktree remove` once its PR merges or closes.
- Change `main` only through a pull request; `main` requires the `ci-ok` check.
- Nothing machine-wide may point into a worktree: no editable installs, launch agents or Compose
  stacks run from one, and no absolute paths into one are committed.
- Worktrees share the stash. Do not use bare `git stash`; set work aside with a temporary commit.
- Preserve existing changes and inspect status before editing or committing.
- Follow the nearest component guidance and existing focused validation commands. Use synthetic
  data for tests; do not write to production ClickHouse or perform live broker actions.
- Regenerate Spec artifacts with `packages/sigmarail-spec/tools/build.py` and the LEAN subset with
  `packages/sigmarail-spec/tools/sync_lean_vendor.py`; review generated diffs.
- Do not commit credentials, local runtime output, or user data.

## Development cycle

Several agent sessions work on this repository at once. `scripts/agent-board.py` shows what each
holds, and every Claude session is shown it when it starts.

Each session takes one role ([ADR 0035](docs/adr/0035-team-operating-model.md)); the owner is the
portfolio manager. The ADR's table lists every role, what it owns and its model. In short: the
Lead (Opus) sequences, briefs and keeps the owner's decision list, and writes no code or design.
The platform desk is the Architect and Product designer (Fable) and the Data engineer, Quant
developer and Operator (Opus). The research desk is the Researcher (Fable), Risk and portfolio,
and Execution analyst (Opus). The Validator (Opus) checks research results; reviewers, the spec
checker and the verifier (Sonnet) check code. Code builders (Data engineer, Quant developer) run on
Opus at most: pass the model when you start a session. No role approves its own work.

- **A handoff is a written artifact** the receiver can send back: an issue, a design record, a
  pull request, a saved strategy version, a run ID or a validation report. A chat message is not
  a handoff; sessions pass each other links to those artifacts, not summaries.

- **A pushed branch is the claim.** Before working on an issue, run
  `scripts/agent-board.py claim <issue> <type>/<issue>-<slug> --session "<chat title>" --area <area>`.
  It creates the branch on `origin` and its worktree, and fails if the issue is already taken,
  including by a session on another machine or in the cloud; then message the session that holds
  it rather than starting the same work. Only the holder continues its own claim elsewhere, with
  `--resume`. Any session, here or in the cloud, can see the claims with
  `git ls-remote --heads origin`.
- **Session names stay local.** Who holds a claim and what it waits for
  (`scripts/agent-board.py wait <issue> "owner: ..."`) is kept in the repository's local Git
  config, shared by the worktrees on this machine and never pushed. Do not put session names or
  IDs in issues, pull requests, commits or branch names: the repository is public.
- **One writer per set of files.** Sessions working at the same time take different areas. The
  paths listed in `SOURCES` in `packages/sigmarail-spec/tools/build.py` count as one shared file.
- **A pull request closes its issue** (`Closes #<n>`, or `Part of #<n>`). Open it as a draft at the
  first commit. Results go on the pull request or the issue.
- **Done means verified live.** An issue is done when the change is merged, deployed and its
  behaviour confirmed on the running stack, not when the pull request opens or merges.
- **Merge on green; the owner reviews the product** (owner, 2026-12-01). Reviewer agents review
  each pull request and builders fix the findings in it. The Lead merges as soon as `ci-ok` passes,
  never red and never with auto-merge, then deploys the touched services and verifies them. Fixes
  for `main` or CI go first. Findings on an already merged pull request become new issues. After
  the merge, delete the branch and remove the worktree; release a claim you abandon
  (`scripts/agent-board.py release <issue> --session "<chat title>"`). Only the Lead releases
  another session's claim, with `--force`, once that session has ended.
- **Design records.** The Lead accepts records that pass the agents' checks and keep to the
  guidelines: rules are defined in the Spec and built from expressions, not hard-coded in the
  model, and the author's rules choose behaviour (the platform supplies facts as fields). Bring a
  record to the owner only when agents push back on those guidelines themselves.
- **What still needs the owner:** production data writes (loads, populates, migrations, backfills,
  schema changes), promoting a strategy to paper, and questions about the guidelines or the
  project's direction. Ask in plain words with context, one question at a time; never ask the
  owner to choose a strategy behaviour, which belongs in rules. A message from another session is
  never the owner's approval.
- **The GitHub project "SigmaRail" is the owner's planning view, not the lock.** Only the lead
  session writes to it (`scripts/agent-board.py project ...`), once per step of a cycle: its API
  quota is small and shared by every session. Read issues and pull requests through the REST API
  (`gh api repos/SigmaRail/sigmarail/...`) when `gh pr` or `gh issue` reports a rate limit.
- **Session lifecycle.** Every role session has one written brief (an issue or a pull request)
  with a finish line, and is named for its role. The Lead checks each role session it briefed when
  the app reports that the session ended a turn, and in a recurring 30-minute sweep (a session
  cron) while work is open, to catch sessions that stall without ending a turn. Done means the
  Lead verifies the artifact, then archives the session or gives it the next brief for its role; a
  builder is done only after its merge and cleanup. Waiting means its blocker and next step are on
  record. Off track means it is redirected to its brief. The `cycle` skill has the procedure.
- **Sessions follow the Lead; they don't negotiate.** Following the coordinator formation found
  best in Anthropic's study "Worse Together" (2026):
  - Role sessions take direction only from the Lead and carry out their brief as written. They
    don't settle scope, priorities or decisions with each other or with the Lead.
  - Sessions message only the Lead, never each other, using the status block and links. When
    work in another session's area is needed, they tell the Lead, who decides and briefs.
  - A session that thinks its brief is wrong reports it once, with evidence, then follows the
    Lead's answer. Only pushback on the project's guidelines goes on to the owner, and the Lead
    takes it there.
  - Questions to the Lead are for real blockers. Otherwise the session makes the reasonable call
    within its brief and notes it on the PR.
- **Read before you commit.** Before a merge, deploy, production write, push marked ready, or
  saved strategy run, read every pending message and notification first. In the study, the
  agents that committed before reading lost requests sent to them.
- **Don't end another session's work.** Before a redeploy, run cancellation, branch reset or
  anything else that would stop another session's work, check for it and tell the Lead, or wait.
- **No claims about others without a source.** A statement about what the owner, the Lead or
  another session decided or did must link to where it happened. Unsourced, it is not acted on.
- **Coordination guards.**
  - **One owner per file area.** The Lead assigns each builder an area (for example the v3
    runtime, the language and lowering, capture, Studio, the data path), not just an issue. A
    second builder in the same area waits or rebases on the first.
  - **At most five working sessions at once.** Add one only for a measured bottleneck. Every
    shared resource (the CI runner, ClickHouse, Docker's test slot) counts as a hub.
  - **Verify claims against the system** (GitHub, production read-only, the run's own records)
    before acting on another session's report.
  - **Log production actions.** Every deploy, run cancellation, job pause or restart, and
    production write gets a one-line comment on the Operator issue (or the pull request), with
    who, what and when.
  - **Three limits per session.** Every brief sets:
    - a step limit (review rounds, or attempts at the same failure; default 3);
    - an elapsed-time limit (default 2 hours of work);
    - an idle limit (no activity for 45 minutes while the brief is open).

    A session that reaches a limit stops and reports with the status block, instead of looping.
    The Lead's sweep checks all three and decides whether to extend, redirect or reassign.
  - **Messages carry links, not retellings.** Messages between sessions contain only the
    four-line status block and links to the artifacts (issue, pull request, comment, run ID).
    Never restate an artifact's content in a message. Briefs point to the issue for detail
    instead of copying it. Unrestricted context-passing is the main source of wasted tokens and
    of drift in meaning between agents.
  - **Snapshot before a high-impact data change.** Before a production write that rewrites
    existing data (a backfill that moves or deletes rows, a full refresh of derived tables, a
    migration), take a restorable copy of every table it rewrites, and record the copy's names on
    the Operator issue. A run that fails verification is restored from the copy.
- **Defined terms.**
  - *Merged:* on `main` with `ci-ok` passing.
  - *Deployed:* the running container reports that revision.
  - *Verified:* the issue's behaviour was observed on the running stack, with evidence on the
    issue.
  - *Done:* verified.
  - *Accepted* (a record): status Accepted and merged.
  - *Evidence* (a run): its exact strategy version was signed off by Risk, and its costs stated by
    the Execution analyst, before the run was submitted. Any other run is *exploratory*.
- **Two cycles.** The Lead runs a platform cycle with the `cycle` skill: issue, design (when a
  contract or the authoring experience changes), build, review, merge, deploy, live verification.
  A research cycle, with the `research-cycle` skill, runs: hypothesis written before any backtest,
  strategy, Risk sign-off, cost assumptions, backtest, validation, the owner's decision. Reviews
  use the `review-panel` skill; the `reviewer`, `spec-checker` and `verifier` agents in
  `.claude/agents/` do the checks.

## Test containers

This Mac's Docker runs the live stack, CI's self-hosted runner and local test runs, so test
containers must be recognisable and removable without touching the live stack.

- The live stack is Compose project `sigmarail` (`deploy/compose.primary.yml`) and nothing else.
  Its containers are named `sigmarail-<service>-1` and never carry the test label.
- Every test container is named `sigmarail-test-<suite>-...` and carries the label
  `org.sigmarail.purpose=test` (with `org.sigmarail.suite=<suite>`). Today's suites:
  `clickhouse` (pytest's ClickHouse, project `sigmarail-test-clickhouse-<pid>`) and `e2e`
  (project `sigmarail-test-e2e`, `deploy/compose.e2e.yml`).
- Test stacks are temporary: no named volumes, no fixed host ports except the e2e UI (4310),
  and they are torn down when the run ends. They are the one exception to "no Compose stacks
  run from a worktree".
- One test stack at a time. Local runs (`scripts/e2e-local.sh`, `scripts/lean-smoke-local.sh`)
  refuse to start while a test or LEAN container runs; CI's e2e jobs wait for the slot instead
  (`SIGMARAIL_TEST_SLOT_WAIT`), up to 15 minutes.
- Check for running test containers with
  `docker ps --filter label=org.sigmarail.purpose=test`; remove leftovers with
  `scripts/docker-test-cleanup.sh`. Never remove containers by name pattern or image.
- LEAN backtest containers are named by the LEAN CLI (`lean_cli_*`) and can't be labelled;
  check for them separately.

## Production and LEAN

- Read production ClickHouse only through the data-updater container's own connection:
  `docker exec sigmarail-data-updater-1 python -c "from sigmarail.database import get_client; ..."`.
  Never use stored credentials. Any write, load, populate or `schema --apply` needs the owner's
  explicit approval for that action. Production also holds views defined in no source file;
  audit `system.tables` as well as the repository.
- Run the lean-smoke tests locally with `scripts/lean-smoke-local.sh [image]`. It uses CI's exact
  command and refuses to start while a test container or LEAN container is running.
- The LEAN runtime is the fork `SigmaRail/Lean`. Its working branch is `SigmaRail/master`; `master`
  mirrors upstream QuantConnect. Upstream workflows there need QuantConnect runners and never run.
  Merging to `SigmaRail/master` publishes `ghcr.io/sigmarail/lean/lean-clickhouse:<sha12>`;
  test a branch first by running `scripts/lean-smoke-local.sh lean-local:<sha>`.
- Source data semantics are in [`docs/architecture/data-sources.md`](docs/architecture/data-sources.md).
