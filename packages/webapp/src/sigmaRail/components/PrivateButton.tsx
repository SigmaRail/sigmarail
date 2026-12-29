import { Eye, EyeOff } from "lucide-react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { setPrivate, usePrivate } from "../lib/privacy";

/**
 * Private, in the bar every Studio page has (issue 1654): one setting, kept in this browser.
 * On a phone it is the icon alone; its accessible name is always the label.
 */
export function PrivateButton() {
  const hidden = usePrivate();
  const label = hidden ? "Private: on" : "Private: off";
  const hint = hidden
    ? "Your cash amounts and share counts are hidden on Dashboard and Deploy. Percentages and stock prices stay."
    : "Hide your cash amounts and share counts. Percentages and stock prices stay.";
  return (
    <>
      <Button
        type="button"
        variant={hidden ? "secondary" : "ghost"}
        size="sm"
        className="h-7 shrink-0 gap-1 px-2 text-[11px]"
        aria-pressed={hidden}
        aria-label={label}
        aria-describedby="private-hint"
        title={hint}
        onClick={() => setPrivate(!hidden)}
      >
        {hidden ? <EyeOff aria-hidden="true" className="h-4 w-4" /> : <Eye aria-hidden="true" className="h-4 w-4" />}
        <span className="hidden sm:inline">{label}</span>
      </Button>
      <span id="private-hint" className="sr-only">
        {hint}
      </span>
    </>
  );
}
