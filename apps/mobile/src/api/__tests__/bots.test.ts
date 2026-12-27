import { RemoteError } from "../errors";
import { botsPc, withStreams } from "../../screens/shared/__tests__/botsPc";
import { failure } from "../../screens/shared/__tests__/pc";
import { change, flagValue, read, runScheduleNow } from "../bots";

// How a screen sends a command: a read, a change that goes out once under the name of its tap, and a schedule that is run now.

describe("one command", () => {
  it("gives the data of its answer, and rejects with the PC's words when it refuses", async () => {
    const pc = botsPc({ "bots list": failure("CONFIG_ERROR", "A bot file is damaged.") });

    await expect(read(pc.transport, ["departments", "list"], undefined)).resolves.toMatchObject({ unassigned: ["loner"] });
    await expect(read(pc.transport, ["bots", "list"], undefined)).rejects.toMatchObject({ view: { code: "CONFIG_ERROR", message: "A bot file is damaged." } });
  });

  it("PHA-R1 sends a change once with the id of its tap, also when its answer is lost", async () => {
    const run = jest.fn().mockRejectedValue(new RemoteError("NETWORK", "The connection to the PC was lost."));

    await expect(change({ run } as never, ["bots", "delete", "--", "scout"], "tap-1")).rejects.toMatchObject({ view: { code: "NETWORK" } });
    expect(run.mock.calls).toEqual([[["bots", "delete", "--", "scout"], { requestId: "tap-1" }]]);
  });

  it("refuses a value that would be read as a flag, before anything is sent", () => {
    expect(flagValue("scout", ["bots", "list"])).toBe("scout");
    expect(() => flagValue("--harness", ["bots", "list"])).toThrow(expect.objectContaining({ view: expect.objectContaining({ code: "USAGE" }) }));
  });
});

describe("a schedule that is run now", () => {
  it("runs now through the stream and resolves when the turn has ended", async () => {
    const streams = withStreams(botsPc());

    const done = runScheduleNow(streams.transport, "analyst", "morning");
    streams.finish({ ok: true, schema: "vt.test.v1", data: {} } as never);

    await expect(done).resolves.toBeUndefined();
    expect(streams.streamed()).toEqual([["bots", "schedules", "run", "--ndjson", "--", "analyst", "morning"]]);
  });

  it("rejects when the run did not start", async () => {
    const streams = withStreams(botsPc());

    const done = runScheduleNow(streams.transport, "analyst", "morning");
    streams.finish({ ok: false, schema: "vt.error.v1", error: { code: "SCHEDULE_BUSY", message: "Already running." } } as never);

    await expect(done).rejects.toMatchObject({ view: { code: "SCHEDULE_BUSY", message: "Already running." } });
  });
});
