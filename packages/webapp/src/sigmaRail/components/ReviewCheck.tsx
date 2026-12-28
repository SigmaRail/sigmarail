import { formatDate } from "../lib/format";
import { runTime } from "../lib/runListWords";
import { Learnable, topicHasText } from "../learn/Learnable";
import { useLearn } from "../learn/LearnProvider";
import type { PromotionCheck } from "../types";

/** The glossary entry that explains a check's title; an area with no entry has no link. */
const TITLE_TOPIC: Partial<Record<PromotionCheck["area"], string>> = { validator: "glossary:validator_review" };

/** The only code that means no review is on record; other codes also come with `recorded` null. */
const NO_REVIEW = "validator_accept_missing";

function CheckTitle({ check }: { check: PromotionCheck }) {
  const learn = useLearn();
  const topic = TITLE_TOPIC[check.area];
  if (!learn || !topic || !topicHasText(learn.topic(topic))) return <span className="font-medium">{check.title}</span>;
  return (
    <Learnable topic={topic}>
      <button
        type="button"
        className="rounded font-medium underline decoration-dotted underline-offset-2 hover:decoration-solid focus:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        onClick={(event) => learn.explain(topic, undefined, event.currentTarget)}
      >
        {check.title}
      </button>
    </Learnable>
  );
}

/**
 * One served check's words, on Deploy's checklist and in a version's records (#999, ADR 0103 rule 7):
 * its title, its line, its next step, and what is on record. Every sentence but the record line is
 * the server's. The page adds its own mark: a missing Risk review isn't a failure for paper (ADR 0149).
 */
export function ReviewCheck({ check }: { check: PromotionCheck }) {
  return (
    <div className="min-w-0 space-y-0.5">
      <p className="text-ink">
        <CheckTitle check={check} /> <span data-testid="check-line">{check.message}</span>
        {check.next ? <> <span data-testid="check-next" className="text-ink-muted">{check.next}</span></> : null}
      </p>
      {check.recorded ? (
        <p data-testid="check-record" className="text-ink-muted">
          Recorded {formatDate(runTime(check.recorded.at))} by {check.recorded.by}
        </p>
      ) : check.code === NO_REVIEW ? (
        <p data-testid="check-record" className="text-ink-muted">Nothing is recorded yet.</p>
      ) : null}
    </div>
  );
}
