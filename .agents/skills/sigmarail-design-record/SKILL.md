---
name: sigmarail-design-record
description: Propose, update or apply SigmaRail architecture and design decisions. Use when a task changes or depends on a strategy, expression, metric, query, rule, slot or run contract, when the user makes a design decision, or when briefing a subagent on design work.
---

# SigmaRail design records

Decisions live in `docs/adr/`; living design lives in `docs/architecture/`. Both are indexed by their `README.md`.

## Load only what the task needs

- Read `docs/architecture/principles.md`, the rows of `docs/architecture/contracts.md` for your area, `docs/adr/README.md`, and only the records its index lists for that area.
- Read only the cited section of an architecture document, not the whole document.
- Treat `Proposed` records as direction under review, and `Accepted` records as binding. If code conflicts with an accepted record, report it rather than silently following either.

## When the user makes or changes a decision

1. Find the record it affects. Update a `Proposed` record in place; for an `Accepted` one, write a new record from `docs/adr/template.md` and mark the old one `Superseded by NNNN`.
2. Add the record to the index in `docs/adr/README.md` with its "read when changing" area.
3. Update the affected architecture section only if the design itself changed.
4. Commit on a branch and open or update a PR. Decisions are not final until they are in the repository.
5. When the `scope-critic` says `BUILD NOW` and the `spec-checker` finds no conflict and no owner needed (ADR 0066), set the status to `Accepted` with the date and PR number, and merge the PR once `ci-ok` passes. Don't wait for the owner. This covers PRs that change only design records, architecture docs and this skill.

A record that removes, renames or redefines part of a contract surface quotes the owner's yes with its link; the Lead cannot accept it without one (ADR 0066). A record that breaks a principle goes to the owner as one question. When the PR that builds a record merges, update its **Built** cell in the index.

Keep each record to one decision and under about 40 lines. Fill in its **Need** and **Cost** lines (ADR 0063); a record without them is sent back. Before handing it over, run the `scope-critic` agent, then the `spec-checker`, and put the critic's verdict in the PR body.

## Briefing a subagent

Give the subagent only:

- the task and its definition of done;
- the paths of the one to three relevant records and the architecture section number;
- the files or directories to read or change.

Do not paste whole design documents or conversation history into the brief. The subagent reads the cited files itself.

## Implementation work

Implementation is tracked by GitHub issues labeled `design`. Each issue and PR names the records it implements. Report any gap found during implementation as a proposed record or a PR comment, not as an undocumented code choice.
