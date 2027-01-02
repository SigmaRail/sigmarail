import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import type { StrategyExample } from "../../api/strategyExamples";
import { Learnable } from "../../learn/Learnable";
import { TryAgainButton } from "../TryAgainButton";
import { EXAMPLE_FACTS, inStudioOrder } from "./exampleCards";
import { focusHome } from "./focusReturn";

/** What is known of the served examples: still loading, failed, or the list. */
export type ExamplesState =
  | { state: "loading" }
  | { state: "failed"; onRetry: () => void }
  | { state: "ready"; examples: StrategyExample[] };

export type HowToBeginProps = {
  examples: ExamplesState;
  /** The never-saved draft waiting in this browser: its name and when it last changed, already written out. */
  draft: { name: string; lastChanged: string } | null;
  onContinue: () => void;
  onOpenSaved: () => void;
  onRead: (example: StrategyExample) => void;
  onCopy: (example: StrategyExample) => void;
  onChooseScreen: () => void;
  onStartBlank: () => void;
};

// Every button is a 44px target, and a long label wraps instead of widening its card.
const ACTION = "h-auto min-h-11 whitespace-normal";
const SECTION_TITLE = "text-[16px] font-semibold text-heading";
const BODY = "text-[14px] text-ink-muted [overflow-wrap:anywhere]";

/**
 * "How do you want to begin?" (#431, #671): a draft that waits, then the served examples, then a
 * saved screen, then blank. Nothing is created here; each way in says what it starts with.
 */
export function HowToBegin({ examples, draft, onContinue, onOpenSaved, onRead, onCopy, onChooseScreen, onStartBlank }: HowToBeginProps) {
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto bg-surface-raised" data-testid="how-to-begin">
      <div className="mx-auto w-full max-w-7xl space-y-5 px-3 py-5 sm:px-6">
        <header className="space-y-1">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h1 {...focusHome("page")} tabIndex={-1} className="min-w-0 text-[20px] font-semibold text-heading">
              How do you want to begin?
            </h1>
            <Button type="button" variant="outline" className={ACTION} onClick={onOpenSaved}>
              Open a saved strategy
            </Button>
          </div>
          <p className={BODY}>You can change everything later.</p>
        </header>

        {draft ? (
          <Card className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 shadow-none" data-testid="begin-draft">
            <div className="min-w-0 flex-1 basis-64 space-y-1">
              <h2 className={SECTION_TITLE}>Continue your unsaved strategy</h2>
              <p className={BODY}>{`“${draft.name}” was last changed at ${draft.lastChanged} and hasn't been saved.`}</p>
            </div>
            <Learnable topic="glossary:unsaved_draft">
              <Button type="button" className={ACTION} onClick={onContinue}>
                Continue
              </Button>
            </Learnable>
          </Card>
        ) : null}

        <section className="space-y-3" aria-labelledby="begin-examples">
          <div className="space-y-1">
            <h2 id="begin-examples" className={SECTION_TITLE}>
              Start from a working example
            </h2>
            <p className={BODY}>
              Each one is complete and can be backtested as it is. They show how a strategy is written, not that it makes money.
            </p>
          </div>
          {examples.state === "loading" ? (
            <Card role="status" className="px-4 py-3 text-[14px] text-ink-muted shadow-none">
              Loading the examples.
            </Card>
          ) : examples.state === "failed" ? (
            <Card role="alert" className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 shadow-none">
              <span className="min-w-0 flex-1 basis-64 text-[14px] text-ink">
                The examples couldn't be loaded. You can still start from a screen or blank.
              </span>
              <TryAgainButton size="default" className={ACTION} onClick={examples.onRetry} />
            </Card>
          ) : (
            <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {inStudioOrder(examples.examples).map((example) => {
                const facts = EXAMPLE_FACTS[example.id];
                return (
                  <li key={example.id} className="min-w-0">
                    <Card className="flex h-full flex-col gap-3 px-4 py-3 shadow-none" data-testid={`example-${example.id}`}>
                      <h3 className="text-[15px] [overflow-wrap:anywhere] font-semibold text-heading">{example.name}</h3>
                      <p className={BODY}>{example.description}</p>
                      {facts ? (
                        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-[13px]">
                          <dt className="text-ink-muted">Buys first</dt>
                          <dd className="text-ink [overflow-wrap:anywhere]">{facts.buysFirst}</dd>
                          <dt className="text-ink-muted">Sells when</dt>
                          <dd className="text-ink [overflow-wrap:anywhere]">{facts.sellsWhen}</dd>
                          <dt className="text-ink-muted">Trades</dt>
                          <dd className="text-ink [overflow-wrap:anywhere]">{facts.trades}</dd>
                        </dl>
                      ) : null}
                      <div className="mt-auto flex flex-wrap gap-2 pt-1">
                        <Learnable topic="glossary:reading_a_strategy">
                          <Button
                            {...focusHome(`read:${example.id}`)}
                            type="button"
                            variant="outline"
                            className={ACTION}
                            aria-label={`Read it: ${example.name}`}
                            onClick={() => onRead(example)}
                          >
                            Read it
                          </Button>
                        </Learnable>
                        <Learnable topic="glossary:working_example">
                          <Button
                            {...focusHome(`copy:${example.id}`)}
                            type="button"
                            variant="outline"
                            className={ACTION}
                            aria-label={`Copy and edit: ${example.name}`}
                            onClick={() => onCopy(example)}
                          >
                            Copy and edit
                          </Button>
                        </Learnable>
                      </div>
                    </Card>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <div className="grid gap-3 md:grid-cols-2">
          <Card className="flex flex-col gap-3 px-4 py-3 shadow-none" data-testid="begin-screen">
            <h2 className={SECTION_TITLE}>Start from one of your screens</h2>
            <p className={BODY}>
              The screen becomes the strategy's Universe, with a starting rule that sells and a starting order to buy in. You choose when to buy and how much.
            </p>
            <div className="mt-auto">
              <Learnable topic="glossary:beginning_from_screen">
                <Button {...focusHome("choose-screen")} type="button" variant="outline" className={ACTION} onClick={onChooseScreen}>
                  Choose a screen
                </Button>
              </Learnable>
            </div>
          </Card>
          <Card className="flex flex-col gap-3 px-4 py-3 shadow-none" data-testid="begin-blank">
            <h2 className={SECTION_TITLE}>Start blank</h2>
            <p className={BODY}>No slot has a rule yet, so you write every one, including one that sells.</p>
            <div className="mt-auto">
              <Learnable topic="glossary:beginning">
                <Button type="button" variant="outline" className={ACTION} onClick={onStartBlank}>
                  Start blank
                </Button>
              </Learnable>
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
