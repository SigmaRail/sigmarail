/** The layout observers jsdom lacks. */

type Observed = { report: ResizeObserverCallback; elements: Set<Element> };

/** Every ResizeObserver made since `stubBrowserLayout`; a disconnected one observes no elements. */
export const resizeObservers: Observed[] = [];

export function stubBrowserLayout() {
  resizeObservers.length = 0;
  window.matchMedia = jest.fn().mockReturnValue({ matches: false, addEventListener: jest.fn(), removeEventListener: jest.fn() });
  window.ResizeObserver = class {
    private readonly observed: Observed;
    constructor(report: ResizeObserverCallback) {
      this.observed = { report, elements: new Set() };
      resizeObservers.push(this.observed);
    }
    observe(element: Element) {
      this.observed.elements.add(element);
    }
    unobserve(element: Element) {
      this.observed.elements.delete(element);
    }
    disconnect() {
      this.observed.elements.clear();
    }
  };
}

/** Reports a new size for every element observed now. */
export function resizeAll(width: number, height: number) {
  for (const { report, elements } of resizeObservers) {
    const entries = [...elements].map((target) => ({ target, contentRect: { width, height } }) as ResizeObserverEntry);
    if (entries.length > 0) report(entries, {} as ResizeObserver);
  }
}
