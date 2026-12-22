import { loadOpenPanels, OPEN_PANELS_KEY, saveOpenPanels } from "./openPanels";

beforeEach(() => window.localStorage.clear());
afterEach(() => jest.restoreAllMocks());

const refuse = () => {
  throw new DOMException("The operation is insecure.", "SecurityError");
};

test("the panels left open are open again", () => {
  saveOpenPanels(["growth", "ownership"]);
  expect(loadOpenPanels()).toEqual(["growth", "ownership"]);
});

test.each([
  ["nothing is saved", null],
  ["what is saved can't be read", "{growth"],
  ["what is saved isn't a list", '{"growth":true}'],
  ["what is saved is a word", '"growth"'],
])("every panel starts closed when %s", (_, saved) => {
  if (saved !== null) window.localStorage.setItem(OPEN_PANELS_KEY, saved);
  expect(loadOpenPanels()).toEqual([]);
});

test("a saved panel that the page doesn't close is left out", () => {
  window.localStorage.setItem(OPEN_PANELS_KEY, '["valuation","growth","no such panel",3]');
  expect(loadOpenPanels()).toEqual(["growth"]);
});

test("a browser that keeps nothing starts every panel closed, and one still opens for this view", () => {
  jest.spyOn(Storage.prototype, "getItem").mockImplementation(refuse);
  jest.spyOn(Storage.prototype, "setItem").mockImplementation(refuse);
  expect(loadOpenPanels()).toEqual([]);
  expect(() => saveOpenPanels(["growth"])).not.toThrow();
});
