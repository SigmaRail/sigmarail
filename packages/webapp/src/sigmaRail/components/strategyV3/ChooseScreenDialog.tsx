import { useEffect, useState } from "react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@sb/webapp-core/components/ui/dialog";
import { TryAgainButton } from "../TryAgainButton";
import { useFocusReturn } from "./focusReturn";
import { Button } from "@sb/webapp-core/components/ui/button";
import type { V3Query } from "./v3Document";

/** One of the person's saved screens, as the dialog lists it. */
export type ScreenChoice = { id: string; name: string; query: V3Query };

/** What is known of the person's saved screens: still loading, failed, or the list (which may be empty). */
export type ScreenChoices =
  | { state: "loading" }
  | { state: "failed"; onRetry: () => void }
  | { state: "ready"; screens: ScreenChoice[] };

/**
 * "Choose a screen" (#431): the person's saved screens, one of which becomes the Universe of a
 * new draft. With none saved it says so and leads to the Screener; a list that didn't load says
 * so and can be asked for again. It never shows an empty list.
 */
export function ChooseScreenDialog({
  open,
  choices,
  onUse,
  onOpenScreener,
  onCancel,
}: {
  open: boolean;
  choices: ScreenChoices;
  onUse: (screen: ScreenChoice) => void;
  onOpenScreener: () => void;
  onCancel: () => void;
}) {
  const [chosen, setChosen] = useState<string | null>(null);
  useEffect(() => {
    if (open) setChosen(null);
  }, [open]);
  const screens = choices.state === "ready" ? choices.screens : [];
  const screen = screens.find((item) => item.id === chosen) ?? null;

  const focusReturn = useFocusReturn();

  return (
    <Dialog open={open} onOpenChange={(next) => !next && onCancel()}>
      <DialogContent size="sm" className="max-h-[85dvh] overflow-y-auto" {...focusReturn}>
        <DialogHeader>
          <DialogTitle>Choose a screen</DialogTitle>
          <DialogDescription className="sr-only">Choose a screen</DialogDescription>
        </DialogHeader>
        {choices.state === "loading" ? (
          <p role="status" className="text-[14px] text-ink-muted">
            Loading your screens.
          </p>
        ) : choices.state === "failed" ? (
          <p role="alert" className="text-[14px] text-danger">
            Your screens couldn't be loaded.
          </p>
        ) : screens.length === 0 ? (
          <p className="text-[14px] text-ink">You have no saved screens yet. Save one in the Screener, then start from it here.</p>
        ) : (
          <div role="radiogroup" aria-label="Choose a screen" className="space-y-1.5">
            {screens.map((item) => (
              <label
                key={item.id}
                className="flex min-h-11 cursor-pointer items-center gap-2.5 rounded-md border border-line px-3 py-2 text-[14px] text-ink has-[:checked]:border-accent has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-accent"
              >
                <input
                  type="radio"
                  name="screen"
                  className="h-4 w-4 shrink-0"
                  checked={chosen === item.id}
                  onChange={() => setChosen(item.id)}
                />
                <span className="min-w-0 [overflow-wrap:anywhere]">{item.name}</span>
              </label>
            ))}
          </div>
        )}
        <DialogFooter className="gap-2 pt-2">
          <Button type="button" variant="outline" className="min-h-11" onClick={onCancel}>
            Cancel
          </Button>
          {choices.state === "failed" ? (
            <TryAgainButton variant="default" size="default" className="min-h-11" onClick={choices.onRetry} />
          ) : choices.state === "ready" && screens.length === 0 ? (
            <Button type="button" className="min-h-11" onClick={onOpenScreener}>
              Open the Screener
            </Button>
          ) : choices.state === "ready" ? (
            <Button type="button" className="min-h-11" disabled={!screen} onClick={() => screen && onUse(screen)}>
              Use this screen
            </Button>
          ) : null}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
