# 0035. Agents work as a quant team: platform, research and independent validation

- **Status:** Accepted (2026-12-01, #120); rule 5 refined by [0048](0048-merge-on-green-and-lead-acceptance.md); sessions per role replaced by [0065](0065-two-issue-threads-and-owner-approvals.md), then restored as one standing session per role by [0085](0085-standing-team-and-live-review.md)
- **Date:** 2026-12-01
- **Refined by:** [0149](0149-paper-without-sign-off.md) (2026-12-27, #1543, the owner): rule 3: an exploratory run can approve a paper start. A live start still needs a run made under Risk's sign-off.
- **Refined by:** [0037](0037-validator-gate.md) (amended 2026-12-11, the owner): rule 4, promotion to paper also needs the Validator's standing `accept` on the version. An owner override of a rejection stands in for the `accept`.
- **Context doc:** none yet; the procedures are the `cycle` and `review-panel` skills

## Decision

The owner is the portfolio manager. Agent sessions take one role each, on the model listed.

| Desk | Role | Owns | Model |
|---|---|---|---|
| — | Lead | Sequencing, briefs, the owner's decision list. Writes no code or design | Opus |
| Platform | Architect | Strategy contract, Spec, design records | Fable |
| Platform | Product designer | Authoring experience in Studio and the MCP | Fable |
| Platform | Data engineer | Feeds, tables, point-in-time correctness | Opus |
| Platform | Quant developer | Compiler, LEAN runtime, backend, MCP | Opus |
| Platform | Operator | Deploys and production jobs; one holder at a time | Opus |
| Research | Researcher | Hypotheses and version 3 strategies, through the MCP only | Fable |
| Research | Risk and portfolio | Sizing, drawdown and exposure limits | Opus |
| Research | Execution analyst | Cost, slippage and liquidity assumptions | Opus |
| Check | Validator | Reproducing and trying to break a result; records the experiment decision | Opus |
| Check | Reviewers, spec checker, verifier | Code review, contract check, live verification | Sonnet |

Rules:

1. **A handoff is a written artifact** the receiver may send back: an issue, a design record, a pull request, a saved strategy version, a run ID, a validation report. A chat message is not a handoff.
2. **No role approves its own work.** A builder does not review its pull request, a designer does not build its own design, and the Validator has not worked on the strategy.
3. **Risk signs off before the run.** A backtest counts as evidence only if Risk signed off on that strategy version before it ran. Other runs are exploratory and cannot be promoted.
4. **A Validator rejection blocks promotion to paper trading** unless the owner overrides it.
5. **The owner alone** accepts design records, merges code, approves production writes and promotes a strategy to paper. Disagreements between roles go to the owner with both positions.
6. **Research is the platform's customer.** The Researcher works only through the product; what it cannot express or trust becomes a platform issue.

A platform cycle runs issue, design (when a contract or the authoring experience changes), build, review, merge, deploy, live verification. A research cycle runs hypothesis written before any backtest, strategy, risk sign-off, cost assumptions, backtest, validation, the owner's decision.

## Why

Sessions that designed, built and ran production at once stopped at open pull requests and nearly collided in production. Research that sets its own limits after seeing results, or validates itself, overfits. Separating the desks and giving Risk and the Validator a block makes a result mean something. Fable goes where judgment is hardest to check: contract design, product design and research.

## Consequences

- Role definitions and a research-cycle procedure are added to `.claude/agents/` and `.agents/skills/`; `AGENTS.md` names the roles.
- The MCP must record a Risk sign-off against a strategy version and refuse to mark a run as evidence without one; promotion must check the Validator's decision. Neither exists yet.
- Until the platform milestones that establish trustworthy runs are met, the research desk produces requirements and reference strategies, not trading decisions.
