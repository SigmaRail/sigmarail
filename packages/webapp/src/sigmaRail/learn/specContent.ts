/**
 * Turns Spec teaching data into Learn topics. The input shapes follow the accepted records, so
 * the GraphQL fields that serve them (#680, #682, #656) plug in without a second copy:
 *
 * - ADR 0082: `FieldSpec` and action text, `{title, unit, meaning}` (served on `v3_authoring()`).
 * - ADR 0083: glossary entries, `{id, term, definition, records, fields, see_also}`.
 * - ADR 0081: each slot's `fixed` behaviours, `{id, text, records}`, beside its `question`.
 *
 * - ADR 0088: each expression node's `{title, meaning, example, group}` and the `node_groups`
 *   table (served on `v3_authoring()`, #728).
 *
 * Topic ids: `slot:<slot>`, `field:<ns>.<name>`, `action:<type>`, `action:<type>.<field>`,
 * `namespace:<ns>`, `model:<model>.<field>`, `node:<type>` and `glossary:<id>`.
 */
import type { V3Authoring, V3SlotProfile } from "../components/strategyV3/v3Document";
import type { LearnContent, LearnFixed, LearnRecord, LearnTopic } from "./types";

export type SpecText = { title?: string; unit?: string; meaning?: string; records?: LearnRecord[] };
export type SpecFieldText = SpecText & { ns: string; name: string; see_also?: string[] };
export type SpecActionText = SpecText & { type: string; fields?: (SpecText & { name: string })[]; see_also?: string[] };
export type SpecNamespaceText = SpecText & { ns: string };
export type SpecModelFieldText = SpecText & { model: string; name: string; see_also?: string[] };
export type SpecNodeText = { type: string; title?: string; meaning?: string; example?: string; group?: string };
export type SpecNodeGroup = { id: string; title: string; meaning?: string };
export type SpecGlossaryEntry = {
  id: string;
  term: string;
  definition: string;
  records: LearnRecord[];
  fields?: string[];
  see_also?: string[];
  /** Fixture-only until a record serves worked examples. */
  example?: string;
};
export type SpecSlotText = {
  slot: string;
  title: string;
  question: string;
  fixed: LearnFixed[];
  records?: LearnRecord[];
  see_also?: string[];
  /** The slot's Learn profile (ADR 0090, #810): when served, it replaces the fixed list. */
  profile?: V3SlotProfile | null;
};

export type SpecTeaching = {
  /** Group field text by suffix; `{by}` in it names the group field (ADR 0082 `group_fields.suffix_text`). */
  groupFields?: Record<string, SpecText>;
  fields?: SpecFieldText[];
  actions?: SpecActionText[];
  namespaces?: SpecNamespaceText[];
  models?: SpecModelFieldText[];
  glossary?: SpecGlossaryEntry[];
  slots?: SpecSlotText[];
  /** Expression nodes in the Spec's order, and the groups they are taught in (ADR 0088). */
  nodes?: SpecNodeText[];
  nodeGroups?: SpecNodeGroup[];
};

const unitLine = (text: SpecText) => (text.unit ? `Unit: ${text.unit}` : undefined);

function textTopic(id: string, fallbackTitle: string, text: SpecText, related: string[] = []): LearnTopic {
  return {
    id,
    title: text.title ?? fallbackTitle,
    line: unitLine(text),
    definition: text.meaning,
    records: text.records ?? [],
    related,
  };
}

/** Topics from served Spec text. Later sources win over earlier ones for the same id. */
export function learnContentFromSpec(spec: SpecTeaching): LearnContent {
  const topics: Record<string, LearnTopic> = {};
  const put = (topic: LearnTopic) => {
    topics[topic.id] = topic;
  };
  for (const ns of spec.namespaces ?? []) put(textTopic(`namespace:${ns.ns}`, ns.ns, ns));
  for (const f of spec.fields ?? []) put(textTopic(`field:${f.ns}.${f.name}`, `${f.ns}.${f.name}`, f, f.see_also));
  for (const a of spec.actions ?? []) {
    put(textTopic(`action:${a.type}`, a.type, a, a.see_also));
    for (const f of a.fields ?? []) put(textTopic(`action:${a.type}.${f.name}`, f.name, f, [`action:${a.type}`]));
  }
  for (const m of spec.models ?? []) put(textTopic(`model:${m.model}.${m.name}`, m.name, m, m.see_also));
  for (const topic of nodeTopics(spec.nodes ?? [], spec.nodeGroups ?? [])) put(topic);
  for (const s of spec.slots ?? []) {
    if (s.profile) {
      for (const topic of slotProfileTopics(s.slot, s.question, s.profile)) put(topic);
      continue;
    }
    put({
      id: `slot:${s.slot}`,
      title: s.title,
      line: s.question || undefined,
      fixed: s.fixed,
      records: s.records ?? [...new Set(s.fixed.flatMap((f) => f.records))],
      related: s.see_also ?? [],
    });
  }
  for (const g of spec.glossary ?? []) {
    put({
      id: `glossary:${g.id}`,
      title: g.term,
      definition: g.definition,
      example: g.example,
      records: g.records,
      related: [...(g.see_also ?? []).map((id) => `glossary:${id}`), ...(g.fields ?? []).map((f) => (f.includes(".") ? `field:${f}` : `action:${f}`))],
    });
  }
  // A field or action a glossary entry names links back to that entry, e.g. target_quantity → Position sizing.
  for (const g of spec.glossary ?? []) {
    for (const f of g.fields ?? []) {
      const topic = topics[f.includes(".") ? `field:${f}` : `action:${f}`];
      const link = `glossary:${g.id}`;
      if (topic && !topic.related.includes(link)) topic.related = [...topic.related, link];
    }
  }
  return { topics, groupFields: spec.groupFields };
}

/**
 * One `node:<type>` topic per expression node (ADR 0088 rule 3, #730): its served title, meaning
 * and example. A node in a served group links to the group's other members, in the Spec's order,
 * under the group's title, so *Is at least* sits beside *Is above* and *Is at most*.
 */
function nodeTopics(nodes: SpecNodeText[], groups: SpecNodeGroup[]): LearnTopic[] {
  return nodes.map((n) => {
    const group = n.group ? groups.find((g) => g.id === n.group) : undefined;
    const siblings = group ? nodes.filter((o) => o.group === group.id && o.type !== n.type).map((o) => `node:${o.type}`) : [];
    return {
      id: `node:${n.type}`,
      title: n.title ?? n.type,
      definition: n.meaning,
      example: n.example,
      group: group ? { title: group.title, meaning: group.meaning } : undefined,
      records: [],
      related: siblings,
    };
  });
}

/**
 * A slot's served profile as Learn topics (#810): `slot:<slot>` is "What <slot> does", with the
 * question as its line and the slot's own topics as links in teaching order: what your rules
 * can use, each capability, what it hands on, and how its rules run. The fixed list is not
 * shown: each behaviour sits in a topic (ADR 0090 rule 2).
 */
function slotProfileTopics(slot: string, question: string, profile: V3SlotProfile): LearnTopic[] {
  const home = `slot:${slot}`;
  const inputs = `${home}.inputs`;
  const rulesRun = `${home}.rules_run`;
  const sub = (id: string) => `${home}.${id}`;
  const parts = [...profile.capabilities, ...profile.outputs];
  const back = [home];
  // Every heading is served (principle 8); Studio writes none of its own.
  const titles = profile.titles;
  const topics: LearnTopic[] = [
    {
      id: home,
      title: titles.does,
      line: question || undefined,
      definition: profile.does,
      records: [],
      related: [inputs, ...parts.map((p) => sub(p.id)), rulesRun],
      ownTopics: true,
    },
    {
      id: inputs,
      title: titles.inputs,
      definition: profile.inputs.map((i) => `- ${i.text}`).join("\n"),
      records: [],
      related: back,
    },
    ...parts.map((p) => ({
      id: sub(p.id),
      title: p.title,
      line: p.summary || undefined,
      definition: p.text,
      note: p.run && profile.run_note ? profile.run_note : undefined,
      records: p.records ?? [],
      related: back,
    })),
    {
      id: rulesRun,
      title: titles.rules_run,
      // This slot's line first, then the shared body every slot has.
      definition: [profile.rules_run, profile.rules_run_shared].filter(Boolean).join("\n\n"),
      records: [],
      related: back,
    },
  ];
  return topics;
}

/**
 * A topic by id. A group field `field:grp.<by>_<suffix>` is made from its suffix's text, with
 * `{by}` read as the field the strategy groups by, such as `sector`.
 */
export function findTopic(content: LearnContent, id: string): LearnTopic | undefined {
  const known = content.topics[id];
  if (known || !content.groupFields || !id.startsWith("field:grp.")) return known;
  const name = id.slice("field:grp.".length);
  for (const [suffix, text] of Object.entries(content.groupFields)) {
    if (!name.endsWith(`_${suffix}`) || name.length <= suffix.length + 1) continue;
    const by = name.slice(0, -(suffix.length + 1));
    const fill = (value?: string) => value?.split("{by}").join(by);
    return textTopic(id, `grp.${name}`, { title: fill(text.title), unit: text.unit, meaning: fill(text.meaning) });
  }
  return undefined;
}

/** Plain slot names, kept here until the Spec serves a slot title. */
const SLOT_TITLES: Record<string, string> = {
  universe: "Universe",
  alpha: "Alpha",
  portfolio: "Portfolio",
  risk: "Risk",
  execution: "Execution",
};

/**
 * The text the authoring payload serves: each field's, action's, action field's and
 * namespace's `title`, `unit` and `meaning` (ADR 0082, #680), and each slot's `question` and
 * `fixed` behaviours (ADR 0081, #656). An older server without them falls back to the field
 * `description` and the action `doc`, and a slot it serves no text for gets no topic. Each
 * expression node's `title`, `meaning`, `example` and `group` and the `node_groups` table
 * (ADR 0088, #728) make the `node:<type>` topics.
 */
export function specTeachingFromAuthoring(authoring: V3Authoring): SpecTeaching {
  const served = authoring as V3Authoring & {
    group_fields?: { suffix_text?: Record<string, SpecText> };
    risk_mode_text?: Record<string, SpecText>;
  };
  const modelFields = (["allocation", "schedule", "param", "rule", "run"] as const).flatMap((model) =>
    (authoring[model]?.fields ?? [])
      .filter((f) => f.title || f.meaning)
      // "text" says nothing a reader needs on a setting, so it isn't shown (#688 review).
      .map((f) => ({ model, name: f.name, title: f.title, unit: f.unit === "text" ? undefined : f.unit, meaning: f.meaning })),
  );
  // Each value of schedule.decide is a mode of its own (ADR 0096): Trade at the open, at the close.
  const decideModes = (authoring.schedule?.fields.find((f) => f.name === "decide")?.value_text ?? [])
    .filter((t) => t.title || t.meaning)
    .map((t) => ({ model: "schedule_decide", name: t.value, title: t.title, meaning: t.meaning }));
  // The Risk slot's two modes, "none" and "rules", are settings of the strategy too.
  const riskModes = Object.entries(served.risk_mode_text ?? {})
    .filter(([, t]) => t.title || t.meaning)
    .map(([name, t]) => ({ model: "risk_mode", name, title: t.title, meaning: t.meaning }));
  return {
    groupFields: served.group_fields?.suffix_text,
    models: [...modelFields, ...decideModes, ...riskModes],
    slots: (authoring.slots ?? [])
      .filter((s) => s.question || s.fixed?.length || s.profile)
      .map((s) => ({
        slot: s.slot,
        title: SLOT_TITLES[s.slot] ?? s.slot,
        question: s.question ?? "",
        fixed: (s.fixed ?? []).map((f) => ({ id: f.id, text: f.text, records: f.records })),
        profile: s.profile ?? null,
      })),
    namespaces: (authoring.namespaces ?? []).map((n) => ({ ns: n.ns, title: n.title, meaning: n.meaning })),
    fields: authoring.fields.map((f) => ({
      ns: f.ns,
      name: f.name,
      title: f.title,
      unit: f.unit,
      meaning: f.meaning ?? f.description,
    })),
    nodes: (authoring.nodes ?? []).map((n) => ({ type: n.type, title: n.title, meaning: n.meaning, example: n.example, group: n.group })),
    nodeGroups: authoring.node_groups,
    actions: authoring.actions.map((a) => ({
      type: a.type,
      title: a.title,
      meaning: a.meaning ?? a.doc ?? undefined,
      fields: a.fields.map((f) => ({ name: f.name, title: f.title, unit: f.unit, meaning: f.meaning })),
    })),
  };
}

/** Merges content; later content wins for the same topic id. */
export function mergeLearnContent(...contents: (LearnContent | null | undefined)[]): LearnContent {
  return {
    topics: Object.assign({}, ...contents.map((c) => c?.topics ?? {})),
    groupFields: Object.assign({}, ...contents.map((c) => c?.groupFields ?? {})),
  };
}
