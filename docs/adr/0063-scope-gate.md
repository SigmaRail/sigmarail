# 0063. Need and cost are checked before a build or an acceptance

- **Status:** Accepted (2026-12-05, #345), by the owner; rule 3 superseded by [0065](0065-two-issue-threads-and-owner-approvals.md)
- **Date:** 2026-12-05
- **Refined by:** [#1636](https://github.com/SigmaRail/sigmarail/issues/1636) (2026-12-28, the owner): the critic reads the proposal on the issue; Need and Cost are stated there and copied into the record.
- **Context doc:** `.claude/skills/cycle/SKILL.md`, plan step 4; refines [0048](0048-merge-on-green-and-lead-acceptance.md) rules 2 and 3
- **Need:** product spec §7 and answers 9–10 (MVP first); the owner's request and approval in the Lead chat, 2026-12-05 (#343)
- **Cost:** none in production; one read-only Sonnet agent run per briefed issue and per record

## Decision

1. **Need and Cost.** Every build issue and every design record states both.
   - *Need:* a #267 gap, a #33 milestone, a product-spec answer, or a quoted owner request with its link.
     An owner request counts only when the owner asked for the capability; an owner's yes to an agent's proposal ("Accept and merge") is not a Need by itself.
   - *Cost:* tables, rows or bytes, populate time and maintenance added; or `none`.
2. **Scope critic.** The `scope-critic` agent checks Need and Cost before an issue is briefed to a builder and before a record is accepted. Its verdict is `BUILD NOW`, `LATER` or `PARK`, with reasons. Only `BUILD NOW` goes on. The `spec-checker` still checks consistency, after the critic.
3. **Owner-only records.** The Lead may not accept a record that adds a production table, a backfill, a new Studio surface or a new top-level strategy document field. It goes to the owner with the critic's verdict.
4. **Fan-out.** One request becomes several issues only when each child cites its own Need. Otherwise the work stays as one tracker issue.

Rule 1 of 0048 stands. Rule 2 of 0048 gains the critic's check (rule 2 above); rule 3 of 0048 gains the owner-only records (rule 3 above).

## Why

The scope review of 2026-12-05 found that 38 of the 43 open issues #284–#340, and most of records 0051–0055 and 0059–0062, close no MVP gap, no #33 milestone and no product-spec answer. One plan (#285) became 28 issues in 18 minutes. The spec-checker asks whether a change fits the accepted records, never whether it is needed or what it costs. The owner, 2026-12-05: "We don't have a more critical reviewer verifying the Issues and ADR prior to them being turned into development, which means we are getting a lot of scope drift."

## Consequences

- `docs/adr/template.md` gains Need and Cost lines; the `cycle` and `sigmarail-design-record` skills run the critic.
- An issue or record without Need and Cost is sent back before any other check.
- The scope critic joins 0035's Check row (Sonnet), beside the reviewers, spec checker and verifier.
- `LATER` and `PARK` items stay open but are not briefed; the critic's reasons are posted on the issue or PR.
- Records accepted before this one keep their status; #344 defers the parts no MVP gap needs.
