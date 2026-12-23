import { useEffect, useId, useState } from "react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@sb/webapp-core/components/ui/dialog";
import { useFocusReturn, type FocusHome } from "./focusReturn";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Input } from "@sb/webapp-core/components/ui/input";

/**
 * "Copy and edit" asks what the copy is called before anything is made (#671). The name starts as
 * "Copy of" the example's; an empty one is refused in words, beside the field.
 */
export function NameCopyDialog({
  exampleName,
  openedBy,
  onCreate,
  onCancel,
}: {
  /** The example being copied; null keeps the dialog closed. */
  exampleName: string | null;
  /** The button that asked, for when the question about the draft stood between it and this. */
  openedBy?: FocusHome;
  onCreate: (name: string) => void;
  onCancel: () => void;
}) {
  const inputId = useId();
  const errorId = useId();
  const [value, setValue] = useState("");
  const [refused, setRefused] = useState(false);
  useEffect(() => {
    if (exampleName === null) return;
    setValue(`Copy of ${exampleName}`);
    setRefused(false);
  }, [exampleName]);

  const focusReturn = useFocusReturn(openedBy);

  return (
    <Dialog open={exampleName !== null} onOpenChange={(open) => !open && onCancel()}>
      <DialogContent size="sm" className="max-h-[85dvh] overflow-y-auto" {...focusReturn}>
        <DialogHeader>
          <DialogTitle>Name your copy</DialogTitle>
          <DialogDescription className="sr-only">Name your copy</DialogDescription>
        </DialogHeader>
        <form
          noValidate
          className="space-y-1.5"
          onSubmit={(event) => {
            event.preventDefault();
            const name = value.trim();
            if (name) onCreate(name);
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
          <DialogFooter className="gap-2 pt-2">
            <Button type="button" variant="outline" className="min-h-11" onClick={onCancel}>
              Cancel
            </Button>
            <Button type="submit" className="min-h-11">
              Create copy
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
