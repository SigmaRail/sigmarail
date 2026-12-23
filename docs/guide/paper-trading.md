# Paper trading

**Planned.** The full page isn't written yet. This is what Studio does today:

- **Deploy** starts a strategy on a paper account from a finished backtest, and lists what the run
  still needs first. [Run it on paper](getting-started.md#4-run-it-on-paper) explains the approvals.
  Only a strategy that trades at the open can run on paper.
- **Monitor** lists your paper deployments, with each one's status and when it was last heard from.
  Select one to open it on Deploy.
- **Deploy** also shows a deployment's alerts, how many positions it has open, and its sessions.
  Open a session's record to see its orders. Studio doesn't list the holdings: see those in your
  broker's paper account.
- **Stop**, on Deploy, leaves the positions and orders at the broker. **Stop and sell everything**
  cancels every open order in that paper account and sells every position there, including any this
  strategy didn't buy.

See [Paper trading](glossary.md#paper_trading), [Promotion](glossary.md#promotion) and
[Stop and sell everything](glossary.md#stop_and_sell) in the glossary.
