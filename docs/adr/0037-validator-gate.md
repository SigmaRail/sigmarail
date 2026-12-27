# 0037. The Validator's decision on a strategy version gates promotion to paper

- **Status:** Accepted (2026-12-01, #130)
- **Date:** 2026-12-01
- **Refined by:** [0149](0149-paper-without-sign-off.md) (2026-12-27, #1543, the owner): rule 3: its Risk check applies to live only. The Validator's `accept` is still needed for paper.
- **Amended:** 2026-12-11 (#917 review item 4, #904), rule 2, accepted by the Lead 2026-12-11 (ADR 0065 rule 8). **Only the owner clears a rejection on a version.**
  - A rejection on a content hash stands until an owner override names it (rule 4). A later `accept` on the same hash is recorded, but it no longer clears the rejection.
  - Why: roles are declared, not authenticated (0036 rule 6), so anyone with the MCP could record an `accept` declared as Validator and undo a rejection. That has the same effect as the override, which rule 4 keeps for the owner alone.
  - A new hash still starts with no decision. An edited strategy is a new version, and the Validator decides on it afresh. A Validator who changes their mind on the same version asks the owner to override.
  - **Known limit, not closed here.** Promotion needs no `accept`, only no standing rejection (Consequences; the owner's choice of 2026-12-01). So an edit that makes a new hash leaves the rejection behind. The new version needs its own Risk sign-off and evidence run (0036), but no Validator decision. Closing that means requiring an `accept`, which needs the owner. *(Closed by the owner's amendment of 2026-12-11, below.)*
  - The build: the gate and the evidence read treat a rejection as standing unless an override names it, whatever was recorded after it, with a focused test.
- **Amended:** 2026-12-11, rule 3, **Accepted (owner, 2026-12-11)**: the owner's "Yes" on [#917](https://github.com/SigmaRail/sigmarail/pull/917#issuecomment-7611009770). **Paper needs the Validator's standing `accept` on the run's exact hash.** It replaces "promotion needs no `accept`, only no standing rejection" (Consequences, 2026-12-01) and closes the known limit above.
  - Rule 3 gains a refusal: no `accept` stands on the approval run's `strategy_content_hash`. An `accept` stands when it is the latest decision on that hash and no rejection on the hash stands (rule 2 as amended above).
  - An owner override that names the standing rejection lets the version pass, standing in for an `accept` (the Lead's reading on [#917](https://github.com/SigmaRail/sigmarail/pull/917#issuecomment-7611009770): the override exists to overrule the Validator, 0035 rule 4). A later `reject` on the hash stands again until overridden.
  - So an edit, which makes a new hash, needs a new `accept` before it can go to paper. No version reaches paper without the Validator's `accept` or the owner's override.
  - The same check applies to live deployments, as rule 3 says.
  - The build: a refusal code (`validator_accept_missing`) in the promotion gate, with focused tests: no decision is refused; an `accept` passes; a rejection after an `accept` is refused; an `accept` after a rejection is refused; an override of the standing rejection passes. Runs already recorded are unchanged. A run without an `accept` simply can't be promoted until the Validator decides. The glossary's `promotion` entry (Spec) and `promotion_records.py`'s docstring and tests, which say an `accept` isn't required, change in the same build.
- **Context doc:** none yet; implements ADR 0035 rules 4 and 5 and its promotion consequence. Builds on 0026 and the Risk sign-off in 0036.

## Decision

1. **The Validator decides on a version.** The record names a strategy's `ir_id` and content hash, and the run IDs the Validator reproduced or examined. The decision is `accept` or `reject`. A rejection lists one or more reasons. The record holds the role (`validator`), the authenticated user, the declared agent or session label and the server time. It is append-only.
2. **The latest decision on a version stands.** A rejection stands until an owner override names it. A later `accept` on the same hash no longer clears it (amended 2026-12-11, above). A new hash has no decision until the Validator makes one.
3. **Promotion is creating a paper deployment.** Deployment admission already requires an approval run and deploys that run's stored copy. It also refuses when:
   - the approval run is `exploratory`, or its Risk sign-off has since been withdrawn (0036);
   - a rejection stands on the approval run's `strategy_content_hash` and no owner override covers it;
   - no `accept` stands on that hash and no owner override covers a rejection there (amended 2026-12-11, above).
   The same checks apply to live deployments.
4. **Only the owner overrides.** An override names the rejection it overrides and a reason, and is recorded with the user and time. It is a Studio action. Its GraphQL mutation is not an Apollo operation and is not in `mutation-allowlist.txt`, because SigmaRail MCP acts with the owner's credentials (0036 rule 6).
5. **The MCP records and shows it.** A mutation records a Validator decision. Strategy reads list a version's decisions and overrides. Deployment refusals return a code for each failed check.

`RecordSigmaRailExperimentDecision` stays as the research log on one run (`retain`, `revise`, `discard`, `defer`). It gates nothing.

## Why

ADR 0035 makes an independent rejection binding, but today a paper deployment needs only an approval run. Deciding on the content hash, not the run, means the decision follows the document that would be deployed: two runs of one version share it, and an edited document needs a new decision. Keeping the override out of the MCP makes "the owner alone" something the tool list enforces, not only a rule agents follow.

## Consequences

- A validation-decision table and an override table in `sigmarail_bridge`, service functions, GraphQL fields, one Apollo mutation and new refusal codes in deployment admission (0029; strategy-editing design section 4.4).
- Studio shows a version's sign-offs, decisions and overrides, and offers the override to the owner.
- *(Superseded 2026-12-11 by the owner's amendment above.)* Promotion needs no `accept`, only no standing rejection, as 0035 rule 4 says. The owner chose this on 2026-12-01 ("No, not yet"). Requiring an `accept` would be a new record.
