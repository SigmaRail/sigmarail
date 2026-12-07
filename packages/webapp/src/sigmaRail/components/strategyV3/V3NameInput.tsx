import { useEffect, useRef, useState } from "react";

/**
 * The strategy name, edited in place (issue #469).
 *
 * The field shows what is typed from its own state, so each keystroke lands in the input at
 * once, and every change is written into the document through `onCommit`. Driving the field
 * from the document let a re-render carrying an older name overwrite letters typed in between
 * ("name" kept as "nae"). While the field has focus the document can't overwrite what is being
 * typed; when the document changes while the field is idle (a restore, a merge, the Settings
 * tab), or when the field loses focus, the field shows the document's name again.
 */
export function V3NameInput({
  value,
  onCommit,
  className,
  placeholder,
  "aria-label": ariaLabel,
  "data-testid": testId,
}: {
  value: string;
  onCommit: (name: string) => void;
  className?: string;
  placeholder?: string;
  "aria-label": string;
  "data-testid"?: string;
}) {
  const [text, setText] = useState(value);
  const focused = useRef(false);
  const valueRef = useRef(value);
  valueRef.current = value;

  // Follow the document while the field is idle.
  useEffect(() => {
    if (!focused.current) setText(value);
  }, [value]);

  return (
    <input
      type="text"
      aria-label={ariaLabel}
      data-testid={testId}
      value={text}
      placeholder={placeholder}
      className={className}
      onFocus={() => {
        focused.current = true;
      }}
      onBlur={() => {
        focused.current = false;
        setText(valueRef.current);
      }}
      onChange={(event) => {
        const next = event.target.value;
        setText(next);
        onCommit(next);
      }}
    />
  );
}
