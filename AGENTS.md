# SigmaRail repository guidance

Every role reads [`docs/architecture/team-primer.md`](docs/architecture/team-primer.md) first: what SigmaRail is for, how a strategy runs, the map of records and code, and each role's place.

This repository contains the SigmaRail implementation. The canonical data and strategy contract is the `sigmarail-spec` Python package at `packages/sigmarail-spec/`; do not use a separate checkout as a second source of Spec behavior.

Strategies have exactly five fixed slots: universe selection, alpha, portfolio construction, risk management, and execution. User-authored documents express SigmaRail semantics; the compiler maps them to the supported runtime. Do not add arbitrary LEAN class selection, undocumented fields, extra slots, or UI-only strategy behavior. If a capability cannot be expressed in the Spec contract, update the Spec, examples, generated documents, and tests before wiring consumers.

## Ownership

- `packages/sigmarail-spec/` owns versioned schemas, expression and strategy ASTs, compiler and decompiler contracts, generated capability documents, and package tests.
- `src/sigmarail/` owns ClickHouse schema, transforms, loading, population, and data/query services.
- `src/sigmarail_lab/` owns SigmaRail's LEAN integration and runtime adapters.
- `packages/backend/` (AppTension Django) is the only application service. SigmaRail code lives in `apps/sigmarail_bridge/`: strategy storage, run admission and the GraphQL that serves both clients. It consumes Spec and does not define independent strategy semantics.
- `packages/mcp-server/` (Apollo MCP) is the only MCP; each tool is a GraphQL operation on the backend. `packages/webapp/src/sigmaRail/` is the only Studio UI.
- `studio/` is being retired ([ADR 0029](docs/adr/0029-application-boundaries.md)). Add no new code there; move what you touch to the owners above. The component map is [`docs/architecture/system-architecture.md`](docs/architecture/system-architecture.md).
- `trading_lab/` owns LEAN project templates and runners. Its `sigmarail_spec/` subset is generated from `packages/sigmarail-spec/` and must not be edited by hand.
- `packages/` contains deployable services and frontend packages. Services in this repository should consume the local Spec package; downstream projects use a published, pinned PyPI version.

## The work folder and staging

The owner's rule (2026-12-20, [ADR 0133](docs/adr/0133-work-folder-staging-channel.md); amended 2026-12-30, [ADR 0163](docs/adr/0163-staging-branch-two-stage.md)):

- "Primary" is the default work folder. It stays on the branch `staging`, which takes merges without CI. Builders work in secondary worktrees on branches cut from `staging` and named for their issue; they run focused tests, commit and report, and open no pull request. The Lead merges each finished branch into `staging` with a merge commit, pushes it, and deploys backend, backtest worker and MCP from `staging` at once.
- `staging` is promoted to `main`, the stable branch, through one pull request at a time, merged with a merge commit (never a squash, so the two branches share history) once `ci-ok` is green. A failed CI run is fixed by a side track; its fix goes to `staging` and the promotion branch.
- No branch lives longer than two days: by then it is merged into `staging`, or closed with its notes on the issue. Unfinished work that does no harm merges switched off. No draft pull request is a place to park work; the promotion is the only pull request, opened every day `staging` has something new. The merge step (`scripts/merge-to-staging.sh`) removes the branch and its worktree, and `scripts/status.sh` counts the branches past two days.
- The work folder is the one channel that writes to staging ClickHouse. The Lead does database work there (schema, loaders, transforms, populate) and validates it directly against staging with `scripts/data-dev.sh`, before CI and before a merge. That runs in the development container, which mounts the work folder's code and has no scheduler.
- Branches in secondary worktrees may read staging. Their writes go to a test ClickHouse (a Docker container), never to staging.
- The nightly load and populate is its own container, always built from `main`; development never runs in it. It is stopped while a staging fix is in development, and started again when the owner agrees the tables are stable.
- A full database rebuild or a full populate needs the owner's yes for that run, with the reason. A retry after a failure is a new ask. The Lead starts it with `scripts/data-rebuild.sh`, which refuses without the reason. It runs in its own container, from a checkout of its own on a branch cut from `staging` when it starts, so the work folder is free for merges, deploys and code work meanwhile. Other writes to staging wait until it finishes.
- Keep to the current objective. Three or four subagents at once, no more, each on a bounded piece; say what each is doing. Anything else found becomes an issue, not work.

## Commands

- Where things stand (work folder branch and pull request, containers, running jobs, the hold): `scripts/status.sh`. Every script has a row in [`scripts/README.md`](scripts/README.md).
- Work in flight and claims: `scripts/agent-board.py`.
- Regenerate Spec artifacts with `packages/sigmarail-spec/tools/build.py` and the LEAN subset with `packages/sigmarail-spec/tools/sync_lean_vendor.py`; review generated diffs.
- **No full test suites on the workstation; GitHub CI runs the full suite** (owner, 2026-12-08). Locally, run only the tests for the files you changed, on one worker (jest `--maxWorkers=1`, pytest without `-n`). No local e2e, Playwright, lean-smoke or full `--sigmarail-clickhouse` runs, unless the Lead asks for one to reproduce a CI failure a `ci-triage` couldn't explain.

## Hard rules

- Change `main` only through a pull request; `main` requires the `ci-ok` check. Only the Lead merges into `staging`.
- On the workstation, agents reach SigmaRail's GitHub repositories only as the `sigmarail` App, never with a person's login. A Claude session's `gh` and `git` do this by themselves (`.claude/settings.json`, #1590). Any other agent, and any login shell (`zsh -l`), first puts `~/.config/sigmarail-build/bin` at the front of its `PATH`. If the App is refused or missing, stop and tell the Lead. Agents' commits are authored and committed by `sigmarail[bot]`: the session hook sets this in the environment, so never change git config or pass another author ([ADR 0151](docs/adr/0151-agents-author-as-the-app.md)). A cloud session can't use the App yet, so it works as the person who started it (#1600).
- The work folder is shared. Do not use `git stash`, `git add -A`, `git commit -a`, `git reset` or `git checkout -- .`; commit only your own paths.
- Preserve existing changes and inspect status before editing or committing.
- No absolute paths into the work folder are committed.
- Do not commit credentials, local runtime output, or user data.
- Follow the nearest component guidance and existing focused validation commands. Tests use synthetic data and never touch staging or production ClickHouse; only the Lead's own validation runs do (ADR 0133). No live broker actions.
- The repository is public: session names stay out of issues, pull requests and commits, and no commit or pull request carries AI attribution.
- Hooks (`.claude/settings.json`, #1062) enforce the shared-folder git rules, no AI attribution, no hand edits to generated files and the live-stack limits; a blocked command prints the rule and the way through.

## Things agents get wrong

- Another role's hunks swept into a commit: `git diff` each file before `git commit -- <paths>`.
- A generated file edited by hand instead of regenerated (`contracts.md`, "Generated and copied files").
- A path in `SOURCES` (`packages/sigmarail-spec/tools/build.py`) changed without `build.py --write-lock` in the same commit.
- `api.graphql` changed without the UI developer regenerating the webapp's types.
- Text a person reads that names an issue or a raw field, or claims what the runtime doesn't do: use the `served-text` skill.
- An unknowable value filled with a fallback instead of reading unknown (principles 3–4).
- A coined field name instead of the source's (`closeunadj`, ADR 0021).

When a reviewer, the designer or the Architect flags the same mistake a second time, the correction goes into this list, or into a hook (`.claude/hooks/`) if a script can check it.

## Where the rest lives

- [`docs/architecture/working-rules.md`](docs/architecture/working-rules.md): design records, contract-first changes, the working and validation rules, the development cycle every role follows, test containers, and production and LEAN. Every standing role reads its "Working and validation rules" and "Development cycle" before its first item.
- The Lead's procedure: the `cycle` skill. Each role's: its `.claude/agents/` file.
