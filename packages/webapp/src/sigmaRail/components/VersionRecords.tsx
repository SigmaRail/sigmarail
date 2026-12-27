import { Button } from "@sb/webapp-core/components/ui/button";
import { Textarea } from "@sb/webapp-core/components/ui/textarea";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  fetchStrategyEvidence,
  overrideValidatorRejection,
  type EvidenceDecision,
  type EvidenceSignOff,
  type StrategyEvidence,
} from "../api/evidence";
import { runTimeLabel } from "../lib/runListWords";
import { versionName } from "../lib/versionWords";
import { useIsWorkspaceOwner } from "../lib/workspaceOwner";
import { TryAgainButton } from "./TryAgainButton";

const OVERRIDE_ASK =
  "Override the Validator's rejection of this version? A finished run of it with its trading costs stated can then start on paper, although the Validator rejected it. The override is recorded with your reason and stays on the record.";

type Entry =
  | { kind: "sign_off"; at: string; record: EvidenceSignOff }
  | { kind: "decision"; at: string; record: EvidenceDecision };

/** One version's records, newest first: Risk's sign-offs and the Validator's decisions (ADR 0036, 0037). */
export function versionEntries(evidence: StrategyEvidence, contentHash: string): Entry[] {
  const entries: Entry[] = [
    ...evidence.sign_offs.filter((s) => s.content_hash === contentHash).map((record) => ({ kind: "sign_off" as const, at: record.recorded_at ?? "", record })),
    ...evidence.decisions.filter((d) => d.content_hash === contentHash).map((record) => ({ kind: "decision" as const, at: record.recorded_at ?? "", record })),
  ];
  return entries.sort((a, b) => (Date.parse(b.at) || 0) - (Date.parse(a.at) || 0));
}

/** Where the version stands, in one line. */
export function standingWords(evidence: StrategyEvidence, contentHash: string): string {
  const version = evidence.versions.find((v) => v.content_hash === contentHash);
  const risk = version?.standing_sign_off_id
    ? "Risk has signed off"
    : evidence.sign_offs.some((s) => s.content_hash === contentHash)
      ? "Risk's sign-off was withdrawn"
      : "No Risk sign-off";
  const validator =
    version?.standing_decision === "accept"
      ? "the Validator accepted it"
      : version?.standing_decision === "reject"
        ? version.rejection_overridden
          ? "the Validator rejected it and the owner overrode that"
          : "the Validator rejected it"
        : "no Validator decision";
  return `${risk}; ${validator}.`;
}

function when(at: string | undefined): string {
  return runTimeLabel(at) ?? "time not recorded";
}

/** Who recorded it: the member (name, else email), with the label they gave, as the backend serves both. */
function by(record: { label?: string; recorded_by?: string | null }): string {
  const member = record.recorded_by?.trim();
  const label = record.label?.trim();
  if (member && label && label !== member) return `${member} (${label})`;
  return member || label || "not named";
}

function SignOffItem({ record }: { record: EvidenceSignOff }) {
  const limits = Object.entries(record.limits ?? {});
  return (
    <li data-testid="record-sign-off" className="space-y-0.5 border-b border-line py-2 last:border-b-0">
      <p className="text-ink">
        <span className="font-medium">Risk signed off</span>{" "}
        <span className="text-ink-muted">· {when(record.recorded_at)} · by {by(record)}</span>
        {record.withdrawn ? <span className="ml-1 font-medium text-warn">· withdrawn</span> : null}
      </p>
      {limits.length ? (
        <p className="text-ink-muted">Limits: {limits.map(([name, value]) => `${name} ${value}`).join(", ")}</p>
      ) : null}
      {record.rationale ? <p className="text-ink-muted">{record.rationale}</p> : null}
      {record.withdrawal ? (
        <p data-testid="record-withdrawal" className="text-ink">
          <span className="font-medium">Withdrawn</span>{" "}
          <span className="text-ink-muted">· {when(record.withdrawal.recorded_at)} · by {by(record.withdrawal)}:</span>{" "}
          {record.withdrawal.reason}
        </p>
      ) : null}
    </li>
  );
}

function DecisionItem({
  record,
  stands,
  irId,
  contentHash,
  onRecorded,
}: {
  record: EvidenceDecision;
  /** The rejection that stands on the version, with no override: the owner may override it. */
  stands: boolean;
  irId: string;
  contentHash: string;
  onRecorded: () => void;
}) {
  const rejected = record.decision === "reject";
  const runs = record.run_ids?.length ?? 0;
  return (
    <li data-testid="record-decision" className="space-y-0.5 border-b border-line py-2 last:border-b-0">
      <p className="text-ink">
        <span className="font-medium">{rejected ? "Validator rejected" : "Validator accepted"}</span>{" "}
        <span className="text-ink-muted">
          · {when(record.recorded_at)} · by {by(record)}
          {runs ? ` · ${runs} run${runs === 1 ? "" : "s"} examined` : ""}
        </span>
        {stands ? <span className="ml-1 font-medium text-danger">· stands</span> : null}
      </p>
      {record.reasons.length ? (
        <ul className="list-disc pl-5 text-ink">
          {record.reasons.map((reason, i) => (
            <li key={i}>{reason}</li>
          ))}
        </ul>
      ) : null}
      {record.rationale ? <p className="text-ink-muted">{record.rationale}</p> : null}
      {(record.overrides ?? []).map((override) => (
        <p key={override.override_id} data-testid="record-override" className="text-ink">
          <span className="font-medium">Owner overrode it</span>{" "}
          <span className="text-ink-muted">
            · {when(override.recorded_at)}
            {override.recorded_by ? ` · by ${override.recorded_by}` : ""}:
          </span>{" "}
          {override.reason}
        </p>
      ))}
      {stands ? <OverrideControl rejectionId={record.decision_id} irId={irId} onRecorded={onRecorded} /> : null}
    </li>
  );
}

/** The owner's override of one standing rejection: a written reason, then a confirm (ADR 0037 rule 4, #934). */
function OverrideControl({ rejectionId, irId, onRecorded }: { rejectionId: string; irId: string; onRecorded: () => void }) {
  const owner = useIsWorkspaceOwner();
  const queryClient = useQueryClient();
  const [step, setStep] = useState<"closed" | "writing" | "confirming">("closed");
  const [reason, setReason] = useState("");
  const mutation = useMutation({
    mutationFn: () => overrideValidatorRejection(rejectionId, reason.trim()),
    onSuccess: () => {
      setStep("closed");
      setReason("");
      onRecorded();
      void queryClient.invalidateQueries({ queryKey: ["strategy-evidence", irId] });
      void queryClient.invalidateQueries({ queryKey: ["promotion-gate"] });
    },
    onError: () => setStep("writing"),
  });

  if (!owner) {
    return <p data-testid="override-owner-only" className="text-ink-muted">This rejection blocks paper. Only the workspace's owner can override it.</p>;
  }
  if (step === "closed") {
    return (
      <Button type="button" variant="outline" size="sm" className="mt-1" onClick={() => setStep("writing")}>
        Override this rejection
      </Button>
    );
  }
  return (
    <div data-testid="override-form" className="mt-1 space-y-2 rounded border border-line bg-surface-sunk p-2.5">
      <label className="block text-ink" htmlFor={`override-${rejectionId}`}>
        Why you're overriding it. Your reason is recorded with the override.
      </label>
      <Textarea
        id={`override-${rejectionId}`}
        value={reason}
        maxLength={5000}
        disabled={step === "confirming"}
        onChange={(e) => setReason(e.target.value)}
        className="min-h-16 text-[12px]"
      />
      {mutation.isError ? (
        <p role="alert" className="text-danger">The override wasn't recorded: {(mutation.error as Error).message}</p>
      ) : null}
      {step === "confirming" ? (
        <div role="alertdialog" data-testid="override-confirm" className="space-y-2 rounded border border-danger/50 bg-danger/5 p-2.5">
          <p className="text-ink">{OVERRIDE_ASK}</p>
          <div className="flex flex-wrap gap-2">
            <Button type="button" size="sm" variant="destructive" disabled={mutation.isPending} onClick={() => mutation.mutate()}>
              {mutation.isPending ? "Recording…" : "Yes, override it"}
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setStep("writing")}>
              Go back
            </Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button type="button" size="sm" disabled={!reason.trim()} onClick={() => setStep("confirming")}>
            Override
          </Button>
          <Button type="button" size="sm" variant="ghost" onClick={() => { setStep("closed"); setReason(""); }}>
            Cancel
          </Button>
        </div>
      )}
    </div>
  );
}

/**
 * A strategy version's Risk sign-offs, Validator decisions and owner overrides, with when and by
 * whom each was recorded (#934). Collapsed to one line; a standing rejection opens it.
 */
/**
 * When a version was first saved. The evidence lists only versions with a sign-off or decision, so a
 * version with none is dated by the strategy's current version when it is that one (#1035).
 */
function savedAt(evidence: StrategyEvidence | undefined, contentHash: string): string | null {
  if (!evidence) return null;
  const listed = evidence.versions.find((v) => v.content_hash === contentHash)?.saved_at;
  if (listed) return listed;
  return evidence.current_content_hash === contentHash ? evidence.current_saved_at ?? null : null;
}

export function VersionRecords({ irId, contentHash }: { irId: string; contentHash: string }) {
  const query = useQuery({
    queryKey: ["strategy-evidence", irId, contentHash],
    queryFn: () => fetchStrategyEvidence(irId, contentHash),
    staleTime: 60_000,
  });
  const [open, setOpen] = useState<boolean | null>(null);
  // After an override the rejection no longer stands: keep the list open on the owner's entry (#934 review).
  const [recorded, setRecorded] = useState(false);
  const evidence = query.data;
  const version = evidence?.versions.find((v) => v.content_hash === contentHash);
  const standingRejection = version?.standing_decision === "reject" && !version.rejection_overridden ? version.standing_decision_id : null;
  const entries = evidence ? versionEntries(evidence, contentHash) : [];
  const expanded = open ?? Boolean(standingRejection);

  return (
    <section data-testid="version-records" aria-label="Sign-offs and decisions" className="rounded border border-line bg-surface px-3 py-2 text-[12px]">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-ink">
          <span className="font-medium">Sign-offs and decisions</span>{" "}
          <span className="text-ink-muted" title={`Version id: ${contentHash}`}>
            on {versionName(savedAt(evidence, contentHash), contentHash) ?? "this version"}:{" "}
          </span>
          <span data-testid="version-standing">
            {query.isLoading ? "Checking…" : query.isError ? "Couldn't read them just now." : evidence ? standingWords(evidence, contentHash) : null}
          </span>
        </p>
        {query.isError ? (
          <TryAgainButton variant="ghost" onClick={() => void query.refetch()} retrying={query.isFetching} />
        ) : entries.length ? (
          <Button type="button" variant="ghost" size="sm" aria-expanded={expanded} onClick={() => setOpen(!expanded)}>
            {expanded ? "Hide records" : `Show records (${entries.length})`}
          </Button>
        ) : null}
      </div>
      {recorded ? (
        <p role="status" data-testid="override-recorded" className="mt-1 text-accent">
          Override recorded. The Validator's rejection no longer stops this version from starting on paper.
        </p>
      ) : null}
      {expanded && entries.length && !version?.standing_sign_off_id ? (
        <p data-testid="paper-without-sign-off" className="mt-1 text-ink-muted">Paper trading doesn't need Risk's sign-off.</p>
      ) : null}
      {expanded && entries.length ? (
        <ul data-testid="version-record-list" className="mt-1">
          {entries.map((entry) =>
            entry.kind === "sign_off" ? (
              <SignOffItem key={`s-${entry.record.sign_off_id}`} record={entry.record} />
            ) : (
              <DecisionItem
                key={`d-${entry.record.decision_id}`}
                record={entry.record}
                stands={entry.record.decision_id === standingRejection}
                irId={irId}
                contentHash={contentHash}
                onRecorded={() => {
                  setOpen(true);
                  setRecorded(true);
                }}
              />
            ),
          )}
        </ul>
      ) : null}
    </section>
  );
}
