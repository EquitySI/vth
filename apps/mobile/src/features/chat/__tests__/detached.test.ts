// The reducer and the bounded re-attach of a detached chat turn (Spec 30 sections 11.4, 11.5, 11.11).
import { RemoteError } from "../../../api/errors";
import type { CliEvent, Envelope, StreamHandle, Transport } from "../../../api/transport";
import { failTransport, initialTurn, reconnectTurn, reduce } from "../reducer";
import { REATTACH_DELAYS_S, isRetryable, reattach } from "../reattach";

const result: CliEvent = {
  event: "result",
  ok: true,
  schema: "vt.chat.send.v1",
  data: { message: { id: "m_1", content: "ab" }, session: { id: "s_1" } },
  seq: 5,
};

describe("reducer with numbered events", () => {
  it("records the last seq, skips replayed events and ignores the line events", () => {
    let turn = initialTurn(null, 0);
    turn = reduce(turn, { event: "start", call_id: "c_0123456789", detached: true, seq: 1 });
    turn = reduce(turn, { event: "delta", text: "a", seq: 2 });
    turn = reduce(turn, { event: "delta", text: "a", seq: 2 });
    expect(turn.text).toBe("a");
    expect(turn.lastSeq).toBe(2);
    turn = reconnectTurn(turn);
    expect(turn.reconnecting).toBe(true);
    for (const line of [
      { event: "attached", call_id: "c_0123456789", first: 1, last: 2, running: true },
      { event: "gap", from: 3, to: 3 },
      { event: "ping" },
    ]) {
      expect(reduce(turn, line)).toBe(turn);
    }
    turn = reduce(turn, { event: "delta", text: "b", seq: 4 });
    expect(turn.reconnecting).toBe(false);
    expect(turn.text).toBe("ab");
    turn = reduce(turn, result, 10);
    expect(turn.phase).toBe("done");
    expect(turn.endedAt).toBe(10);
  });

  it("a final turn is not reconnecting and a failure clears it", () => {
    const turn = reconnectTurn(reduce(initialTurn(null, 0), { event: "delta", text: "a", seq: 2 }));
    expect(failTransport(turn).reconnecting).toBe(false);
    const done = reduce(turn, result);
    expect(reconnectTurn(done)).toBe(done);
  });
});

function handle(done: Promise<Envelope>): StreamHandle {
  done.catch(() => undefined);
  return { callId: Promise.resolve("c_0123456789"), cancel: jest.fn(async () => undefined), done };
}

function fakeTransport(outcomes: (Envelope | RemoteError)[]): Transport & { calls: number[] } {
  const calls: number[] = [];
  return {
    calls,
    run: jest.fn(),
    stream: jest.fn(),
    attach: (_callId: string, after: number) => {
      calls.push(after);
      const next = outcomes.shift();
      return handle(next instanceof RemoteError ? Promise.reject(next) : Promise.resolve(next as Envelope));
    },
  };
}

const ok: Envelope = { ok: true, schema: "vt.chat.send.v1", data: {} };
const sleep = async () => undefined;

describe("reattach", () => {
  it("retries network failures with the last seq and stops at the end", async () => {
    let seq = 3;
    const transport = fakeTransport([new RemoteError("NETWORK", "down"), ok]);
    const envelope = await reattach(transport, "c_0123456789", () => undefined, {
      lastSeq: () => seq++,
      sleep,
    });
    expect(envelope.ok).toBe(true);
    expect(transport.calls).toEqual([3, 4]);
  });

  it("is bounded: five attempts, then the last error", async () => {
    const transport = fakeTransport(
      REATTACH_DELAYS_S.map(() => new RemoteError("NETWORK", "down"))
    );
    const waits: number[] = [];
    await expect(
      reattach(transport, "c_0123456789", () => undefined, {
        lastSeq: () => 1,
        sleep: async (ms) => {
          waits.push(ms);
        },
      })
    ).rejects.toMatchObject({ kind: "NETWORK" });
    expect(transport.calls).toHaveLength(5);
    expect(waits).toEqual([1000, 2000, 4000, 8000, 15000]);
  });

  it("stops at once when the PC no longer has the call", async () => {
    const transport = fakeTransport([new RemoteError("CALL_NOT_FOUND", "gone", 404), ok]);
    await expect(
      reattach(transport, "c_0123456789", () => undefined, { lastSeq: () => 1, sleep })
    ).rejects.toMatchObject({ kind: "CALL_NOT_FOUND" });
    expect(transport.calls).toHaveLength(1);
  });

  it("stops when the screen is gone or Stop was pressed", async () => {
    const transport = fakeTransport([ok]);
    await expect(
      reattach(transport, "c_0123456789", () => undefined, {
        lastSeq: () => 1,
        sleep,
        active: () => false,
      })
    ).rejects.toMatchObject({ kind: "ABORTED" });
    expect(transport.calls).toHaveLength(0);
  });

  it("retries only connection failures", () => {
    expect(isRetryable(new RemoteError("NETWORK", "x"))).toBe(true);
    expect(isRetryable(new RemoteError("BAD_RESPONSE", "x", 200))).toBe(true);
    expect(isRetryable(new RemoteError("SERVER", "x", 503))).toBe(true);
    expect(isRetryable(new RemoteError("UNAUTHORIZED", "x", 401))).toBe(false);
    expect(isRetryable(new RemoteError("CALL_NOT_FOUND", "x", 404))).toBe(false);
    expect(isRetryable(new Error("x"))).toBe(false);
  });
});
