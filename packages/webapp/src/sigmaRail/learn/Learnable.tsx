import { cloneElement, isValidElement, type ReactElement } from "react";
import { useLearn } from "./LearnProvider";

/** Elements a keyboard already reaches; others get a tab stop in Learn mode. */
const FOCUSABLE = new Set(["a", "button", "input", "select", "textarea", "summary"]);

export type LearnableProps = {
  /** The topic this control explains, e.g. `slot:risk` or `glossary:priority`. */
  topic: string;
  /** Its value in this strategy, shown as "In this strategy: …". */
  value?: string | number | null;
  /** A stable anchor for tours when several targets share a topic, e.g. `rule:r0`. */
  id?: string;
  children: ReactElement;
};

/** The attributes that mark an element as a Learn target (for elements built without JSX children). */
export function learnAttrs(topic: string, value?: string | number | null, id?: string): Record<string, string> {
  const attrs: Record<string, string> = { "data-learn": topic };
  if (value != null && value !== "") attrs["data-learn-value"] = String(value);
  if (id) attrs["data-learn-id"] = id;
  return attrs;
}

/**
 * Marks one real control as a Learn target (#684). It adds `data-learn` attributes to its single
 * child and changes nothing else: outside Learn mode the control behaves as it always does. In
 * Learn mode the surrounding `LearnSurface` outlines it on hover and opens its topic on click
 * or F1, and a target that can't take focus gets a tab stop.
 */
export function Learnable({ topic, value, id, children }: LearnableProps) {
  const learn = useLearn();
  if (!isValidElement(children)) return children;
  const props: Record<string, unknown> = learnAttrs(topic, value, id);
  const tag = typeof children.type === "string" ? children.type : null;
  const childProps = children.props as { tabIndex?: number };
  if (learn?.enabled && tag && !FOCUSABLE.has(tag) && childProps.tabIndex == null) props.tabIndex = 0;
  return cloneElement(children as ReactElement<Record<string, unknown>>, props);
}
