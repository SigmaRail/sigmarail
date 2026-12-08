# 0073. The author chooses whether a target above `max_weight` is clipped or skipped

- **Status:** Proposed. Needs the owner's yes (ADR 0066 rule 5): see Consequences.
- **Date:** 2026-12-08
- **Context doc:** [contracts.md](../architecture/contracts.md), Portfolio allocation. Refines 0013, whose text is silent on this; 0044 rule 4 and 0045 rule 3 state the cap for increases and candidates. Issue #628.
- **Need:** #33 M3, the all-slots MVP (#267): its Portfolio sizes risk-based (1% of equity ÷ (entry − stop)) with a "cap of 20% of equity per position". When a stop is tight, the size goes over the cap. The cap or the skip that follows is fixed in `allocation.py:29` as an "interpretation recorded for review", and the slot review (#625) lists it as fixed runtime behaviour.
- **Cost:** none stored; one allocation field in the Spec, the runtime and Studio's allocation editor

## Decision

1. **New allocation field `max_weight_overflow`, `clip` or `skip`**, beside `overflow`. It applies when a Portfolio target's weight is above `max_weight` and is an entry or an increase to a holding:
   - `clip`: the target becomes `max_weight`. This is today's behaviour, the cap in 0044 rule 4 and 0045 rule 3. The decision is `capped_max_weight`.
   - `skip`: the target is not applied. A candidate is `skipped` with limit `max_weight`, and later candidates are still considered. A holding keeps its current weight, as if no rule matched (0006).
2. **Required, with no default**, like the other fields of 0013. A missing value is a `missing_value` diagnostic: Save accepts it and runs are refused (0027). Studio's blank document and `set_allocation` leave the choice to the author.
3. **Allocation does not reduce holdings** (0013, 0045). A target at or below a holding's current weight is applied as the rule wrote it, even when it is above `max_weight`. Today the code cuts it to `max_weight`, which is a reduction no rule asked for.
4. **Facts for rules are unchanged.** An author who wants another response writes it in the sizing rule, for example `min(…, param.max_w)`, or `def.size ≤ param.max_w` in the entry rule.

## Why

The runtime has two legitimate answers and no physical reason to pick one (principles 3–4). A capped position takes more risk per point of stop than the sizing rule asked for, and a skipped one gives up the trade. That is the author's choice, as 0013's `overflow` and 0045's group `overflow` already are. Rejected alternatives:
- an optional field whose absence means `clip`, which keeps saved documents runnable but is a default the document doesn't state;
- writing `clip` into saved documents, which is the platform choosing for the authors.

## Consequences

- **Owner's yes needed.** Making the field required redefines what a complete allocation is: every saved strategy stops being admitted until its author sets the field. Rule 3 also changes the target of a drifted holding whose rule asks for less than it holds but more than `max_weight`. If the owner prefers saved strategies to keep running, the fallback is the first rejected alternative, which needs no yes.
- Spec: `Allocation`, `ALLOCATION_FIELDS`, `edits` and generated schemas. Runtime: `allocation.py` with its module note removed, and decisions for holdings, increases and candidates. Studio: `AllocationEditor` and the Portfolio tab's decision words (#628's "names it"). MCP: `set_allocation`. The Spec lock is refreshed.
- Index: 0013 is refined by 0073. The #625 box drops "cap above max_weight".
