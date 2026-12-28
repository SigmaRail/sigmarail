/**
 * A strategy version's Risk sign-offs and Validator decisions (ADR 0036, 0037, #904), the same
 * GraphQL field the research desk records through the MCP. Studio only reads them.
 */
import type { PromotionCheck } from "../types";
import { sigmarailGraphql } from "./paperDeployments";

export type EvidenceVersion = {
  content_hash: string;
  /** When this version was first saved, UTC ISO 8601; null when no save is on record (ADR 0026 rule 7). */
  saved_at?: string | null;
  standing_sign_off_id: string | null;
  standing_decision: "accept" | "reject" | string | null;
  standing_decision_id: string | null;
  rejection_overridden: boolean;
};

export type EvidenceWithdrawal = { withdrawal_id: string; reason: string; label: string; recorded_by?: string | null; recorded_at: string };

export type EvidenceSignOff = {
  sign_off_id: string;
  content_hash: string;
  withdrawn: boolean;
  /** The recorder's own label (ADR 0036 rule 1), and the member's name or email. */
  label?: string;
  recorded_by?: string | null;
  limits?: Record<string, number>;
  rationale?: string;
  recorded_at?: string;
  withdrawal?: EvidenceWithdrawal | null;
};

export type EvidenceOverride = { override_id: string; rejection_id: string; reason: string; recorded_by?: string | null; recorded_at: string };

export type EvidenceDecision = {
  decision_id: string;
  content_hash: string;
  decision: string;
  reasons: string[];
  label?: string;
  recorded_by?: string | null;
  rationale?: string;
  run_ids?: string[];
  recorded_at?: string;
  overrides?: EvidenceOverride[];
};

export type StrategyEvidence = {
  versions: EvidenceVersion[];
  /** The strategy's current version, and when it was first saved (ADR 0026 rule 7). */
  current_content_hash?: string | null;
  current_saved_at?: string | null;
  sign_offs: EvidenceSignOff[];
  decisions: EvidenceDecision[];
  /** The version's Risk review and Validator review, in the served words; empty when it isn't a saved version (ADR 0103 rule 7). */
  reviews: PromotionCheck[];
};

export const STRATEGY_EVIDENCE_QUERY = `query SigmaRailStrategyEvidence($tenantId: ID!, $irId: String!, $contentHash: String) {
  sigmarailStrategyEvidence(tenantId: $tenantId, irId: $irId, contentHash: $contentHash)
}`;

export async function fetchStrategyEvidence(irId: string, contentHash: string): Promise<StrategyEvidence> {
  const data = (await sigmarailGraphql(STRATEGY_EVIDENCE_QUERY, { irId, contentHash }, "sigmarailStrategyEvidence")) as
    | (Partial<StrategyEvidence> & { ok?: boolean; message?: string })
    | null;
  if (!data || data.ok === false) throw new Error(data?.message || "The strategy's sign-offs couldn't be read.");
  return {
    versions: data.versions ?? [],
    current_content_hash: data.current_content_hash ?? null,
    current_saved_at: data.current_saved_at ?? null,
    sign_offs: data.sign_offs ?? [],
    decisions: data.decisions ?? [],
    reviews: data.reviews ?? [],
  };
}

export const OVERRIDE_REJECTION_MUTATION = `mutation SigmaRailOverrideValidatorRejection($tenantId: ID!, $rejectionId: String!, $reason: String!) {
  sigmarailOverrideValidatorRejection(tenantId: $tenantId, rejectionId: $rejectionId, reason: $reason)
}`;

/**
 * The owner overrides one Validator rejection, with a reason (ADR 0037 rule 4). A Studio action
 * only: no MCP operation calls it. A refusal (owner_only, not_found, …) is thrown with its message.
 */
export async function overrideValidatorRejection(rejectionId: string, reason: string): Promise<EvidenceOverride> {
  const data = (await sigmarailGraphql(OVERRIDE_REJECTION_MUTATION, { rejectionId, reason }, "sigmarailOverrideValidatorRejection")) as
    | { ok?: boolean; message?: string; override?: EvidenceOverride }
    | null;
  if (!data || data.ok === false || !data.override) throw new Error(data?.message || "The override wasn't recorded.");
  return data.override;
}
