/** Two made-up lines for the panel test: the same every time, and as uneven as a real run by session. */
export type MadeUpPoint = { date: string; strategy: number; benchmark: number };

const FIRST_MONDAY = Date.UTC(2021, 0, 4);
const DAY = 86_400_000;

/** Steps between -`drop` and 2 - `drop`, from a small fixed sequence. */
function steps(seed: number, drop: number): () => number {
  let state = seed;
  return () => {
    state = (state * 73 + 41) % 1009;
    return (2 * state) / 1009 - drop;
  };
}

/** One point for each weekday, both lines starting at 100. */
export function madeUpLines(sessions: number): MadeUpPoint[] {
  const [strategyStep, benchmarkStep] = [steps(7, 0.96), steps(11, 0.97)];
  let [strategy, benchmark] = [100, 100];
  return Array.from({ length: sessions }, (_, index) => {
    if (index > 0) {
      strategy += strategyStep();
      benchmark += benchmarkStep();
    }
    const day = Math.floor(index / 5) * 7 + (index % 5);
    return {
      date: new Date(FIRST_MONDAY + day * DAY).toISOString().slice(0, 10),
      strategy: Math.round(strategy * 100) / 100,
      benchmark: Math.round(benchmark * 100) / 100,
    };
  });
}
