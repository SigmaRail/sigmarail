import { type ReactNode, useRef, useState } from "react";

import { type FieldChange, FieldNotice } from "../ruleFieldPicker/FieldNotice";
import { RuleFieldPicker, type RuleFieldPickerProps } from "../ruleFieldPicker/RuleFieldPicker";
import type { FieldCatalog, PickableField } from "../ruleFieldPicker/fieldSearch";
import { READY } from "./ruleFieldPickerFixtures";

const BOX = "flex min-h-9 items-center rounded border border-line bg-surface px-2.5 text-sm max-lg:min-h-11";

/** One condition as a rule shows it: the field, the comparison and the value. */
export function Condition({ field, children }: { field: ReactNode; children?: ReactNode }) {
  return (
    <div className="max-w-3xl rounded-lg border border-line bg-surface p-3">
      <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-start gap-2 max-sm:grid-cols-1">
        {field}
        <div className={BOX}>is at least</div>
        <div className={BOX}>80</div>
      </div>
      {children}
    </div>
  );
}

interface ExampleProps extends Partial<
  Pick<RuleFieldPickerProps, "fit" | "firstTime" | "initialSearch" | "defaultOpen">
> {
  catalog?: FieldCatalog;
  chosen?: PickableField | null;
  change?: FieldChange | null;
  /** Check's problem for a field that is added, as the server would send it. */
  problemFor?: (field: PickableField) => string | undefined;
}

const none = () => undefined;

/** The picker in a condition that keeps its own state, standing in for the strategy. */
export function RuleFieldPickerExample({
  catalog: start = READY,
  chosen: first = null,
  change: firstChange = null,
  firstTime = false,
  problemFor,
  ...picker
}: ExampleProps) {
  const [catalog, setCatalog] = useState(start);
  const [chosen, setChosen] = useState(first);
  const [change, setChange] = useState(firstChange);
  const [hinted, setHinted] = useState(firstTime);
  const before = useRef({ catalog: start, chosen: first });
  const field = useRef<HTMLButtonElement>(null);

  const pick = (picked: PickableField, { adds }: { adds: boolean }) => {
    setChosen(picked);
    if (!adds || catalog.status !== "ready") {
      setChange(null);
      return;
    }
    before.current = { catalog, chosen };
    setCatalog({
      ...catalog,
      universe: [...catalog.universe, picked],
      add: catalog.add.filter(({ id }) => id !== picked.id),
    });
    setHinted(false);
    setChange({ kind: "added", title: picked.title, problem: problemFor?.(picked) });
  };

  const undo = () => {
    if (!change) return;
    setCatalog(before.current.catalog);
    setChosen(before.current.chosen);
    setChange({ kind: "removed", title: change.title });
    field.current?.focus();
  };

  return (
    <Condition
      field={
        <RuleFieldPicker
          {...picker}
          ref={field}
          label="First value"
          catalog={catalog}
          chosen={chosen}
          firstTime={hinted}
          onPick={pick}
          onRetry={() => setCatalog(READY)}
          onGoToUniverse={none}
        />
      }
    >
      <FieldNotice change={change} onUndo={undo} onGoToUniverse={none} />
    </Condition>
  );
}
