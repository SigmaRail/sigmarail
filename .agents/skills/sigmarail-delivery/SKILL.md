---
name: sigmarail-delivery
description: Carry an approved SigmaRail implementation plan through validation, required Git gates, local Docker Compose deployment, and live verification. Use when the user asks to complete a plan, commit or merge work, update the local deployment, or verify behavior on a running SigmaRail URL.
---

# Deliver and verify SigmaRail changes

Use this workflow to finish requested outcomes, not just produce source changes. Follow the root
and nearest `AGENTS.md` files. The user’s approved scope and repository gates define the finish line.

## 1. Turn the request into checkable outcomes

- Read the approved plan and list its acceptance criteria as a working checklist.
- Identify which outcomes require source changes, generated artifacts, tests, commit, merge,
  deployment, browser interaction, or accounting/backtest reconciliation.
- For each outcome, identify the evidence that will prove it is done. Keep implementation, validation,
  Git delivery, and runtime verification as distinct items.

## 2. Scope the checkout safely

- Inspect the current branch, upstream relationship, working tree, staged changes, and recent commits.
- Read repository and component instructions. Identify which dirty changes belong to this task and
  which predate it. Ask only when ownership cannot be determined and the choice affects what may be
  committed or overwritten.
- Do not reset, stash, clean, or stage the entire tree to simplify delivery. Use selective staging
  of task-owned paths or hunks; use an isolated worktree when that preserves active work more safely.
- A dirty checkout alone is not a completion blocker. Continue with independent work and isolate
  changes as needed.

## 3. Implement and validate the approved plan

- Implement each acceptance criterion, including documentation and migration work explicitly in scope.
- Run the focused commands required by repository instructions and the approved plan. For contract
  work, regenerate owned artifacts and vendor copies through their source tools, then check parity.
- Run the relevant tests and any requested integration, parity, representative five-slot LEAN, or
  backtest reconciliation checks. Record commands and outcomes; do not imply unrun checks passed.
- Review the full task diff for omissions, unrelated files, credentials, generated local data, and
  inconsistencies between source and generated copies.

## 4. Commit and satisfy Git gates

- Stage only task-owned changes. Preserve unrelated working-tree changes and explain exclusions if
  commit scope is ambiguous.
- Create a coherent commit when requested or when committing is part of the agreed delivery. Report
  its exact SHA.
- Follow branch protection, CI, CODEOWNERS, and independent-review requirements. Never bypass a gate.
  If a human review or approval remains, complete all independent preparation, report the exact SHA
  and required action, and mark delivery as awaiting that gate rather than complete.
- Merge only when it is included in the user’s requested scope and all required gates pass.

## 5. Deploy and verify when requested

- For the primary workstation Compose deployment, follow `docs/PRIMARY_DOCKER_RUNTIME.md` and
  `deploy/compose.primary.yml`. Inspect effective host port mappings before using an endpoint.
- The primary local UI is `http://127.0.0.1:4300/`; its health endpoint is
  `http://127.0.0.1:4300/health`. The API is published at `http://127.0.0.1:5001/`.
- Build and update only the app services named by the deployment guide. Preserve Postgres and Redis
  volumes; never use `down -v` as routine deployment cleanup.
- Verify containers are running and healthy, then read the UI runtime identity and confirm its
  revision equals the intended commit. Use the logged-in local browser to verify the requested
  user-visible workflow. A successful HTTP health check alone does not verify a feature or revision.
- Public URLs vary by deployment. Read them from personal or environment-specific configuration
  when external testing is requested; do not add a machine-specific public URL to shared guidance.

## 6. Close with evidence

Report each requested outcome as complete, failed, or waiting on a named gate. Include relevant test
commands and results, commit SHA, CI/review/merge state, Compose service state, runtime revision, and
browser or backtest evidence. Do not describe the overall task as complete while any requested
acceptance criterion is unverified or blocked.
