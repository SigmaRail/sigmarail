# 0149. Paper needs no sign-off; a nightly forward run is SigmaRail's own paper account; the approval checks guard live

- **Status:** Proposed
- **Date:** 2026-12-26
- **Context doc:** [product-spec.md](../architecture/product-spec.md), section 3 steps 4 and 5, and answers 3 and 9; [contracts.md](../architecture/contracts.md), "Run settings, costs and input capture" and "Strategy saving, editing and run admission"
- **Need:** the owner, on a voice call of 2026-12-26 (speech-recognized, no link): "do we have the ability to move forward back tests each new day of trading?" and "Why are we not just running paper accounts ourselves?" On sign-offs, the owner asked why we care about them when it is only paper, and then asked for this record.
- **Cost:** two PostgreSQL tables (forward runs, and their sessions); one input file per session per run ([0099](0099-live-session-inputs.md) estimates tens of kB); a nightly job with a comparison and an alert; three GraphQL operations and a Studio view. One replay per run per night, one at a time, growing with the run's age: today's one-year backtests take 83 to 129 seconds (six runs, 2026-12-24). No ClickHouse table and no populate time.
- **Needs the owner** ([0066](0066-contract-changes-and-principles.md) rule 5): it reverses the owner's answer of [2026-12-11](https://github.com/SigmaRail/sigmarail/pull/917#issuecomment-7611009770), that paper needs the Validator's `accept`.

## What the gate does today

| Step | Sign-off needed? | Where (`apps/sigmarail_bridge/` unless stated) |
|---|---|---|
| Save | No | [0027](0027-save-incomplete-run-valid.md) |
| Backtest | No. It must pass Check and state cash, benchmark and costs. Without a Risk sign-off it is labelled `exploratory` | `views.py`, `backtests/jobs`; `evidence.py`, `admission_evidence` |
| Start on a broker's paper account | **Yes:** a finished run of that version made after Risk's sign-off on it, the Validator's `accept` (or the owner's override of a rejection), and stated costs | `deployments.py`, `request_deployment_action`; `promotion_gate.py`, `check_v3_promotion_gate`; `promotion_records.py`, `_failures` |
| Trade real money | No such path. Only accounts marked `paper` can be used, and `paper` is the only live mode a run spec takes | `deployments.py`, `Reads.active_account`; `sigmarail_lab/v3/run_package.py`, `PAPER_MODE` |

So the gate never blocked a nightly backtest; what is missing is something that runs one. And a broker paper start refuses every strategy that trades at the close (`live_schedule_not_built`) before it looks at sign-offs, so removing them starts only strategies that trade at the open.

## Decision

**Sign-offs**

1. **Paper needs no approval.** Any saved version that passes Check can start as a forward run (rule 4) or on a broker's paper account, with no Risk sign-off, Validator decision or earlier backtest. An incomplete strategy still can't run (0027). A broker start keeps every refusal that isn't an approval: access, account, slots, a pending sale, and trading at the close.
2. **The approval checks guard real money.** The whole gate (a finished run of the same version, Risk, Validator, costs) moves unchanged to the start of a live deployment. Live stays closed until its own record ([0100](0100-paper-deployment-hosting.md) rule 5), which may add checks and may not drop one.
3. **A start states what the approval run used to supply:** the version's content hash, the benchmark and the costs, and for a forward run its cash. Nothing has a default ([0007](0007-explicit-run-settings.md)).

**The forward run**

4. **A forward run is a paper account that SigmaRail keeps itself.** It has no broker, so no Alpaca account. Orders fill as in a backtest.
   - Its first decision is at the next session after it is created, never in the past.
   - Each night, once the session's data is loaded, 0099's producer saves that session's inputs. They are read from the warehouse once and never rewritten. A strategy that decides before the open also needs the session before its first one, saved when the run is created.
   - A backtest then replays the strategy from its start over the saved inputs, through that session.
   - The run keeps the code and LEAN image it started with, as a paper deployment keeps its code. Newer code means a new forward run.
5. **What is recorded.** The first three rows are fixed at the start. The rest are added each session and never edited.

   | Recorded | Why |
   |---|---|
   | Strategy ID, content hash, stored copy, time created | An edit is a new version, so a new forward run |
   | Start session, cash, benchmark, costs | It can be reproduced and compared |
   | Code revision and LEAN image | A later difference isn't the code's |
   | Data date, hash of the saved inputs, time saved | Shows what the decision could have known |
   | The session's decisions, orders and fills, as first computed | Later data can't change them |

6. **No data, no session.** If a table the strategy or its fills read isn't loaded, `daily_prices` included, nothing runs and an alert names the table and date. When it loads, the missed sessions run in order. A decision whose inputs were saved after the first market open that follows their data date is marked `late`, and the result says how many are.
7. **The first record stands.** Each replay is compared with what is recorded: past decisions, the orders they placed, and fills by the session they happened in. An open order that fills or expires later belongs to that later session, so it isn't a difference. On a difference the forward run stops, an alert names the first session, and the record stays as it was. Going on means a new forward run.
8. **It is not a sign-off.** It carries the `evidence` or `exploratory` label of any run ([0036](0036-risk-sign-off.md) rule 3). Its result shows the number of sessions, and how many forward runs the workspace has started, stopped ones included.
9. **Start, stop and read** are GraphQL operations that Studio and SigmaRail MCP both call, as for backtests, each with its own permission ([0146](0146-connected-app-permissions.md) rule 3). Starting on a broker's paper account stays closed to connected apps (0146 rule 6).

## Two examples

**`buffett-quality-value-20-broad`, version `48a2f706`, a forward run.** It ranks common stocks on value, quality and low volatility, holds 20 at 4.9% each for at least 30 sessions, and trades at the close.

- Today it has no sign-off, and has been backtested anyway. A broker paper start is refused with `live_schedule_not_built`.
- Under this record, anyone who may run it starts a forward run with its last backtest's settings: $1,000,000, SPY, 25 basis points of slippage. After the first session its 60 best scores are saved, and it buys the top 20.
- Its score divides by `marketcap`. The vendor reissues past market values, and the load may start taking them ([#1348](https://github.com/SigmaRail/sigmarail/issues/1348)). A plain rerun could then rank another stock 20th on day one, "buy" it weeks after the fact, and hold it at least 30 sessions. With saved inputs, day one's ranking stays.

**`research-964-growth-breakout-at-open`, version `ccbf2f04`, a broker paper account.** It trades at the open. Risk's sign-off was written on [#964](https://github.com/SigmaRail/sigmarail/issues/964) on 2026-12-11, but SigmaRail holds no sign-off for it, so it is refused today. Under this record it can start once a paper account is set up.

## Why

Paper risks no money, so a review before it costs more than it protects. On 2026-12-26 nothing was deployed and the 40 most recent backtests were all `exploratory`: so far the gate has only kept paper unused. The independent check belongs where a wrong strategy costs money.

The runtime can't extend a finished backtest by a day; it restores saved state only for a broker deployment. Replaying from a fixed start is the simplest way to move one forward, and it is honest only if the past can't change underneath it. 0099's producer already writes hashed, write-once inputs per session, so this reuses it.

Rejected:
- **A plain nightly rerun on current data:** the smallest build, but restated data changes past orders (#1348, [#401](https://github.com/SigmaRail/sigmarail/issues/401), [#995](https://github.com/SigmaRail/sigmarail/issues/995)). Its history is a backtest's, not a forward record.
- **LEAN's live mode without a broker:** it needs a live data feed and a container that runs for weeks. Worth it only if fills during the session matter.
- **Only a broker's paper account:** it holds one of two slots and can't yet trade at the close.
- **A lighter sign-off for paper:** still a step to wait for, with nothing at risk.
- **No sign-offs at all, live included:** they are the only independent check before real money.

## Limits and risks

- **Trading at the close is optimistic.** The order fills at the close its decision read ([0096](0096-decide-and-trade-at-the-close.md)), which nobody can do. Every order in the first example is like this, and the result must say so. Only [0098](0098-live-decisions-at-the-close.md)'s 15:45 decision fixes it.
- **Many forward runs, one winner.** With no gate, it is easy to start thirty and keep the best, which will look good by luck. Rule 8 shows the count; it doesn't correct for it.
- **It is slow evidence.** Three months of a strategy that holds for 30 sessions is a few trades in one market regime. It tests the data and the machinery sooner than the edge.
- **Prices aren't saved.** Fills use price bars, splits and dividends from the warehouse, though [0014](0014-run-input-capture.md) says a run captures its prices. A correction can change a past fill. Rule 7 catches that and stops the run; it doesn't prevent it.
- **It depends on the nightly load,** which [0133](0133-work-folder-staging-channel.md) suspends while a staging fix is in development. Those nights make `late` sessions.
- **Wide strategies hit the 200 MB record limit.** A 50-stock strategy was refused at a projected 224 MB over 493 sessions.

## Records this changes

| Record | Change |
|---|---|
| [0037](0037-validator-gate.md) rule 3 and its second 2026-12-11 amendment | They apply to live, not paper. Recording decisions and overrides is unchanged |
| [0035](0035-team-operating-model.md) rules 3 to 5, [0065](0065-two-issue-threads-and-owner-approvals.md) rule 8 | "Promotion" means going live. The Lead no longer promotes to paper |
| [0100](0100-paper-deployment-hosting.md) rule 6 | A start needs a version that passes Check, not the promotion gate |
| [0099](0099-live-session-inputs.md) rule 5 | Benchmark and costs come from the start request. Its producer also serves forward runs |
| [0103](0103-served-deployment-states-and-checks.md) rules 3, 4, 6 and 7 | The checks are served for live. `version_check`, the warning that a running paper deployment's approval lapsed, is removed |
| [0096](0096-decide-and-trade-at-the-close.md) rule 7, [0098](0098-live-decisions-at-the-close.md) rules 3 and 8 | The trade-at-the-close refusal, and later its deploy check, move out of the gate into the broker start |
| [0101](0101-decision-timeline.md) | A forward run uses the backtest's times and fills |

Unchanged: [0011](0011-version-1-scope.md)'s qualifying backtest for live (rule 2 keeps it), 0036 and 0146. [0148](https://github.com/SigmaRail/sigmarail/pull/1522) (proposed account limits) is separate and still fits.

## Consequences

- **Build, in this order, each its own issue, neither before acceptance:** the forward run; then removing the paper check. The second also changes the glossary, the user guide, product-spec section 3, strategy-editing 4.4, Studio's Deploy page, the `research-cycle` skill and the researcher's role file.
- Existing sign-offs, decisions, overrides and run labels are kept. There are no deployments to migrate.
- Tests, on synthetic data: a replay through D equals the first D sessions of a longer one; a restated row changes nothing; a changed bar stops the run and keeps the record; an order open overnight doesn't; an unloaded table runs nothing; a late decision is marked; paper starts with no sign-off; an incomplete strategy is refused.

## Open questions for the owner

1. What must live check beyond today's gate, such as a minimum number of forward sessions? The live record decides.
2. Should price bars be saved too, closing the gap with 0014? Proposed: not at first; see how often rule 7 fires.
3. How many forward runs at once? Proposed: measure the nightly window with a few, then set it.
