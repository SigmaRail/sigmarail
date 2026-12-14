/**
 * Learn mode (#684): the shapes the sidecar reads.
 *
 * Studio writes no teaching copy of its own (principle 8, ADR 0082). Every topic is built from
 * Spec data: field and action text (ADR 0082), glossary entries (ADR 0083) and each slot's fixed
 * behaviours (ADR 0081). Until those are served, only Storybook fixtures carry them, in these
 * same shapes (`specContent.ts` turns them into topics).
 */

/** One accepted record a topic cites, e.g. `0015`. */
export type LearnRecord = string;

/** A behaviour the runtime does on its own, with the records that decide it (ADR 0081 rule 1). */
export type LearnFixed = { id: string; text: string; records: LearnRecord[] };

/** What the sidecar shows for one topic. Every string comes from the Spec, never from Studio. */
export type LearnTopic = {
  id: string;
  /** Short plain name: a field's `title`, a glossary `term`, a slot's name. */
  title: string;
  /** One plain line: a slot's question, a field's unit, an action's title. */
  line?: string;
  /** The definition: a field's `meaning`, a glossary `definition`. Slot profile text may use
   * `**bold**`, `` `code` ``, `*italic*`, blank-line paragraphs and `- ` lists. */
  definition?: string;
  /** What the runtime does on its own here (ADR 0081 `fixed`). */
  fixed?: LearnFixed[];
  /** A short worked example. */
  example?: string;
  /** Said beside a topic whose text cites a run: what a run does and doesn't show. */
  note?: string;
  /** The related topics are this topic's own, in teaching order, listed as "Topics". */
  ownTopics?: boolean;
  /**
   * The served group this topic belongs to (an expression node's, ADR 0088). The related topics
   * are then the group's other members, listed under its title and meaning.
   */
  group?: { title: string; meaning?: string };
  /** The accepted records that decide it, shown last as "Source". */
  records: LearnRecord[];
  /** Related topic ids (glossary `see_also`), shown as links. */
  related: string[];
};

export type LearnContent = {
  topics: Record<string, LearnTopic>;
  /**
   * Text for the group fields `grp.<by>_<suffix>`, keyed by suffix (ADR 0082 `group_fields`).
   * `<by>` is any text field a strategy groups by, so these topics are made when asked for.
   */
  groupFields?: Record<string, { title?: string; unit?: string; meaning?: string }>;
};

/** One step of a tour: which target to spotlight, which topic to open, and where it lives. */
export type LearnTourStep = {
  /** Matches a target's `data-learn-id`, or else its topic (`data-learn`). */
  target: string;
  /** The topic the sidecar opens; defaults to the target's own. */
  topic: string;
  /** The route the target is on; the tour navigates there first when it differs. */
  route?: string;
  /** One line about where the step lands, shown with the tour's step count (#918). */
  note?: string;
};

export type LearnTour = { id: string; steps: LearnTourStep[] };

/** One entry in the sidecar's Back/Forward history: a topic and its value where it was clicked. */
export type LearnEntry = { topic: string; value?: string };
