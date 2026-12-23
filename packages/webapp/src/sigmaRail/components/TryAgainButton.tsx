import type { ButtonHTMLAttributes } from "react";
import { Button, type ButtonProps } from "@sb/webapp-core/components/ui/button";

type Shared = {
  onClick: () => void;
  /** The request is being repeated now: the button says so and waits. */
  retrying?: boolean;
};
type Props = Shared &
  (
    | ({ inText?: false } & Omit<ButtonProps, "children" | "onClick" | "type">)
    /** A link inside a sentence, drawn by the caller's own classes. */
    | ({ inText: true } & Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children" | "onClick" | "type">)
  );

/** The one button that repeats a failed request, and the only place its words are written (#1402). */
export function TryAgainButton({ retrying = false, ...props }: Props) {
  const words = retrying ? "Trying again…" : "Try again";
  if (props.inText) {
    const { inText: _inText, ...button } = props;
    return (
      <button type="button" {...button} disabled={retrying || button.disabled}>
        {words}
      </button>
    );
  }
  const { inText: _inText, ...button } = props;
  return (
    <Button type="button" size="sm" variant="outline" {...button} disabled={retrying || button.disabled}>
      {words}
    </Button>
  );
}
