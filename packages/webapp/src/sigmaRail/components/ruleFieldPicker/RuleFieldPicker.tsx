import { Dialog, DialogContent, DialogTitle } from "@sb/webapp-core/components/ui/dialog";
import { Popover, PopoverContent, PopoverTrigger } from "@sb/webapp-core/components/ui/popover";
import { cn } from "@sb/webapp-core/lib/utils";
import { ChevronDown } from "lucide-react";
import { type KeyboardEvent, type Ref, useEffect, useLayoutEffect, useRef, useState } from "react";

import { FieldList, type FieldListProps } from "./FieldList";
import { type ListPlace, placeList } from "./placeList";

export interface RuleFieldPickerProps extends Pick<
  FieldListProps,
  "catalog" | "fit" | "firstTime" | "onPick" | "onRetry" | "onGoToUniverse"
> {
  /** What the field is for, such as "First value"; read out before the chosen field. */
  label: string;
  /** The field the rule reads now, with the title to show while the list isn't loaded. */
  chosen: { id: string; title: string } | null;
  /** What the search holds each time the list opens. */
  initialSearch?: string;
  defaultOpen?: boolean;
  /** The closed field, so that Undo can give the focus back to it. */
  ref?: Ref<HTMLButtonElement>;
}

/** The field a rule reads, chosen from one searchable list. Holds no strategy state of its own. */
export function RuleFieldPicker({
  label,
  chosen,
  initialSearch = "",
  defaultOpen = false,
  ref,
  onPick,
  onGoToUniverse,
  ...list
}: RuleFieldPickerProps) {
  const [open, setOpen] = useState(defaultOpen);
  const [search, setSearch] = useState(initialSearch);
  const [place, setPlace] = useState<ListPlace | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const openNow = useRef(open);
  const goingElsewhere = useRef(false);

  useLayoutEffect(() => {
    if (!open || !box.current) return;
    const field = box.current;
    const update = () =>
      setPlace(placeList(field.getBoundingClientRect(), { width: window.innerWidth, height: window.innerHeight }));
    update();
    window.addEventListener("resize", update);
    return () => window.removeEventListener("resize", update);
  }, [open]);

  useEffect(() => {
    openNow.current = open;
    if (open) goingElsewhere.current = false;
  }, [open]);

  const change = (next: boolean) => {
    if (next) setSearch(initialSearch);
    setOpen(next);
  };
  const close = () => change(false);
  const text = chosen?.title ?? "Choose a field…";
  const panel = (className: string) => (
    <FieldList
      {...list}
      search={search}
      onSearch={setSearch}
      chosenId={chosen?.id}
      className={className}
      onLeave={close}
      onPick={(field, how) => {
        close();
        onPick(field, how);
      }}
      onGoToUniverse={() => {
        goingElsewhere.current = true;
        close();
        onGoToUniverse();
      }}
    />
  );
  // Closing gives the focus back to the field, except when the person went to Universe or the open
  // list only moved between its place beside the field and the sheet.
  const givesFocusBack = () => !openNow.current && !goingElsewhere.current;

  return (
    <div ref={box} className="min-w-0">
      <Popover open={open && place?.kind === "beside"} onOpenChange={change}>
        <PopoverTrigger
          ref={ref}
          aria-label={`${label}: ${text}`}
          aria-expanded={open}
          onKeyDown={(event: KeyboardEvent) => {
            if (event.key !== "ArrowDown") return;
            event.preventDefault();
            change(true);
          }}
          className={cn(
            "flex min-h-9 w-full items-center gap-2 rounded border border-line bg-surface px-2.5 py-1.5 text-left text-sm focus:outline-none focus-visible:ring-1 focus-visible:ring-accent max-lg:min-h-11",
            chosen ? "text-ink" : "text-ink-muted"
          )}
        >
          <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{text}</span>
          <ChevronDown aria-hidden="true" className="h-4 w-4 shrink-0 text-ink-muted" />
        </PopoverTrigger>
        {place?.kind === "beside" ? (
          <PopoverContent
            align="start"
            side={place.side}
            collisionPadding={8}
            aria-label="Find a field"
            onCloseAutoFocus={(event) => {
              if (!givesFocusBack()) event.preventDefault();
            }}
            style={{ width: place.width, height: place.height }}
            className="flex overflow-hidden border-line p-0"
          >
            {panel("flex-1")}
          </PopoverContent>
        ) : null}
      </Popover>
      {place?.kind === "sheet" ? (
        <Dialog open={open} onOpenChange={change}>
          <DialogContent
            aria-describedby={undefined}
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              if (givesFocusBack()) box.current?.querySelector("button")?.focus();
            }}
            style={{ height: place.height }}
            className="bottom-0 left-0 top-auto flex w-full max-w-none translate-x-0 translate-y-0 flex-col gap-0 overflow-hidden rounded-t-2xl border-line p-0 data-[state=closed]:animate-none data-[state=open]:animate-none [&>button]:right-1 [&>button]:top-2.5 [&>button]:grid [&>button]:h-11 [&>button]:w-11 [&>button]:place-items-center [&>button]:!bg-transparent [&>button]:!text-ink"
          >
            <DialogTitle className="sr-only">Find a field</DialogTitle>
            {panel("flex-1")}
          </DialogContent>
        </Dialog>
      ) : null}
    </div>
  );
}
