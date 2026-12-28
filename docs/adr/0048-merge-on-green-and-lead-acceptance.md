# 0048. Merge on green; the Lead accepts records within the guidelines

- **Status:** Accepted (2026-12-01, by the owner in the Lead session); rule 2's guideline list superseded by [0066](0066-contract-changes-and-principles.md) and [principles.md](../architecture/principles.md); rule 3 superseded by [0065](0065-two-issue-threads-and-owner-approvals.md)
- **Date:** 2026-12-01
- **Refined by:** [#1636](https://github.com/SigmaRail/sigmarail/issues/1636) (2026-12-28, the owner): the Lead accepts a record inside the pull request that builds it. Who approves is unchanged.
- **Context doc:** [`working-rules.md`](../architecture/working-rules.md), "Development cycle" (moved from `AGENTS.md`, #1061); refines [0035](0035-team-operating-model.md) rule 5

## Decision

1. **Merge on green.** Reviewer agents review each pull request and builders fix the findings in it. The Lead merges as soon as `ci-ok` passes, then deploys the touched services and verifies them. The owner reviews the finished product, not pull requests. Findings on an already merged pull request become new issues.
2. **The Lead accepts design records** that pass the agents' checks and keep to the guidelines:
   - rules are defined in the Spec and built from expressions, not hard-coded in the model;
   - the author's rules choose behaviour, with the platform supplying facts as fields.

   Pushback on those guidelines themselves goes to the owner.
3. **The owner still decides:**
   - production data writes;
   - promotion to paper or live;
   - the guidelines and the project's direction.

   Questions are asked in plain words with context. The owner is never asked to choose a strategy behaviour.

Rule 5 of 0035 ("the owner alone accepts design records, merges code…") is replaced by these three rules. Rules 1–4 and 6 of 0035 stand.

## Why

The owner, 2026-12-01: "You don't have to wait for me or ask me to merge PRs… The end product is what I'll review." On design records: "yes, you can accept them unless they are questioning the overarching design choices we're making." On strategy behaviour: "the user gets to pick the rule… constructed using the expression language."

Waiting for the owner to review intermediate artifacts cost time and tokens and produced questions the owner could not evaluate.

## Consequences

- `AGENTS.md` and the `cycle` skill describe merge-on-green, Lead acceptance, what still needs the owner, coordination guards and defined terms.
- `ci-ok` remains a hard gate, so a red check is never merged.
- An accepted record still binds: a change to its decision needs a new record.
