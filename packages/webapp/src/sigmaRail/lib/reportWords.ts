/**
 * A backtest report highlight as Studio shows it (#536). The report keeps "Model ir_id: <id>" as
 * it returns it to every client, MCP included; Studio names it in plain words.
 */
export function highlightWords(highlight: string): string {
  return highlight.replace(/^Model ir_id:\s*/, "Strategy ID: ");
}
