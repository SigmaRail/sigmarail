import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import * as evidenceApi from "../api/evidence";
import * as owner from "../lib/workspaceOwner";
import { VersionRecords } from "./VersionRecords";

jest.mock("../api/evidence");
jest.mock("../lib/workspaceOwner");

const records: evidenceApi.StrategyEvidence = {
  versions: [{ content_hash: "hash0001xyz", standing_sign_off_id: null, standing_decision: "reject", standing_decision_id: "d2", rejection_overridden: false }],
  sign_offs: [
    {
      sign_off_id: "s1", content_hash: "hash0001xyz", withdrawn: true, label: "Risk desk", recorded_by: "Pat Lee", limits: { max_drawdown_pct: 20 },
      rationale: "Limits fit the account.", recorded_at: "2026-12-10T09:00:00Z",
      withdrawal: { withdrawal_id: "w1", reason: "Drawdown limit too loose.", label: "Risk desk", recorded_at: "2026-12-11T09:00:00Z" },
    },
  ],
  decisions: [
    { decision_id: "d1", content_hash: "hash0001xyz", decision: "reject", reasons: ["Old reason"], label: "Validator", recorded_at: "2026-12-09T09:00:00Z",
      overrides: [{ override_id: "o1", rejection_id: "d1", reason: "Checked by hand.", recorded_at: "2026-12-09T12:00:00Z" }] },
    { decision_id: "d2", content_hash: "hash0001xyz", decision: "reject", reasons: ["Costs not stated", "One run only"], label: "Validator",
      run_ids: ["r1"], recorded_at: "2026-12-10T15:00:00Z", overrides: [] },
  ],
};

function renderRecords(isOwner: boolean, evidence = records) {
  jest.mocked(owner.useIsWorkspaceOwner).mockReturnValue(isOwner);
  jest.mocked(evidenceApi.fetchStrategyEvidence).mockResolvedValue(evidence);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <VersionRecords irId="s1" contentHash="hash0001xyz" />
    </QueryClientProvider>,
  );
}

describe("a version's sign-offs and decisions (#934)", () => {
  it("lists sign-offs, withdrawals, decisions with reasons and overrides, newest first, with who recorded each", async () => {
    renderRecords(false);
    // A standing rejection opens the list.
    const list = await screen.findByTestId("version-record-list");
    expect(screen.getByTestId("version-standing")).toHaveTextContent("Risk's sign-off was withdrawn; the Validator rejected it.");
    const items = within(list).getAllByRole("listitem").filter((li) => li.dataset.testid?.startsWith("record-"));
    expect(items.map((li) => li.dataset.testid)).toEqual(["record-decision", "record-sign-off", "record-decision"]);
    expect(items[0]).toHaveTextContent(/Validator rejected.*by Validator.*1 run examined.*stands/);
    expect(items[0]).toHaveTextContent("Costs not stated");
    expect(items[1]).toHaveTextContent(/Risk signed off.*by Pat Lee \(Risk desk\).*withdrawn/);
    expect(items[1]).toHaveTextContent("Limits: max_drawdown_pct 20");
    expect(within(items[1]!).getByTestId("record-withdrawal")).toHaveTextContent(/Withdrawn.*by Risk desk.*Drawdown limit too loose\./);
    expect(within(items[2]!).getByTestId("record-override")).toHaveTextContent(/Owner overrode it.*Checked by hand\./);
    expect(screen.getByTestId("override-owner-only")).toHaveTextContent("Only the workspace's owner can override it.");
    expect(screen.queryByRole("button", { name: "Override this rejection" })).toBeNull();
  });

  it("lets the owner override the standing rejection with a written reason, after a confirm", async () => {
    jest.mocked(evidenceApi.overrideValidatorRejection).mockResolvedValue({ override_id: "o2", rejection_id: "d2", reason: "r", recorded_at: "x" });
    renderRecords(true);
    // Only the standing rejection offers it; the overridden one doesn't.
    fireEvent.click(await screen.findByRole("button", { name: "Override this rejection" }));
    const override = screen.getByRole("button", { name: "Override" });
    expect(override).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/Why you're overriding it/), { target: { value: "Costs are stated in the run's settings." } });
    fireEvent.click(override);
    expect(screen.getByTestId("override-confirm")).toHaveTextContent(
      /^Override the Validator's rejection of this version\? A finished run of it with its trading costs stated can then start on paper, although the Validator rejected it\. The override is recorded with your reason and stays on the record\./,
    );
    expect(evidenceApi.overrideValidatorRejection).not.toHaveBeenCalled();
    // Once the refetch shows the override, the list stays open on the owner's entry (#934 review).
    jest.mocked(evidenceApi.fetchStrategyEvidence).mockResolvedValue({
      ...records,
      versions: [{ ...records.versions[0]!, rejection_overridden: true }],
      decisions: records.decisions.map((d) =>
        d.decision_id === "d2" ? { ...d, overrides: [{ override_id: "o2", rejection_id: "d2", reason: "Costs are stated in the run's settings.", recorded_at: "2026-12-11T12:00:00Z" }] } : d,
      ),
    });
    fireEvent.click(screen.getByRole("button", { name: "Yes, override it" }));
    await waitFor(() => expect(evidenceApi.overrideValidatorRejection).toHaveBeenCalledWith("d2", "Costs are stated in the run's settings."));
    expect((await screen.findByTestId("override-recorded")).textContent).toBe(
      "Override recorded. The Validator's rejection no longer stops this version from starting on paper.",
    );
    await waitFor(() => expect(screen.getAllByTestId("record-override")).toHaveLength(2));
    expect(screen.getByTestId("version-record-list")).toBeTruthy();
    expect(screen.getByTestId("override-recorded")).toBeTruthy();
  });

  it("with no standing Risk sign-off, the opened records say paper doesn't need one (ADR 0149)", async () => {
    renderRecords(false);
    expect((await screen.findByTestId("paper-without-sign-off")).textContent).toBe("Paper trading doesn't need Risk's sign-off.");
    fireEvent.click(screen.getByRole("button", { name: "Hide records" }));
    expect(screen.queryByTestId("paper-without-sign-off")).toBeNull();
  });

  it("with a standing Risk sign-off, the opened records don't add that line", async () => {
    renderRecords(false, { ...records, versions: [{ ...records.versions[0]!, standing_sign_off_id: "s1" }] });
    await screen.findByTestId("version-record-list");
    expect(screen.queryByTestId("paper-without-sign-off")).toBeNull();
  });

  it("says a refused override and keeps the reason", async () => {
    jest.mocked(evidenceApi.overrideValidatorRejection).mockRejectedValue(new Error("Only the workspace's owner may override a Validator rejection."));
    renderRecords(true);
    fireEvent.click(await screen.findByRole("button", { name: "Override this rejection" }));
    fireEvent.change(screen.getByLabelText(/Why you're overriding it/), { target: { value: "Reason" } });
    fireEvent.click(screen.getByRole("button", { name: "Override" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, override it" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The override wasn't recorded: Only the workspace's owner may override");
    expect(screen.getByLabelText(/Why you're overriding it/)).toHaveValue("Reason");
  });
});

describe("the version is named by when it was saved (#1035)", () => {
  it("dates the strategy's current version even when it has no sign-off or decision yet", async () => {
    jest.mocked(owner.useIsWorkspaceOwner).mockReturnValue(false);
    jest.mocked(evidenceApi.fetchStrategyEvidence).mockResolvedValue({
      versions: [],
      sign_offs: [],
      decisions: [],
      current_content_hash: "hash0001xyz",
      current_saved_at: new Date(2026, 11, 10, 23, 26).toISOString(),
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <VersionRecords irId="s1" contentHash="hash0001xyz" />
      </QueryClientProvider>,
    );
    expect(await screen.findByText(/^on version saved 10 Dec 2026, 23:26:$/)).toBeInTheDocument();
  });

  it("reads the version's first save, with its id in the hover", async () => {
    jest.mocked(owner.useIsWorkspaceOwner).mockReturnValue(false);
    jest.mocked(evidenceApi.fetchStrategyEvidence).mockResolvedValue({
      ...records,
      versions: [{ ...records.versions[0]!, saved_at: new Date(2026, 11, 10, 23, 26).toISOString() }],
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <VersionRecords irId="s1" contentHash="hash0001xyz" />
      </QueryClientProvider>,
    );
    const line = await screen.findByText(/^on version saved/);
    expect(line).toHaveTextContent(/^on version saved 10 Dec 2026, 23:26:$/);
    expect(line).toHaveAttribute("title", "Version id: hash0001xyz");
  });

  it("says the save time isn't on record when none is served", async () => {
    renderRecords(false);
    expect(await screen.findByText(/^on version \(save time not on record\):$/)).toBeInTheDocument();
  });
});
