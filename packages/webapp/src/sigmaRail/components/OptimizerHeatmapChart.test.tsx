import { fireEvent, render, screen } from "@testing-library/react";

import { THEMES, tokenContrast } from "../../tests/utils/tokenContrast";
import type { OptimizerHeatmapData } from "../types";
import { OptimizerHeatmapChart } from "./OptimizerHeatmapChart";

const row = (values: number[]) => [values];
const heatmap = {
  param_x_name: "length",
  param_x_values: [1, 2, 3, 4, 5, 6],
  param_y_name: null,
  param_y_values: [],
  sharpe_matrix: row([-0.4, 0.2, 0.6, 1.3, 2, 2.6]),
  return_matrix: row([-0.1, 0.02, 0.1, 0.2, 0.4]),
  drawdown_matrix: row([0.3, 0.1, 0.06, 0.02]),
  run_id_matrix: row([1, 2, 3, 4, 5, 6]).map((ids) => ids.map(String)),
} as unknown as OptimizerHeatmapData;

const TOKEN: Record<string, string> = { ink: "foreground", "ink-muted": "muted-foreground", surface: "background", "surface-raised": "card" };
const token = (classes: string, kind: "bg" | "text") => {
  const names = [...classes.matchAll(new RegExp(`(?:^| )${kind}-([a-z][a-z/0-9-]*)`, "g"))].map(([, name]) => name);
  const name = names.find((candidate) => !/^(center|sm|xs)$/.test(candidate)) ?? "";
  return TOKEN[name] ?? name;
};

/** The fill and text of each tier, worst result first, as the cells paint them. */
const tiers = (tab: string, values: string[]) => {
  render(<OptimizerHeatmapChart heatmap={heatmap} />);
  fireEvent.mouseDown(screen.getByRole("tab", { name: tab }), { button: 0 });
  return values.map((value) => {
    const { className } = screen.getByRole("button", { name: value });
    return { fill: token(className, "bg"), text: token(className, "text") };
  });
};

const METRICS: [string, string[]][] = [
  ["Sharpe Ratio", ["\u22120.40", "0.20", "0.60", "1.30", "2.00", "2.60"]],
  ["Total Return", ["\u221210.0%", "2.0%", "10.0%", "20.0%", "40.0%"]],
  ["Max Drawdown", ["30.0%", "10.0%", "6.0%", "2.0%"]],
];

describe.each(METRICS)("%s", (tab, values) => {
  it("gives every tier its own fill", () => {
    const fills = tiers(tab, values).map(({ fill }) => fill);
    expect(new Set(fills).size).toBe(values.length);
  });

  it.each(THEMES)("steps clearly and reads at 4.5:1 or better on every tier in %s", (theme) => {
    const cells = tiers(tab, values);
    for (const { fill, text } of cells) expect(tokenContrast(theme, text, fill)).toBeGreaterThanOrEqual(4.5);
    const good = ["card", ...cells.map(({ fill }) => fill).filter((fill) => fill.startsWith("positive"))];
    good.slice(1).forEach((fill, i) => expect(tokenContrast(theme, fill, good[i])).toBeGreaterThanOrEqual(1.1));
  });
});
