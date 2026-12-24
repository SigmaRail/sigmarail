# Working with an AI agent

An AI app, such as Claude or ChatGPT, can use SigmaRail through SigmaRail MCP. You choose what
each app may do.

## Choose what an app may do

Open your profile and find **Connected apps**. An app appears there the first time it uses
SigmaRail. Each app has its own switches, in two groups:

- **Can see:** market data; strategies and backtests; paper trading; organization settings.
- **Can change:** save strategies and screens; run and cancel backtests; record decisions; stop
  paper trading.

A new app starts with everything on except organization settings. A change applies to the app's
next request. An app can never do more than you can: your own role still applies.

**Disconnect** stops an app from getting anything from SigmaRail. **Allow again** gives it back the
same permissions as before.

## What no app can do

No app can change these permissions, your sign-in or security settings, billing or your
organization, start paper trading, sell positions, or override a Validator rejection. You do those
in SigmaRail yourself.

## See what an app changed

When your organization has activity logging on, the activity log lists each change with the name of
the app that made it.

## Planned

This page will also cover:

- connecting an AI app to SigmaRail MCP;
- what an agent is useful for: looking up stocks, previewing screens, drafting and validating
  strategies, and running backtests for you to review;
- reviewing an agent's edits to a strategy you are also editing in Studio.
