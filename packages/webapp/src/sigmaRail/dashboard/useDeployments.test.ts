import { chooseDeployment, startDate } from "./useDeployments";

const dep = (deployment_id: string, holds_slot = false) => ({ deployment_id, holds_slot });

describe("which deployment is shown", () => {
  it("is the only one when there is one", () => {
    expect(chooseDeployment([dep("a")], null)).toBe("a");
  });
  it("is the one the person chose while it is still listed", () => {
    expect(chooseDeployment([dep("a", true), dep("b")], "b")).toBe("b");
    expect(chooseDeployment([dep("a", true), dep("b")], "gone")).toBe("a");
  });
  it("is the first one the runner holds a slot for, else none", () => {
    expect(chooseDeployment([dep("a"), dep("b", true), dep("c", true)], null)).toBe("b");
    expect(chooseDeployment([dep("a"), dep("b")], null)).toBeNull();
    expect(chooseDeployment([], "a")).toBeNull();
  });
});

describe("a deployment's start date", () => {
  it("is the day it was started, and unknown when no start is on record", () => {
    expect(startDate({ created_at: "2026-12-01T14:30:00Z" })).toBe("2026-12-01");
    expect(startDate({ created_at: null })).toBeNull();
  });
});
