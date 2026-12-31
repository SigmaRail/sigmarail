# 0149. Paper needs no Risk sign-off; the Validator's accept stays

- **Status:** Accepted (owner, 2026-12-27, [#1543](https://github.com/SigmaRail/sigmarail/pull/1543)): "Mark both accepted", with 0150. Built ([#1574](https://github.com/SigmaRail/sigmarail/issues/1574)); live stays closed
- **Date:** 2026-12-26; narrowed 2026-12-27 to the approvals. How a paper run works each night is [0150](0150-always-on-paper-container.md).
- **Context doc:** [product-spec.md](../architecture/product-spec.md), section 3 steps 4 and 5, and answers 3 and 9; [contracts.md](../architecture/contracts.md), "Strategy saving, editing and run admission"
- **Need:** the owner, on a voice call of 2026-12-26 (no link), asked why we care about sign-offs when it is only paper, and then asked for this record. Asked on 2026-12-27 whether paper should also stop needing the Validator's `accept`: "Keep it".
- **Cost:** no table, no rows, no populate time. One check no longer applies to paper, and the documents and Studio's Deploy page change with it.
- **Needs the owner** ([0066](0066-contract-changes-and-principles.md) rule 5): it changes who must approve a paper start. The owner's answer of [2026-12-11](https://github.com/SigmaRail/sigmarail/pull/917#issuecomment-7611009770), that paper needs the Validator's `accept`, stands.

## What the gate does today

| Step | Approval needed? | Where (`apps/sigmarail_bridge/` unless stated) |
|---|---|---|
| Save | No | [0027](0027-save-incomplete-run-valid.md) |
| Backtest | No. It must pass Check and state cash, benchmark and costs. Without a Risk sign-off it is labelled `exploratory` | `views.py`, `backtests/jobs`; `evidence.py`, `admission_evidence` |
| Start on paper | **Yes:** a finished run of that version made after Risk's sign-off on it, the Validator's `accept` (or the owner's override of a rejection), and stated costs | `deployments.py`, `request_deployment_action`; `promotion_gate.py`, `check_v3_promotion_gate`; `promotion_records.py`, `_failures` |
| Trade real money | No such path. Only accounts marked `paper` can be used, and `paper` is the only live mode a run spec takes | `deployments.py`, `Reads.active_account`; `sigmarail_lab/v3/run_package.py`, `PAPER_MODE` |

So the gate never blocked a backtest. It blocks one thing: the paper runner that is already built ([0100](0100-paper-deployment-hosting.md)).

Risk's sign-off is the step that can force a repeat. It counts only for runs made after it, so signing off a version that has already been backtested means running the backtest again.

## Decision

1. **Paper needs no Risk sign-off.** A start on paper needs a finished backtest of that exact version with its costs stated, and the Validator's standing `accept` on it, or the owner's override of a rejection. The backtest may be `exploratory`. A missing or withdrawn Risk sign-off doesn't block the start.
2. **Real money needs all of it.** Today's whole gate, Risk included, applies to the start of a live deployment. Live stays closed until its own record (0100 rule 5), which may add checks and may not drop one. A paper result is not a sign-off.

Everything else about a paper start stays: access, account, slots, a pending sale, and the refusal of strategies that trade at the close until [#819](https://github.com/SigmaRail/sigmarail/issues/819) is built. The benchmark and costs still come from the approved backtest ([0099](0099-live-session-inputs.md) rule 5). 0150 adds the starting cash and the account type.

## Example

`research-964-growth-breakout-at-open`, version `ccbf2f04`, trades at the open. Risk's sign-off was written on [#964](https://github.com/SigmaRail/sigmarail/issues/964) on 2026-12-11, but SigmaRail holds no sign-off, no backtest and no Validator decision for it. Today it needs all three, in that order. Under this record it needs two: one finished backtest and the Validator's `accept`.

## Why

Paper risks no money, so limits approved in advance protect nothing there. The Validator's check is different: it asks whether the backtest can be trusted, and a paper run of a strategy with a broken backtest wastes weeks. It also limits how many paper runs are started, so fewer can look good by luck.

Rejected:
- **No approval at all for paper** (an earlier version of this record): the owner keeps the Validator's `accept`.
- **No Risk sign-off at all, live included:** limits set before the results are seen are what protects real money.

**Where this is weak.** Without a sign-off, nobody has written down the acceptable loss before the backtest is seen. The Validator then judges the result against the limits in the strategy document only.

## Records this changes

| Record | Change |
|---|---|
| [0035](0035-team-operating-model.md) rule 3 | An exploratory run can approve a paper start. It still can't approve a live one |
| [0036](0036-risk-sign-off.md) | Its sign-off is required for live only. Recording sign-offs is unchanged |
| [0037](0037-validator-gate.md) rule 3 | Its first check, on `exploratory` runs and withdrawn sign-offs, applies to live only. Its Validator checks still apply to both |
| [0065](0065-two-issue-threads-and-owner-approvals.md) rule 8 | The Lead promotes to paper without a Risk sign-off. The other conditions stay |
| [0100](0100-paper-deployment-hosting.md) rule 6 | A paper start needs the gate without its Risk check |
| [0103](0103-served-deployment-states-and-checks.md) rules 3, 4, 6 and 7 | The `risk` check is served for live only. A running paper deployment no longer gets a warning when a Risk sign-off is withdrawn. It still gets one when the Validator's approval lapses |

Unchanged: [0011](0011-version-1-scope.md)'s qualifying backtest for live, and [0146](0146-connected-app-permissions.md): starting on a broker's paper account stays closed to connected apps (its rule 6). [0148](https://github.com/SigmaRail/sigmarail/pull/1522) (proposed account limits) is separate and still fits.

## Consequences

- One issue: the paper check. It also changes the glossary, the user guide, product-spec section 3, strategy-editing 4.4, Studio's Deploy page, the `research-cycle` skill, and the Validator's and researcher's role files.
- Existing sign-offs, decisions, overrides and run labels are kept. There are no deployments to migrate.
- Tests: paper starts from an exploratory run with an `accept`; it is refused with no `accept`, with a standing rejection, or without stated costs; an owner's override still counts; a withdrawn Risk sign-off doesn't stop it.
