import { initialTurn, reduce, failTransport, type Turn } from "../reducer";
import type { CliEvent } from "../../../api/transport";
import { RemoteError } from "../../../api/errors";

describe("Chat streaming reducer (Spec 30 Section 6.11)", () => {
  it("initializes turn in sending phase", () => {
    const turn = initialTurn("s_initial", 1000);
    expect(turn).toEqual({
      phase: "sending",
      callId: null,
      sessionId: "s_initial",
      text: "",
      message: null,
      error: null,
      startedAt: 1000,
      endedAt: null,
    });
  });

  it("handles start event with call_id and session object", () => {
    let turn = initialTurn(null);

    // First start event carries call_id
    turn = reduce(turn, {
      event: "start",
      call_id: "c_call123",
      command: "chat send",
    });
    expect(turn.callId).toBe("c_call123");
    expect(turn.phase).toBe("sending");

    // Second start event carries command
    turn = reduce(turn, {
      event: "start",
      command: "chat send",
    });
    expect(turn.callId).toBe("c_call123");

    // Third start event carries session object
    turn = reduce(turn, {
      event: "start",
      session: {
        id: "s_new_session",
        harness: "agy",
        model: "gemini-3.8-flash-low",
      },
    });
    expect(turn.sessionId).toBe("s_new_session");
    expect(turn.phase).toBe("streaming");
  });

  it("handles deltas split anywhere and accumulates text", () => {
    let turn = initialTurn("s_1");

    const deltas: CliEvent[] = [
      { event: "delta", text: "You said: " },
      { event: "delta", text: "- dash text" },
      { event: "delta", text: " | done." },
    ];

    for (const d of deltas) {
      turn = reduce(turn, d);
      expect(turn.phase).toBe("streaming");
    }

    expect(turn.text).toBe("You said: - dash text | done.");
  });

  it("handles result with ok: true", () => {
    let turn = initialTurn("s_1");
    turn = reduce(turn, { event: "delta", text: "Partial text" });

    const finalMessage = {
      id: "m_1",
      session_id: "s_1",
      role: "assistant" as const,
      content: "Final complete reply",
      created_at: "2026-11-22T05:00:00Z",
      usage: { input_tokens: 10, output_tokens: 5 },
    };

    turn = reduce(turn, {
      event: "result",
      ok: true,
      schema: "vt.chat.send.v1",
      data: {
        session: { id: "s_1" },
        message: finalMessage,
        conversation_id: "conv_123",
        usage: { input_tokens: 10, output_tokens: 5 },
      },
    });

    expect(turn.phase).toBe("done");
    expect(turn.message).toEqual(finalMessage);
    expect(turn.sessionId).toBe("s_1");
  });

  it("handles cancelled event", () => {
    let turn = initialTurn("s_1");
    turn = reduce(turn, { event: "delta", text: "Partial" });

    turn = reduce(turn, { event: "cancelled", message: "Chat send was cancelled" });
    expect(turn.phase).toBe("cancelled");
    expect(turn.text).toBe("Partial");
  });

  it("handles error with code CANCELLED as cancelled phase", () => {
    let turn = initialTurn("s_1");
    turn = reduce(turn, {
      event: "error",
      ok: false,
      schema: "vt.error.v1",
      error: { code: "CANCELLED", message: "Chat send was cancelled" },
    });
    expect(turn.phase).toBe("cancelled");
  });

  it("cancelled event followed by error keeps cancelled phase", () => {
    let turn = initialTurn("s_1");
    turn = reduce(turn, { event: "delta", text: "Partial" });
    turn = reduce(turn, { event: "cancelled", message: "Chat send was cancelled" });
    expect(turn.phase).toBe("cancelled");

    turn = reduce(turn, {
      event: "error",
      ok: false,
      schema: "vt.error.v1",
      error: { code: "CANCELLED", message: "Chat send was cancelled" },
    });
    expect(turn.phase).toBe("cancelled");
    expect(turn.text).toBe("Partial");
  });

  it("handles error event with failure message", () => {
    let turn = initialTurn("s_1");
    turn = reduce(turn, {
      event: "error",
      ok: false,
      schema: "vt.error.v1",
      error: {
        code: "CONFIG_ERROR",
        message: "Harness 'claude' exited with code 1: model unavailable",
      },
    });

    expect(turn.phase).toBe("failed");
    expect(turn.error).toBe("Harness 'claude' exited with code 1: model unavailable");
  });

  it("ignores events after reaching terminal phase (done, failed, cancelled)", () => {
    // Done
    let doneTurn: Turn = {
      phase: "done",
      callId: "c_1",
      sessionId: "s_1",
      text: "Completed",
      message: null,
      error: null,
      startedAt: 1,
      endedAt: 2,
    };
    expect(reduce(doneTurn, { event: "delta", text: "extra" })).toBe(doneTurn);
    expect(reduce(doneTurn, { event: "error", error: { message: "err" } })).toBe(doneTurn);

    // Failed
    let failedTurn: Turn = {
      phase: "failed",
      callId: "c_1",
      sessionId: "s_1",
      text: "",
      message: null,
      error: "Boom",
      startedAt: 1,
      endedAt: 2,
    };
    expect(reduce(failedTurn, { event: "delta", text: "extra" })).toBe(failedTurn);

    // Cancelled
    let cancelledTurn: Turn = {
      phase: "cancelled",
      callId: "c_1",
      sessionId: "s_1",
      text: "Stopped",
      message: null,
      error: null,
      startedAt: 1,
      endedAt: 2,
    };
    expect(reduce(cancelledTurn, { event: "delta", text: "more" })).toBe(cancelledTurn);
  });

  it("handles missing session start cleanly", () => {
    // Delta arrives directly without session start
    let turn = initialTurn(null);
    turn = reduce(turn, { event: "delta", text: "Direct text" });
    expect(turn.phase).toBe("streaming");
    expect(turn.text).toBe("Direct text");

    // Failure before session start (e.g. harness disabled)
    let freshTurn = initialTurn(null);
    freshTurn = reduce(freshTurn, {
      event: "error",
      error: { code: "CONFIG_ERROR", message: "Harness disabled" },
    });
    expect(freshTurn.phase).toBe("failed");
    expect(freshTurn.error).toBe("Harness disabled");
    expect(freshTurn.sessionId).toBeNull();
  });

  it("handles failTransport for mid-stream network/connection failure", () => {
    let turn = initialTurn("s_1");
    turn = reduce(turn, { event: "delta", text: "Partial output" });
    expect(turn.phase).toBe("streaming");

    const failed = failTransport(turn, new RemoteError("NETWORK", "Socket closed"));
    expect(failed.phase).toBe("failed");
    expect(failed.error).toBe(
      "Connection lost. The reply may still finish on the PC; pull to refresh."
    );
    expect(failed.text).toBe("Partial output");

    // Does not override already done turn
    const doneTurn: Turn = { ...turn, phase: "done" };
    expect(failTransport(doneTurn)).toBe(doneTurn);
  });

  it("ignores unknown event types", () => {
    // One starting turn: a second `initialTurn` reads the clock again, and a millisecond later it is another turn.
    const started = initialTurn("s_1");
    let turn = started;
    turn = reduce(turn, { event: "notice", text: "Some notice" });
    turn = reduce(turn, { event: "progress", percent: 50 });
    turn = reduce(turn, { event: "unknown_custom", foo: "bar" });
    expect(turn).toEqual(started);
  });
});
