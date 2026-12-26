import AsyncStorage from "@react-native-async-storage/async-storage";
import type { PinnedHttpNative, PinnedHttpRequest } from "../../api/tls";
import { Computers } from "../computers";
import { ConnectionStore } from "../store";
import { pairingWith } from "./pcs";
import { FakeVault } from "./vault";

// PIN-R1 of src/logic/logic.json, over the real store, links and requests: only the native module, which compares the
// certificate in the handshake, is a fake. It keeps every request it was given and what would have reached the computer.

const mockModule: { native: PinnedHttpNative | null } = { native: null };
jest.mock("../../../modules/vt-pinned-http", () => ({
  __esModule: true,
  get default() {
    return mockModule.native;
  },
}));
jest.mock("expo-secure-store");
/** The network without the module: nothing encrypted may take it. */
const mockPlain = jest.fn(async () => Promise.reject(new Error("not through the module")));
jest.mock("expo/fetch", () => ({ fetch: () => mockPlain() }));

const fp = (digit: string) => digit.repeat(64);
const DESK = { ...pairingWith("desk", "10.0.0.1", "desk-token"), scheme: "https" as const, fp: fp("a") };
const LAB = { ...pairingWith("lab", "10.0.0.2", "lab-token"), scheme: "https" as const, fp: fp("b") };
const EXTRA = { scheme: "https" as const, host: "10.0.0.3", port: 8765, fp: fp("c") };

/** The certificate each computer really has. */
let certificates: Record<string, string>;
let asked: PinnedHttpRequest[];
let arrived: PinnedHttpRequest[];

const hostOf = ({ url }: PinnedHttpRequest) => /^https:\/\/([^:/]+)/.exec(url)?.[1] ?? "";
function native(): PinnedHttpNative {
  const bodies = new Map<string, string | null>();
  return {
    request: async (request) => {
      asked.push(request);
      if (request.fingerprint !== certificates[hostOf(request)]) {
        throw Object.assign(new Error("no match"), { code: "ERR_CERTIFICATE_MISMATCH" });
      }
      arrived.push(request);
      const server = { name: hostOf(request), version: "0.3.0", home_label: "trading" };
      const answer = request.url.endsWith("/pair")
        ? { device_id: "d_extra", token: "extra-token", scope: "mobile", server }
        : request.url.endsWith("/me")
          ? { device_id: "d", name: "Phone", platform: "ios", scope: "mobile", created: "", last_seen: "", server }
          : { ok: true, schema: "", data: { items: [] } };
      bodies.set(request.id, Buffer.from(JSON.stringify(answer)).toString("base64"));
      return { status: 200, statusText: "OK", headers: { "content-type": "application/json" } };
    },
    readChunk: async (id) => {
      const body = bodies.get(id) ?? null;
      bodies.set(id, null);
      return body;
    },
    cancel: async () => undefined,
  };
}

const settle = () => jest.advanceTimersByTimeAsync(100);
/** The two computers as they are paired, with nothing asked yet. */
async function start() {
  const store = new ConnectionStore(new FakeVault());
  await store.open();
  await store.add(DESK);
  await store.add(LAB);
  const computers = new Computers({ jitter: () => 1, store });
  await computers.start();
  await settle();
  return computers;
}

beforeEach(async () => {
  jest.useFakeTimers();
  await AsyncStorage.clear();
  certificates = { "10.0.0.1": fp("a"), "10.0.0.2": fp("b"), "10.0.0.3": fp("c") };
  asked = [];
  arrived = [];
  mockModule.native = native();
  mockPlain.mockClear();
});
afterEach(() => {
  expect(mockPlain).not.toHaveBeenCalled();
  jest.useRealTimers();
  jest.restoreAllMocks();
});

const said = (request: PinnedHttpRequest) => [hostOf(request), request.fingerprint, request.headers["authorization"] ?? null];

it("PIN-R1 asks every computer with the fingerprint and the token of its own pairing, and the code goes with that of the link", async () => {
  const computers = await start();
  await computers.linkOf("d_desk")!.transport.run(["version"]);
  await computers.linkOf("d_lab")!.transport.run(["version"]);
  await computers.pair(EXTRA, "ABCD2345", "Phone", "ios");
  await settle();
  const right: Record<string, unknown[][]> = {
    "10.0.0.1": [["10.0.0.1", fp("a"), "Bearer desk-token"]],
    "10.0.0.2": [["10.0.0.2", fp("b"), "Bearer lab-token"]],
    // Without a token there is only the request that pairs.
    "10.0.0.3": [["10.0.0.3", fp("c"), null], ["10.0.0.3", fp("c"), "Bearer extra-token"]],
  };
  expect(new Set(asked.map(hostOf))).toEqual(new Set(Object.keys(right)));
  for (const request of asked) {
    expect(right[hostOf(request)]).toContainEqual(said(request));
  }
  expect(asked.filter((request) => request.body?.includes("ABCD2345")).map(said)).toEqual([["10.0.0.3", fp("c"), null]]);
  computers.close();
});

it("PIN-R1 sends nothing to a computer with another certificate: not the token, not a command, not the code, and keeps no pairing", async () => {
  // The certificates of the two are swapped: each is a certificate this device knows, but not that of this address.
  certificates = { "10.0.0.1": fp("b"), "10.0.0.2": fp("a"), "10.0.0.3": fp("a") };
  const computers = await start();
  for (const id of ["d_desk", "d_lab"]) {
    await expect(computers.linkOf(id)!.transport.run(["connectors", "halt", "--", "fake:main"])).rejects.toMatchObject({ kind: "CERTIFICATE" });
  }
  await expect(computers.pair(EXTRA, "ABCD2345", "Phone", "ios")).rejects.toMatchObject({ kind: "CERTIFICATE" });
  await settle();
  expect(asked.length).toBeGreaterThan(4);
  expect(arrived).toEqual([]);
  expect(computers.snapshot().computers.map((computer) => computer.id)).toEqual(["d_desk", "d_lab"]);
  computers.close();
});

it("PIN-R1 sends nothing at all in a build that cannot compare a certificate", async () => {
  mockModule.native = null;
  const computers = await start();
  await expect(computers.linkOf("d_desk")!.transport.run(["version"])).rejects.toMatchObject({ kind: "NETWORK" });
  await expect(computers.pair(EXTRA, "ABCD2345", "Phone", "ios")).rejects.toMatchObject({ kind: "NETWORK" });
  computers.close();
});
