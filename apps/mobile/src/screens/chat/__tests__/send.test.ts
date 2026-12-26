import { RemoteError } from "../../../api/errors";
import { botsPc, message, withStreams } from "../../shared/__tests__/botsPc";
import { streamSend } from "../send";

// The stream of `chat send`, moved from the old Chat screen with its argv, its re-attach and its Stop unchanged
// (Spec 30 sections 6.10.9 and 11).

const reply = message("m_9", "s_plain", "assistant", "Hello there.", 0);
const result = (seq: number) => ({ event: "result", ok: true, seq, data: { message: reply, session: { id: "s_plain" } } });

afterEach(() => {
  jest.useRealTimers();
});

describe("a turn", () => {
  it("sends the text unchanged with no harness, model or reasoning flag, and streams the reply", async () => {
    const streams = withStreams(botsPc());
    const deltas: string[] = [];

    const sending = streamSend(streams.transport)("s_plain", "  Hi there ", (text) => deltas.push(text));
    streams.emit({ event: "start", call_id: "c1", seq: 1, session: { id: "s_plain" } });
    streams.emit({ event: "delta", text: "Hello", seq: 2 });
    streams.emit({ event: "delta", text: " there.", seq: 3 });
    streams.emit(result(4));
    streams.finish({ ok: true, schema: "vt.chat.send.v1", data: {} } as never);

    const sent = await sending;
    expect(streams.streamed()).toEqual([["chat", "send", "--ndjson", "--", "s_plain", "  Hi there "]]);
    expect(streams.streamed()[0]?.some((word) => /^--(harness|model|reasoning)$/.test(word))).toBe(false);
    expect([...new Set(deltas)]).toEqual(["", "Hello", "Hello there."]);
    expect(sent.message).toMatchObject({ id: "m_9", role: "assistant", content: "Hello there." });
    expect(sent.usage).toEqual({ input_tokens: 12, output_tokens: 34 });
  });

  it("rejects with the PC's words when the turn failed", async () => {
    const streams = withStreams(botsPc());

    const sending = streamSend(streams.transport)("s_plain", "Hi", () => undefined);
    streams.emit({ event: "start", call_id: "c1", seq: 1, session: { id: "s_plain" } });
    streams.emit({ event: "error", seq: 2, error: { code: "HARNESS_FAILED", message: "The harness crashed." } });
    streams.finish({ ok: false, schema: "vt.error.v1", error: { code: "HARNESS_FAILED", message: "The harness crashed." } } as never);

    await expect(sending).rejects.toMatchObject({ view: { message: "The harness crashed." } });
  });

  it("fails with the connection words when the stream broke before the call started", async () => {
    const streams = withStreams(botsPc());

    const sending = streamSend(streams.transport)("s_plain", "Hi", () => undefined);
    streams.fail(new RemoteError("NETWORK", "Connection lost"));

    await expect(sending).rejects.toMatchObject({ view: { message: expect.stringContaining("Connection lost") } });
    expect(streams.attached()).toEqual([]);
  });
});

describe("Stop", () => {
  it("cancels the call on the PC, keeps nothing and rejects as stopped", async () => {
    const streams = withStreams(botsPc());
    const controller = new AbortController();

    const sending = streamSend(streams.transport)("s_plain", "Hi", () => undefined, controller.signal);
    streams.emit({ event: "start", call_id: "c1", seq: 1, session: { id: "s_plain" } });
    streams.emit({ event: "delta", text: "Hel", seq: 2 });
    controller.abort();
    streams.fail(new RemoteError("ABORTED", "Aborted"));

    await expect(sending).rejects.toMatchObject({ end: "stopped" });
    expect(streams.cancels).toHaveBeenCalledTimes(1);
    expect(streams.attached()).toEqual([]);
  });

  it("does not start when it was stopped already", async () => {
    const streams = withStreams(botsPc());
    const controller = new AbortController();
    controller.abort();

    await expect(streamSend(streams.transport)("s_plain", "Hi", () => undefined, controller.signal)).rejects.toMatchObject({ end: "refused" });
    expect(streams.streamed()).toEqual([]);
  });
});

describe("a dropped connection", () => {
  it("re-attaches to the call after the last event it saw and finishes the turn", async () => {
    jest.useFakeTimers();
    const streams = withStreams(botsPc());
    const deltas: string[] = [];

    const sending = streamSend(streams.transport)("s_plain", "Hi", (text) => deltas.push(text));
    streams.emit({ event: "start", call_id: "c1", seq: 1, session: { id: "s_plain" } });
    streams.emit({ event: "delta", text: "Hello", seq: 2 });
    streams.fail(new RemoteError("NETWORK", "Connection lost"));
    await jest.advanceTimersByTimeAsync(1000);

    expect(streams.attached()).toEqual([{ callId: "c1", after: 2 }]);
    streams.emit({ event: "delta", text: " there.", seq: 3 });
    streams.emit(result(4));
    streams.finish({ ok: true, schema: "vt.chat.send.v1", data: {} } as never);

    expect((await sending).message.content).toBe("Hello there.");
    expect([...new Set(deltas)]).toEqual(["", "Hello", "Hello there."]);
    // The call was sent once: re-attaching never sends the message again.
    expect(streams.streamed()).toHaveLength(1);
  });

  it("stops re-attaching on Stop and cancels the attached call", async () => {
    jest.useFakeTimers();
    const streams = withStreams(botsPc());
    const controller = new AbortController();

    const sending = streamSend(streams.transport)("s_plain", "Hi", () => undefined, controller.signal);
    sending.catch(() => undefined);
    streams.emit({ event: "start", call_id: "c1", seq: 1, session: { id: "s_plain" } });
    streams.emit({ event: "delta", text: "Hel", seq: 2 });
    streams.fail(new RemoteError("NETWORK", "Connection lost"));
    await jest.advanceTimersByTimeAsync(1000);
    expect(streams.attached()).toHaveLength(1);

    controller.abort();
    await jest.advanceTimersByTimeAsync(0);
    streams.fail(new RemoteError("ABORTED", "Aborted"));

    await expect(sending).rejects.toMatchObject({ end: "stopped" });
    expect(streams.attachCancels).toHaveBeenCalledTimes(1);
    expect(streams.cancels).toHaveBeenCalledTimes(1);
  });

  it("fails after the attempts are used up, naming the connection", async () => {
    jest.useFakeTimers();
    const streams = withStreams(botsPc());

    const sending = streamSend(streams.transport)("s_plain", "Hi", () => undefined);
    sending.catch(() => undefined);
    streams.emit({ event: "start", call_id: "c1", seq: 1, session: { id: "s_plain" } });
    streams.emit({ event: "delta", text: "Hel", seq: 2 });
    streams.fail(new RemoteError("NETWORK", "Connection lost"));
    for (const delay of [1, 2, 4, 8, 15]) {
      await jest.advanceTimersByTimeAsync(delay * 1000);
      streams.fail(new RemoteError("NETWORK", "Connection lost"));
    }

    await expect(sending).rejects.toMatchObject({ view: { message: expect.stringContaining("Connection lost") } });
    expect(streams.attached()).toHaveLength(5);
  });
});
