# 0103. The backend serves paper deployment states and every promotion check; clients switch on codes, never on sentences

- **Status:** Proposed
- **Date:** 2026-12-11
- **Context doc:** [contracts.md](../architecture/contracts.md), "GraphQL operations and SigmaRail MCP tools"; `apps/sigmarail_bridge/deployments.py`, `promotion_gate.py`, `promotion_records.py`; `src/sigmarail_lab/live/paper_runner.py`. Builds on [0028](0028-resting-session-orders.md) rule 6, [0036](0036-risk-sign-off.md), [0037](0037-validator-gate.md), [0065](0065-two-issue-threads-and-owner-approvals.md) rule 8 and [0100](0100-paper-deployment-hosting.md). Design: [#950](https://github.com/SigmaRail/sigmarail/issues/950#issuecomment-7617223750).
- **Need:** #33 M3, paper trading the all-slots MVP. The person in Studio and an agent through the MCP must see the same answer that the runner and the gate act on. Today the runner, the backend and Studio each keep their own copy of the runner's statuses and the rules built on them, and Studio rebuilds the gate's checklist from the records and matches its English text (#950, #951, #957). The copies have already drifted: `liquidation_failed` was missing from the backend, so a retried sale never ran (#947, blocking item 1).
- **Cost:**
  - one runtime module of names;
  - five read-only deployment fields;
  - one `checks` list on the gate's answer, and one new refusal code;
  - no stored data or migration, and no runtime behaviour change.

## Decision

1. **The runtime names every runner status once.**
   - Each status the paper runner writes is a named constant in one module of `sigmarail_lab.live`, with no LEAN or Docker imports.
   - The module also defines the sets the rules use: ended, sale done, sale not done.
   - The runner writes only these constants, and the backend imports them; it already imports `sigmarail_lab`.
   - A test fails if a status the runner writes is missing from the module, or isn't placed in each set.
2. **Each deployment serves its states, from the same functions that admit requests.** The backend serves, on every deployment, in GraphQL and the MCP:
   - `holds_slot`;
   - `holds_account`, as 0028 rule 6 and 0100 define it;
   - `sale_pending`;
   - `can_start`;
   - `can_sell`, which includes whether the account is active on this server.

   Each value comes from the function the backend uses to admit or refuse that request. So what a client shows and what the backend refuses can't differ, and no client keeps a set of runner statuses or rebuilds these rules.
3. **The gate serves every approval check, in a fixed order.**
   - The run-integrity checks (`ir_mismatch`, `job_not_done`, the stored-copy and hash checks, `live_schedule_not_built`) still refuse first. While one of them fails, `checks` is empty.
   - Once they pass, the answer adds `checks`: one entry per approval area, in this order: `risk`, `validator`, `costs`.
   - Each entry is `{area, passed, code, message, next}`:
     - `code` is null when the area passes;
     - `message` is the area's sentence, passed or failing;
     - `next` is the step that clears a failing area, and null when it passes.
   - The answer's `code` stays the first failing code, so its HTTP status and every existing refusal are unchanged.
   - The checks and their meanings are 0036's, 0037's (as amended) and 0065 rule 8's; this record changes none of them.
4. **A new code, `run_before_sign_off`, names a run made before its version's sign-off.**
   - The `risk` area fails with it when the version has a standing Risk sign-off but this run wasn't made under it. Its next step is a new backtest of the version.
   - In every other case without a sign-off for the run, the code stays `risk_sign_off_missing`.
   - It is a promotion refusal, answered like the others (403). It is not a version check: a running deployment was admitted under a sign-off.
5. **Codes are the contract; sentences are not.**
   - Clients decide by `code`, `area`, `passed` and the deployment fields, and show `message` and `next` as served.
   - No client logic reads a sentence. The backend may reword any sentence without a record.
   - A client meeting a code it doesn't know shows the served `message`, with one generic fallback for an answer that carries none.
   - Every refusal code the backend can return has a sentence, and every promotion code also has a next step. A test fails on any code without them.
6. **One deliberate client exception: the running deployment's lapse words.**
   - Studio writes its own sentence and next step for each `version_check` code (#942, the Lead's decision). The gate's sentence describes a refused start, and these describe a deployment that keeps running.
   - Studio still keys them by the served code, never by text, and shows the served `message` for a code it has no words for.

## Why

Every copy of a rule outside its owner is a second rule that can disagree with the first, and #947 shipped one such disagreement. The runner owns what its statuses are. The backend owns what they and the records mean for a request, because it admits the request. Serving the answers puts each rule in one place and makes the clients thinner.

Rejected:
- **Keeping the copies with drift tests in each client:** this catches drift only after it happens, in three languages, and still leaves Studio rebuilding the gate from the records.
- **Serving a vocabulary endpoint (all codes and words) for clients to look up:** words already travel with each answer, and a lookup table invites clients to rebuild logic on it again.
- **Serving all checks as a flat list of every failing code:** the checklist also shows the areas that pass, and one entry per area keeps Risk's three cases (missing, run before, withdrawn) as one line, as people read them.
- **Leaving the run-before-sign-off case to Studio (`signedOffSince`):** it is a fact about the run and the records, which the gate already reads.

## Consequences

- **Runtime area (#960):** the statuses module, used by the runner, and its coverage test.
- **Spec and backend area (#961):**
  - `deployments.py` imports the sets and drops its copies;
  - the five deployment fields;
  - `promotion_records.checks()`, with `refusal()` as its first failure;
  - `run_before_sign_off`;
  - the sentences and next steps, with their coverage test;
  - the gate's GraphQL field adds `checks`, and `api.graphql` is regenerated.
- **MCP area (#962):** the deployment and gate operations select the new fields.
- **UI area (#963):**
  - Studio reads the fields and deletes its status sets, its rule functions and its copies of the words;
  - the checklist renders `checks`, with no rules rebuilt from the records and no text matching;
  - the lapse words of rule 6 stay.
- **contracts.md:** the "GraphQL operations and SigmaRail MCP tools" row adds 0103.
- **Additions only (0066):** new fields, a list and a code. No existing field, code, status or meaning is removed or redefined. A client that ignores them keeps working.
  - `run_before_sign_off` does take one case from `risk_sign_off_missing`: a run made before its version's sign-off. The gate refuses that case exactly as before; only the code naming it changes.
  - A client that knows only the old code shows the served sentence for the new one.
  - Within this repository, only Studio's `signedOffSince` reads that case, and #963 replaces it.
