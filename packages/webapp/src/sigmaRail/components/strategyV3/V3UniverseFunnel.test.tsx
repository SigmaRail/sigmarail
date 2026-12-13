/**
 * #1141 review, #1142: the query editor's counts on a new session never carry the failure of the
 * session before. Only the network is mocked.
 */
import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { fetchUniverseFunnel } from "../../api/universeFunnel";
import { screenDocument } from "./screenDocument";
import { UniverseFunnelProvider, usePublishFunnelTarget, useUniverseQueryCounts } from "./V3UniverseFunnel";
import type { V3Document, V3Query } from "./v3Document";

jest.mock("../../api/universeFunnel", () => ({
  fetchUniverseFunnel: jest.fn(),
  UniverseFunnelError: class UniverseFunnelError extends Error {},
}));

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const example = JSON.parse(readFileSync(join(SPEC, "examples/v3/trend-template-breakout.json"), "utf-8")) as V3Document;
const DOC = screenDocument(example.universe.query as V3Query);

/** Every state the editor's counts passed through, in order. */
const seen: { asOf: string | null; failed: boolean; fetching: boolean }[] = [];

function Counts({ asOf }: { asOf: string }) {
  usePublishFunnelTarget(DOC, "doc-1", asOf);
  const counts = useUniverseQueryCounts();
  if (counts) seen.push({ asOf: counts.asOf, failed: counts.failed, fetching: counts.fetching });
  return <span data-testid="state">{counts ? `${counts.asOf} ${counts.failed ? "failed" : counts.fetching ? "counting" : "counted"}` : "none"}</span>;
}

test("a new session's counts start as counting, never as the last session's failure", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  jest.mocked(fetchUniverseFunnel).mockImplementation(async (_doc, asOf) => {
    if (asOf === "2026-11-26") throw new Error("Gateway Timeout");
    return new Promise(() => undefined);
  });
  const tree = (asOf: string) => (
    <QueryClientProvider client={client}>
      <UniverseFunnelProvider doc={DOC}>
        <Counts asOf={asOf} />
      </UniverseFunnelProvider>
    </QueryClientProvider>
  );
  const view = render(tree("2026-11-26"));
  await waitFor(() => expect(screen.getByTestId("state")).toHaveTextContent("2026-11-26 failed"));

  seen.length = 0;
  view.rerender(tree("2026-11-27"));
  await waitFor(() => expect(screen.getByTestId("state")).toHaveTextContent("2026-11-27 counting"));
  // Not one render on 27 Nov showed 26 Nov's failure.
  expect(seen.filter((s) => s.asOf === "2026-11-27")).not.toHaveLength(0);
  expect(seen.filter((s) => s.asOf === "2026-11-27" && s.failed)).toEqual([]);
});
