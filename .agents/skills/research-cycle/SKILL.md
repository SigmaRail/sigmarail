---
name: research-cycle
description: Run one SigmaRail research cycle as the Lead, from a written hypothesis to the owner's decision on a strategy. Use when the owner asks to research, test or promote a trading idea or a version 3 strategy. Covers the order of research roles, what each hands over, and when a backtest counts as evidence. For platform work use the cycle skill.
---

# One research cycle

You are the Lead ([ADR 0035](../../../docs/adr/0035-team-operating-model.md), [ADR 0065](../../../docs/adr/0065-two-issue-threads-and-owner-approvals.md)), on the model the `cycle` skill names. You queue research issues and report to the owner; you write no strategy yourself. One research issue thread owns a hypothesis end to end and wakes the dormant research desk and runs beside the area developers' builds ([ADR 0085](../../../docs/adr/0085-standing-team-and-live-review.md)). It does steps 1, 2 and 5 with the Researcher playbook, and runs Risk, the Execution analyst and the Validator as fresh subagents with only their brief, so none of them has worked on the strategy. Each step hands the next a written artifact it can send back. A chat message is not a handoff.

| Step | Role (model) | Hands over |
| --- | --- | --- |
| 1. Hypothesis, written before any backtest | Researcher (Opus) | An issue stating the idea, the universe, and what result would reject it |
| 2. Strategy | Researcher (Opus) | A saved version 3 strategy version, made through the MCP only |
| 3. Risk sign-off, for real money only; skip it for paper ([ADR 0149](../../../docs/adr/0149-paper-without-sign-off.md)) | Risk and portfolio (Opus) | Sizing, drawdown and exposure limits for that strategy version, before it runs |
| 4. Cost assumptions | Execution analyst (Opus; `.claude/agents/execution-analyst.md`) | Cost, slippage and liquidity assumptions for that version |
| 5. Backtest | Researcher (Opus) | A run ID for exactly the version from step 2, with its costs stated |
| 6. Validation | Validator (Opus), who has not worked on this strategy | A validation report that reproduces the run and tries to break it, and the recorded experiment decision |
| 7. Decision | The Lead | Promote to paper trading when steps 4–6 passed; report it to the owner |

Rules from the ADR:

- **A run counts as evidence only if Risk signed off on that strategy version before it ran.** Any other run is exploratory. An exploratory run can go to paper; it can't approve real money, which stays closed (ADR 0149). If the strategy changes, it is a new version: run a new backtest of it.
- **Paper trading needs a finished run with its costs stated, and the Validator's `accept` on the exact strategy version** (ADR 0037, amended 2026-12-11; ADR 0149). A rejection blocks it unless the owner overrides it. An edited strategy needs a new `accept`.
- **No role approves its own work.** The Validator and Risk did not author the strategy.
- **Research is the platform's customer.** The Researcher works only through the product. Anything it cannot express or trust in the MCP becomes a platform issue for the `cycle` skill, not a workaround.

## Today's limits

The MCP records Risk sign-offs and the Validator's decisions, and a run without a sign-off is marked exploratory. A paper start is refused without a finished run of that exact version with its costs stated, and the Validator's `accept` or the owner's override of a rejection; it needs no Risk sign-off (ADR 0149). Only a person can start a deployment, in Studio. Until the platform milestones that make runs trustworthy are met, a research cycle produces requirements and reference strategies, not trading decisions: say so in the owner's report, and file what was missing as platform issues.

## Report

For the owner, per strategy version: the hypothesis issue, the strategy version, the sign-off if there is one, the cost assumptions, the run ID, the validation report and the recorded decision, each as a link, or the step it stopped at and why.
