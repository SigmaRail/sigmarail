import { act, render } from "@testing-library/react";

import { resizeAll, stubBrowserLayout } from "../../../tests/mocks/browserLayout";
import { MadeUpCharts } from "./MadeUpCharts";

beforeAll(stubBrowserLayout);

/** A 320-point panel less its 12 points of padding on each side. */
function drawn() {
  const { container } = render(<MadeUpCharts />);
  act(() => resizeAll(296, 180));
  return container;
}
const points = (path: Element) => path.getAttribute("d")!.split(/[ML]/).length - 1;

it("draws both lines of both charts with every session, inside the width of a narrow phone", () => {
  const container = drawn();
  expect(Array.from(container.querySelectorAll("path.recharts-line-curve"), points)).toEqual([250, 250, 1000, 1000]);
  expect(Array.from(container.querySelectorAll("svg.recharts-surface"), (svg) => svg.getAttribute("width"))).toEqual(["296", "296"]);
});

it("tells the lines apart by dash as well as colour, and names each in words", () => {
  const container = drawn();
  expect(Array.from(container.querySelectorAll("path.recharts-line-curve"), (path) => path.getAttribute("stroke-dasharray"))).toEqual([
    null, "5 3", null, "5 3",
  ]);
  expect(Array.from(container.querySelectorAll("h3, figcaption span"), (node) => node.textContent)).toEqual([
    "250 sessions", "Made-up strategy", "Made-up benchmark",
    "1,000 sessions", "Made-up strategy", "Made-up benchmark",
  ]);
});

it("puts at most four dates on an axis, and says the lines are made up", () => {
  const container = drawn();
  // Sessions 31, 93, 156 and 218 of 250, then 125, 375, 625 and 875 of 1,000.
  expect(Array.from(container.querySelectorAll(".recharts-xAxis-tick-labels .recharts-cartesian-axis-tick-label"), (node) => node.textContent)).toEqual([
    "Feb 2021", "May 2021", "Aug 2021", "Nov 2021",
    "Jun 2021", "Jun 2022", "May 2023", "May 2024",
  ]);
  expect(container.querySelector("p")?.textContent).toBe(
    "These lines are made up. They are not a backtest, and SigmaRail was not asked for them.",
  );
});
