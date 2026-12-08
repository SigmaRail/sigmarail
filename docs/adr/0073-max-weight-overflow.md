# 0073. The author chooses whether a target above `max_weight` is clipped or skipped

- **Status:** Accepted. The owner said yes on 2026-12-08 (ADR 0066 rule 5), with the migration below.
- **Date:** 2026-12-08
- **Context doc:** [contracts.md](../architecture/contracts.md), Portfolio allocation. Refines 0013, whose text is silent on this, 0027 rule 1 for this field, and 0044 rule 4 and 0045 rule 3, which state the cap for increases and candidates. Issue #628.
- **Need:** #33 M3, the all-slots MVP (#267): its Portfolio sizes risk-based (1% of equity ÷ (entry − stop)) with a "cap of 20% of equity per position". When a stop is tight, the size goes over the cap. The cap or the skip that follows is fixed in `allocation.py:29` as an "interpretation recorded for review", and the slot review (#625) lists it as fixed runtime behaviour.
- **Cost:** none stored; one allocation field in the Spec, the runtime and Studio's allocation editor

## Decision

1. **New allocation field `max_weight_overflow`, `clip` or `skip`**, beside `overflow`. It applies when a Portfolio target's weight is above `max_weight` and is an entry or an increase to a holding:
   - `clip`: the target becomes `max_weight`. This is today's behaviour, the cap in 0044 rule 4 and 0045 rule 3. The decision is `capped_max_weight`.
   - `skip`: the target is not applied. A candidate is `skipped` with the decision's limit `max_weight`, beside 0045's `group_limit`, and later candidates are still considered. A holding keeps its current weight, as if no rule matched (0006).

   A target at or below a holding's current weight is not an entry or an increase. This record doesn't change it.
2. **Required, with no default**, like the other fields of 0013. The outline (0027 rule 1) changes for this one field: it may be absent, which reads as null, so saved documents written before it still pass the outline, load and edit. Today the outline refuses an allocation that lacks any required key (`edits.py:124`). A missing value is a `missing_value` diagnostic: Save accepts it and runs are refused (0027). Studio's blank document and `set_allocation` leave the choice to the author.
3. **Facts for rules are unchanged.** An author who wants another response writes it in the sizing rule, for example `min(…, param.max_w)`, or `def.size ≤ param.max_w` in the entry rule.

## Why

The runtime has two legitimate answers and no physical reason to pick one (principles 3–4). A clipped position takes less total risk than the sizing rule asked for, so the tightest-stop trades add less to the portfolio than their R-multiples suggest, and a skipped one gives up the trade. That is the author's choice, as 0013's `overflow` and 0045's group `overflow` already are. Rejected alternatives:
- an optional field whose absence means `clip`, which keeps saved documents runnable but is a default the document doesn't state;
- writing `clip` into saved documents, which is the platform choosing for the authors.

## Migration (owner, 2026-12-08)

When this is built, a one-time migration writes `max_weight_overflow: clip` into every saved version 3 strategy document, and every Spec example states it too. Each document then states today's behaviour, no strategy stops being runnable, and the runtime still has no default. Documents written after the build must set the field themselves.

## Consequences

- **Owner's yes needed**, on three grounds:
  - Making the field required redefines what a complete allocation is. Every saved strategy stops being admitted until its author sets the field.
  - `skip` makes 0044 rule 4's and 0045 rule 3's cap the author's choice rather than a rule.
  - Rule 2 changes 0027 rule 1's outline for this field.
  If the owner prefers saved strategies to keep running unchanged, the fallback is the first rejected alternative, which needs no yes.
- Spec: the `Allocation` model, `ALLOCATION_FIELDS` and the outline, `missing_value` and `_PLACEHOLDER_ALLOCATION` in `edits.py`, and generated schemas. Runtime: `allocation.py` with its module note removed, and decisions for holdings, increases and candidates. Studio: `AllocationEditor` and the Portfolio tab's decision words (#628's "names it"). MCP: `set_allocation`. The Spec lock is refreshed.
- Index: 0013, 0027, 0044 and 0045 are refined by 0073. The #625 box drops "cap above max_weight".
