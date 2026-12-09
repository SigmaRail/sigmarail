# 0090. Each slot is described in one served shape: Does, Inputs, Capabilities, Outputs; its limits are issues

- **Status:** Accepted (2026-12-08), by the Lead (ADR 0065 rule 8), with the owner's request as the approval to remove `fixed` (ADR 0066). The owner, 2026-12-08: "Every slot's Learn topic and slot header use one fixed structure: **Does / Inputs / Capabilities / Outputs**. It replaces today's list of things the slot doesn't do." and "Limits: what the slot can't express today. These become issues, not served text."
- **Date:** 2026-12-08
- **Amended:** 2026-12-09 (#673, the Learn build spec §7), rule 4, for the run numbers. Rule 4 checks an example's rule ids against the example document; the profiles also cite numbers from a run of that document (dates, prices, counts), which go stale when the example is re-run. Rule 4a below serves them as data checked against a committed extract of one pinned run. An addition only; proposed for the Lead's acceptance (ADR 0065 rule 8)
- **Context doc:** [slot-authoring.md](../architecture/slot-authoring.md) §2 (the slot header); `sigmarail_spec/rules/slots.py`, `authoring_v3.py` (`slots`). Amends [0081](0081-slot-fixed-behaviours.md) rule 1 (the served `fixed` list) and the part of its Consequences where Studio's header reads `fixed`. Builds on [0054](0054-slot-authoring-facts.md) rule 1 (slot questions), [0074](0074-serve-v3-examples.md) (served examples) and [0082](0082-field-and-action-text.md) (field and action text). Issues #746–#750, under #673.
- **Need:** the owner's request of 2026-12-08, quoted in the status line, part of the owner's teaching priority (#673).
- **Cost:** none stored. One profile per slot in `slots.py`, written one slot at a time (#746 Risk first, then #747 Execution, #748 Portfolio, #749 Alpha, #750 Universe), one authoring key and two Spec tests. Later, the removal of `fixed`.
- **Depends on:** #656 (`feat/656-slot-facts-served`), which adds `question` and `fixed` to the slot table and the authoring payload. It isn't on `main` yet; this record applies once it merges.

## Decision

1. **Each slot has a profile in the slot table.** `SlotRules` gains `profile`, and `v3_authoring().slots` serves it after `question` (0054 rule 1). The question stays as the slot's heading; the profile follows it, in four parts, in this order:

   | Part | Content |
   |---|---|
   | `does` | One sentence: the slot's job. |
   | `inputs` | Each thing the slot's rules read, by its served name (0082), with where it comes from: data, an earlier slot or the run. |
   | `capabilities` | Each thing a rule here can do, with one worked example from the served example strategy (0074). |
   | `outputs` | What the slot produces, which slot or step reads it next, and where it shows in a run's report. |

2. **The profile replaces `fixed`.** The served `fixed` list (0081 rule 1) is removed, with the owner's yes. Each behaviour in 0081 rule 2's table is restated in the part where a person needs it, as a capability or an output; for example, Execution's rounding down to whole shares is an output. 0081 rule 2 stays the record for those behaviours, and 0081 rule 3 holds: stating a behaviour records what runs and doesn't endorse it.
3. **Every capability and output has a record.** Each carries `records`: the accepted records that decide it. A Spec test fails when one has none, as 0081's test does today. A behaviour with no record gets one before it's served. Inputs don't carry records, because 0082's field text already covers their names and sources.
4. **Examples are checked against the example.** Each capability's example names rule ids and values from the served example strategy, "Trend template breakout with a risk ladder". A Spec test fails when a named rule id isn't in that document.
4a. **Run numbers are served data, checked against one pinned run.** `v3_authoring()` serves `example_run` beside the profiles:
   - `run`: the pinned run's id, and `runtime`: the commit of the runtime it ran on.
   - `values`: named values that a capability or output cites, such as `portfolio.share_target.rblx_shares`. Each value names where it comes from in the run's facts: the session, the slot, the symbol and the field, as the run reader (0061) returns them.
   - Profile text cites a value by its name, never by retyping the number. Studio and MCP fill it in from `example_run`.
   - The values file sits beside the example document (`examples/v3/`). A committed extract of the pinned run's facts, only the sessions and symbols the values cite, sits in the Spec's test fixtures. The Spec doesn't read the run database, and tests don't touch production.
   - A Spec test fails when a value differs from the extract at its declared place, or when profile text cites a name that `values` lacks.
   - Re-pinning means a new run of the example, a new extract and new values in one change. The run must be of the current example document: the extract records the document hash, and the test compares it with the served example's.
5. **Text states what runs** (0082 rule 5). Where a record and the code disagree, the text says what the code does, and the gap goes in contracts.md.
6. **Limits are issues, not served text.** What a slot can't express today is filed as an issue under #673, linked from that slot's issue. It isn't part of the profile. When a gap is closed, its capability is added to the profile.
7. **One shape everywhere.** Studio's slot header and its Learn `slot:` topic render the profile in this order, with these headings. MCP serves the same data. Neither writes its own slot text (principle 8).

## Why

The owner asked for one shape, so that a person learns where to look on every slot. A list of what a slot does on its own answers a question nobody asks first. "What does it read, what can I do, what comes out, what can't I do" is the order in which a person builds a rule. Keeping 0081's discipline, a record for every claim, carries its guarantee into the new shape. Limits are tracked as issues, as the owner asked, so a gap is something to close rather than text to maintain. Rejected: writing the profiles in Studio, which principle 8 rules out.

## Consequences

- Built one slot at a time: each of #746–#750 writes that slot's profile. Until a slot's profile lands, that slot keeps serving its `fixed` items, so no slot loses its text in between. The last build removes `FixedBehaviour` and `fixed`.
- Studio's slot header and `slot:` topic read `profile` and drop the "What SigmaRail does on its own" block. slot-authoring.md §2 is updated to match.
- **Rule 4a:** one served key (`example_run`), one values file, one fixture extract and one Spec test. The pinned run is chosen by the Lead when the build starts; run 7bbffb95 is the write-ups' current source. Until rule 4a is built, profile text that cites run numbers is a draft.
- A slot's model doesn't change here. A change found while writing a profile needs its own record.
