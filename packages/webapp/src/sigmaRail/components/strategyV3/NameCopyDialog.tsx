import { useEffect, useId, useRef, useState } from "react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@sb/webapp-core/components/ui/dialog";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Input } from "@sb/webapp-core/components/ui/input";
import { ApiError } from "../../api/httpErrors";
import { errorText } from "../RequestState";
import { focusIsLost, useFocusReturn, type FocusHome } from "./focusReturn";

const NO_ANSWER = "The server did not answer.";

/** The server's own sentence, or that there was none. */
const whyItFailed = (error: unknown) =>
  error instanceof ApiError && error.status === 0 ? NO_ANSWER : errorText(error, NO_ANSWER);

/**
 * "Copy and edit" asks what the copy is called before anything is made (#671). The name starts as
 * "Copy of" the original's, or empty when that has none; an empty one is refused in words, beside the field. When the copy is
 * saved at once (from the library, #1402), the dialog waits for the save and says if it failed.
 */
export function NameCopyDialog({
  sourceName,
  note,
  openedBy,
  onCreate,
  onCancel,
}: {
  /** The name of the strategy being copied, "" when it has none; null keeps the dialog closed. */
  sourceName: string | null;
  /** What becomes of the copy, under the title. */
  note?: string;
  /** The button that asked, for when the question about the draft stood between it and this. */
  openedBy?: FocusHome;
  /** Return a promise to keep the dialog open, busy, until it settles. The caller closes it. */
  onCreate: (name: string) => void | Promise<void>;
  onCancel: () => void;
}) {
  const inputId = useId();
  const errorId = useId();
  const [value, setValue] = useState("");
  const [refused, setRefused] = useState(false);
  const [creating, setCreating] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  useEffect(() => {
    if (sourceName === null) return;
    setValue(sourceName ? `Copy of ${sourceName}` : "");
    setRefused(false);
    setCreating(false);
    setFailure(null);
  }, [sourceName]);
  const createRef = useRef<HTMLButtonElement>(null);
  // Disabling the pressed button dropped focus; it comes back with the button.
  useEffect(() => {
    if (failure && focusIsLost()) createRef.current?.focus();
  }, [failure]);

  const focusReturn = useFocusReturn(openedBy);

  const create = async (name: string) => {
    const made = onCreate(name);
    if (!made) return;
    setCreating(true);
    setFailure(null);
    try {
      await made;
    } catch (error) {
      setFailure(whyItFailed(error));
    } finally {
      setCreating(false);
    }
  };

  return (
    <Dialog open={sourceName !== null} onOpenChange={(open) => !open && !creating && onCancel()}>
      <DialogContent size="sm" className="max-h-[85dvh] overflow-y-auto" {...focusReturn}>
        <DialogHeader>
          <DialogTitle>Name your copy</DialogTitle>
          <DialogDescription className={note ? undefined : "sr-only"}>{note ?? "Name your copy"}</DialogDescription>
        </DialogHeader>
        <form
          noValidate
          className="space-y-1.5"
          onSubmit={(event) => {
            event.preventDefault();
            const name = value.trim();
            if (creating) return;
            if (name) void create(name);
            else setRefused(true);
          }}
        >
          <label htmlFor={inputId} className="text-sm font-medium text-ink">
            Strategy name
          </label>
          <Input
            id={inputId}
            type="text"
            className="h-11"
            value={value}
            readOnly={creating}
            aria-invalid={refused || undefined}
            aria-describedby={refused ? errorId : undefined}
            onChange={(event) => {
              setValue(event.target.value);
              if (event.target.value.trim()) setRefused(false);
            }}
          />
          {refused ? (
            <p id={errorId} role="alert" className="text-[13px] text-danger">
              Enter a name for the copy.
            </p>
          ) : null}
          {failure ? (
            <p role="alert" className="text-[13px] text-danger [overflow-wrap:anywhere]">
              Copying didn&apos;t finish. {failure}
            </p>
          ) : null}
          <DialogFooter className="gap-2 pt-2">
            <Button type="button" variant="outline" className="min-h-11" disabled={creating} onClick={onCancel}>
              Cancel
            </Button>
            <Button ref={createRef} type="submit" className="min-h-11" disabled={creating}>
              {creating ? "Creating copy…" : "Create copy"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
