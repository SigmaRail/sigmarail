# 0149. Paper needs no sign-off; the approval checks guard live

- **Status:** Proposed
- **Date:** 2026-12-26; narrowed 2026-12-27 to the sign-offs. How a paper run works each night is [0150](0150-always-on-paper-container.md).
- **Context doc:** [product-spec.md](../architecture/product-spec.md), section 3 steps 4 and 5, and answers 3 and 9; [contracts.md](../architecture/contracts.md), "Strategy saving, editing and run admission"
- **Need:** the owner, on a voice call of 2026-12-26 (no link), asked why we care about sign-offs when it is only paper, and then asked for this record.
- **Cost:** no table, no rows, no populate time. One check moves, the start request gains two stated settings, one count is served, and the documents and Studio's Deploy page change with it.
- **Needs the owner** ([0066](0066-contract-changes-and-principles.md) rule 5): it reverses the owner's answer of [2026-12-11](https://github.com/SigmaRail/sigmarail/pull/917#issuecomment-7611009770), that paper needs the Validator's `accept`.

## What the gate does today

| Step | Sign-off needed? | Where (`apps/sigmarail_bridge/` unless stated) |
|---|---|---|
| Save | No | [0027](0027-save-incomplete-run-valid.md) |
| Backtest | No. It must pass Check and state cash, benchmark and costs. Without a Risk sign-off it is labelled `exploratory` | `views.py`, `backtests/jobs`; `evidence.py`, `admission_evidence` |
| Start on a broker's paper account | **Yes:** a finished run of that version made after Risk's sign-off on it, the Validator's `accept` (or the owner's override of a rejection), and stated costs | `deployments.py`, `request_deployment_action`; `promotion_gate.py`, `check_v3_promotion_gate`; `promotion_records.py`, `_failures` |
| Trade real money | No such path. Only accounts marked `paper` can be used, and `paper` is the only live mode a run spec takes | `deployments.py`, `Reads.active_account`; `sigmarail_lab/v3/run_package.py`, `PAPER_MODE` |

So the gate never blocked a backtest. It blocks one thing: the paper runner that is already built ([0100](0100-paper-deployment-hosting.md)). A strategy that trades at the close is refused before sign-offs are looked at (`live_schedule_not_built`), so this record starts only strategies that trade at the open.

## Decision

1. **Paper needs no approval.** Any saved version that passes Check can start on a paper account, with no Risk sign-off, Validator decision or earlier backtest. An incomplete strategy still can't run (0027). A start keeps every refusal that isn't an approval: access, account, slots, a pending sale, and trading at the close.
2. **The approval checks guard real money.** The whole gate (a finished run of the same version, Risk, Validator, costs) moves unchanged to the start of a live deployment. Live stays closed until its own record (0100 rule 5), which may add checks and may not drop one.
3. **A start states what the approval run used to supply:** the version's content hash, the benchmark and the costs. 0150 adds its price-gap limit. Nothing has a default ([0007](0007-explicit-run-settings.md)).
4. **A paper result is not a sign-off,** and Studio shows how many paper deployments the workspace has made, stopped ones included, beside each result.

## Example

`research-964-growth-breakout-at-open`, version `ccbf2f04`, trades at the open. Risk's sign-off was written on [#964](https://github.com/SigmaRail/sigmarail/issues/964) on 2026-12-11, but SigmaRail holds no sign-off for it, so a paper start is refused today. Under this record it can start once a paper account is set up, with SPY as its benchmark and its costs stated in the start.

## Why

Paper risks no money, so a review before it costs more than it protects. On 2026-12-26 nothing was deployed and the 40 most recent backtests were all `exploratory`: so far the gate has only kept paper unused. The independent check belongs where a wrong strategy costs money.

Rejected:
- **A lighter sign-off for paper:** still a step to wait for, with nothing at risk.
- **No sign-offs at all, live included:** they are the only independent check before real money.

**Where this is weak.** With no gate it is easy to start many paper runs and keep the best, which will look good by luck. Rule 4 shows the count; it doesn't correct for it.

## Records this changes

| Record | Change |
|---|---|
| [0037](0037-validator-gate.md) rule 3 and its second 2026-12-11 amendment | They apply to live, not paper. Recording decisions and overrides is unchanged |
| [0035](0035-team-operating-model.md) rules 3 to 5, [0065](0065-two-issue-threads-and-owner-approvals.md) rule 8 | "Promotion" means going live. The Lead no longer promotes to paper |
| [0100](0100-paper-deployment-hosting.md) rule 6 | A start needs a version that passes Check, not the promotion gate |
| [0099](0099-live-session-inputs.md) rule 5 | Benchmark and costs come from the start request |
| [0103](0103-served-deployment-states-and-checks.md) rules 3, 4, 6 and 7 | The checks are served for live. `version_check`, the warning that a running paper deployment's approval lapsed, is removed |
| [0096](0096-decide-and-trade-at-the-close.md) rule 7, [0098](0098-live-decisions-at-the-close.md) rules 3 and 8 | The trade-at-the-close refusal, and later its deploy check, move out of the gate into the paper start |

Unchanged: [0011](0011-version-1-scope.md)'s qualifying backtest for live (rule 2 keeps it), [0036](0036-risk-sign-off.md), and [0146](0146-connected-app-permissions.md): starting on a broker's paper account stays closed to connected apps (its rule 6). [0148](https://github.com/SigmaRail/sigmarail/pull/1522) (proposed account limits) is separate and still fits.

## Consequences

- One issue, after acceptance: the paper check. It also changes the glossary, the user guide, product-spec section 3, strategy-editing 4.4, Studio's Deploy page, the `research-cycle` skill and the researcher's role file.
- Existing sign-offs, decisions, overrides and run labels are kept. There are no deployments to migrate.
- Tests: paper starts with no sign-off; an incomplete strategy is refused; a start without a benchmark or costs is refused.

## Open questions for the owner

1. Should paper stop needing the Validator's `accept`? Rule 1 says yes, and it reverses the 2026-12-11 answer.
2. What must live check beyond today's gate, such as a minimum number of paper sessions? The live record decides.
