import { joinWords } from "./joinWords";

it("joins words as a sentence does", () => {
  expect(joinWords([])).toBe("");
  expect(joinWords(["the fields"])).toBe("the fields");
  expect(joinWords(["the fields", "your saved screens"])).toBe("the fields and your saved screens");
  expect(joinWords(["a", "b", "c"])).toBe("a, b and c");
});
