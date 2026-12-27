# 0103. The backend serves paper deployment states and every promotion check; clients switch on codes, never on sentences

- **Status:** Accepted (2026-12-11), by the Lead (ADR 0065 rule 8), with the `ended` amendment (#972)
- **Amended:** 2026-12-11 (#999), rule 7, accepted by the Lead 2026-12-11 (ADR 0065 rule 8, #1023): each approval check also serves its title, who acts next and what is on record, and the strategy evidence read serves the same entries. Applies 0036 rule 5 and 0037 rule 5, whose evidence read gains `reviews`. Need: #999, the last step before paper (#33 M3). Cost: three served keys on each check, one `reviews` list on the evidence read, two glossary entries; no stored data or migration; both fields are `GenericScalar`, so `api.graphql` changes only in their descriptions, and the webapp types are regenerated.
- **Date:** 2026-12-11
- **Refined by:** [0149](0149-paper-without-sign-off.md) (2026-12-27, #1543, the owner): rules 3, 4, 6 and 7: the `risk` check is served for live only.
- **Refined by:** [0150](0150-always-on-paper-container.md) (2026-12-27, #1543, the owner): a deployment holds a slot but no shared paper account.
- **Context doc:** [contracts.md](../architecture/contracts.md), "GraphQL operations and SigmaRail MCP tools"; `apps/sigmarail_bridge/deployments.py`, `promotion_gate.py`, `promotion_records.py`; `src/sigmarail_lab/live/paper_runner.py`. Builds on [0028](0028-resting-session-orders.md) rule 6, [0036](0036-risk-sign-off.md), [0037](0037-validator-gate.md), [0065](0065-two-issue-threads-and-owner-approvals.md) rule 8 and [0100](0100-paper-deployment-hosting.md). Design: [#950](https://github.com/SigmaRail/sigmarail/issues/950#issuecomment-7617223750).
- **Need:** #33 M3, paper trading the all-slots MVP. The person in Studio and an agent through the MCP must see the same answer that the runner and the gate act on. Today the runner, the backend and Studio each keep their own copy of the runner's statuses and the rules built on them, and Studio rebuilds the gate's checklist from the records and matches its English text (#950, #951, #957). The copies have already drifted: `liquidation_failed` reached the runner and Studio but not the backend, so a retried sale never ran (#947, blocking item 1; fixed there by hand). A Studio checklist rebuilt from the records can also show a run as approved that the gate refuses, which is a second copy of 0037 rule 3 on the path to paper.
- **Cost:**
  - one runtime module of names, replacing three copies (runner, backend, Studio);
  - six read-only deployment fields;
  - one `checks` list on the gate's answer, with a sentence and next step for each code;
  - the backend's request checks extracted into functions that both admit requests and serve the fields;
  - `api.graphql` regenerated, and four build issues (#960–#963);
  - no stored data, migration, new code, or change to what is admitted or refused.

## Decision

1. **The runtime names every runner status once.**
   - Each status the paper runner writes is a named constant in one module of `sigmarail_lab.live`, with no LEAN or Docker imports.
   - The module also defines the sets the rules use: ended, sale done, sale not done.
   - The runner writes only these constants, and the backend imports them; it already imports `sigmarail_lab`.
   - A test fails if a status the runner writes is missing from the module, or isn't placed in each set.
2. **Each deployment serves its states, from the same functions that admit requests.** The backend serves, on every deployment, in GraphQL and the MCP:
   - `holds_slot`;
   - `ended`: the runner's last report is one of the module's ended statuses (rule 1's `ENDED`), so the deployment runs no engine. Studio offers a new start on it only when this is true (PR #970 review 1); no client infers it from when the runner reported (added 2026-12-11, before acceptance);
   - `holds_account`: the deployment holds its paper account until the runner reports a full sale (`liquidated`), as the backend admits today (`_uses_account`, #917 review). This record states that rule, which no record stated before: a plain stop leaves positions and resting orders at the broker that a second engine on the account would count as its own (the reason of 0028 rule 6);
   - `sale_pending`;
   - `can_start` and `can_sell`: whether a start or a stop-and-sell would pass the request checks that need no warehouse read (access, the account active on this server, a sale already done, the account in use, the slot count). The gate's own verdict is served separately (rule 3).

   Each value comes from the function the backend uses to admit or refuse that request; the inline checks in `request_deployment_action` move into such functions, without changing what they admit. So what a client shows and what the backend refuses can't differ, and no client keeps a set of runner statuses or rebuilds these rules.
3. **The gate serves every approval check, in a fixed order.**
   - The run-integrity checks (`ir_mismatch`, `job_not_done`, the stored-copy and hash checks, `live_schedule_not_built`) still refuse first. While one of them fails, `checks` is empty.
   - Once they pass, the answer adds `checks`: one entry per approval area, in this order: `risk`, `validator`, `costs`.
   - Each entry is `{area, passed, code, message, next}`:
     - `code` is null when the area passes;
     - `message` is the area's sentence, passed or failing;
     - `next` is the step that clears a failing area, and null when it passes.
   - The answer's `code` stays the first failing code, so its HTTP status and every existing refusal are unchanged.
   - The checks and their meanings are 0036's, 0037's (as amended) and 0065 rule 8's; this record changes none of them.
4. **No new refusal code.** A run made before its version's Risk sign-off stays `risk_sign_off_missing`, as 0036 rule 3 and 0037 rule 5 have it. The `risk` entry's `message` and `next` say which case it is ("this run started before Risk signed off; a new backtest of this version can approve a deployment"), so no client needs a code to tell them apart.
5. **Codes are the contract; sentences are not.**
   - Clients decide by `code`, `area`, `passed` and the deployment fields, and show `message` and `next` as served.
   - No client logic reads a sentence. The backend may reword any sentence without a record.
   - A client meeting a code it doesn't know shows the served `message`, with one generic fallback for an answer that carries none.
   - Every refusal code the backend can return has a sentence, and every promotion code also has a next step. A test fails on any code without them.
6. **One deliberate client exception: the running deployment's lapse words.**
   - Studio writes its own sentence and next step for each `version_check` code (#942, the Lead's decision). The gate's sentence describes a refused start, and these describe a deployment that keeps running.
   - Studio still keys them by the served code, never by text, and shows the served `message` for a code it has no words for.

7. **Each approval check says who acts and what is on record** (amended 2026-12-11, #999).
   - Each `checks` entry (rule 3) gains three keys:
     - `title`: the area's name to show: "Risk review", "Validator review", "Trading costs". It is never "Risk" alone, which is also a slot's name.
     - `actor`: who takes the step that clears a failing area, as a code, and null when the area passes:

       | Code | `actor` |
       |---|---|
       | `risk_sign_off_missing`, `risk_sign_off_withdrawn`, no sign-off stands on the version | `risk_review` |
       | the same two codes, a sign-off stands on the version (a new backtest clears it) | `you` |
       | `validator_accept_missing` | `validator_review` |
       | `validator_rejected` | `you` (change the strategy; `next` also names the owner's override, 0037 rule 4) |
       | `costs_not_stated`, `not_promoted` | `you` |

     - `recorded`: what is on record **for the version** in this area, `{at, by}`, or null. It doesn't depend on the run or its `code`. For `risk`, the standing sign-off; for `validator`, the standing decision, or the owner's override when one stands; for `costs`, and when the records can't be read (`not_promoted`), null. `by` is the declared label (0036 rule 6, 0037 rule 1); an override has none, so its `by` is "workspace owner".
   - **The same entries for a version with no run chosen.** `sigmarailStrategyEvidence` and `GetSigmaRailStrategyEvidence` serve `reviews`: the `risk` and `validator` entries, in rule 3's shape with these keys, with the same codes, titles and actors as the gate.
     - They are built from the version's records alone, so they can carry only `risk_sign_off_missing`, `risk_sign_off_withdrawn` (when every sign-off on the version is withdrawn), `validator_accept_missing` and `validator_rejected`.
     - Their sentences speak of the version, not a run, and are the backend's, beside the gate's in one place. The run-specific cases (a run made before its sign-off, costs) stay on the gate, which needs a run.
   - Clients show `title`, `message` and `next` as served, and decide by `code`, `passed` and `actor` (rule 5). Studio's own review sentences in `VersionRecords.tsx` go. `StageBar.tsx`'s one gate line per stage may stay generic, or read `reviews`; that is the UI's choice.
   - **What each review is** is not a served key on every check. It is two glossary entries, "Risk review" and "Validator review" (0083), linked from the `title`, which Learn reads too.
   - **No requested state.** Nothing records that a review was asked for. A page says what is on record (`recorded`), or that nothing is yet. A request step would need a stored record and a mutation, and its own record (0066).

## Why

Every copy of a rule outside its owner is a second rule that can disagree with the first, and #947 shipped one such disagreement. The runner owns what its statuses are. The backend owns what they and the records mean for a request, because it admits the request. Serving the answers puts each rule in one place and makes the clients thinner.

Rejected:
- **Keeping the copies with drift tests in each client:** this catches drift only after it happens, in three languages, and still leaves Studio rebuilding the gate from the records.
- **Serving a vocabulary endpoint (all codes and words) for clients to look up:** words already travel with each answer, and a lookup table invites clients to rebuild logic on it again.
- **Serving all checks as a flat list of every failing code:** the checklist also shows the areas that pass, and one entry per area keeps Risk's three cases (missing, run before, withdrawn) as one line, as people read them.
- **A new code for a run made before its sign-off:** it would take a case from `risk_sign_off_missing`, which redefines that code (0066 rule 5). The served sentence and next step carry the difference instead, and Studio's `signedOffSince` goes.

## Consequences

- **Runtime area (#960):** the statuses module, used by the runner, and its coverage test.
- **Spec and backend area (#961):**
  - `deployments.py` imports the sets and drops its copies;
  - the six deployment fields;
  - `promotion_records.checks()`, with `refusal()` as its first failure;
  - the sentences and next steps, with their coverage test;
  - the gate's GraphQL field adds `checks`, and `api.graphql` is regenerated.
- **MCP area (#962):** the deployment and gate operations select the new fields.
- **UI area (#963):**
  - `signedOffSince` goes; the risk line shows the served sentence;
  - Studio reads the fields and deletes its status sets, its rule functions and its copies of the words;
  - the checklist renders `checks`, with no rules rebuilt from the records and no text matching;
  - the lapse words of rule 6 stay.
- **contracts.md:** the "GraphQL operations and SigmaRail MCP tools" row adds 0103.
- **Additions only (0066):** new fields and a list. No existing field, code, status or meaning is removed, renamed or redefined, and every refusal keeps its code. A client that ignores the additions keeps working. Rule 2's `holds_account` states the rule the backend already applies; it changes nothing that is admitted.
