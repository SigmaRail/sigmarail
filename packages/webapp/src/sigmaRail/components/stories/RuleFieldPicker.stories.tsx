import { type ReactNode, useState } from "react";

import "../../index.css";
import { FieldList, type FieldListProps } from "../ruleFieldPicker/FieldList";
import { FieldProblem } from "../ruleFieldPicker/FieldNotice";
import type { FieldChange } from "../ruleFieldPicker/FieldNotice";
import { RuleFieldPickerExample } from "./RuleFieldPickerExample";
import {
  ADD,
  CLOSE_TAKEN,
  COMPUTED,
  FULL,
  LONG_MEANING,
  LONG_TITLE,
  LOOK_BACK_PROBLEM,
  NO_SCREEN,
  READY,
  ROE,
  RS_RATING,
  SHORT,
  SMA50,
  WITH_COMPUTED,
  WITH_LONG_MEANING,
} from "./ruleFieldPickerFixtures";

/*
 * The field a rule reads, chosen from one searchable list that can also add a stored field to the
 * Universe. One story per state; AllStates puts the lists side by side without opening them.
 * The fields and the strategy are made up. PhoneSheet needs a window under 640 px wide,
 * and so does LongMeaningPhone.
 */

type Example = Parameters<typeof RuleFieldPickerExample>[0];

function Page({ children, low = false }: { children: ReactNode; low?: boolean }) {
  return (
    <div className={`flex min-h-screen flex-col bg-surface-sunk p-4 text-ink ${low ? "justify-end" : ""}`}>
      {children}
    </div>
  );
}

const example = (props: Example, low = false) => (
  <Page low={low}>
    <RuleFieldPickerExample {...props} />
  </Page>
);
const open = (props: Example, low = false) => example({ fit: "number", defaultOpen: true, ...props }, low);

const ADDED: FieldChange = { kind: "added", title: SMA50.title };
const UNDONE: FieldChange = { kind: "removed", title: SMA50.title };
const ADDED_WITH_PROBLEM: FieldChange = { kind: "added", title: ROE.title, problem: LOOK_BACK_PROBLEM };
const WITH_SMA50 = { ...READY, universe: [...READY.universe, SMA50], add: ADD.filter((field) => field !== SMA50) };
const WITH_ROE = { ...READY, universe: [...READY.universe, ROE], add: ADD.filter((field) => field !== ROE) };

export const ClosedEmpty = () => example({});
export const ClosedChosen = () => example({ chosen: RS_RATING });
export const ClosedLongTitle = () => example({ chosen: LONG_TITLE });

export const OpenFirstTime = () => open({ catalog: SHORT, firstTime: true, chosen: RS_RATING });
export const OpenAfterFirstTime = () => open({ chosen: RS_RATING });
export const ComputedColumn = () => open({ catalog: WITH_COMPUTED, chosen: COMPUTED });
export const NotComputedYet = () => open({ initialSearch: "dividend rating" });
export const WrongType = () => open({ initialSearch: "moving average" });
export const OpenAbove = () => open({ chosen: RS_RATING }, true);
export const PhoneSheet = () => open({ chosen: RS_RATING });
PhoneSheet.parameters = {
  viewport: { options: { phone: { name: "Phone, 390 px", styles: { width: "390px", height: "844px" } } } },
};
PhoneSheet.globals = { viewport: { value: "phone" } };

/** The "?" pressed: its sentence comes into view under the group's title. */
export const HintOpened = () => open({ chosen: RS_RATING });
HintOpened.play = () =>
  document.querySelector<HTMLButtonElement>('button[aria-label="What adding a field does"]')?.click();

export const LongMeaning = () => open({ catalog: WITH_LONG_MEANING, chosen: LONG_MEANING });
export const LongMeaningPhone = () => <LongMeaning />;
LongMeaningPhone.parameters = PhoneSheet.parameters;
LongMeaningPhone.globals = PhoneSheet.globals;

export const SearchTitle = () => open({ initialSearch: "50 day average" });
export const SearchExactName = () => open({ initialSearch: "sma50d" });
export const SearchMeaning = () => open({ initialSearch: "shareholders" });
export const SameTitle = () => open({ initialSearch: "close distance" });
export const NoMatch = () => open({ initialSearch: "zebra" });

export const Loading = () => open({ catalog: { status: "loading" } });
export const LoadFailed = () => open({ catalog: { status: "failed" } });
export const NameTaken = () => open({ catalog: CLOSE_TAKEN, initialSearch: "close" });
export const UniverseFull = () => open({ catalog: FULL, initialSearch: "average" });
export const NoScreen = () => open({ catalog: NO_SCREEN });

export const Added = () => example({ catalog: WITH_SMA50, chosen: SMA50, change: ADDED });
export const Undone = () => example({ change: UNDONE });
export const AddedWithLookBackProblem = () => example({ catalog: WITH_ROE, chosen: ROE, change: ADDED_WITH_PROBLEM });

function ReturnedFields() {
  return (
    <div className="max-w-3xl rounded-lg border border-line bg-surface p-3">
      <h3 className="mb-2 text-sm font-bold">Returned fields</h3>
      <ul className="divide-y divide-line text-sm">
        <li className="py-2">{RS_RATING.title}</li>
        <li className="space-y-1 py-2">
          <div>{ROE.title}</div>
          <FieldProblem text={LOOK_BACK_PROBLEM} />
        </li>
      </ul>
    </div>
  );
}

export const LookBackProblemInUniverse = () => (
  <Page>
    <ReturnedFields />
  </Page>
);

export const KeyboardPickAndUndo = () =>
  example({
    fit: "number",
    firstTime: true,
    chosen: RS_RATING,
    problemFor: (field) => (field.id === ROE.id ? LOOK_BACK_PROBLEM : undefined),
  });

const none = () => undefined;
const LISTS: [string, Partial<FieldListProps>][] = [
  ["Open, first time", { catalog: SHORT, firstTime: true, chosenId: RS_RATING.id }],
  ["Open, after the first time", { chosenId: RS_RATING.id }],
  ["Computed and renamed columns", { catalog: WITH_COMPUTED, chosenId: COMPUTED.id }],
  ["Not computed yet", { search: "dividend rating" }],
  ["Wrong kind of value", { search: "moving average" }],
  ["Search: title", { search: "50 day average" }],
  ["Search: exact name", { search: "sma50d" }],
  ["Search: meaning", { search: "shareholders" }],
  ["Same title", { search: "close distance" }],
  ["No match", { search: "zebra" }],
  ["Loading", { catalog: { status: "loading" } }],
  ["Load failed", { catalog: { status: "failed" } }],
  ["Name taken", { catalog: CLOSE_TAKEN, search: "close" }],
  ["Long meaning", { catalog: WITH_LONG_MEANING, chosenId: LONG_MEANING.id }],
  ["Universe full", { catalog: FULL, search: "average" }],
  ["No screen", { catalog: NO_SCREEN }],
];

function List(props: Partial<FieldListProps>) {
  const [search, setSearch] = useState(props.search ?? "");
  return (
    <FieldList
      catalog={READY}
      fit="number"
      onPick={none}
      onRetry={none}
      onGoToUniverse={none}
      onLeave={none}
      {...props}
      search={search}
      onSearch={setSearch}
      className="h-[480px] max-w-[440px] rounded-md border border-line shadow-md"
    />
  );
}

function State({ name, children }: { name: string; children: ReactNode }) {
  return (
    <section className="min-w-0">
      <h2 className="mb-1 text-xs text-ink-muted">{name}</h2>
      {children}
    </section>
  );
}

export const AllStates = () => (
  <Page>
    <div className="grid gap-4 lg:grid-cols-2">
      <State name="Closed, empty">
        <RuleFieldPickerExample />
      </State>
      <State name="Closed, chosen">
        <RuleFieldPickerExample chosen={RS_RATING} />
      </State>
      <State name="Closed, long title">
        <RuleFieldPickerExample chosen={LONG_TITLE} />
      </State>
      <State name="Added">
        <RuleFieldPickerExample catalog={WITH_SMA50} chosen={SMA50} change={ADDED} />
      </State>
      <State name="Undone">
        <RuleFieldPickerExample change={UNDONE} />
      </State>
      <State name="Added, with a look-back problem">
        <RuleFieldPickerExample catalog={WITH_ROE} chosen={ROE} change={ADDED_WITH_PROBLEM} />
      </State>
      <State name="Look-back problem in Universe">
        <ReturnedFields />
      </State>
    </div>
    <div className="mt-6 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
      {LISTS.map(([name, props]) => (
        <State key={name} name={name}>
          <List {...props} />
        </State>
      ))}
    </div>
  </Page>
);
export const AllStatesDark = () => <AllStates />;
AllStatesDark.globals = { theme: "dark" };

export default { title: "SigmaRail/Rule field picker", parameters: { layout: "fullscreen" } };
