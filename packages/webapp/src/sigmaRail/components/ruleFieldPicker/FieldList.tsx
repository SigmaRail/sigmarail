import { Button } from "@sb/webapp-core/components/ui/button";
import { cn } from "@sb/webapp-core/lib/utils";
import { type KeyboardEvent, type ReactNode, useId, useLayoutEffect, useMemo, useRef, useState } from "react";

import { TryAgainButton } from "../TryAgainButton";
import { LINK_IN_LINE } from "./FieldNotice";
import {
  type FieldCatalog,
  type FieldFit,
  type ListedField,
  type ListedGroup,
  type PickableField,
  listFields,
} from "./fieldSearch";

const FIT_WORDS: Record<FieldFit, string> = { number: "a number", string: "text", bool: "yes or no" };

const ADD_HINT = "Picking one of these also adds it to the fields your Universe returns.";
/** Not said when the screen looks back over past sessions: there it may not hold. */
const SAME_STOCKS = " Adding it doesn't change which stocks the screen returns.";

const BLOCK_WORDS = {
  full: "Your Universe already returns 200 fields, the most it can. Remove one to add another.",
  "no-screen": "Pick a screen in Universe first. Fields are added to the screen.",
};

const NAME_TAKEN = "Your Universe already uses this name for a different column. Rename that column to add this field.";

export interface FieldListProps {
  catalog: FieldCatalog;
  /** The kind of value the place holds; omitted when any kind fits. */
  fit?: FieldFit;
  /** The reference the rule reads now. */
  chosenId?: string | null;
  /** Nobody has added a field here yet, so what adding does is spelled out. */
  firstTime?: boolean;
  /** Kept by the parent, so that it outlasts the list moving into the phone's sheet. */
  search: string;
  onSearch: (search: string) => void;
  onPick: (field: PickableField, how: { adds: boolean }) => void;
  onRetry: () => void;
  onGoToUniverse: () => void;
  /** Tab moved past the list's last control, or before its first. */
  onLeave: () => void;
  className?: string;
}

function Line({ children, ...props }: { children: ReactNode; role?: "status" | "alert" }) {
  return (
    <div {...props} className="px-3 py-2 text-[13px] text-ink-muted">
      {children}
    </div>
  );
}

/** The searchable list of fields. Focus stays in the search box; the arrows move the highlight. */
export function FieldList({
  catalog,
  fit,
  chosenId = null,
  firstTime = false,
  search,
  onSearch,
  onPick,
  onRetry,
  onGoToUniverse,
  onLeave,
  className,
}: FieldListProps) {
  const id = useId();
  const [movedTo, setMovedTo] = useState<string | null>(null);
  const [hintOpen, setHintOpen] = useState(firstTime);
  const panel = useRef<HTMLDivElement>(null);
  const searchBox = useRef<HTMLInputElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const hint = useRef<HTMLDivElement>(null);
  const foot = useRef<HTMLDivElement>(null);

  const listing = useMemo(
    () => (catalog.status === "ready" ? listFields(catalog, search, fit) : { groups: [], leftOut: false }),
    [catalog, search, fit]
  );
  const options = listing.groups.flatMap((group) => group.fields);
  const isChosen = (option: ListedField) => !option.adds && option.field.id === chosenId;
  const pickable = options.filter((option) => !option.disabled);
  const active =
    options.find((option) => option.key === movedTo) ??
    (search.trim() ? (pickable.find((option) => option.exact) ?? pickable[0]) : options.find(isChosen)) ??
    options[0];
  const activeKey = active?.key;
  const block = catalog.status === "ready" ? catalog.addBlock : undefined;
  const looksBack = catalog.status === "ready" && catalog.looksBack;
  const optionId = (key: string) => `${id}-option-${key}`;
  const groupId = (group: ListedGroup) => `${id}-group-${group.id}`;

  // Keep the highlighted field in view below its sticky group title, scrolling the list only. Offsets,
  // because rectangles are scaled while the panel zooms open.
  useLayoutEffect(() => {
    const box = scroller.current;
    const row = box?.querySelector<HTMLElement>("[data-active]");
    if (!box || !row) return;
    const title = row.closest("[role=group]")?.parentElement?.firstElementChild as HTMLElement | null | undefined;
    const top = row.offsetTop - box.offsetTop - box.scrollTop;
    const covered = title?.offsetHeight ?? 0;
    if (box.querySelector("[role=option]") === row) box.scrollTop = 0;
    else if (top < covered) box.scrollTop += top - covered;
    else if (top + row.offsetHeight > box.clientHeight) box.scrollTop += top + row.offsetHeight - box.clientHeight;
  }, [activeKey, search]);

  // The hint opens under its group's title, which can be the last line in view.
  useLayoutEffect(() => {
    const box = scroller.current;
    if (!box || !hint.current || !hintOpen || firstTime) return;
    const bottom = hint.current.offsetTop + hint.current.offsetHeight - box.offsetTop;
    box.scrollTop = Math.max(box.scrollTop, bottom - box.clientHeight);
  }, [hintOpen, firstTime]);

  const pick = (option: ListedField | undefined) => {
    if (option && !option.disabled) onPick(option.field, { adds: option.adds });
  };

  const onSearchKey = (event: KeyboardEvent) => {
    const at = options.findIndex((option) => option.key === activeKey);
    const last = options.length - 1;
    const next = { ArrowDown: Math.min(last, at + 1), ArrowUp: Math.max(0, at - 1), Home: 0, End: last }[event.key];
    if (next !== undefined) {
      event.preventDefault();
      setMovedTo(options[next]?.key ?? null);
    } else if (event.key === "Enter") {
      event.preventDefault();
      pick(active);
    }
  };

  // Tab visits the list's buttons and a foot that has more to scroll to, then goes back to the field.
  const onPanelKey = (event: KeyboardEvent) => {
    if (event.key !== "Tab" || !panel.current) return;
    event.preventDefault();
    event.stopPropagation();
    const stops = [...panel.current.querySelectorAll<HTMLElement>("input, button")];
    if (foot.current && foot.current.scrollHeight > foot.current.clientHeight) stops.push(foot.current);
    const next = stops[stops.indexOf(document.activeElement as HTMLElement) + (event.shiftKey ? -1 : 1)];
    if (next) next.focus();
    else onLeave();
  };

  const groupTitle = (group: ListedGroup) => {
    const helps = group.adds && !block && !hintOpen;
    return (
      <div className="sticky top-0 z-[1] flex items-center border-b border-line bg-surface px-3 py-1.5 text-xs font-bold">
        <span id={`${groupId(group)}-title`}>
          {group.title}{" "}
          <span className="ml-1 font-normal text-ink-muted">
            {group.adds && search.trim() ? `${group.fields.length} of ${group.total}` : group.fields.length}
          </span>
        </span>
        {helps ? (
          <button
            type="button"
            aria-label="What adding a field does"
            className="-my-1.5 ml-1 min-h-8 min-w-8 rounded text-sm hover:bg-accent-soft focus:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-accent max-lg:min-h-11 max-lg:min-w-11"
            onClick={() => {
              setHintOpen(true);
              searchBox.current?.focus();
            }}
          >
            ?
          </button>
        ) : null}
      </div>
    );
  };

  const reasonId = `${id}-reason`;
  const meaningId = `${id}-meaning`;

  return (
    // The keys are the search box's and the buttons' own; the panel only watches Tab leave them.
    <div
      ref={panel}
      onKeyDown={onPanelKey}
      className={cn("flex min-h-0 min-w-0 flex-col overflow-hidden bg-surface text-ink", className)}
    >
      <div className="shrink-0 border-b border-line p-2.5 max-sm:pr-14">
        <input
          ref={searchBox}
          type="text"
          role="combobox"
          aria-label="Find a field"
          aria-expanded={options.length > 0}
          aria-controls={`${id}-list`}
          aria-autocomplete="list"
          aria-activedescendant={activeKey ? optionId(activeKey) : undefined}
          autoComplete="off"
          spellCheck={false}
          placeholder="Find a field"
          value={search}
          onChange={(event) => {
            onSearch(event.target.value);
            setMovedTo(null);
          }}
          onKeyDown={onSearchKey}
          className="min-h-9 w-full rounded border border-line bg-surface px-2.5 text-sm text-ink placeholder:text-ink-muted focus:outline-none focus:ring-1 focus:ring-accent max-lg:min-h-11 max-sm:text-base"
        />
      </div>
      {/* The buttons between groups can't sit inside a listbox, so it owns the groups instead. */}
      <div
        id={`${id}-list`}
        role="listbox"
        aria-label="Fields"
        aria-owns={listing.groups.map(groupId).join(" ") || undefined}
      />
      <div ref={scroller} className="min-h-24 flex-1 overflow-y-auto overflow-x-hidden pb-1.5">
        {catalog.status === "loading" ? <Line role="status">Loading fields…</Line> : null}
        {catalog.status === "failed" ? (
          <Line role="alert">
            The fields didn't load. Your strategy is unchanged.{" "}
            <TryAgainButton
              variant="link"
              size="default"
              className={LINK_IN_LINE}
              onClick={() => {
                onRetry();
                searchBox.current?.focus();
              }}
            />
          </Line>
        ) : null}
        {catalog.status === "ready" && options.length === 0 && search.trim() ? (
          <Line role="status">{`No field matches "${search.trim()}".`}</Line>
        ) : null}
        {listing.groups.map((group) => (
          <div key={group.id}>
            {groupTitle(group)}
            {group.adds && block ? (
              <Line>
                <span id={reasonId}>{BLOCK_WORDS[block]}</span>{" "}
                <Button type="button" variant="link" className={LINK_IN_LINE} onClick={onGoToUniverse}>
                  Go to Universe
                </Button>
              </Line>
            ) : null}
            {group.adds && !block && hintOpen ? (
              <div ref={hint} className="border-b border-line">
                <Line>{ADD_HINT + (looksBack ? "" : SAME_STOCKS)}</Line>
              </div>
            ) : null}
            <div id={groupId(group)} role="group" aria-labelledby={`${groupId(group)}-title`}>
              {group.fields.map((option) => {
                const { field } = option;
                const highlighted = option.key === activeKey;
                // Muted ink is too faint on the highlight.
                const quiet = highlighted ? "text-ink opacity-75" : "text-ink-muted";
                return (
                  // Focus stays in the search box, which handles the keys (aria-activedescendant).
                  <div
                    key={option.key}
                    id={optionId(option.key)}
                    role="option"
                    aria-selected={isChosen(option)}
                    aria-disabled={option.disabled || undefined}
                    aria-describedby={
                      [option.adds && block && reasonId, highlighted && field.meaning && meaningId]
                        .filter(Boolean)
                        .join(" ") || undefined
                    }
                    data-active={highlighted || undefined}
                    onMouseMove={() => setMovedTo(option.key)}
                    onClick={() => pick(option)}
                    className={cn(
                      "flex min-h-8 gap-2 border-l-[3px] border-transparent px-2.5 py-1.5 text-sm max-lg:min-h-11",
                      highlighted && "border-accent bg-accent-soft",
                      option.disabled ? "cursor-default" : "cursor-pointer"
                    )}
                  >
                    <span className="min-w-0 flex-1 self-center [overflow-wrap:anywhere]">
                      <span className={cn("block", option.disabled && quiet)}>{field.title}</span>
                      {field.computed ? <span className={cn("block text-xs", quiet)}>Computed in Universe</span> : null}
                      {field.storedTitle ? (
                        <span className={cn("block text-xs", quiet)}>{field.storedTitle}</span>
                      ) : null}
                      {option.showName ? <code className={cn("block text-xs", quiet)}>{field.name}</code> : null}
                      {option.adds && field.nameTaken ? (
                        <span className="block text-xs text-ink">{NAME_TAKEN}</span>
                      ) : null}
                    </span>
                    {isChosen(option) ? (
                      <span aria-hidden="true" className="self-center text-accent">
                        ✓
                      </span>
                    ) : null}
                  </div>
                );
              })}
            </div>
          </div>
        ))}
        {listing.leftOut && fit ? <Line>{`Only fields that hold ${FIT_WORDS[fit]} fit here.`}</Line> : null}
      </div>
      <div
        ref={foot}
        id={meaningId}
        tabIndex={-1}
        className="max-h-[168px] min-h-[62px] overflow-y-auto border-t border-line px-3 py-2 text-xs text-ink-muted focus:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-accent"
      >
        {active?.field.meaning}
      </div>
    </div>
  );
}
