# 0085. A standing team, one agent per role, reviews work live on port 4300

- **Status:** Accepted (2026-12-08, #696), on the owner's request (#695), after a fresh spec-checker passed
- **Date:** 2026-12-08
- **Context doc:** `AGENTS.md`, "Development cycle"; the `cycle` skill. Supersedes rules 2 and 4 of [0065](0065-two-issue-threads-and-owner-approvals.md); its other rules hold. Refines [0035](0035-team-operating-model.md): roles are standing sessions again
- **Need:** owner request, 2026-12-08 (#695): "a few agents, one in each role, hand work back and forth, bring it up live on 4300 so the others review it on the spot and give the developer feedback; more communication between each other"
- **Cost:** none; documents only

## Decision

1. **Standing roles, not a session per issue.** One session each: Lead, Studio developer, Platform developer, Product designer, Architect, Operator. The Lead gives each role its next item from the one queue (0065 rule 1). Both developers follow the `quant-developer` playbook, and the Platform developer the `data-engineer` one for data issues. In flight at once: one design record, and at most two builds, one Studio and one Platform. A research thread takes the Platform build's place.
2. **Port 4300 is the live review slot** (#690): a branch's Vite dev server against the live backend, served on the tailnet at turnip:8445. One branch holds it. The Studio developer runs it and hands it over on request, within the hour, once the current branch's review round is answered.
3. **Review on the spot.** When a build has something to see, the developer puts it on 4300 with a draft pull request and messages the reviewers directly: the Product designer always, the Architect for Spec or record text, the Lead in one line. Reviewers look within the hour and reply to the developer. The developer fixes live and pings again. When the reviewers say usable, the developer marks the pull request ready; the Lead runs the reviewer subagent and merges on green. A change with nothing to see skips 4300 and goes straight to ready.
4. **Roles talk to each other directly** about the item at hand, in short messages with links. Decisions go on the issue or pull request, never only in a message.
5. **Owner feedback goes to the Lead,** who routes it to the owning role within minutes. The Lead never builds or designs.

## Why

Up to 15 sessions, one per issue or record, worked without talking to each other, so layout and teaching problems surfaced only when the owner opened Studio on an iPad. Standing roles keep context between items, and a live review on the build under test catches what a diff review cannot see, before merge. Checks stay independent: the designer and Architect review work they did not build, and the reviewer, spec-checker and verifier still run as fresh subagents (0065 rule 5). The check after the deploy is still a fresh `product-designer` subagent that did not write the issue's criteria.

## Consequences

- `AGENTS.md`, the `cycle` skill and the developer and Architect role files describe this; the rule "message no other session" is gone.
- The Lead, not the developer, merges a build. The developer still runs the verifier after the deploy.
- Records still pass the scope-critic and spec-checker before the Lead accepts them (0065 rule 8, 0066).
