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

Several agent sessions work here at once, each in one role ([ADR 0035](docs/adr/0035-team-operating-model.md),
[ADR 0048](docs/adr/0048-merge-on-green-and-lead-acceptance.md)). The Lead coordinates and runs the
`cycle` and `research-cycle` skills; those skills hold the Lead's procedure. Every other session
follows these rules:

- **Follow the Lead.** Carry out your brief and the Lead's later instructions as written. Report on
  GitHub: post the status block from your brief as a comment on your pull request (or the issue),
  with links to artifacts, never retold content. Message the Lead only for a blocker that needs an
  answer, and never other sessions. If the brief looks wrong, report once with evidence, then
  follow the answer. Don't poll CI; the Lead comments on the pull request if `ci-ok` fails.
- **Claim before you start.** Run `scripts/agent-board.py claim <issue> <type>/<issue>-<slug>
  --session "<chat title>" --area <area>`. It creates the branch and worktree and fails if the
  issue is taken. Stay in your brief's file area. Session names stay out of issues, pull requests
  and commits, because the repository is public.
- **Deliver a pull request** that says `Closes #<n>` or `Part of #<n>`. Reviewer agents review
  it; fix their findings in it. The Lead merges on green `ci-ok` and deploys.
- **Limits.** Stop and report when you reach your brief's step limit (default 3 review rounds or
  attempts at one failure) or elapsed limit (default 2 h).
- **Read before you commit.** Read every pending message before a push marked ready, a run, or
  any production action.
- **Don't end another session's work** (redeploy, cancel, reset) without the Lead.
- **No claims about others without a source.** Link where the owner, the Lead or a session said it.
- **Production writes need the owner's yes**, given through the Lead. Before a write that
  rewrites existing data, snapshot the tables it rewrites and record the names on the Operator
  issue. Log every production action there in one line.
- **Done means verified live**: merged, deployed, and the behaviour observed on the running stack.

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
- Live backtests and the LEAN and e2e test runs share one Docker slot, the network
  `sigmarail-lean-slot` ([#197](https://github.com/SigmaRail/sigmarail/issues/197)). The worker
  takes it before each LEAN container, and `scripts/e2e-local.sh`, `scripts/lean-smoke-local.sh`
  and CI's lean-smoke take it through `scripts/docker-slot.sh`. `scripts/docker-slot.sh status`
  says who holds it.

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
