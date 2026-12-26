import { ConnectionStore, LIST_KEY, SLOTS, STORAGE_KEY, StorageUnreadable, entryKey, type Kept, type Pairing } from "../store";
import { BREAKS, FakeVault, type Break } from "./vault";

jest.mock("expo-secure-store");

// The rules of the pairings on this device (src/logic/logic.json): moving the one pairing of the app before it knew several
// computers, and every change after it, with the app ending or the store failing at every single step.

const pairing = (n: number, more: Partial<Pairing> = {}): Pairing => ({
  scheme: "https",
  host: `192.168.1.${n}`,
  port: 8765,
  fp: String(n % 10).repeat(64),
  token: `token-${n}-secret`,
  deviceId: `d_${n}`,
  deviceName: "Phone",
  serverName: `pc-${n}`,
  serverVersion: "0.3.0",
  homeLabel: "trading",
  pairedAt: `2026-12-0${n}T04:30:00.000Z`,
  ...more,
});
const OLD = pairing(1);
const before = (): Record<string, string> => ({ [STORAGE_KEY]: JSON.stringify(OLD) });

const open = (vault: FakeVault) => new ConnectionStore(vault).open();
/** What an app that starts now has, with a store that works. */
const restart = async (items: Record<string, string>) => {
  const vault = new FakeVault({ ...items });
  return { vault, kept: await open(vault) };
};
const paired = (kept: Kept) => kept.computers.map((computer) => computer.pairing);
const entries = (items: Record<string, string>) => Object.keys(items).filter((key) => key !== LIST_KEY);
const tokens = (text: string) => text.match(/token-[\w-]+/g) ?? [];

/** The steps of one run without a break. */
async function stepsOf(items: Record<string, string>, act: (vault: FakeVault) => Promise<unknown>): Promise<number> {
  const vault = new FakeVault({ ...items });
  await act(vault);
  return vault.steps;
}

/** Runs `act` with a break at every step, each kind of break. */
async function everyCut(items: Record<string, string>, act: (vault: FakeVault) => Promise<unknown>, check: (vault: FakeVault, at: Break) => Promise<void>): Promise<number> {
  const steps = await stepsOf(items, act);
  let cuts = 0;
  // A run after a failure may take more steps than one without.
  for (let step = 1; step <= steps + 4; step += 1) {
    for (const kind of BREAKS) {
      const vault = new FakeVault({ ...items }, { ...kind, step });
      await act(vault).catch(() => undefined);
      await check(vault, { ...kind, step });
      cuts += 1;
    }
  }
  return cuts;
}

const said = (at: Break) => `${at.how} ${at.done ? "after" : "before"} step ${at.step}`;

describe("the move of the pairing from before the app knew several computers", () => {
  it("MOVE-R1 keeps the address, the token, the device id, the fingerprint and the date", async () => {
    const { vault, kept } = await restart(before());
    expect(paired(kept)).toEqual([OLD]);
    expect(kept.current).toBe(OLD.deviceId);
    expect(kept.computers[0]).toMatchObject({ id: "d_1", serverName: "pc-1", pairedAt: OLD.pairedAt, revokedAt: null, name: null, unread: false });
    expect(entries(vault.items)).toEqual([entryKey(0)]);
    expect(JSON.parse(vault.items[entryKey(0)]!)).toEqual(OLD);
  });

  it("MOVE-R2 changes nothing at the second start and at every one after it", async () => {
    const { vault } = await restart(before());
    for (let start = 0; start < 3; start += 1) {
      const next = await restart(vault.items);
      expect(paired(next.kept)).toEqual([OLD]);
      expect(next.vault.changes).toEqual([]);
      expect(next.vault.items).toEqual(vault.items);
    }
  });

  const whole = async (items: Record<string, string>, where: string) => {
    const { vault, kept } = await restart(items);
    expect([where, paired(kept)]).toEqual([where, [OLD]]);
    expect([where, entries(vault.items).length, vault.items[STORAGE_KEY]]).toEqual([where, 1, undefined]);
    expect([where, (await restart(vault.items)).vault.changes]).toEqual([where, []]);
  };
  /** At no moment is the pairing only half there. */
  const alwaysThere = (vault: FakeVault, where: string) => {
    const lost = vault.history.filter((items) => !entries(items).some((key) => items[key] === JSON.stringify(OLD)));
    expect([where, lost]).toEqual([where, []]);
  };

  it("MOVE-R3 has the pairing, once, after the app ended or the store failed at any step, and finishes the move", async () => {
    const cuts = await everyCut(before(), open, async (vault, at) => {
      alwaysThere(vault, said(at));
      await whole(vault.items, said(at));
    });
    expect(cuts).toBeGreaterThan(100);
  });

  it("MOVE-R3 holds for every two cuts in a row", async () => {
    // Many breaks leave the same behind: each of those is started from once.
    const left = new Map<string, string>();
    await everyCut(before(), open, async (first, one) => void left.set(JSON.stringify(first.items), said(one)));
    const ends = new Map<string, string>();
    for (const [items, one] of left) {
      await everyCut(JSON.parse(items), open, async (second, two) => {
        alwaysThere(second, `${one}, then ${said(two)}`);
        ends.set(JSON.stringify(second.items), `${one}, then ${said(two)}`);
      });
    }
    expect(left.size).toBeGreaterThan(4);
    for (const [items, where] of ends) {
      await whole(JSON.parse(items), where);
    }
  });

  it("MOVE-R3 works with the pairing also in the run in which the move failed", async () => {
    await everyCut(before(), open, async (vault, at) => {
      const run = await open(new FakeVault({ ...before() }, at)).catch((error: unknown) => error);
      if (run instanceof StorageUnreadable) {
        return;
      }
      expect([said(at), paired(run as Kept)]).toEqual([said(at), [OLD]]);
    });
  });

  it("MOVE-R3 brings a computer that was forgotten in a run whose move failed not back", async () => {
    await everyCut(
      before(),
      async (vault) => {
        const store = new ConnectionStore(vault);
        await store.open();
        await store.forget("d_1");
        vault.changes.push("forgotten");
      },
      async (vault, at) => {
        if (vault.changes.includes("forgotten")) {
          expect([said(at), paired((await restart(vault.items)).kept)]).toEqual([said(at), []]);
        }
      },
    );
  });

  it("MOVE-R4 takes a store that cannot be read not for an empty one: nothing is changed and the start says so", async () => {
    const { vault: moved } = await restart(before());
    for (const items of [before(), moved.items]) {
      for (const key of [LIST_KEY, ...entries(items)]) {
        const vault = new FakeVault({ ...items });
        vault.locked.add(key);
        await expect(open(vault)).rejects.toBeInstanceOf(StorageUnreadable);
        expect(vault.changes).toEqual([]);
        vault.locked.clear();
        expect(paired(await open(vault))).toEqual([OLD]);
      }
    }
  });

  it("MOVE-R4 changes nothing for a computer that cannot be read beside one that can", async () => {
    const vault = new FakeVault(before());
    const store = new ConnectionStore(vault);
    await store.open();
    await store.add(pairing(2));
    const items = { ...vault.items };
    const next = new FakeVault({ ...items });
    next.locked.add(entryKey(0));
    const kept = await open(next);
    expect(kept.computers.map(({ id, unread, pairing: one }) => [id, unread, one?.token])).toEqual([
      ["d_1", true, undefined],
      ["d_2", false, "token-2-secret"],
    ]);
    expect(next.items).toEqual(items);
  });

  it.each([
    ["no JSON", "{"],
    ["an https pairing without its fingerprint", JSON.stringify({ ...OLD, fp: undefined })],
    ["a pairing without a token", JSON.stringify({ ...OLD, token: "" })],
  ])("MOVE-R4 leaves an entry it does not understand alone until a new pairing is kept: %s", async (_name, odd) => {
    const vault = new FakeVault({ [STORAGE_KEY]: odd });
    const store = new ConnectionStore(vault);
    expect((await store.open()).computers).toEqual([]);
    expect(vault.items).toEqual({ [STORAGE_KEY]: odd });
    await store.add(pairing(2));
    expect(vault.items[STORAGE_KEY]).toBeUndefined();
    expect(paired((await restart(vault.items)).kept)).toEqual([pairing(2)]);
  });
});

describe("several computers", () => {
  /** Two computers, as they are kept. */
  const two = async () => {
    const vault = new FakeVault();
    const store = new ConnectionStore(vault);
    await store.open();
    await store.add(pairing(1));
    await store.add(pairing(2));
    return vault.items;
  };
  const AGAIN = pairing(1, { token: "token-1-again", deviceId: "d_1b", pairedAt: "2026-12-09T04:30:00.000Z" });
  const acts: Record<string, { act: (store: ConnectionStore) => Promise<unknown>; after: (string | undefined)[][] }> = {
    // What the first computer's token may be after a break; the second one's never changes.
    "pairing a third": { act: (store) => store.add(pairing(3)), after: [["token-1-secret"]] },
    "pairing the first again": { act: (store) => store.add(AGAIN), after: [["token-1-secret"], ["token-1-again"]] },
    "a revoke of the first": { act: (store) => store.revoke("d_1", "token-1-secret", "2026-12-10T00:00:00Z"), after: [["token-1-secret"], [undefined]] },
    "forgetting the first": { act: (store) => store.forget("d_1"), after: [["token-1-secret"], []] },
    "a name for the first": { act: (store) => store.rename("d_1", "Desk"), after: [["token-1-secret"]] },
    "turning to the second": { act: (store) => store.select("d_2"), after: [["token-1-secret"]] },
  };

  it.each(Object.entries(acts))("KEEP-R1 touches no other computer, and leaves what was there or what is new, whatever breaks: %s", async (_name, { act, after }) => {
    const items = await two();
    await everyCut(
      items,
      async (vault) => {
        const store = new ConnectionStore(vault);
        await store.open();
        await act(store);
      },
      async (vault, at) => {
        const { kept, vault: next } = await restart(vault.items);
        const second = kept.computers.filter((computer) => computer.id === "d_2");
        expect([said(at), second.map((computer) => computer.pairing)]).toEqual([said(at), [pairing(2)]]);
        const first = kept.computers.filter((computer) => computer.id === "d_1").map((computer) => computer.pairing?.token);
        expect(after).toContainEqual(first);
        // Every entry that is left has a line.
        expect([said(at), entries(next.items).length]).toEqual([said(at), kept.computers.filter((computer) => computer.pairing).length]);
        expect([said(at), (await restart(next.items)).vault.changes]).toEqual([said(at), []]);
      },
    );
  });

  it("KEEP-R1 says that a pairing was not kept, and then the one before still works in this run", async () => {
    const items = await two();
    const steps = await stepsOf(items, open);
    const vault = new FakeVault({ ...items }, { step: steps + 1, how: "dies", done: false });
    const store = new ConnectionStore(vault);
    await store.open();
    await expect(store.add(AGAIN)).rejects.toMatchObject({ kind: "SERVER" });
    const kept = await store.select("d_1");
    expect(paired(kept)).toEqual([pairing(1), pairing(2)]);
  });

  it("KEEP-R2 has a token in the entry of its computer only, never in the list, at every step of every change", async () => {
    for (const { act } of Object.values(acts)) {
      const vault = new FakeVault({ ...before() });
      const store = new ConnectionStore(vault);
      await store.open();
      await store.add(pairing(2));
      await act(store);
      for (const items of vault.history) {
        expect(tokens(items[LIST_KEY] ?? "")).toEqual([]);
        for (const key of entries(items)) {
          expect(tokens(items[key]!)).toHaveLength(1);
        }
      }
    }
  });

  it("KEEP-R2 makes a line for an entry that has none", async () => {
    const items = await two();
    for (const list of [undefined, "{", JSON.stringify({ v: 1, computers: "?" })]) {
      const { [LIST_KEY]: _gone, ...rest } = items;
      const { kept } = await restart(list === undefined ? rest : { ...rest, [LIST_KEY]: list });
      expect(paired(kept)).toEqual([pairing(1), pairing(2)]);
    }
  });

  it("KEEP-R2 keeps a line whose entry is gone, and that computer can be paired again in it", async () => {
    const { [entryKey(0)]: _gone, ...rest } = await two();
    const vault = new FakeVault(rest);
    const store = new ConnectionStore(vault);
    const kept = await store.open();
    expect(kept.computers.map(({ id, pairing: one, unread, revokedAt }) => [id, one?.token, unread, revokedAt])).toEqual([
      ["d_1", undefined, false, null],
      ["d_2", "token-2-secret", false, null],
    ]);
    const again = await store.add(AGAIN);
    expect(again.id).toBe("d_1");
    expect(paired(again.kept)).toEqual([AGAIN, pairing(2)]);
  });

  it("KEEP-R3 puts a computer that is paired again into its own line, with its id and its name, and answers the pairing before", async () => {
    const vault = new FakeVault(await two());
    const store = new ConnectionStore(vault);
    await store.open();
    await store.rename("d_1", "Desk");
    // The same certificate at another address is the same computer.
    const moved = { ...AGAIN, host: "100.64.0.9" };
    const { kept, id, replaced } = await store.add(moved);
    expect([id, replaced]).toEqual(["d_1", pairing(1)]);
    expect(kept.computers.map(({ id: one, name, host }) => [one, name, host])).toEqual([
      ["d_1", "Desk", "100.64.0.9"],
      ["d_2", null, "192.168.1.2"],
    ]);
    expect(entries(vault.items)).toHaveLength(2);
  });

  it("KEEP-R3 takes another computer that has the address by now not for the one that had it", async () => {
    const store = new ConnectionStore(new FakeVault(await two()));
    await store.open();
    const { kept } = await store.add(pairing(3, { host: "192.168.1.1" }));
    expect(paired(kept)).toEqual([pairing(1), pairing(2), pairing(3, { host: "192.168.1.1" })]);
  });

  it("REVOKE-R1 marks the computer whose token was refused, takes its token off the device and leaves the others", async () => {
    const vault = new FakeVault(await two());
    const store = new ConnectionStore(vault);
    await store.open();
    const kept = await store.revoke("d_1", "token-1-secret", "2026-12-10T00:00:00Z");
    expect(kept.computers.map(({ id, revokedAt, pairing: one }) => [id, revokedAt, one?.token])).toEqual([
      ["d_1", "2026-12-10T00:00:00Z", undefined],
      ["d_2", null, "token-2-secret"],
    ]);
    expect(JSON.stringify(vault.items)).not.toContain("token-1");
    expect((await restart(vault.items)).kept).toEqual(kept);
  });

  it("REVOKE-R1 marks nothing for a late refusal of a token from before the computer was paired again", async () => {
    const store = new ConnectionStore(new FakeVault(await two()));
    await store.open();
    await store.add(AGAIN);
    const kept = await store.revoke("d_1", "token-1-secret", "2026-12-10T00:00:00Z");
    expect(kept.computers.map(({ revokedAt, pairing: one }) => [revokedAt, one?.token])).toEqual([
      [null, "token-1-again"],
      [null, "token-2-secret"],
    ]);
  });

  it("keeps as many computers as it has room for, and pairs one of them again when it is full", async () => {
    const vault = new FakeVault();
    const store = new ConnectionStore(vault);
    await store.open();
    const many = Array.from({ length: 16 }, (_, n) => pairing(n + 10, { fp: undefined, scheme: "http", pairedAt: "2026-12-01T00:00:00Z" }));
    for (const one of many) {
      expect(store.hasRoom(one)).toBe(true);
      await store.add(one);
    }
    expect(store.hasRoom(pairing(1))).toBe(false);
    await expect(store.add(pairing(1))).rejects.toMatchObject({ kind: "SERVER" });
    const again = await store.add({ ...many[3]!, token: "token-new" });
    expect(again.kept.computers).toHaveLength(16);
    expect(entries(vault.items)).toHaveLength(16);
    expect(SLOTS).toBeGreaterThan(16);
  });

  it("gives two computers with the same device id an id each", async () => {
    const store = new ConnectionStore(new FakeVault());
    await store.open();
    await store.add(pairing(1));
    const { kept } = await store.add(pairing(2, { deviceId: "d_1" }));
    expect(new Set(kept.computers.map((computer) => computer.id)).size).toBe(2);
  });

  it("does the steps of two calls one after the other", async () => {
    const vault = new FakeVault();
    const store = new ConnectionStore(vault);
    await store.open();
    await Promise.all([store.add(pairing(1)), store.add(pairing(2)), store.rename("d_1", "Desk"), store.forget("d_2")]);
    const { kept } = await restart(vault.items);
    expect(kept.computers.map(({ id, name }) => [id, name])).toEqual([["d_1", "Desk"]]);
  });

  it("changes nothing before it was opened", async () => {
    const vault = new FakeVault(before());
    await expect(new ConnectionStore(vault).add(pairing(2))).rejects.toMatchObject({ kind: "SERVER" });
    expect(vault.items).toEqual(before());
  });
});
