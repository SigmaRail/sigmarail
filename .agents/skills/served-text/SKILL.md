---
name: served-text
description: Rules for any SigmaRail text a person reads. Use it first whenever you write or change a refusal or error message, an alert, a field's title, summary or meaning, an MCP tool or field description, an action or setting description, glossary or Learn text, or a Studio label, hint, empty state or button. Builders, the Product designer and the Architect all use it, so text is agreed once in the issue and not reworded after the build.
---

# Text a person reads

This is the one set of rules for served text: Studio, MCP tool and field descriptions, refusals, alerts, the glossary and Learn. The Product designer writes the text into the issue with these rules before the build; the builder uses that text as written. A word changes only through the issue (the `cycle` skill, section 1, step 5). Glossary, Learn, intro and tour text is the Documentation writer's (`cycle`, section 3), written with these rules and the `write-docs` skill.

## Before you write

1. **Find the agreed text.** If the issue holds it, use it word for word. If it doesn't, and the text is new or changed, write it into the issue first and ask the Product designer to agree it; don't invent it in code.
2. **Find where it lives.** Field, action and setting text is served by the Spec beside its `FieldSpec` or model ([ADR 0082](../../../docs/adr/0082-field-and-action-text.md)); glossary terms are in `packages/sigmarail-spec/glossary.json`, which wins for teaching text ([ADR 0083](../../../docs/adr/0083-served-glossary.md)). Studio shows served text; it never writes its own copy of it (principle 8).
3. **Read what the code does.** Text says what runs, not what a record hopes for (0082 rule 5). When they differ, the text says what the code does, and the gap goes to the Architect.

## The rules

- **Plain words.** Write for a trader, not a developer. No raw identifiers: no `ir_id`, field paths, AST shapes, class names, enum values or status codes. Use the field's served `title`.
- **A full sentence.** Subject and verb, ending in a full stop. A label may be a noun phrase; a message may not.
- **No issue or record numbers, and no vendor names.** The person can't open them.
- **Say a thing once.** Don't repeat the page title, the label or the previous sentence. One idea per sentence; one place per fact. A hint shown once sits behind a "?" after that.
- **Facts, not defaults** ([principles](../../../docs/architecture/principles.md) 3–4). Say what the platform knows and what the author's rule decides. Never describe a fallback value, a guess or a favourite setting as behaviour.
- **A refusal or error says three things:** what was refused, why, and what to do next. A failure is never shown as an empty result.
- **An alert** says what happened, to which strategy, symbol or run, and whether anything is needed from the person.
- **A description** (MCP tool, field, setting) says what it is, its unit, and what changes when it changes. Not how it is built.
- **Numbers carry units.** "25% of equity", "3 sessions", "$12.40 (raw price)".
- **Claims stay inside the evidence.** A worked example that cites a run says the run shows the rule behaved as written, not that it works.

## Check before you hand it over

- The text matches the issue word for word.
- Each sentence passes the rules above; read it aloud once.
- Any sentence that states what the runtime does has been checked by the Architect.
- An e2e test that reads the old text is updated in the same change.
