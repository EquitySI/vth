import type { DockView } from "../../../design/contract/workspace";
import { dockAllowed, dockReducer } from "../dock";

const view = (): DockView => ({
  bot: { id: "father", name: "Chief of staff", enabled: true, harness: "claude · sonnet" },
  sessions: [],
  active_session: "s_1",
  messages: [],
  turn: null,
  context_line: { on: false, url: null, sent_to: null },
  harness_ready: true,
});
const at = "2026-12-06T10:00:00Z";

describe("the views the panel shows on", () => {
  it("shows on every view but Chat (Spec 39 section 9.3)", () => {
    for (const path of ["/", "/research", "/live", "/bots", "/bots/scout", "/bots/scout/schedules", "/runs", "/alphas/mom_demo", "/paper"]) {
      expect(dockAllowed(path)).toBe(true);
    }
    for (const path of ["/chat", "/chat/s_1"]) {
      expect(dockAllowed(path)).toBe(false);
    }
    expect(dockAllowed("/chatter")).toBe(true);
  });
});

describe("the transcript", () => {
  it("sends a message with no page context, streams the reply and files it when done", () => {
    let next = dockReducer(view(), { type: "send", text: "Why?", at, id: "m_1" });
    expect(next.messages[0]).toMatchObject({ role: "user", content: "Why?", context: null });
    expect(next.turn?.state).toBe("streaming");

    next = dockReducer(next, { type: "stream", text: "Because" });
    next = dockReducer(next, { type: "done", at, id: "m_2" });

    expect(next.turn).toBeNull();
    expect(next.messages.at(-1)).toMatchObject({ role: "assistant", id: "m_2", content: "Because" });
  });

  it("files the reply as the PC has it when it differs from what streamed", () => {
    const started = dockReducer(dockReducer(view(), { type: "send", text: "Hi", at, id: "m_1" }), { type: "stream", text: "Bec" });

    expect(dockReducer(started, { type: "done", at, id: "m_2", content: "Because." }).messages.at(-1)?.content).toBe("Because.");
  });

  it("keeps the text of a turn that failed, with the PC's words, and drops a turn that was stopped", () => {
    const started = dockReducer(dockReducer(view(), { type: "send", text: "Hi", at, id: "m_1" }), { type: "stream", text: "Par" });

    expect(dockReducer(started, { type: "failed", message: "The harness crashed." }).turn).toEqual({ state: "failed", text: "Par", error: "The harness crashed." });
    expect(dockReducer(started, { type: "cancelled" }).turn).toBeNull();
  });

  it("ignores a stream, a failure or an end with no turn running, and switches session", () => {
    const idle = view();

    expect(dockReducer(idle, { type: "stream", text: "x" })).toBe(idle);
    expect(dockReducer(idle, { type: "done", at, id: "m_3" })).toBe(idle);
    expect(dockReducer(idle, { type: "failed", message: "x" })).toBe(idle);
    expect(dockReducer(idle, { type: "session", id: "s_2" }).active_session).toBe("s_2");
  });
});
