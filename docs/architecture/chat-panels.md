# Panels in the chat: where they help and in what order

Status: **Plan**, 2026-12-24, updated 2026-12-27. This is a strategy, not a decision. Two panels are decided: the first in [0144](../adr/0144-strategy-change-panel.md), and the second in [0147](../adr/0147-backtest-report-panel.md), for a finished run and the trades in it. The order of the rest is the owner's, 2026-12-25. Nothing else here is queued; each later panel needs the owner's word and, where it changes a contract, its own record.

A chat app that supports MCP Apps can draw a small interactive panel from an MCP tool's answer. Today every SigmaRail tool answers in text, so the person reads Claude's retelling of a table, a chart or a change.

## The recommendation

1. The small test in 0144 rule 7 passed in the Claude desktop app on 2026-12-25. Panels don't draw in Claude Code on a phone; the web and the phone app's normal chat are still to be tried.
2. The strategy change panel is built (0144).
3. The backtest report and trade explainer come next ([0147](../adr/0147-backtest-report-panel.md), accepted 2026-12-27).
4. Leave the rest until one strategy paper trades ([#33](https://github.com/SigmaRail/sigmarail/issues/33) M3), then take them in the order below. None is needed for M3: Studio and the text tools already cover that path.

## How far to go: panels, or Studio itself

Claude [can now open an app beside the chat or full screen, and work inside it](https://claude.com/resources/articles/interactive-connectors-full-tool). This is a public preview (November 2026), and some parts are limited to certain organizations. So small panels are a choice, not a limit. There are three routes:

| Route | What the person gets | What stands in the way |
|---|---|---|
| **A. Small panels** | one job at a time, inside the conversation | nothing on the desktop; the web and the phone app are untried |
| **B. Studio views beside the chat** | a slot editor or a full backtest report at half width or full screen. Claude changes the draft on screen and the person sees it | every figure must come through a named MCP tool, because the view can't call Studio's own server. Side panels are for web and desktop only |
| **C. The Studio site inside Claude** | all of Studio, unchanged | [Claude's rules](https://claude.com/docs/connectors/building/mcp-apps/embedded-sites.md) refuse IP addresses and private-network names. Studio's Tailscale name is neither, so it may be accepted; the rules don't mention Tailscale. Studio can be framed, but it arrives signed out (see "Signing in"). For a private connector this is open to some organizations only |

**Start with A, and decide on B after using it.** B answers the original question best: the person and Claude working on the same loaded draft. It also makes "which strategy is open?" disappear, because the view can tell Claude what it holds. But it is a much larger build that leans on preview features, and A proves the parts it depends on. B would need its own record and the owner's decision, because it adds a second place to edit beside Studio (principle 8). **C is worth a short test, not a plan yet.** If it works it could give all of Studio for less work than B. Try Studio's address on the owner's own Tailscale network first: the documentation implies that the person's browser loads the site, so Studio may not need to be public. Tailscale Funnel is the fallback. It would put Studio's sign-in page on the public internet, which is the owner's decision. How Claude would act inside an embedded Studio is not documented.

Studio already has an [in-page bridge for agents](../../packages/webapp/src/sigmaRail/lib/studioAgentBridge.ts). It may supply some of B's actions; whether it fits version 3 strategies has not been checked.

## When a panel is worth building

A panel earns its place when the person has to **look, compare, choose or adjust**. If Claude only needs the answer to carry on, text is better: it is cheaper and Claude can reason over it.

One panel serves a job, not a tool. Eight panels would cover the product, from about 60 tools. Panel 1 is built and 2 is decided. Each of 3 to 8 needs its design agreed on an issue first; a record, if it needs one, comes in the pull request that builds it.

| Panel | What the person does in it | Tools behind it today | What has to come first |
|---|---|---|---|
| **1. Strategy change** | tick, adjust, save or discard Claude's proposed changes | trial edit, edit | built (0144) |
| **2. Backtest report and trade explainer** | read a finished run's verdict and equity curve, compare two runs, open one trade and see why it was made | report, run facts, compare | nothing; accepted in [0147](../adr/0147-backtest-report-panel.md), not built |
| **3. Screen results with a funnel** | see the matches and how many stocks each condition removes, open one stock, save the screen | query and screen previews, condition counts | nothing known |
| **4. Stock chart** | see one stock's price with the facts a rule would read | stock snapshot and summary | nothing known |
| **5. Market conditions** | see trend, breadth, McClellan, the 2-year yield and the entry gate, and what they mean for new entries | market regime, entry gate, allocation | a read for McClellan and the 2-year yield, which the regime tool doesn't return; and two open faults in these tools: [#1203](https://github.com/SigmaRail/sigmarail/issues/1203), [#1204](https://github.com/SigmaRail/sigmarail/issues/1204) |
| **6. Strategy comparison** | see what changed between two versions, beside its effect on results | compare runs; the strategy diff reads only the old format | the owner's yes to [#438](https://github.com/SigmaRail/sigmarail/issues/438), a diff for version 3 |
| **7. Paper against backtest** | see where paper trading departs from the backtest; whether it also shows state, positions and today's orders is for its record | deployment, performance | a deployment to watch (M3) |
| **8. Data health** | see the last good date of each table | readiness, which covers prices and market data only | a read that covers every table |

**An idea, not in the order:** an evidence panel, to read what supports a version and record a decision. It needs a rule on who may click first, because roles are declared, not proven ([0036](../adr/0036-risk-sign-off.md), [0037](../adr/0037-validator-gate.md)).

Two ideas join panel 1 rather than becoming panels: choosing a method to fill a slot ([#683](https://github.com/SigmaRail/sigmarail/issues/683)), and showing what a rule would admit over time ([0123](../adr/0123-alpha-portfolio-rule-results-over-time.md)).

## How they work together

The gain is in the chain, not in any one panel. Each panel tells Claude what the person picked, so the next request can be short.

- **Building a strategy.** Screen results → "use this as my universe" → strategy change → "backtest it" → backtest report → open the worst trade → "it held too long, tighten the exits" → strategy change again.
- **Evening review.** Data health → market conditions → paper against backtest → tomorrow's plan. The plan is a product goal with no tool yet.
- **Away from the desk.** The backtest report and paper against backtest are the two worth reading on a phone. Alerts stay with the phone alerts already planned; a panel only appears when the person asks.

## Guided steps

A panel can lead the person through a job one step at a time. Two parts work in the strategy change panel: a button [calls a named SigmaRail tool](../../packages/webapp/src/sigmaRail/chatPanels/chatTool.ts), and the panel [tells Claude what was picked](../../packages/webapp/src/sigmaRail/chatPanels/strategyChange/chatHost.ts), so the next message can be short.

The MCP Apps standard also lets a panel ask the chat app to post a message (`ui/message`), so a button could start Claude's next step. We haven't tried that in Claude. A guided flow needs that test first, then its own record.

## Rules for every panel

- **Text first.** The tool's answer holds the panel's data and the same facts as text (0147 rule 15). The text is complete, so clients that can't draw panels lose nothing. Claude Code is not on the published list of apps that can.
- **Same numbers as Studio.** A panel's tools use the same backend functions as Studio, and it shares Studio's components. It calculates nothing, and an unknown value reads unknown.
- **The person clicks to write.** A panel writes only through the existing named tools, and only on a click. The button says exactly what it will do, because Claude shows no prompt of its own for it. Claude may adjust what a panel shows, never press its write button. Generic GraphQL execution stays off.
- **High-stakes actions are never in a panel:** starting a deployment, liquidating, and overriding a rejection. They belong to Studio, and a panel links there.
- **Small in the conversation.** At most two buttons and about five facts before "more", readable at 320 points wide, in light and dark.
- **Learnable.** Terms open the served glossary, as in Studio ([0083](../adr/0083-served-glossary.md)).

## Signing in

- **Routes A and B need no new sign-in.** A panel never signs in itself. Its buttons call SigmaRail through the connector, which the person already approved with OAuth, and the server checks the person and tenant on every call.
- **Route C does.** Studio signs in with a browser cookie that is marked for use on its own site only, so the browser is expected to withhold it inside another site's page. Signing in again inside the frame probably wouldn't last, for the same reason.
- **If C is ever built,** the likely way is for the connector, which knows who is asking, to give the frame a one-time sign-in that expires quickly, and for Studio to keep a separate cookie valid only inside Claude. Studio would then also have to refuse to be framed by any site except Claude; today it sets no such limit. This changes how sign-in works, so it needs its own record and a security review.

## What stays as it is

- **Text only:** schemas, the data catalog, expression parsing, tenants, permissions and readiness.
- **Studio only, unless route B is built:** editing a whole strategy, large charts and long tables. The high-stakes actions named above stay out of the chat either way.
- **Files:** a large result is a download ([0143](../adr/0143-bulk-downloads-by-signed-link.md)); once that is built, a panel can show its link.

## What it costs and what could go wrong

- Each panel is one more view to keep in step with Studio. Sharing components limits that but doesn't remove it. This is the main reason for eight panels and not one per tool.
- Chat apps differ and are changing. A panel that fails to draw must leave the text answer usable.
- Panel code runs in the chat app and its data passes through it, as every tool's text answer already does.
- A panel keeps nothing when it is reopened. Anything worth keeping is saved on our server.

## Known and not known

**Known.** The MCP server version we run supports panels. It lists them only on a connection whose address ends in `?app=<name>`, so the backend's MCP proxy adds them to the plain address (0144). In the Claude desktop app, a signed-in read and save work from a panel's button ([result](https://github.com/SigmaRail/sigmarail/issues/1502#issuecomment-8069931279)).

**Tried on 2026-12-24 in a local stand-in, not in Claude.** A throwaway panel drew, and its buttons reached SigmaRail's named read and write tools; with no sign-in, both calls were refused. Studio at its private address also drew inside a frame in Chrome, but showed its sign-in page although the same browser was signed in to Studio.

**Documented by Claude, not tried by us:** Claude asks before it uses an action inside a panel; and an action fails once the panel is closed.

**Not known:** whether panels draw in Claude on the web and in the phone app's normal chat; whether Claude accepts Studio's private address; and whether this account has the preview features route B needs.
