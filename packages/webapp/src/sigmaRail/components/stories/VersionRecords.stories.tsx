import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import currentTenantContext from "@sb/webapp-tenants/providers/currentTenantProvider/currentTenantProvider.context";
import type { StrategyEvidence } from "../../api/evidence";
import "../../index.css";
import { VersionRecords } from "../VersionRecords";

/*
 * A strategy version's sign-offs, decisions and overrides (#934), with fixture records only. The
 * staging evidence store is append-only and a fake accept could let a real start pass, so the
 * filled list and the owner's override are shown here instead (Lead, #934). The override's
 * mutation isn't sent from here: "Yes, override it" fails with no workspace, and says so.
 */

const IR_ID = "strat-fixture";
const HASH = "24258416aa00bb11cc22dd33ee44ff55";

const RECORDS: StrategyEvidence = {
  versions: [{ content_hash: HASH, standing_sign_off_id: null, standing_decision: "reject", standing_decision_id: "d2", rejection_overridden: false }],
  sign_offs: [
    {
      sign_off_id: "s1", content_hash: HASH, withdrawn: true, label: "Risk desk",
      limits: { max_drawdown_pct: 20, max_position_pct: 10, risk_pct: 0.5 },
      rationale: "Limits fit a 25,000 dollar paper account at the open.", recorded_at: "2026-12-10T09:12:00Z",
      withdrawal: { withdrawal_id: "w1", reason: "The drawdown limit is too loose for the run's volatility.", label: "Risk desk", recorded_at: "2026-12-11T08:40:00Z" },
    },
  ],
  decisions: [
    {
      decision_id: "d2", content_hash: HASH, decision: "reject", label: "Validator", run_ids: ["79dbfb8b", "4e0c5bef"],
      reasons: ["Trading costs aren't stated in either run.", "Only 11 closed trades: too few to judge."],
      rationale: "Reproduced both runs; results match to the cent.", recorded_at: "2026-12-10T15:30:00Z", overrides: [],
    },
    {
      decision_id: "d1", content_hash: HASH, decision: "reject", label: "Validator", run_ids: ["4e0c5bef"],
      reasons: ["The run used a universe date before the data loaded."], recorded_at: "2026-12-09T10:00:00Z",
      overrides: [{ override_id: "o1", rejection_id: "d1", reason: "The data date was checked by hand; the run is valid.", recorded_at: "2026-12-09T12:05:00Z" }],
    },
  ],
  reviews: [
    { area: "risk", title: "Risk review", passed: false, code: "risk_sign_off_withdrawn", message: "The sign-off was withdrawn.",
      next: "Paper trading doesn't need one. A sign-off is recorded outside Studio, through an AI assistant connected to SigmaRail MCP.",
      actor: "risk_review", recorded: null },
    { area: "validator", title: "Validator review", passed: false, code: "validator_rejected", message: "The Validator review rejected this version.",
      next: "Change the strategy, run a new backtest and have the new version reviewed. Or, while this is still the strategy's saved version, the workspace's owner can override the rejection in the editor, under Sign-offs and decisions.",
      actor: "you", recorded: { at: "2026-12-10T15:30:00Z", by: "Validator" } },
  ],
};

const ACCEPTED: StrategyEvidence = {
  versions: [{ content_hash: HASH, standing_sign_off_id: "s0", standing_decision: "accept", standing_decision_id: "d3", rejection_overridden: false }],
  sign_offs: [{ sign_off_id: "s0", content_hash: HASH, withdrawn: false, label: "Risk desk", limits: { max_drawdown_pct: 15 }, rationale: "Limits fit the account.", recorded_at: "2026-12-11T08:00:00Z" }],
  decisions: [{ decision_id: "d3", content_hash: HASH, decision: "accept", reasons: [], label: "Validator", run_ids: ["4e0c5bef"], recorded_at: "2026-12-11T09:00:00Z", overrides: [] }],
  reviews: [
    { area: "risk", title: "Risk review", passed: true, code: null, message: "Signed off.", next: null, actor: null, recorded: { at: "2026-12-11T08:00:00Z", by: "Risk desk" } },
    { area: "validator", title: "Validator review", passed: true, code: null, message: "The Validator review accepted this version.", next: null,
      actor: null, recorded: { at: "2026-12-11T09:00:00Z", by: "Validator" } },
  ],
};

function Frame({ records, owner, children }: { records: StrategyEvidence; owner: boolean; children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  client.setQueryData(["strategy-evidence", IR_ID, HASH], records);
  const tenant = { data: { membership: { role: owner ? "OWNER" : "MEMBER", invitationAccepted: true } } } as never;
  return (
    <QueryClientProvider client={client}>
      <currentTenantContext.Provider value={tenant}>
        <div className="max-w-3xl bg-background p-4 text-ink">{children}</div>
      </currentTenantContext.Provider>
    </QueryClientProvider>
  );
}

export default { title: "SigmaRail/Version records (#934)" };

export const StandingRejectionOwner = () => (
  <Frame records={RECORDS} owner>
    <VersionRecords irId={IR_ID} contentHash={HASH} />
  </Frame>
);
StandingRejectionOwner.storyName = "Withdrawn sign-off and a standing rejection, owner (override offered)";

export const StandingRejectionMember = () => (
  <Frame records={RECORDS} owner={false}>
    <VersionRecords irId={IR_ID} contentHash={HASH} />
  </Frame>
);
StandingRejectionMember.storyName = "Withdrawn sign-off and a standing rejection, not the owner";

export const Accepted = () => (
  <Frame records={ACCEPTED} owner>
    <VersionRecords irId={IR_ID} contentHash={HASH} />
  </Frame>
);
Accepted.storyName = "Signed off and accepted (collapsed)";
