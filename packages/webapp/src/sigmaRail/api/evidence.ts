/**
 * A strategy version's Risk sign-offs and Validator decisions (ADR 0036, 0037, #904), the same
 * GraphQL field the research desk records through the MCP. Studio only reads them.
 */
import { sigmarailGraphql } from "./paperDeployments";

export type EvidenceVersion = {
  content_hash: string;
  standing_sign_off_id: string | null;
  standing_decision: "accept" | "reject" | string | null;
  standing_decision_id: string | null;
  rejection_overridden: boolean;
};

export type EvidenceSignOff = { sign_off_id: string; content_hash: string; withdrawn: boolean };

export type EvidenceDecision = { decision_id: string; content_hash: string; decision: string; reasons: string[] };

export type StrategyEvidence = {
  versions: EvidenceVersion[];
  sign_offs: EvidenceSignOff[];
  decisions: EvidenceDecision[];
};

export const STRATEGY_EVIDENCE_QUERY = `query SigmaRailStrategyEvidence($tenantId: ID!, $irId: String!, $contentHash: String) {
  sigmarailStrategyEvidence(tenantId: $tenantId, irId: $irId, contentHash: $contentHash)
}`;

export async function fetchStrategyEvidence(irId: string, contentHash: string): Promise<StrategyEvidence> {
  const data = (await sigmarailGraphql(STRATEGY_EVIDENCE_QUERY, { irId, contentHash }, "sigmarailStrategyEvidence")) as
    | (Partial<StrategyEvidence> & { ok?: boolean; message?: string })
    | null;
  if (!data || data.ok === false) throw new Error(data?.message || "The strategy's sign-offs couldn't be read.");
  return { versions: data.versions ?? [], sign_offs: data.sign_offs ?? [], decisions: data.decisions ?? [] };
}
