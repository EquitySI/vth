import AsyncStorage from "@react-native-async-storage/async-storage";
import NetInfo, { type NetInfoState } from "@react-native-community/netinfo";
import { act, cleanup, renderHook } from "@testing-library/react-native";
import * as SecureStore from "expo-secure-store";
import { AppState, type AppStateStatus } from "react-native";
import type { ReactNode } from "react";
import { CERTIFICATE_MESSAGE, RemoteError } from "../../api/errors";
import { ConnectionProvider, useConnection, type ConnectionContextValue } from "../provider";
import { SEEN_KEY } from "../seen";
import { LIST_KEY, STORAGE_KEY, entryKey, type Pairing } from "../store";
import { networkOf, newPc, pairingWith, secureItems, type FakePc } from "./pcs";

jest.mock("expo-secure-store");

// The computers of this device in the app (Spec 30 section 6.6): each has a state of its own, and what one of them answers
// changes nothing about another. The secure store and the computers are fakes; everything between them is real.

const DESK = pairingWith("desk", "10.0.0.1", "desk-token");
const LAB = pairingWith("lab", "10.0.0.2", "lab-token", { pairedAt: "2026-12-02T04:30:00.000Z" });
const line = (pairing: Pairing, slot: number) => ({
  id: pairing.deviceId, slot, device: pairing.deviceId, scheme: pairing.scheme, host: pairing.host, port: pairing.port, fp: pairing.fp ?? null,
  serverName: pairing.serverName, serverVersion: pairing.serverVersion, name: null, pairedAt: pairing.pairedAt, revokedAt: null,
});
const kept = (...pairings: Pairing[]): Record<string, string> => ({
  [LIST_KEY]: JSON.stringify({ v: 1, computers: pairings.map(line), current: pairings[0]?.deviceId ?? null, adding: [], dropping: [] }),
  ...Object.fromEntries(pairings.map((pairing, slot) => [entryKey(slot), JSON.stringify(pairing)])),
});

let app: (state: AppStateStatus) => void = () => undefined;
let network: (state: NetInfoState) => void = () => undefined;
let desk: FakePc;
let lab: FakePc;

const wait = (ms = 10) => act(async () => jest.advanceTimersByTimeAsync(ms));

async function start(fetchFn = networkOf({ "10.0.0.1:8765": desk, "10.0.0.2:8765": lab })) {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <ConnectionProvider fetchFn={fetchFn} jitterFn={() => 1}>
      {children}
    </ConnectionProvider>
  );
  const hook = await renderHook(() => useConnection(), { wrapper });
  await wait();
  return hook.result as { current: ConnectionContextValue };
}

const states = ({ current }: { current: ConnectionContextValue }) => Object.fromEntries(current.computers.map((computer) => [computer.id, computer.link?.state ?? "none"]));
const asked = (pc: FakePc) => pc.calls.filter((call) => call.startsWith("me")).length;

beforeEach(async () => {
  jest.useFakeTimers();
  desk = newPc("desk", "desk-token");
  lab = newPc("lab", "lab-token");
  await AsyncStorage.clear();
  jest.spyOn(AppState, "addEventListener").mockImplementation(((_type: string, listener: typeof app) => {
    app = listener;
    return { remove: () => undefined };
  }) as never);
  (NetInfo.addEventListener as jest.Mock).mockImplementation((listener) => {
    network = listener;
    return () => undefined;
  });
});

afterEach(async () => {
  await cleanup();
  jest.useRealTimers();
  jest.restoreAllMocks();
});

describe("one computer", () => {
  it("is unpaired when nothing is stored", async () => {
    secureItems();
    const { current } = await start();
    expect(current).toMatchObject({ state: "unpaired", pairing: null, transport: null, computer: null, computers: [], unreadable: false });
  });

  it("MOVE-R1 is paired after the update as before it, and hears nothing of the move", async () => {
    const items = secureItems({ [STORAGE_KEY]: JSON.stringify(DESK) });
    const connection = await start();
    expect(connection.current.state).toBe("connected");
    const { token: _token, ...safe } = DESK;
    expect(connection.current.pairing).toEqual(safe);
    expect(connection.current.server?.name).toBe("desk");
    // The two reads of every start, and nothing else.
    expect(desk.calls).toEqual(["me desk-token", "chat sessions list desk-token"]);
    expect(JSON.parse(items[entryKey(0)]!)).toEqual(DESK);
    expect(items[STORAGE_KEY]).toBeUndefined();
  });

  it("MOVE-R4 is not unpaired while the secure store does not answer, and is there when it does", async () => {
    const items = secureItems(kept(DESK));
    const before = { ...items };
    (SecureStore.getItemAsync as jest.Mock).mockRejectedValue(new Error("locked"));
    const connection = await start();
    expect(connection.current).toMatchObject({ unreadable: true, state: "checking", computers: [] });
    expect(items).toEqual(before);
    secureItems(items);
    await act(async () => app("background"));
    await act(async () => app("active"));
    await wait();
    expect(connection.current).toMatchObject({ unreadable: false, state: "connected", computer: "d_desk" });
  });

  it("is asked again when the app comes back, and when the network does", async () => {
    secureItems(kept(DESK));
    const connection = await start();
    expect(asked(desk)).toBe(1);
    await act(async () => app("background"));
    await wait(60_000);
    expect(asked(desk)).toBe(1);
    await act(async () => app("active"));
    await wait();
    expect(asked(desk)).toBe(2);
    await act(async () => network({ isConnected: false } as NetInfoState));
    expect(connection.current.state).toBe("offline");
    await wait(60_000);
    expect(asked(desk)).toBe(2);
    await act(async () => network({ isConnected: true } as NetInfoState));
    await wait();
    expect(connection.current.state).toBe("connected");
  });

  it("is asked every 30 s while it answers", async () => {
    secureItems(kept(DESK));
    await start();
    await wait(30_000);
    expect(asked(desk)).toBe(2);
    await wait(30_000);
    expect(asked(desk)).toBe(3);
  });

  it("is tried again after 1, 2, 4 and 8 s, is unreachable then, and Retry finds it", async () => {
    secureItems(kept(DESK));
    desk.down = true;
    const connection = await start();
    for (const pause of [1_000, 2_000, 4_000]) {
      expect(connection.current.state).toBe("reconnecting");
      await wait(pause);
    }
    expect(connection.current.state).toBe("reconnecting");
    await wait(8_000);
    expect(connection.current.state).toBe("unreachable");
    expect(connection.current.recentErrors[0]).toMatchObject({ kind: "NETWORK", command: "me" });
    desk.down = false;
    await act(async () => connection.current.retry());
    expect(connection.current).toMatchObject({ state: "connected", error: null });
  });

  it("is unreachable at once with another certificate, no timer tries it, and Retry does once", async () => {
    secureItems(kept({ ...DESK, scheme: "https", fp: "ab".repeat(32) }));
    let other = true;
    const real = networkOf({ "10.0.0.1:8765": desk });
    const connection = await start((async (...args: Parameters<typeof fetch>) => {
      if (other) {
        desk.calls.push("me refused");
        throw new RemoteError("CERTIFICATE", CERTIFICATE_MESSAGE);
      }
      return real(...args);
    }) as typeof fetch);
    expect(connection.current).toMatchObject({ state: "unreachable", error: CERTIFICATE_MESSAGE });
    await wait(300_000);
    expect(asked(desk)).toBe(1);
    await act(async () => connection.current.retry());
    expect(asked(desk)).toBe(2);
    expect(connection.current.state).toBe("unreachable");
    other = false;
    await act(async () => connection.current.retry());
    expect(connection.current).toMatchObject({ state: "connected", error: null });
  });

  it("sends no command of an https pairing in a build that cannot check the certificate", async () => {
    secureItems(kept({ ...DESK, scheme: "https", fp: "ab".repeat(32) }));
    const connection = await start(null as never);
    await act(async () => void (await expect(connection.current.transport!.run(["version"])).rejects.toMatchObject({ kind: "NETWORK" })));
  });
});

describe("several computers", () => {
  it("have a state each, and say what works and waits there and when they answered last", async () => {
    secureItems(kept(DESK, LAB));
    lab.down = true;
    desk.chats = [{ work: { state: "working" } }, { work: { state: "waiting" } }, { work: { state: "waiting" } }, { work: { state: "done" } }, {}];
    const connection = await start();
    expect(states(connection)).toEqual({ d_desk: "connected", d_lab: "reconnecting" });
    const [first, second] = connection.current.computers;
    expect(first).toMatchObject({ work: { working: 1, waiting: 2 }, seen: { name: "desk", version: "0.3.0" } });
    expect(second).toMatchObject({ work: null, seen: null });
    expect(JSON.stringify(connection.current.computers)).not.toMatch(/-token|"fp"/);
    expect(await AsyncStorage.getItem(SEEN_KEY)).not.toMatch(/token|10\.0\.0/);
  });

  it("KEEP-R1 pairing another one sends nothing to the first and leaves it as it was", async () => {
    const items = secureItems(kept(DESK));
    const connection = await start();
    const { transport } = connection.current;
    const before = desk.calls.length;
    let id = "";
    await act(async () => void ({ id } = await connection.current.pair({ scheme: "http", host: "10.0.0.2", port: 8765 }, "ABCD-2345", " Pixel 8 ", "android")));
    await wait();
    expect(states(connection)).toEqual({ d_desk: "connected", d_lab_1: "connected" });
    expect(id).toBe("d_lab_1");
    expect(desk.calls.slice(before)).toEqual([]);
    // The app stays on the computer it was on, over the same connection.
    expect(connection.current.computer).toBe("d_desk");
    expect(connection.current.transport).toBe(transport);
    expect(JSON.parse(items[entryKey(0)]!)).toEqual(DESK);
  });

  it("KEEP-R1 a code that is refused changes nothing, and says why and how many tries are left", async () => {
    const items = secureItems(kept(DESK));
    const connection = await start();
    const before = { ...items };
    await act(async () => {
      await expect(connection.current.pair({ scheme: "http", host: "10.0.0.2", port: 8765 }, "WRONG", "Pixel 8", "android")).rejects.toMatchObject({
        kind: "PAIR_CODE_INVALID",
        details: { answer: "PAIR_CODE_WRONG", tries_left: 4 },
      });
    });
    expect(items).toEqual(before);
    expect(connection.current).toMatchObject({ state: "connected", computer: "d_desk" });
  });

  it("KEEP-R1 pairing the same one again keeps its line, uses the new token, and ends the old one there only then", async () => {
    const items = secureItems(kept(DESK, LAB));
    const connection = await start();
    const before = desk.calls.length;
    const old = connection.current.transport!;
    await act(async () => void (await connection.current.pair({ scheme: "http", host: "10.0.0.1", port: 8765 }, "ABCD2345", "Pixel 8", "android")));
    await wait();
    expect(states(connection)).toEqual({ d_desk: "connected", d_lab: "connected" });
    expect(connection.current.computer).toBe("d_desk");
    expect(desk.calls.slice(before).filter((call) => !call.startsWith("chat"))).toEqual(["pair", "me desk-token-1", "unpair desk-token"]);
    expect(JSON.stringify(items)).not.toContain('desk-token\\"');
    // The connection from before is used by nobody any more.
    await expect(old.run(["version"])).rejects.toMatchObject({ kind: "UNAUTHORIZED" });
  });

  it("KEEP-R1 a pairing that could not be stored leaves the one before in use", async () => {
    const items = secureItems(kept(DESK));
    const connection = await start();
    (SecureStore.setItemAsync as jest.Mock).mockRejectedValue(new Error("full"));
    await act(async () => {
      await expect(connection.current.pair({ scheme: "http", host: "10.0.0.1", port: 8765 }, "ABCD2345", "Pixel 8", "android")).rejects.toMatchObject({ kind: "SERVER" });
    });
    expect(desk.calls).not.toContain("unpair desk-token");
    expect(connection.current.state).toBe("connected");
    expect(items).toEqual(kept(DESK));
  });

  it("KEEP-R2 knows the computer of an address before anything is sent, by the line the new pairing would take", async () => {
    secureItems(kept(DESK, LAB));
    const connection = await start();
    const calls = [desk.calls.length, lab.calls.length];
    expect(connection.current.known({ scheme: "http", host: "10.0.0.2", port: 8765 })).toBe("d_lab");
    expect(connection.current.known({ scheme: "http", host: "10.0.0.2", port: 8766 })).toBeNull();
    expect(connection.current.known({ scheme: "http", host: "10.0.0.9", port: 8765 })).toBeNull();
    expect([desk.calls.length, lab.calls.length]).toEqual(calls);
  });

  it("KEEP-R1 a pairing that is stopped before it was answered leaves everything as it was", async () => {
    const items = secureItems(kept(DESK));
    const connection = await start();
    lab.hold = new Promise(() => undefined);
    const stop = new AbortController();
    const asked = connection.current.pair({ scheme: "http", host: "10.0.0.2", port: 8765 }, "ABCD2345", "Pixel 8", "android", stop.signal).catch((error: unknown) => error);
    await wait();
    await act(async () => stop.abort());
    expect(await asked).toMatchObject({ kind: "ABORTED" });
    await wait(60_000);
    expect(lab.calls.filter((call) => call.startsWith("pair"))).toHaveLength(1);
    expect(items).toMatchObject(kept(DESK));
    expect(states(connection)).toEqual({ d_desk: "connected" });
  });

  it("REVOKE-R1 a refused token ends that computer's pairing alone, with its date", async () => {
    const items = secureItems(kept(DESK, LAB));
    const connection = await start();
    lab.tokens.clear();
    lab.revokedAt = "2026-12-20T09:00:00Z";
    await wait(30_000);
    expect(states(connection)).toEqual({ d_desk: "connected", d_lab: "none" });
    expect(connection.current.computers[1]).toMatchObject({ id: "d_lab", revokedAt: "2026-12-20T09:00:00Z", serverName: "lab" });
    expect(connection.current).toMatchObject({ computer: "d_desk", state: "connected" });
    expect(JSON.stringify(items)).not.toContain("lab-token");
    expect(JSON.parse(items[entryKey(0)]!)).toEqual(DESK);
    const calls = lab.calls.length;
    await wait(300_000);
    expect(lab.calls).toHaveLength(calls);
  });

  it("REVOKE-R1 the one the app is on stays the one it is on: nothing goes to another by itself", async () => {
    secureItems(kept(DESK, LAB));
    const connection = await start();
    desk.tokens.clear();
    await act(async () => void (await connection.current.transport!.run(["runs", "list"]).catch(() => undefined)));
    await wait();
    expect(connection.current).toMatchObject({ computer: "d_desk", state: "unpaired", transport: null, pairing: null });
    expect(connection.current.computers[0]!.revokedAt).not.toBeNull();
  });

  it("REVOKE-R1 a late refusal of the old token does not end the new pairing", async () => {
    secureItems(kept(DESK));
    const connection = await start();
    let answer: () => void = () => undefined;
    desk.hold = new Promise((resolve) => (answer = resolve));
    const late = connection.current.transport!.run(["runs", "list"]).catch((error: unknown) => error);
    await wait();
    desk.hold = null;
    await act(async () => void (await connection.current.pair({ scheme: "http", host: "10.0.0.1", port: 8765 }, "ABCD2345", "Pixel 8", "android")));
    await wait();
    await act(async () => answer());
    expect(await late).toMatchObject({ kind: "UNAUTHORIZED" });
    await wait();
    expect(connection.current).toMatchObject({ state: "connected", computer: "d_desk" });
    expect(connection.current.computers[0]).toMatchObject({ revokedAt: null });
  });

  it("starts on one it has a key for when the last one ended its pairing", async () => {
    const items = kept(DESK, LAB);
    const list = JSON.parse(items[LIST_KEY]!);
    list.computers[0] = { ...list.computers[0], slot: null, revokedAt: "2026-12-20T09:00:00Z" };
    secureItems({ ...items, [LIST_KEY]: JSON.stringify(list) });
    expect((await start()).current).toMatchObject({ computer: "d_lab", state: "connected" });
  });

  it("SWITCH-R1 turns to another one with its own connection, and is there again at the next start", async () => {
    const items = secureItems(kept(DESK, LAB));
    const connection = await start();
    const before = connection.current.transport!;
    let answer: () => void = () => undefined;
    lab.hold = new Promise((resolve) => (answer = resolve));
    let turned: Promise<void> = Promise.resolve();
    await act(async () => void (turned = connection.current.open("d_lab")));
    // It is on the other one at once, which has not answered yet.
    expect(connection.current).toMatchObject({ opening: "d_lab", computer: "d_lab", state: "checking", pairing: { serverName: "lab" } });
    expect(connection.current.transport).not.toBe(before);
    await act(async () => {
      answer();
      await turned;
    });
    expect(connection.current).toMatchObject({ opening: null, computer: "d_lab", state: "connected", pairing: { serverName: "lab" } });
    const labs = lab.calls.length;
    // What was opened before the switch still speaks to the computer it was opened on, and to no other.
    await act(async () => void (await before.run(["connectors", "halt", "--", "fake:main"])));
    expect(desk.calls.at(-1)).toBe("connectors halt desk-token");
    expect(lab.calls).toHaveLength(labs);
    expect(JSON.parse(items[LIST_KEY]!).current).toBe("d_lab");
  });

  it("SWITCH-R1 turns to one that does not answer too, and says so", async () => {
    secureItems(kept(DESK, LAB));
    lab.down = true;
    const connection = await start();
    await act(async () => connection.current.open("d_lab"));
    expect(connection.current).toMatchObject({ computer: "d_lab", state: "reconnecting" });
  });

  it("SWITCH-R1 goes to the last one that was chosen", async () => {
    secureItems(kept(DESK, LAB));
    const connection = await start();
    let answer: () => void = () => undefined;
    lab.hold = new Promise((resolve) => (answer = resolve));
    await act(async () => {
      const first = connection.current.open("d_lab");
      await connection.current.open("d_desk");
      answer();
      await first;
    });
    expect(connection.current).toMatchObject({ computer: "d_desk", opening: null });
  });

  it("FORGET-R1 takes the token off the device first, then tells that computer, and turns to one that is left", async () => {
    const items = secureItems(kept(DESK, LAB));
    const connection = await start();
    await act(async () => connection.current.forget("d_desk"));
    await wait();
    expect(states(connection)).toEqual({ d_lab: "connected" });
    expect(connection.current.computer).toBe("d_lab");
    expect(JSON.stringify(items)).not.toContain("desk-token");
    expect(desk.calls.at(-1)).toBe("unpair desk-token");
    expect(lab.calls.some((call) => call.startsWith("unpair"))).toBe(false);
  });

  it("FORGET-R1 forgets one that does not answer, and the last one leaves nothing", async () => {
    const items = secureItems(kept(DESK));
    desk.down = true;
    const connection = await start();
    await act(async () => connection.current.forget("d_desk"));
    await wait(10_000);
    expect(connection.current).toMatchObject({ state: "unpaired", computers: [], computer: null });
    expect(JSON.stringify(items)).not.toContain("token");
  });

  it("FORGET-R1 changes nothing, here and there, when the device cannot forget it", async () => {
    secureItems(kept(DESK));
    const connection = await start();
    (SecureStore.setItemAsync as jest.Mock).mockRejectedValue(new Error("full"));
    await act(async () => {
      await expect(connection.current.forget("d_desk")).rejects.toMatchObject({ message: "The pairing could not be removed from this device." });
    });
    expect(desk.calls.some((call) => call.startsWith("unpair"))).toBe(false);
    expect(connection.current.state).toBe("connected");
  });

  it("has a name of this device for a computer, and says when it could not be kept", async () => {
    secureItems(kept(DESK));
    const connection = await start();
    await act(async () => connection.current.rename("d_desk", "My desk"));
    expect(connection.current.computers[0]).toMatchObject({ name: "My desk", serverName: "desk" });
    (SecureStore.setItemAsync as jest.Mock).mockRejectedValue(new Error("full"));
    await act(async () => {
      await expect(connection.current.rename("d_desk", "Other")).rejects.toMatchObject({ message: "The name could not be kept on this device." });
    });
    expect(connection.current.computers[0]!.name).toBe("My desk");
  });
});
