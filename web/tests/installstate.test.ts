import { describe, expect, it } from "vitest";
import {
  INSTALL_IDLE,
  cleanCode,
  codeComplete,
  installReducer,
  installStagesOf,
  isWorking,
  panelOpen,
  stageOf,
  stageText,
  type InstallConfirmView,
  type InstallEvent,
  type InstallProgressView,
  type InstallState,
} from "../src/design/primitives";

// The one install machine (UX11-19): every place that installs in place, and the change dialog, move one of these.

const CONFIRM: InstallConfirmView = { installs: "kimnt93.twap 1.0.0", from: "github.com/test/community", permissions: [], hosts: ["api.example.com"], runsCode: true };
const AT = (percent: number, stage: InstallProgressView["stage"] = "stage"): InstallProgressView => ({ stage, percent, log: [{ text: `${stage}: ${percent}` }] });

const run = (events: InstallEvent[], from: InstallState = INSTALL_IDLE): InstallState => events.reduce(installReducer, from);

const RUNNING = run([{ type: "press" }, { type: "prepared", confirm: CONFIRM }, { type: "confirm" }, { type: "started", progress: AT(0, "resolve") }]);

describe("the install machine", () => {
  it("goes idle, preparing, confirm, running, done, and back to idle on Close", () => {
    const preparing = run([{ type: "press" }]);
    expect(preparing).toEqual({ step: "preparing", paired: false });
    expect(isWorking(preparing)).toBe(true);
    expect(panelOpen(preparing)).toBe(false);
    const confirm = installReducer(preparing, { type: "prepared", confirm: CONFIRM });
    expect(confirm).toEqual({ step: "confirm", confirm: CONFIRM, busy: false, paired: false });
    expect(panelOpen(confirm)).toBe(true);
    expect(RUNNING).toEqual({ step: "running", progress: AT(0, "resolve"), cancel: "open" });
    const moved = installReducer(RUNNING, { type: "progress", progress: AT(41.6) });
    expect(moved.step === "running" && moved.progress.percent).toBe(42);
    const done = installReducer(moved, { type: "succeeded", progress: AT(90, "verify"), restart: "Restart vth serve to load it." });
    expect(done).toMatchObject({ step: "done", restart: "Restart vth serve to load it.", progress: { percent: 100 } });
    expect(installReducer(done, { type: "close" })).toEqual(INSTALL_IDLE);
  });

  it("asks for a pairing: the terminal prints a code, a wrong one empties the field and counts the tries left", () => {
    const pair = run([{ type: "press" }, { type: "needPair" }]);
    expect(pair).toEqual({ step: "pair", code: "", problem: null, busy: false, asking: true, triesLeft: null });
    // Nothing is sent while the terminal is still printing the code.
    const typed = installReducer(pair, { type: "code", value: "abcd-efgh" });
    expect(typed).toMatchObject({ code: "ABCDEFGH", asking: true });
    expect(installReducer(typed, { type: "pairing" })).toBe(typed);
    const asked = installReducer(typed, { type: "asked" });
    const sending = installReducer(asked, { type: "pairing" });
    expect(sending).toMatchObject({ busy: true });
    expect(isWorking(sending)).toBe(true);
    // A busy box takes no typing and no second send.
    expect(installReducer(sending, { type: "code", value: "X" })).toBe(sending);
    expect(installReducer(sending, { type: "pairing" })).toBe(sending);
    const wrong = installReducer(sending, { type: "pairFailed", problem: "wrong", triesLeft: 3 });
    expect(wrong).toEqual({ step: "pair", code: "", problem: "wrong", busy: false, asking: false, triesLeft: 3 });
    const again = installReducer(wrong, { type: "code", value: "ABCDEFGH" });
    expect(again).toMatchObject({ problem: null });
    expect(installReducer(installReducer(again, { type: "pairing" }), { type: "paired" })).toEqual({ step: "preparing", paired: true });
  });

  it("asks for a new code once the code expired or was voided, and sends nothing before", () => {
    const pair = run([{ type: "press" }, { type: "needPair" }, { type: "asked" }, { type: "code", value: "ABCDEFGH" }, { type: "pairing" }]);
    for (const problem of ["expired", "locked"] as const) {
      const stale = installReducer(pair, { type: "pairFailed", problem });
      expect(stale).toMatchObject({ problem, code: "", triesLeft: null });
      expect(installReducer(installReducer(stale, { type: "code", value: "ABCDEFGH" }), { type: "pairing" })).toMatchObject({ busy: false });
      expect(installReducer(stale, { type: "askAgain" })).toEqual({ step: "pair", code: "", problem: null, busy: false, asking: true, triesLeft: null });
    }
  });

  it("asks a running change to stop, and says too late once it is installing", () => {
    const asked = installReducer(RUNNING, { type: "cancelJob" });
    expect(asked).toMatchObject({ step: "running", cancel: "requested" });
    // A second press asks nothing more.
    expect(installReducer(asked, { type: "cancelJob" })).toBe(asked);
    const late = installReducer(asked, { type: "cancelRefused", tooLate: true });
    expect(late).toMatchObject({ cancel: "too_late" });
    expect(installReducer(late, { type: "cancelJob" })).toBe(late);
    // The job keeps its progress while it installs, and ends as it ends.
    expect(installReducer(late, { type: "progress", progress: AT(80, "install") })).toMatchObject({ cancel: "too_late", progress: { percent: 80 } });
    expect(installReducer(late, { type: "succeeded", progress: AT(99, "verify"), restart: "" }).step).toBe("done");
    // A refusal for another reason leaves Cancel to press again.
    expect(installReducer(asked, { type: "cancelRefused", tooLate: false })).toMatchObject({ cancel: "open" });
    const stopped = installReducer(asked, { type: "cancelled", progress: AT(30) });
    expect(stopped).toEqual({ step: "cancelled", progress: AT(30) });
    expect(installReducer(stopped, { type: "retry" })).toEqual({ step: "preparing", paired: false });
  });

  it("fails with the error and retries, refuses with the command, and drops what does not fit", () => {
    const failed = installReducer(RUNNING, { type: "failed", progress: AT(50, "check"), error: "the package did not load" });
    expect(failed).toMatchObject({ step: "failed", error: "the package did not load" });
    expect(installReducer(failed, { type: "retry" })).toEqual({ step: "preparing", paired: false });
    const refused = installReducer(INSTALL_IDLE, { type: "refused", reason: "Open Plugins on that PC.", command: "vth plugins install kimnt93/vn30 --version 1.0.0" });
    expect(refused).toMatchObject({ step: "refused", command: "vth plugins install kimnt93/vn30 --version 1.0.0" });
    expect(installReducer(refused, { type: "close" })).toEqual(INSTALL_IDLE);
    const error = run([{ type: "press" }, { type: "error", message: "Cannot reach the PC." }]);
    expect(error).toEqual({ step: "error", message: "Cannot reach the PC." });
    // Events that do not fit the state change nothing.
    expect(installReducer(INSTALL_IDLE, { type: "confirm" })).toBe(INSTALL_IDLE);
    expect(installReducer(INSTALL_IDLE, { type: "cancelJob" })).toBe(INSTALL_IDLE);
    expect(installReducer(RUNNING, { type: "cancel" })).toBe(RUNNING);
    expect(installReducer(RUNNING, { type: "close" })).toBe(RUNNING);
    // Cancel on the confirm block changes nothing on the PC: the row is idle again.
    expect(run([{ type: "press" }, { type: "prepared", confirm: CONFIRM }, { type: "cancel" }])).toEqual(INSTALL_IDLE);
  });

  it("clamps the percent, steps the stages and reads a stage the job names", () => {
    const over = installReducer(RUNNING, { type: "progress", progress: AT(140) });
    expect(over.step === "running" && over.progress.percent).toBe(100);
    expect(installStagesOf(AT(10, "stage")).map((stage) => stage.state)).toEqual(["done", "done", "current", "todo", "todo", "todo"]);
    expect(installStagesOf(AT(10, "check"), true).map((stage) => stage.state)).toEqual(["done", "done", "done", "failed", "todo", "todo"]);
    expect(installStagesOf(AT(10, "resolve"), false, true).every((stage) => stage.state === "done")).toBe(true);
    expect(stageText("stage")).toBe("Step 3 of 6: Stage the files");
    expect(stageOf(null)).toBe("resolve");
    expect(stageOf("install")).toBe("install");
    expect(stageOf("nothing")).toBe("resolve");
  });

  it("keeps the code to 8 characters of the terminal's alphabet", () => {
    expect(cleanCode(" k7p2-qxlo uu9z ")).toBe("K7P2QX9Z");
    expect(codeComplete("K7P2QX9Z")).toBe(true);
    expect(codeComplete("K7P2QX")).toBe(false);
  });
});
