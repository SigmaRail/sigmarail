import { toExternalChartSymbol } from "./externalChartSymbol";

test.each([
  ["an ordinary share", "AAPL", "NASDAQ", "NASDAQ:AAPL"],
  ["a class share, as it is stored", "BRK.B", "NYSE", "NYSE:BRK.B"],
  ["a preferred share with a series letter", "T-PC", "NYSE", "NYSE:T/PC"],
  ["a preferred share with no series letter", "DCOM-P", "NASDAQ", "NASDAQ:DCOM/P"],
  ["a preferred share whose exchange isn't known", "T-PC", null, "T/PC"],
  ["a fund that has its own exchange", "SPY", "NYSEARCA", "AMEX:SPY"],
  ["another suffix that starts with a dash", "EMQ-CL", "NYSE", "NYSE:EMQ-CL"],
])("%s", (_, ticker, exchange, symbol) => {
  expect(toExternalChartSymbol(ticker, exchange)).toBe(symbol);
});
