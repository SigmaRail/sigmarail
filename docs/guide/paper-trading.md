# Paper trading

**Planned.** Paper trading isn't available yet: no strategy runs on paper. It will run in a simulated
account that the trading engine keeps itself, with pretend cash and no broker. Studio already has the
screens for it, and this is what they do today:

- **Deploy** lists what a finished backtest still needs before it can go to paper. [Run it on
  paper](getting-started.md#4-run-it-on-paper) explains what that is. Only a strategy that trades at
  the open can be deployed.
- **Deploy to paper** appears once a run has what it needs. You enter the simulated account's
  **Starting cash** in US dollars and choose its **Account type**, Cash or Margin. Studio fills in
  neither for you, and neither can be changed afterwards.
- **Start on paper** only records your request for now. The deployment waits, takes one of the two
  [slots](glossary.md#deployment_slots), and would start once paper trading is turned on. If you
  don't want that, open the deployment on Deploy and press **Stop**. That frees the slot at once,
  though its status may go on saying "Stopping".
- **Monitor** lists your deployments, with each one's status and when it was last heard from. Select
  one to open it on Deploy.

Know what **Stop** does before you rely on it. It sells nothing, and the deployment's cash,
positions and open orders are saved. While it is stopped nothing fills, so its stops don't sell
either. **Start again** goes on from the saved account, and an open order whose time passed while it
was stopped expires. **Stop and sell** cancels the waiting orders and protective stops, sells every
position at the next minute's price of a regular session, and then stops.

See [Paper trading](glossary.md#paper_trading), [What paper trading can't tell
you](glossary.md#paper_trading_limits), [Promotion](glossary.md#promotion) and [Stop a
deployment](glossary.md#deployment_stop) in the glossary.
