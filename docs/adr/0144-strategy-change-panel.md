# 0144. A strategy change is tried without saving, shown as a panel in the chat, and saved only when the person clicks Save

- **Status:** Proposed. Not built; the build waits for the owner's word and for the test in rule 8
- **Date:** 2026-12-24
- **Context doc:** [strategy-editing.md](../architecture/strategy-editing.md); the wider plan is [chat-panels.md](../architecture/chat-panels.md). Refines [0054](0054-slot-authoring-facts.md) rule 6. Applies [0026](0026-shared-strategy-editing.md) rules 3, 5 and 6, [0029](0029-application-boundaries.md) and [0066](0066-contract-changes-and-principles.md).
- **Need:** owner request, 2026-12-24, quoted on this record's pull request. It is not on the path to [#33](https://github.com/SigmaRail/sigmarail/issues/33) M3, so accepting this record does not queue a build: that needs the owner's word, and before M3 an exception to [0066](0066-contract-changes-and-principles.md) rule 4.
- **Cost:** no table, no stored rows, no populate time. One service function, one GraphQL query and one MCP tool; one panel to build, ship in the `mcp-server` image and keep working as chat apps change.

## Decision

1. **A trial edit runs the real edit without the save.** A new read-only query, `TrySigmaRailStrategyEdit`, takes what `EditSigmaRailStrategy` takes: tenant, strategy, expected hash and operations. It makes the same access and hash checks and applies the same operations through one shared function, so the two can't disagree. It writes nothing, not even a history entry. It is a query, not a flag on the edit, so the list of allowed writes still names every write.
2. **It returns before and after:** each touched rule's served description, the diagnostics, `runnable`, and which requirements are newly met or still open. It also returns the operations and the hash they apply to.
3. **The panel shows that answer** as one line per change, grouped by slot, under the strategy's name and "Not saved". The person can untick a change, or alter a value the change already sets. Either one runs the trial again. If a remaining change depended on an unticked one, the panel shows the server's refusal beside it. The panel never fills in a value of its own. While it is open, Claude can change the same proposal ("drop the second one") through one panel action, where the chat app allows that; elsewhere Claude runs a new trial. That action never saves.
4. **Only the person's click saves.** Claude's documentation says a button's tool call [shows no approval prompt](https://claude.com/docs/connectors/building/mcp-apps/app-tools.md), so the button is the confirmation: it names the strategy and the number of changes, and nothing saves on opening or on a timer. Save sends the operations still ticked to the existing `EditSigmaRailStrategy`, with the hash the trial used. If someone else saved in between, the save is refused as today, and the panel says the strategy has changed and offers to try again on the new version. Discard sends nothing.
5. **Undo is a new save of the document the panel replaced** (0026 rule 6), against the current hash. It is offered only until something else is saved. Browsing or restoring older versions is not included.
6. **The answer is complete as text.** A client that can't draw panels gets the same content and saves as today, when the person asks. Claude is told which changes are ticked and whether they were saved, so the conversation can go on from there. A panel that is reopened starts over: it runs its trial again, and says so if the strategy has changed since.
7. **The panel holds no rules.** Its source sits with Studio's in `packages/webapp` and reuses its components; the built file ships with `mcp-server`. It calls only named SigmaRail tools. Generic GraphQL execution stays off, and the panel loads nothing from another site. It can't start a run or a deployment, or record a sign-off.
8. **A small test comes first.** On the test account, a throwaway panel must show that it draws, and that a button can call a named read tool and a named write tool, with generic execution off, through the gateway, in Claude on the web, on the desktop and on a phone. If a button can't save, Save instead puts the request in the chat for Claude to carry out. If panels don't draw reliably, only rules 1, 2 and 6 are built.

## Why

Today an agent can check a whole document without saving, but the edit tool always saves. So the person approves a description of a change, not its result. Studio could show the proposal instead, as 0054 rule 6 planned, but the request is made in the chat, and the person would have to switch to Studio to answer it. That Studio view stays deferred ([0064](0064-defer-unneeded-scope.md)); this record moves the same "accept before it applies" rule to where the request is made.

A flag on the edit tool was rejected: one tool would then either write or not, so a chat app couldn't treat trials as safe, and a forgotten flag would save.

## Consequences

- Adds one operation to the "GraphQL operations and SigmaRail MCP tools" surface; changes no Spec field and no existing tool.
- An agent can still save directly when the person asks for that (0026 rule 5). The server can't tell a click from an agent's call, so rule 4 binds the panel, not every client.
- Separate records if wanted: changing one condition inside a rule, version history, and Claude knowing what is open in Studio. A method list waits for [#683](https://github.com/SigmaRail/sigmarail/issues/683).
- **Not verified:** everything rule 8 tests. The documentation lets a panel call its own server's tools but doesn't say whether Claude limits writes; panel actions are in public preview and may not be on for every account. Also unknown is whether the server version we run can attach a panel to an existing kind of tool or needs a newer one ([#1159](https://github.com/SigmaRail/sigmarail/issues/1159)).
