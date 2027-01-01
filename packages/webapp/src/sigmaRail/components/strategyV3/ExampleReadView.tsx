import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import type { StrategyExample } from "../../api/strategyExamples";
import type { V3ValidationResult } from "../../api/strategyV3";
import { Learnable } from "../../learn/Learnable";
import { TryAgainButton } from "../TryAgainButton";
import { focusHome } from "./focusReturn";
import { DescribedText, definitionsRead, type V3ExprDescriptions } from "./V3ExprView";
import { querySummary } from "./V3StrategyEditor";
import type { V3Document, V3SlotKey } from "./v3Document";

/** The Spec's sentences for the example: still loading, failed, or served. */
export type ExampleSentences =
  | { state: "loading" }
  | { state: "failed"; onRetry: () => void }
  | { state: "ready"; described: Pick<V3ValidationResult, "rules" | "expressions"> };

const SLOTS: Array<[V3SlotKey, string]> = [
  ["universe", "Universe"],
  ["alpha", "Alpha"],
  ["portfolio", "Portfolio"],
  ["risk", "Risk"],
  ["execution", "Execution"],
];
const ACTION = "h-auto min-h-11 whitespace-normal";

/** Whether every part of the query's one line (its filter, each order key, its limit) has a served sentence. */
function queryServed(query: NonNullable<V3Document["universe"]["query"]>, expressions: V3ExprDescriptions): boolean {
  const parts = [
    query.where ? "universe.query.where" : null,
    ...query.order_by.map((key, i) => (key.expr ? `universe.query.order_by[${i}].expr` : null)),
    query.limit ? "universe.query.limit" : null,
  ];
  return parts.every((path) => path === null || Boolean(expressions[path]));
}

/**
 * "Read it" (#671): one served example with its five slots in order and every rule as the Spec's
 * sentence. Nothing here can be edited; "Copy and edit" is the way to a strategy of one's own.
 */
export function ExampleReadView({
  example,
  sentences,
  onBack,
  onCopy,
}: {
  example: StrategyExample;
  sentences: ExampleSentences;
  onBack: () => void;
  onCopy: () => void;
}) {
  const doc = example.document;
  const rules = sentences.state === "ready" ? sentences.described.rules ?? {} : {};
  const expressions = sentences.state === "ready" ? sentences.described.expressions ?? {} : {};
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto bg-surface-raised" data-testid="example-read">
      <div className="mx-auto w-full max-w-4xl space-y-4 px-3 py-5 sm:px-6">
        <Button type="button" variant="ghost" className={`${ACTION} px-2`} onClick={onBack}>
          Back to all the ways to begin
        </Button>
        <header className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h1 {...focusHome("page")} tabIndex={-1} className="min-w-0 text-[20px] [overflow-wrap:anywhere] font-semibold text-heading">
              {example.name}
            </h1>
            <Learnable topic="glossary:working_example">
              <Button {...focusHome(`copy:${example.id}`)} type="button" className={ACTION} onClick={onCopy}>
                Copy and edit
              </Button>
            </Learnable>
          </div>
          <p className="text-[14px] text-ink-muted [overflow-wrap:anywhere]">{example.description}</p>
        </header>
        {sentences.state === "loading" ? (
          <Card role="status" className="px-4 py-3 text-[14px] text-ink-muted shadow-none">
            Loading the example's rules.
          </Card>
        ) : sentences.state === "failed" ? (
          <Card role="alert" className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 shadow-none">
            <span className="min-w-0 flex-1 basis-64 text-[14px] text-ink">The example's rules couldn't be loaded.</span>
            <TryAgainButton size="default" className={ACTION} onClick={sentences.onRetry} />
          </Card>
        ) : (
          <div className="space-y-3">
            {SLOTS.map(([slot, title]) => {
              const section = doc[slot] as { rules?: Array<{ id: string }> };
              const query = slot === "universe" ? doc.universe.query : null;
              const lines = (section.rules ?? []).map((rule) => ({ rule, text: rules[`${slot}.rule.${rule.id}`] }));
              return (
                <Learnable key={slot} topic={`slot:${slot}`}>
                  {/* A plain element, so a keyboard reaches the slot while Learn is on. */}
                  <div className="rounded-lg">
                    <Card className="isolate space-y-2 px-4 py-3 shadow-none" data-testid={`example-slot-${slot}`}>
                      <h2 className="text-[15px] font-semibold text-heading">{title}</h2>
                      {query && queryServed(query, expressions) ? (
                        <p className="text-[14px] text-ink [overflow-wrap:anywhere]" data-testid="example-query">
                          <DescribedText text={querySummary(query, expressions)} params={doc.params} defs={definitionsRead(query, expressions)} />
                        </p>
                      ) : query ? (
                        // A part that wasn't served is never filled with a word of ours, which would read as the example's.
                        <p className="text-[14px] text-ink-muted" data-testid="example-query-unserved">
                          The Universe query's sentence couldn't be loaded.
                        </p>
                      ) : null}
                      {lines.map(({ rule, text }) =>
                        text ? (
                          <p key={rule.id} className="text-[14px] text-ink [overflow-wrap:anywhere]" data-testid="example-rule">
                            <DescribedText text={text} params={doc.params} defs={definitionsRead(rule, expressions)} />
                          </p>
                        ) : (
                          // A sentence that wasn't served is said in the rule's place, never left out as if the rule weren't there.
                          <p key={rule.id} className="text-[14px] text-ink-muted" data-testid="example-rule-unserved">
                            This rule's sentence couldn't be loaded.
                          </p>
                        ),
                      )}
                      {!query && lines.length === 0 ? <p className="text-[14px] text-ink-muted">{`This example has no ${title} rules.`}</p> : null}
                    </Card>
                  </div>
                </Learnable>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
