# 0036. Risk signs off on a strategy version; a run is evidence only with a prior sign-off

- **Status:** Accepted (2026-12-01, #129)
- **Date:** 2026-12-01
- **Refined by:** [0149](0149-paper-without-sign-off.md) (2026-12-27, #1543, the owner): the sign-off is required for live only. Recording one is unchanged.
- **Context doc:** none yet; implements ADR 0035 rule 3 and its MCP consequence. Builds on 0014, 0026 and 0027.

## Decision

1. **A sign-off names one strategy version.** A version is a strategy's `ir_id` and content hash (0026 rule 2), and the hash must be a saved revision of that strategy. The record holds the role (`risk`), the authenticated user, the declared agent or session label, the limits approved as named values (for example `max_drawdown_pct`, `max_position_weight`, `max_gross_exposure`), a rationale and the server time. Sign-off is refused for a version with any diagnostic (0027 rule 3).
2. **Sign-offs are append-only.** Withdrawing one is a new record that names it, with a reason. Nothing is edited or deleted.
3. **Evidence status is fixed when a run is admitted.** Admission looks for a standing sign-off on the run's `strategy_content_hash` recorded before admission. If one exists, the run record stores `evidence` with that sign-off's ID; otherwise it stores `exploratory`. The status never changes afterwards. A later sign-off does not upgrade a run; it needs a new run.
4. **Optimization candidates are exploratory.** A chosen candidate is saved, signed off and run again before it counts.
5. **The MCP records and shows it.** A mutation records a sign-off or a withdrawal. Strategy reads list a version's sign-offs. Backtest job, list and report reads include each run's evidence status and sign-off ID.
6. **Roles are declared, not authenticated.** SigmaRail MCP acts with the owner's credentials, so the role and label are what the caller states. The record makes them auditable; ADR 0035 rule 2 is enforced by procedure.

## Why

ADR 0035 requires limits set before results are seen, and the platform has nowhere to put them. Tying the sign-off to the content hash, not the strategy ID, matters because one document is edited in place (0026): a sign-off on yesterday's document must not cover today's. Fixing the status at admission keeps a run's meaning stable, even after the sign-off is withdrawn. Per-role credentials were rejected for now; they would need separate MCP sign-ins for one owner.

## Consequences

- A sign-off table in `sigmarail_bridge`, an evidence field on `WorkspaceBacktestReference`, one service function per operation, GraphQL fields and an Apollo mutation added to `mutation-allowlist.txt` (0029).
- Runs that exist today are `exploratory`.
- Comparing a run's results with the approved limits is the Validator's job (0037), not admission's.
- Separate credentials per role would need a new record.
