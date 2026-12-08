import { defaultRunId, failureWords, withoutLocalPaths } from "./runFailureWords";

const TRACEBACK = `Traceback (most recent call last):
  File "/Users/someone/FinanceProjects/sigmarail/src/sigmarail_lab/v3/runtime.py", line 440, in decide
    raise NotRunnable(msg)
sigmarail_lab.v3.runtime.NotRunnable: 2026-09-02: no Execution rule matched the AAA target of 22 shares`;

describe("failed runs in words (#567)", () => {
  it("gives one sentence and a next step, with the traceback for Details and no local path", () => {
    const words = failureWords(TRACEBACK);
    expect(words.sentence).toBe("The strategy stopped with an error while the backtest ran.");
    expect(words.next).toMatch(/execution log/);
    expect(words.details).toContain("NotRunnable: 2026-09-02: no Execution rule matched");
    expect(words.details).toContain("…/runtime.py");
    expect(words.details).not.toMatch(/\/Users\/|someone|FinanceProjects/);
  });

  it("names the engine's exit code instead of 'lean exited rc=1'", () => {
    expect(failureWords("lean exited rc=1")).toMatchObject({
      sentence: "The backtest engine stopped with an error (exit code 1).",
      next: "Open the execution log to see the error, then run it again.",
    });
    expect(failureWords("lean exited rc=137").sentence).toBe("The backtest ran out of memory and was stopped.");
  });

  it("says what to do for the worker's own reasons", () => {
    expect(failureWords("Cancelled by user").sentence).toBe("This run was cancelled.");
    expect(
      failureWords("Stopped because the backtest worker restarted while this job was running (worker w1 started at x).").next,
    ).toBe("Submit the backtest again.");
    expect(failureWords("Queued version 3 backtest is missing its run spec.").next).toBe("Submit it again from the strategy.");
    expect(failureWords("Backtest result persistence failed: timeout").sentence).toMatch(/could not be saved/);
    // There is no support desk: the next step is something the person can do (#596).
    expect(failureWords("Backtest result persistence failed: timeout").next).not.toMatch(/support/i);
    expect(failureWords("Backtest result persistence failed: timeout").next).toMatch(/execution log/);
  });

  it("falls back to a plain sentence, and says when nothing was recorded", () => {
    expect(failureWords("something odd")).toEqual({
      sentence: "The run stopped with an error.",
      next: "See the details below or open the execution log.",
      details: "something odd",
    });
    expect(failureWords(null)).toMatchObject({ details: null, next: "Open the execution log." });
  });

  it("cuts local paths of every kind to their file name", () => {
    expect(withoutLocalPaths("at /home/runner/work/x/algo.py and C:\\Users\\a\\b.cs")).toBe("at …/algo.py and …/b.cs");
    expect(withoutLocalPaths("see /private/tmp/lean/out/log.txt.")).toBe("see …/log.txt.");
    expect(withoutLocalPaths('File "/Users/Mark Diggory/code/a.py", line 3')).toBe('File "…/a.py", line 3');
    expect(withoutLocalPaths("at C:\\Users\\Bob Smith\\a.cs")).toBe("at …/a.cs");
    expect(withoutLocalPaths("~/code/a.py /LeanCLI/main.py /data/equity/x.csv")).toBe("…/a.py …/main.py …/x.csv");
    expect(withoutLocalPaths("in /Lean/Launcher/Program.cs:line 12")).toBe("in …/Program.cs:line 12");
    expect(withoutLocalPaths("see https://host/home/x and/or rc=1")).toBe("see https://host/home/x and/or rc=1");
    expect(withoutLocalPaths("-v /Users/mark/data:/Users/mark/out")).toBe("-v …/data:…/out");
    expect(withoutLocalPaths("PATH=/usr/bin:/Users/mark/bin")).toBe("PATH=…/bin:…/bin");
    expect(withoutLocalPaths("path /home/mark/ is a dir")).toBe("path …/ is a dir");
    expect(withoutLocalPaths("Cannot write to /Users/bob because disk is full")).toBe("Cannot write to …/ because disk is full");
    expect(withoutLocalPaths("C:\\Users\\bob and /users/A B/x/f.py")).toBe("…/ and …/f.py");
    expect(withoutLocalPaths("read /Users/mark/a.csv then failed in step 2/3")).toBe("read …/a.csv then failed in step 2/3");
    expect(withoutLocalPaths("in /app/run.py line 3 and then the 1/2 ran")).toBe("in …/run.py line 3 and then the 1/2 ran");
  });
});

describe("what the Backtests list opens on (#567)", () => {
  it("opens the newest finished run, never a failed or running one", () => {
    const runs = [
      { run_id: "failed-new", status: "failed" },
      { run_id: "running", status: "running" },
      { run_id: "done-1", status: "done" },
      { run_id: "done-0", status: "done" },
    ];
    expect(defaultRunId(runs)).toBe("done-1");
    expect(defaultRunId([{ run_id: "f", status: "failed" }])).toBeNull();
    expect(defaultRunId([])).toBeNull();
  });
});
