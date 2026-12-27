// What the follow-ups learn from a turn: did the PC take the text? And the list and the stream together.
import { RemoteError } from "../../../api/errors";
import type { CliEvent, Envelope } from "../../../api/transport";
import { botsPc, withStreams } from "../../shared/__tests__/botsPc";
import { followUpRunner, type TurnEnd } from "../composerModel";
import { sendTurn, type SentTurn } from "../send";
import { RESULT, TURN } from "./recordedTurn";

const OK = { ok: true, schema: "vt.chat.send.v1", data: {} } as unknown as Envelope;
const lost = () => new RemoteError("NETWORK", "Connection lost");
const flush = () => jest.advanceTimersByTimeAsync(0);

beforeEach(() => {
  jest.useFakeTimers();
});
afterEach(() => {
  jest.useRealTimers();
});

type Streams = ReturnType<typeof withStreams>;
const send = (events: readonly CliEvent[], after: (streams: Streams) => void, signal?: AbortSignal): Promise<SentTurn> => {
  const streams = withStreams(botsPc());
  const sent = sendTurn(streams.transport, "s_1", "Hi", undefined, signal);
  events.forEach((event) => streams.emit(event));
  after(streams);
  return sent;
};

describe("how a turn ended for the follow-ups", () => {
  it.each<[string, readonly CliEvent[], (streams: Streams) => void, TurnEnd]>([
    ["the answer came", [...TURN, RESULT], (streams) => streams.finish(OK as never), "done"],
    ["the harness failed", [...TURN, { event: "error", seq: 99, error: { code: "X", message: "It broke." } } as CliEvent], (streams) => streams.finish({ ok: false } as never), "failed"],
    ["the PC refused before it stored the text", [{ event: "error", seq: 1, error: { code: "X", message: "No." } } as CliEvent], (streams) => streams.finish({ ok: false } as never), "refused"],
    ["the PC refused the request", [], (streams) => streams.fail(new RemoteError("TOO_MANY_CALLS", "Later", 429)), "refused"],
    ["the PC broke", [], (streams) => streams.fail(new RemoteError("SERVER", "Oops", 503)), "unsure"],
    ["no answer came", [], (streams) => streams.fail(new RemoteError("TIMEOUT", "Late")), "unsure"],
    ["the connection was lost before the PC answered", [], (streams) => streams.fail(lost()), "unsure"],
    ["another device stopped it", [...TURN, { event: "cancelled", seq: 99 }], (streams) => streams.finish({ ok: false } as never), "stopped"],
  ])("%s", async (_what, events, after, end) => {
    expect((await send(events, after)).end).toBe(end);
  });

  it.each<[string, readonly CliEvent[], TurnEnd]>([
    ["after the PC had the text", TURN.slice(0, 2), "lost"],
    ["before it said so", TURN.slice(0, 1), "unsure"],
  ])("the connection is lost for good %s", async (_when, events, end) => {
    const streams = withStreams(botsPc());
    const sent = sendTurn(streams.transport, "s_1", "Hi");
    events.forEach((event) => streams.emit(event));
    streams.fail(lost());
    for (const delay of [1, 2, 4, 8, 15]) {
      await jest.advanceTimersByTimeAsync(delay * 1000);
      streams.fail(lost());
    }
    expect((await sent).end).toBe(end);
    expect(streams.streamed()).toHaveLength(1);
  });

  it.each<[string, readonly CliEvent[], TurnEnd]>([
    ["after the PC had the text", TURN.slice(0, 4), "stopped"],
    ["before it said so", [], "unsure"],
  ])("Stop %s", async (_when, events, end) => {
    const stop = new AbortController();
    const sent = await send(events, (streams) => {
      stop.abort();
      streams.fail(new RemoteError("ABORTED", "Aborted"));
    }, stop.signal);
    expect(sent.end).toBe(end);
    expect(sent.turn.phase).toBe("cancelled");
  });

  it("sends nothing when it was stopped already", async () => {
    const streams = withStreams(botsPc());
    const stop = new AbortController();
    stop.abort();
    expect((await sendTurn(streams.transport, "s_1", "Hi", undefined, stop.signal)).end).toBe("refused");
    expect(streams.streamed()).toEqual([]);
  });

  it("tells every step of the turn", async () => {
    const streams = withStreams(botsPc());
    const steps: number[] = [];
    const sent = sendTurn(streams.transport, "s_1", "Hi", (turn) => steps.push(turn.items?.length ?? 0));
    [...TURN, RESULT].forEach((event) => streams.emit(event));
    streams.finish(OK as never);
    await sent;
    expect(steps[steps.length - 1]).toBe(8);
  });
});

describe("the follow-ups over the stream", () => {
  it("send each text once, in order, also when the connection drops in the middle of a turn", async () => {
    const streams = withStreams(botsPc());
    let busy = false;
    const list = followUpRunner(
      {
        busy: async () => busy,
        send: async (item, signal) => (await sendTurn(streams.transport, "s_1", item.text, undefined, signal)).end,
        later: (then) => setTimeout(then, 3_000),
      },
      () => undefined,
    );
    const texts = () => streams.streamed().map((argv) => argv[argv.length - 1]);
    list.act({ type: "write", id: "a", text: "one" });
    await flush();
    list.act({ type: "write", id: "b", text: "two" });
    list.act({ type: "write", id: "c", text: "three" });
    expect(texts()).toEqual(["one"]);

    // The connection drops for good while the PC goes on with the turn.
    busy = true;
    TURN.slice(0, 6).forEach((event) => streams.emit(event));
    streams.fail(lost());
    for (const delay of [1, 2, 4, 8, 15]) {
      await jest.advanceTimersByTimeAsync(delay * 1000);
      streams.fail(lost());
    }
    await jest.advanceTimersByTimeAsync(9_000);
    expect(texts()).toEqual(["one"]);

    busy = false;
    await jest.advanceTimersByTimeAsync(3_000);
    expect(texts()).toEqual(["one", "two"]);
    [...TURN, RESULT].forEach((event) => streams.emit(event));
    streams.finish(OK as never);
    await flush();
    expect(texts()).toEqual(["one", "two", "three"]);
    expect(list.state()).toMatchObject({ queue: [], hold: null, unsure: [], current: { id: "c" } });
  });

  it("send nothing after the app was closed", async () => {
    const send = jest.fn();
    const list = followUpRunner({ busy: async () => false, send, later: () => undefined }, () => undefined);
    list.act({ type: "write", id: "a", text: "one" });
    list.close();
    await flush();
    expect(send).not.toHaveBeenCalled();
  });
});
