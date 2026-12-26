import { Platform } from "react-native";
import type { Pairing } from "../../connection/store";
import { PC_CHECK_ARGV, PC_INSTALL_ARGV } from "../../features/settings/updateControl";
import { argv } from "../argv";
import { createHttpTransport, selectFetch } from "../http";
import { me, pair, unpair } from "../pairing";
import { onlyReads } from "../reads";

// Which request the app may send a second time: one that only reads, once, and only when the connection dropped. The
// rules are in logic.json; every command and every failure the app knows is tried here.

let mockSent: { headers: Record<string, string> }[] = [];
jest.mock("expo/fetch", () => ({
  fetch: async (_url: string, init: { headers: Record<string, string> }) => {
    mockSent.push(init);
    return { ok: true, status: 200, headers: { get: () => null }, json: async () => ({ ok: true }) };
  },
}));

/** Every command of the app that only reads, as its builder writes it. */
const READS: Record<string, string[]> = {
  runsList: argv.runsList({ page: 1, pageSize: 20, alpha: "a", state: "failed", kind: "backtest" }),
  runsShow: argv.runsShow("r"),
  runsSeriesEquity: argv.runsSeriesEquity("r"),
  runsSeriesTrades: argv.runsSeriesTrades("r"),
  runsSteps: argv.runsSteps("r"),
  runsCompare: argv.runsCompare("a", "b"),
  alphasList: argv.alphasList(),
  alphasLibrary: argv.alphasLibrary(),
  alphasShow: argv.alphasShow("a"),
  alphasSource: argv.alphasSource("a"),
  dataList: argv.dataList(),
  dataShow: argv.dataShow("d"),
  dataPreview: argv.dataPreview("d", 50, "BTC"),
  dataStats: argv.dataStats("d"),
  paperStatus: argv.paperStatus(),
  paperTable: argv.paperTable("fills"),
  paperEquityTable: argv.paperEquityTable(),
  chatHarnessesList: argv.chatHarnessesList(),
  chatModels: argv.chatModels("h"),
  chatReasoning: argv.chatReasoning("h", "m"),
  chatSessionsList: argv.chatSessionsList(100, "b"),
  chatSearch: argv.chatSearch("words"),
  chatSessionsShow: argv.chatSessionsShow("s"),
  botsList: argv.botsList({ department: "d" }),
  botsShow: argv.botsShow("b"),
  departmentsList: argv.departmentsList(),
  botsMemoryList: argv.botsMemoryList("b"),
  botsMemoryShow: argv.botsMemoryShow("b", "f"),
  schedulesList: argv.schedulesList("b"),
  botScheduleRuns: argv.botScheduleRuns("b"),
  scheduleShow: argv.scheduleShow("b", "s"),
  scheduleRuns: argv.scheduleRuns("b", "s"),
  schedulerStatus: argv.schedulerStatus(),
  connectorsList: argv.connectorsList(),
  connectorsShow: argv.connectorsShow("c"),
  connectorsAccounts: argv.connectorsAccounts(),
  connectorsDoctor: argv.connectorsDoctor("k"),
  connectorsAccount: argv.connectorsAccount("k"),
  connectorsInstruments: argv.connectorsInstruments("k", "BTC"),
  connectorsOrders: argv.connectorsOrders("k", true),
  connectorsFills: argv.connectorsFills("k", "2026-12-01"),
  liveDrift: argv.liveDrift("k", 5),
  alertsList: argv.alertsList({ unread: true, limit: 0 }),
  version: argv.version(),
};

/** Every command of the app that changes something on the PC. */
const CHANGES: Record<string, string[]> = {
  paperPause: argv.paperPause(),
  paperResume: argv.paperResume(),
  paperStop: argv.paperStop(true),
  chatSessionsNew: argv.chatSessionsNew({ bot: "b" }),
  chatSessionsRename: argv.chatSessionsRename("s", "title"),
  chatSessionsDelete: argv.chatSessionsDelete("s"),
  chatSessionsRenew: argv.chatSessionsRenew("b", "s"),
  chatSendNew: argv.chatSendNew("text"),
  chatSendExisting: argv.chatSendExisting("s", "text"),
  chatSendBotNew: argv.chatSendBotNew("b", "text"),
  schedulePause: argv.schedulePause("b", "s"),
  scheduleResume: argv.scheduleResume("b", "s"),
  scheduleRun: argv.scheduleRun("b", "s"),
  connectorsHalt: argv.connectorsHalt("fake:demo", "Phone"),
  alertsRead: argv.alertsRead("al_1", true),
};

/** Not a builder of argv.ts, or a builder with another flag. */
const OTHER_CHANGES: Record<string, string[]> = {
  "chat models --refresh": argv.chatModels("h", true),
  "update check --force": [...PC_CHECK_ARGV],
  "update install": [...PC_INSTALL_ARGV],
  "a command the list does not know": ["runs", "purge"],
  "a word behind a reading command": ["alerts", "list", "read"],
  "the start of a reading command": ["runs"],
  "no command": [],
};

const DROPPED = [
  "fetch failed: The network connection was lost.",
  "The network connection was lost.",
  "fetch failed: java.io.IOException: unexpected end of stream on http://127.0.0.1:8765/...",
  "fetch failed: Connection reset",
  "fetch failed: Connection reset by peer",
  "fetch failed: Software caused connection abort",
  "fetch failed: Broken pipe",
];

const NOT_DROPPED = [
  "fetch failed: Could not connect to the server.",
  "fetch failed: Failed to connect to /127.0.0.1:8765",
  "fetch failed: The Internet connection appears to be offline.",
  "fetch failed: The request timed out.",
  "fetch failed: timeout",
  "fetch failed: Redirect is not allowed when redirect mode is 'error'",
  "Network request failed",
];

const good = { ok: true, status: 200, headers: { get: () => null }, json: async () => ({ ok: true, schema: "s", data: {} }) };

/** A `fetch` that fails with each message in turn, then answers, and counts what was sent. */
function failing(messages: string[]) {
  const sent: string[] = [];
  const fetchFn = (async (url: string, init: { body?: string }) => {
    sent.push(`${url} ${init.body ?? ""}`);
    const message = messages[sent.length - 1];
    if (message !== undefined) {
      throw new Error(message);
    }
    return good;
  }) as unknown as typeof fetch;
  return { fetchFn, sent };
}

const transportOver = (fetchFn: typeof fetch, timeoutMs = 1_000) => createHttpTransport({ baseUrl: "http://pc:8765", fetchFn, timeoutMs });

describe("what counts as reading", () => {
  it("REPEAT-R1 names every builder of argv.ts as one or the other", () => {
    expect([...Object.keys(READS), ...Object.keys(CHANGES)].sort()).toEqual(Object.keys(argv).sort());
  });

  it.each(Object.entries(READS))("REPEAT-R1 %s only reads", (_name, args) => {
    expect(onlyReads(args)).toBe(true);
  });

  it.each(Object.entries({ ...CHANGES, ...OTHER_CHANGES }))("REPEAT-R1 %s counts as changing", (_name, args) => {
    expect(onlyReads(args)).toBe(false);
  });
});

describe("a request that changes something", () => {
  it.each(Object.entries({ ...CHANGES, ...OTHER_CHANGES }))("REPEAT-R1 %s goes out exactly once, whatever fails", async (_name, args) => {
    for (const message of [...DROPPED, ...NOT_DROPPED]) {
      const { fetchFn, sent } = failing([message]);
      await expect(transportOver(fetchFn).run(args)).rejects.toMatchObject({ kind: "NETWORK" });
      expect(sent).toHaveLength(1);
    }
  });

  it.each(DROPPED)("says in plain words that the connection was lost, not: %s", async (message) => {
    const transport = transportOver(failing([message, message]).fetchFn);
    await expect(transport.run(["connectors", "halt"])).rejects.toMatchObject({ kind: "NETWORK", message: "The connection to the PC was lost." });
    await expect(transport.stream(["chat", "send"], () => undefined).done).rejects.toMatchObject({ kind: "NETWORK", message: "The connection to the PC was lost." });
  });

  it.each(Object.entries({ ...CHANGES, ...OTHER_CHANGES }))("REPEAT-R1 %s goes out exactly once as a stream", async (_name, args) => {
    for (const message of DROPPED) {
      const { fetchFn, sent } = failing([message]);
      await expect(transportOver(fetchFn).stream(args, () => undefined).done).rejects.toMatchObject({ kind: "NETWORK" });
      expect(sent).toHaveLength(1);
    }
  });

  it.each(Object.entries(CHANGES))("REPEAT-R1 %s goes out exactly once after a timeout", async (_name, args) => {
    let count = 0;
    const fetchFn = ((_url: string, init: { signal: AbortSignal }) => {
      count += 1;
      return new Promise((_resolve, reject) => init.signal.addEventListener("abort", () => reject(new Error("The network connection was lost."))));
    }) as unknown as typeof fetch;

    await expect(transportOver(fetchFn, 5).run(args)).rejects.toMatchObject({ kind: "TIMEOUT" });
    expect(count).toBe(1);
  });

  const PHONE = { scheme: "http", host: "pc", port: 8765, token: "t" } as Pairing;

  it.each(DROPPED)("REPEAT-R1 pairing and unpairing go out exactly once: %s", async (message) => {
    const first = failing([message]);
    await expect(pair({ scheme: "http", host: "pc", port: 8765 }, "ABCD2345", "Phone", "ios", { fetchFn: first.fetchFn })).rejects.toMatchObject({ kind: "NETWORK" });
    expect(first.sent).toHaveLength(1);

    const second = failing([message]);
    await unpair(PHONE, { fetchFn: second.fetchFn });
    expect(second.sent).toHaveLength(1);
  });
});

describe("a request that only reads", () => {
  it.each(Object.entries(READS))("REPEAT-R2 %s is sent once more when the connection dropped, and nobody sees it", async (_name, args) => {
    for (const message of DROPPED) {
      const { fetchFn, sent } = failing([message]);
      const onTransportFailure = jest.fn();
      const transport = createHttpTransport({ baseUrl: "http://pc:8765", fetchFn, onTransportFailure });

      await expect(transport.run(args)).resolves.toMatchObject({ ok: true });
      expect(sent).toHaveLength(2);
      expect(sent[1]).toBe(sent[0]);
      expect(onTransportFailure).not.toHaveBeenCalled();
    }
  });

  it("REPEAT-R2 is not sent a third time", async () => {
    const { fetchFn, sent } = failing([DROPPED[0]!, DROPPED[2]!, DROPPED[0]!]);

    await expect(transportOver(fetchFn).run(argv.runsList())).rejects.toMatchObject({ kind: "NETWORK" });
    expect(sent).toHaveLength(2);
  });

  it.each(NOT_DROPPED)("REPEAT-R2 is sent once when another thing went wrong: %s", async (message) => {
    const { fetchFn, sent } = failing([message]);

    await expect(transportOver(fetchFn).run(argv.runsList())).rejects.toMatchObject({ kind: "NETWORK" });
    expect(sent).toHaveLength(1);
  });

  it.each([400, 401, 403, 404, 422, 429, 500, 502])("REPEAT-R2 is sent once when the PC answers %i", async (status) => {
    let count = 0;
    const fetchFn = (async () => {
      count += 1;
      return { ok: false, status, headers: { get: () => null }, json: async () => ({ error: { kind: "SERVER", message: "Connection reset" } }) };
    }) as unknown as typeof fetch;

    await expect(transportOver(fetchFn).run(argv.runsList())).rejects.toBeTruthy();
    expect(count).toBe(1);
  });

  it("REPEAT-R2 is sent once when the caller left or the time was up", async () => {
    let count = 0;
    const fetchFn = ((_url: string, init: { signal: AbortSignal }) => {
      count += 1;
      return new Promise((_resolve, reject) => init.signal.addEventListener("abort", () => reject(new Error(DROPPED[0]))));
    }) as unknown as typeof fetch;
    await expect(transportOver(fetchFn, 5).run(argv.runsList())).rejects.toMatchObject({ kind: "TIMEOUT" });
    const controller = new AbortController();
    const left = transportOver(fetchFn).run(argv.runsList(), { signal: controller.signal });
    await Promise.resolve();
    await Promise.resolve();
    controller.abort();
    await expect(left).rejects.toMatchObject({ kind: "ABORTED" });

    expect(count).toBe(2);
  });

  it("REPEAT-R2 is sent once more when the answer broke off in the middle", async () => {
    let count = 0;
    const fetchFn = (async () => {
      count += 1;
      return count === 1 ? { ...good, json: () => Promise.reject(new Error(DROPPED[0])) } : good;
    }) as unknown as typeof fetch;

    await expect(transportOver(fetchFn).run(argv.runsList())).resolves.toMatchObject({ ok: true });
    expect(count).toBe(2);
  });

  it("REPEAT-R2 holds for the check of the connection too", async () => {
    const phone = { scheme: "http", host: "pc", port: 8765, token: "t" } as Pairing;
    const once = failing([DROPPED[0]!]);
    await expect(me(phone, { fetchFn: once.fetchFn })).resolves.toMatchObject({ ok: true });
    expect(once.sent).toHaveLength(2);

    const twice = failing([DROPPED[0]!, DROPPED[0]!]);
    await expect(me(phone, { fetchFn: twice.fetchFn })).rejects.toMatchObject({ kind: "NETWORK" });
    expect(twice.sent).toHaveLength(2);
  });
});

describe("an answer that never ends", () => {
  it("REPEAT-R3 ends with the timeout, so a Halt does not wait forever", async () => {
    let count = 0;
    const fetchFn = (async () => {
      count += 1;
      return { ...good, json: () => new Promise(() => undefined) };
    }) as unknown as typeof fetch;

    await expect(transportOver(fetchFn, 5).run(CHANGES.connectorsHalt!)).rejects.toMatchObject({ kind: "TIMEOUT" });
    expect(count).toBe(1);
  });
});

describe("a kept connection", () => {
  const platform = Platform.OS;
  afterEach(() => {
    Platform.OS = platform;
    mockSent = [];
  });

  it.each(["android", "ios"] as const)("REPEAT-R4 is never asked for on %s", async (os) => {
    Platform.OS = os;
    await selectFetch("http", undefined)("http://pc:8765/api/v1/cli", { method: "POST", headers: { authorization: "Bearer t" }, body: "{}" });

    expect(mockSent[0]!.headers).toEqual({ authorization: "Bearer t", connection: "close" });
  });
});
