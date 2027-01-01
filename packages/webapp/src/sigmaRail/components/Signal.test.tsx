import { render, screen } from "@testing-library/react";
import { Signal, SIGNAL_WORD, type SignalTone } from "./Signal";

const TONES: [SignalTone, string, string][] = [
  ["positive", "Positive", "text-positive"],
  ["caution", "Caution", "text-caution"],
  ["negative", "Negative", "text-negative"],
  ["unknown", "Unknown", "text-ink-muted"],
];

describe.each(TONES)("a %s signal", (tone, word, color) => {
  it("shows an icon and its own word in its colour", () => {
    const { container } = render(<Signal tone={tone} />);
    const signal = container.querySelector(`[data-tone="${tone}"]`)!;
    expect(signal.textContent).toBe(word);
    expect(SIGNAL_WORD[tone]).toBe(word);
    expect(signal).toHaveClass(color);
    expect(signal.querySelectorAll("svg[aria-hidden='true']")).toHaveLength(1);
  });

  it.each(["", null, false])("falls back to its word when given %p", (empty) => {
    const { container } = render(<Signal tone={tone}>{empty}</Signal>);
    expect(container.textContent).toBe(word);
  });
});

it("shows the caller's words in place of its own, still with the icon", () => {
  const { container } = render(<Signal tone="negative" size="md">Below its 200-day average</Signal>);
  expect(container.textContent).toBe("Below its 200-day average");
  expect(screen.queryByText("Negative")).toBeNull();
  expect(container.querySelectorAll("svg")).toHaveLength(1);
});

it("draws a different icon for each tone", () => {
  const drawings = TONES.map(([tone]) => render(<Signal tone={tone} />).container.querySelector("svg")!.innerHTML);
  expect(new Set(drawings).size).toBe(4);
});
