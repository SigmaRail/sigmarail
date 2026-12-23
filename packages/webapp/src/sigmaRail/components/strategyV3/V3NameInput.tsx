import { useEffect, useRef, useState, type Ref } from "react";
import type { FocusHome } from "./focusReturn";

/**
 * The strategy name, edited in place (issue #469).
 *
 * The field shows what is typed from its own state, so each keystroke lands in the input at
 * once, and every change is written into the document through `onCommit`. Driving the field
 * from the document let a re-render carrying an older name overwrite letters typed in between
 * ("name" kept as "nae"). While the field has focus the document can't overwrite what is being
 * typed; when the document's name changes from elsewhere (a restore, a merge, another strategy,
 * the Settings tab), or when the field loses focus, the field shows the document's name again.
 */
export function V3NameInput({
  value,
  onCommit,
  className,
  placeholder,
  "aria-label": ariaLabel,
  "data-testid": testId,
  inputRef,
  "data-focus-home": focusHome,
  ...learnProps
}: {
  value: string;
  onCommit: (name: string) => void;
  className?: string;
  placeholder?: string;
  "aria-label": string;
  "data-testid"?: string;
  inputRef?: Ref<HTMLInputElement>;
  "data-focus-home"?: FocusHome;
  /** Learn's target attributes (`data-learn`, `data-learn-id`, `data-learn-value`). */
  [learnAttr: `data-learn${string}`]: string | undefined;
}) {
  const [text, setText] = useState(value);
  const focused = useRef(false);
  /** Names this field wrote since it took focus; a document name not among them came from elsewhere. */
  const committed = useRef(new Set<string>());

  // Follow the document while the field is idle, and also while it has focus when the name
  // came from elsewhere (another strategy loaded, a merged remote save): a stale field would
  // otherwise write its old text into the new document on the next keystroke.
  useEffect(() => {
    if (!focused.current || !committed.current.has(value)) {
      committed.current.clear();
      setText(value);
    }
  }, [value]);

  return (
    <input
      {...learnProps}
      ref={inputRef}
      data-focus-home={focusHome}
      type="text"
      aria-label={ariaLabel}
      data-testid={testId}
      value={text}
      placeholder={placeholder}
      // A long name cut by a narrow window ends in "…" and reads whole on hover (#548).
      title={text || undefined}
      // As wide as the name, so a long name shows whole where the row has room (#684).
      size={Math.max((text || placeholder || "").length, 12)}
      className={`text-ellipsis ${className ?? ""}`}
      onFocus={() => {
        focused.current = true;
      }}
      onBlur={() => {
        focused.current = false;
        committed.current.clear();
        setText(value);
      }}
      onChange={(event) => {
        const next = event.target.value;
        setText(next);
        committed.current.add(next);
        onCommit(next);
      }}
    />
  );
}
