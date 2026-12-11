import type { ErrorView } from "../../../design/contract/common";
import { IDLE_HALT, haltReducer, type HaltModel } from "../haltModel";

// The halt flow of Home, Live and the account (D-111): ask, send, fail, done. One account at a time, and nothing is sent twice.

const ASKING: HaltModel = { phase: "asking", key: "fake:main", error: null };
const SENDING: HaltModel = { phase: "sending", key: "fake:main", error: null };
const ERROR: ErrorView = { code: "BUSY", message: "the PC is busy", problems: [{ field: "", message: "Code: BUSY" }], retryable: true, command: null };

describe("haltReducer: ask, send, fail, done", () => {
  it("asks first and sends only from the question", () => {
    expect(haltReducer(IDLE_HALT, { type: "send" })).toBe(IDLE_HALT);
    expect(haltReducer(IDLE_HALT, { type: "ask", key: "fake:main" })).toEqual(ASKING);
    expect(haltReducer(ASKING, { type: "send" })).toEqual(SENDING);
  });

  it("sends nothing a second time while a halt is on its way", () => {
    expect(haltReducer(SENDING, { type: "send" })).toBe(SENDING);
    expect(haltReducer(SENDING, { type: "ask", key: "fake:other" })).toBe(SENDING);
    expect(haltReducer(SENDING, { type: "cancel" })).toBe(SENDING);
  });

  it("cancels a question and an error, and keeps the error until the next ask", () => {
    expect(haltReducer(ASKING, { type: "cancel" })).toBe(IDLE_HALT);
    const failed = haltReducer(SENDING, { type: "failed", error: ERROR });
    expect(failed).toEqual({ phase: "failed", key: "fake:main", error: ERROR });
    expect(haltReducer(failed, { type: "cancel" })).toBe(IDLE_HALT);
    // Try again is one more confirmation: one more send.
    expect(haltReducer(failed, { type: "send" })).toEqual(SENDING);
  });

  it("ignores a failure or a result nobody is waiting for", () => {
    expect(haltReducer(ASKING, { type: "failed", error: ERROR })).toBe(ASKING);
    expect(haltReducer(IDLE_HALT, { type: "done" })).toBe(IDLE_HALT);
    expect(haltReducer(ASKING, { type: "done" })).toBe(ASKING);
    expect(haltReducer(SENDING, { type: "done" })).toBe(IDLE_HALT);
  });

  it("closes a question for an account that another device halted", () => {
    expect(haltReducer(ASKING, { type: "done", key: "fake:main" })).toBe(IDLE_HALT);
    expect(haltReducer(ASKING, { type: "done", key: "fake:other" })).toBe(ASKING);
    expect(haltReducer(SENDING, { type: "done", key: "fake:main" })).toBe(SENDING);
  });
});
