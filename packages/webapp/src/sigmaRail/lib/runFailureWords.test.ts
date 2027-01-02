import { defaultRunId, failureWords, withoutLocalPaths } from "./runFailureWords";

const TRACEBACK = `Traceback (most recent call last):
  File "/Users/someone/FinanceProjects/sigmarail/src/sigmarail_lab/v3/runtime.py", line 440, in decide
    raise NotRunnable(msg)
sigmarail_lab.v3.runtime.NotRunnable: 2026-09-02: no Execution rule matched the buy order for AAA (holding 0 shares, target 22 shares), so the run stopped. Check should have found this before the run. Add an Execution rule with the condition “Order side equals buy”, save the strategy and run it again.`;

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

  it("says a memory kill needs a smaller run, wherever it was recorded (#1331)", () => {
    for (const error of [
      "The run was stopped because the backtest worker ran out of memory (the system reported an out-of-memory kill). The job's last update was 2026-12-19T22:14:45. Running it again unchanged may end the same way. Shorten the date range or narrow the universe to use less memory, then submit the backtest again.",
      "lean exited rc=1: LEAN's container was killed for memory (OOMKilled, exit code 137) after: Launching analysis.",
      "lean exited rc=1: Docker reported an out-of-memory kill in LEAN's container, exit code 137.",
      "Backtest result persistence failed: Docker reported an out-of-memory kill",
    ]) {
      expect(failureWords(error)).toEqual({
        sentence: "The backtest ran out of memory and was stopped.",
        next: "Shorten the date range or narrow the universe, then run it again.",
        details: error,
      });
    }
  });

  it("names a full disk wherever the run met it, but not ClickHouse's own (#1331)", () => {
    for (const error of [
      "Backtest worker failed: OSError: [Errno 28] No space left on device",
      "Backtest result persistence failed: OSError: [Errno 28] No space left on device",
      "lean exited rc=1: System.IO.IOException: No space left on device",
    ]) {
      expect(failureWords(error)).toEqual({
        sentence: "The backtest ran out of disk space and stopped.",
        next: "Free disk space where backtests run, shorten the date range or narrow the universe, then run it again.",
        details: error,
      });
    }
    expect(
      failureWords("Backtest result persistence failed: DatabaseError: Received ClickHouse exception, code: 243: No space left on device").sentence,
    ).toBe("The backtest finished, but its results could not be saved.");
  });

  it("says a run without LEAN's own files was refused, and what to do (#1541)", () => {
    const refusal =
      "This backtest didn't start because LEAN's market hours file or symbol file is missing. Restart the backtest worker, then run the backtest again.";
    expect(failureWords(refusal)).toEqual({
      sentence: "This backtest didn't start because LEAN's market hours file or symbol file is missing.",
      next: "Restart the backtest worker, then run the backtest again.",
      details: refusal,
    });
  });

  it("says a missing or changed data file is not the strategy's error (#1642)", () => {
    for (const error of [
      "lean exited rc=1: [Errno 2] No such file or directory: '/LeanCLI/capture/2024-01-03.json'",
      "lean exited rc=1: capture/2024-01-03.json hashes to sha256:bb, but the index says sha256:aa",
      "lean exited rc=1: capture/index.jsonl hashes to sha256:bb; the run was staged with sha256:aa",
      "lean exited rc=1: capture/request-0001.answer.json did not come within 120 seconds",
      "lean exited rc=1: capture/failed.json says request 1 could not be answered: builtins.TimeoutError",
      "lean exited rc=1: capture/request-0001/2024-01-03.json hashes to sha256:bb, but the index says sha256:aa",
    ]) {
      expect(failureWords(error)).toMatchObject({
        sentence: "The backtest stopped because its data files were missing or did not match what was prepared.",
        next: "Run it again.",
      });
    }
    // Another missing file is not one of the run's data files.
    expect(failureWords("lean exited rc=1: [Errno 2] No such file or directory: '/LeanCLI/other.json'").sentence).toBe(
      "The backtest engine stopped with an error (exit code 1).",
    );
  });

  it("shows the engine's own sentence when the session record is too large to store", () => {
    const sentence =
      "This backtest was stopped after 2,410 of its 5,030 sessions because its session record would reach about 417 MB, and SigmaRail stores up to 200 MB.";
    const next = "Shorten the date range or narrow the universe, then run it again.";
    expect(failureWords(`lean exited rc=1: RuntimeError: ${sentence} ${next}`)).toMatchObject({ sentence, next });
  });

  it("says unread splits and dividends are not the strategy's error", () => {
    expect(
      failureWords(
        "lean exited rc=1: ClickHouseDataProvider could not read the splits and dividends, so this backtest was stopped. Start it again.",
      ),
    ).toMatchObject({
      sentence: "The data service failed while the backtest ran.",
      next: "Run it again in a few minutes.",
    });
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
