import { cn } from "@sb/webapp-core/lib/utils";
import type { ComponentProps } from "react";

/** A button that reads as part of the line it is in, and is tall enough to tap without spreading its lines. */
export function TextButton({ className, ...props }: ComponentProps<"button">) {
  return (
    <button
      type="button"
      {...props}
      className={cn(
        "-my-2 inline-flex min-h-8 items-center rounded px-1 font-semibold text-accent underline underline-offset-2 focus:outline-none focus-visible:ring-1 focus-visible:ring-accent max-lg:-my-3 max-lg:min-h-11",
        className
      )}
    />
  );
}
