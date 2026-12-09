# 0090. Each slot is described in one served shape: Does, Inputs, Capabilities, Outputs; its limits are issues

- **Status:** Accepted (2026-12-08), by the Lead (ADR 0065 rule 8), with the owner's request as the approval to remove `fixed` (ADR 0066). The owner, 2026-12-08: "Every slot's Learn topic and slot header use one fixed structure: **Does / Inputs / Capabilities / Outputs**. It replaces today's list of things the slot doesn't do." and "Limits: what the slot can't express today. These become issues, not served text."
- **Date:** 2026-12-08
- **Amended:** 2026-12-09 (#673, the Learn build spec §7), rule 4, for run numbers. Adds rule 4a. Need: the owner's teaching priority (#673), whose worked examples in #746–#750 cite numbers from a run of the example (dates, prices, counts); run 4e0c5bef's numbers already went stale when the runtime changed. Cost: one committed fixture and one Spec test, and a new extract whenever the example is re-run. No served key is added. An addition only; accepted by the Lead 2026-12-09 (ADR 0065 rule 8)
- **Amended:** 2026-12-09 (#810, #827 review items 4–5), rule 7 and the Consequences: the slot header is retired, and the profile renders in the Learn sidecar. The owner, on #810 (2026-12-09, relayed by the Lead): "This should be getting cleaned up and put in the side car ... some of it doesn't even ... make sense, so it needs to get reviewed and cleaned up." That request is the owner's yes (ADR 0066) for two text changes in the same goal:
  - The slot `question` strings are rewritten in plain words. This is 0054 rule 1's authored copy: Alpha's becomes "Which stocks show a setup today?", Portfolio's "How much of each stock should you hold?", Risk's "Which positions should you cut or protect, and should new buying pause?" and Execution's "How does each change reach the market?". This compresses the wording and changes no slot's job. The detail the shorter questions drop is in each profile: Alpha's Does names the holdings it also looks at, and its insight carries the setup name. Execution's Does names the orders it picks: at the open, a limit for the day, a buy stop, an attached stop. Universe's question is unchanged.
  - `SHORT_INSIGHT_MESSAGE` becomes "SigmaRail is long only: an insight's direction must be up." The rule doesn't change; only its message does.

  No served key is added or removed. Accepted by the Lead 2026-12-09 (ADR 0065 rule 8).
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
4a. **Run numbers in the text are checked against one pinned run.** Profile text may cite numbers from a run of the example document, as written prose.
   - A committed extract of that run's facts sits in the Spec's test fixtures. It holds only the sessions, symbols and fields the text cites, as `runFacts` returns them from the session record (0061 rule 4; the fact tables are deferred by 0064). It also holds the run id and the example's `document_hash()`, computed when the extract is taken.
   - A Spec test lists each cited number with where it comes from (session, slot, symbol, field). It fails when the number isn't in that profile's text, when it differs from the extract, or when the extract's `document_hash()` differs from the served example's.
   - Re-running the example means a new extract and the changed numbers in one change, or the test fails.
   - The Spec still reads no run database, and tests touch no production data. The extract is taken once, by the Lead, through the run reader. It holds market prices and counts only, no tenant or user data.
5. **Text states what runs** (0082 rule 5). Where a record and the code disagree, the text says what the code does, and the gap goes in contracts.md.
6. **Limits are issues, not served text.** What a slot can't express today is filed as an issue under #673, linked from that slot's issue. It isn't part of the profile. When a gap is closed, its capability is added to the profile.
7. **One shape everywhere.** Studio's Learn `slot:` topic renders the profile in this order, with the served headings (amended 2026-12-09: the slot page has no header; its question and profile are in the Learn sidecar, #810). MCP serves the same data. Neither writes its own slot text (principle 8).

## Why

The owner asked for one shape, so that a person learns where to look on every slot. A list of what a slot does on its own answers a question nobody asks first. "What does it read, what can I do, what comes out, what can't I do" is the order in which a person builds a rule. Keeping 0081's discipline, a record for every claim, carries its guarantee into the new shape. Limits are tracked as issues, as the owner asked, so a gap is something to close rather than text to maintain. Rejected: writing the profiles in Studio, which principle 8 rules out.

## Consequences

- Built one slot at a time: each of #746–#750 writes that slot's profile. Until a slot's profile lands, that slot keeps serving its `fixed` items, so no slot loses its text in between. The last build removes `FixedBehaviour` and `fixed`.
- Studio's `slot:` topic reads `profile`. The slot header and its "What SigmaRail does on its own" block are retired (amended 2026-12-09, #810). The slot page keeps the rules editor and the slot's results. slot-authoring.md §2 is updated to match.
- **Rule 4a:** one fixture and one Spec test, built with the first profile that cites run numbers. The pinned run is the write-ups' source, 7bbffb95, unless the example is re-run first.
- A slot's model doesn't change here. A change found while writing a profile needs its own record.
