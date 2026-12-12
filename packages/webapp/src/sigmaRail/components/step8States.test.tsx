import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";

import { LeftRail } from "./LeftRail";
import { RankingsTable } from "./RankingsTable";

/** The last screens on the shared loading form (#1000 step 8): each says what is loading. */
describe("the remaining loading states (#1000 step 8)", () => {
  it("the ranked stocks say what is loading, not a bare Loading…", () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <RankingsTable rows={[]} selectedTicker={null} onSelect={jest.fn()} loading />
      </QueryClientProvider>,
    );
    expect(screen.getByTestId("data-table-state")).toHaveTextContent(/^Loading the ranked stocks…$/);
    expect(screen.queryByText(/^Loading…$/)).toBeNull();
  });

  it("the screen rail names the templates and saved screens it is loading", () => {
    render(
      <LeftRail
        presets={[]}
        templates={[]}
        savedScreens={[]}
        source="ir"
        selectedPresetId=""
        selectedTemplateId={null}
        selectedSavedScreenId={null}
        onSelectPreset={jest.fn()}
        onSelectTemplate={jest.fn()}
        onSelectSaved={jest.fn()}
        loading
        savedLoading
      />,
    );
    expect(screen.getByTestId("rail-templates-state")).toHaveTextContent(/^Loading the screen templates…$/);
    expect(screen.getByTestId("rail-saved-state")).toHaveTextContent(/^Loading your saved screens…$/);
  });
});
