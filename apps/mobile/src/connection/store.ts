import * as SecureStore from "expo-secure-store";
import { RemoteError } from "../api/errors";
import { normalizeFingerprint } from "../api/tls";

// The pairings of this device, in the secure store: one entry for each computer, and beside them the list of the computers,
// which holds no token. The system may end the app between any two steps and any step may fail, so the list also names the
// entry that is being written (`adding`) and the ones that have to go (`dropping`): the next start finishes both. An old entry
// goes only after the new one was read back and the list names it. The rules are in src/logic/logic.json (MOVE, KEEP,
// REVOKE, FORGET).

export interface Pairing {
  scheme: "http" | "https";
  host: string;
  port: number;
  fp?: string;
  token: string;
  deviceId: string;
  deviceName: string;
  serverName: string;
  serverVersion: string;
  homeLabel: string;
  pairedAt: string;
}

/** The one entry of the app before it knew several computers. Its pairing is moved into an entry of its own. */
export const STORAGE_KEY = "vt.pairing.v1";
export const LIST_KEY = "vt.computers.v1";
export const entryKey = (slot: number): string => `vt.computer.${slot}`;

/** How many computers a device keeps. There are more slots, so that one that could not be emptied yet is in nobody's way. */
export const MAX_COMPUTERS = 16;
export const SLOTS = 24;

/** Where a pairing is: a numbered entry, or the entry of the app before it knew several computers. */
type Slot = number | "v1";
const keyOf = (slot: Slot): string => (slot === "v1" ? STORAGE_KEY : entryKey(slot));

/** One line of the list. */
export interface Line {
  /** The same for as long as the computer is in the list, also when it is paired again. */
  id: string;
  /** null: its token is not on this device any more. */
  slot: Slot | null;
  /** The device id of its pairing. */
  device: string;
  scheme: "http" | "https";
  host: string;
  port: number;
  fp: string | null;
  serverName: string;
  serverVersion: string;
  /** What this device calls it; null: the computer's own name. */
  name: string | null;
  pairedAt: string;
  /** When the computer unpaired this device; null while it did not. */
  revokedAt: string | null;
}

interface List {
  v: 1;
  computers: Line[];
  /** The one the app is on. */
  current: string | null;
  adding: number[];
  dropping: Slot[];
}

const EMPTY: List = { v: 1, computers: [], current: null, adding: [], dropping: [] };

export interface KeptComputer extends Omit<Line, "slot"> {
  /** null: only pairing it again helps, or its entry cannot be read now (`unread`). */
  pairing: Pairing | null;
  /** The secure store did not give its entry; it may at the next try. */
  unread: boolean;
}

export interface Kept {
  computers: KeptComputer[];
  current: string | null;
}

/** The secure store does not answer, so what is paired is not known: that is not "nothing is paired". */
export class StorageUnreadable extends Error {}

/** The three calls of the secure store. */
export interface Vault {
  get: (key: string) => Promise<string | null>;
  set: (key: string, value: string) => Promise<void>;
  remove: (key: string) => Promise<void>;
}

const OPTIONS: SecureStore.SecureStoreOptions = { keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY };

const deviceVault: Vault = {
  get: (key) => SecureStore.getItemAsync(key, OPTIONS),
  set: (key, value) => SecureStore.setItemAsync(key, value, OPTIONS),
  remove: (key) => SecureStore.deleteItemAsync(key, OPTIONS),
};

const isRecord = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null;
const isText = (value: unknown): value is string => typeof value === "string";
const isName = (value: unknown): value is string => isText(value) && value.length > 0;
const isPort = (value: unknown): boolean => typeof value === "number" && value >= 1 && value <= 65535;
const isSlot = (value: unknown): value is number => Number.isInteger(value) && (value as number) >= 0 && (value as number) < SLOTS;

function json(text: string | null): unknown {
  try {
    return text === null ? null : JSON.parse(text);
  } catch {
    return null;
  }
}

function pairingIn(text: string | null): Pairing | null {
  const p = json(text);
  const whole =
    isRecord(p) &&
    (p.scheme === "http" || (p.scheme === "https" && isText(p.fp) && normalizeFingerprint(p.fp) !== null)) &&
    isName(p.host) &&
    isPort(p.port) &&
    isName(p.token) &&
    isName(p.deviceId) &&
    [p.deviceName, p.serverName, p.serverVersion, p.homeLabel, p.pairedAt].every(isText);
  return whole ? (p as unknown as Pairing) : null;
}

const isLine = (value: unknown): value is Line =>
  isRecord(value) &&
  isName(value.id) &&
  isName(value.device) &&
  (value.slot === null || value.slot === "v1" || isSlot(value.slot)) &&
  (value.scheme === "http" || value.scheme === "https") &&
  isName(value.host) &&
  isPort(value.port) &&
  (value.fp === null || isText(value.fp)) &&
  (value.name === null || isText(value.name)) &&
  (value.revokedAt === null || isText(value.revokedAt)) &&
  [value.serverName, value.serverVersion, value.pairedAt].every(isText);

/** The list as it was kept; null when there is none, or none that can be understood. */
function listIn(text: string | null): List | null {
  const list = json(text);
  const whole =
    isRecord(list) &&
    list.v === 1 &&
    Array.isArray(list.computers) &&
    list.computers.every(isLine) &&
    (list.current === null || isText(list.current)) &&
    Array.isArray(list.adding) &&
    list.adding.every(isSlot) &&
    Array.isArray(list.dropping) &&
    list.dropping.every((slot) => slot === "v1" || isSlot(slot));
  return whole ? (list as unknown as List) : null;
}

type Address = Pick<Pairing, "scheme" | "host" | "port" | "serverName"> & { fp?: string | null };

/** The line of the same computer: the one with its certificate, else the one at its address. At one address there may be
 * another computer by now: it has another certificate and another name. */
function sameComputer<T extends Address>(lines: readonly T[], one: Address): T | undefined {
  const fp = (row: Address) => (row.scheme === "https" && row.fp ? normalizeFingerprint(row.fp) : null);
  const mine = fp(one);
  return (
    lines.find((line) => mine !== null && fp(line) === mine) ??
    lines.find(
      (line) =>
        line.host.toLowerCase() === one.host.toLowerCase() &&
        line.port === one.port &&
        !(mine !== null && fp(line) !== null && line.serverName !== one.serverName),
    )
  );
}

const without = <T>(rows: readonly T[], gone: readonly T[]): T[] => rows.filter((row) => !gone.includes(row));

/** The list with this pairing in it: in the line of its computer, whose earlier entry has to go, or in a new line. */
function placed(list: List, pairing: Pairing, slot: Slot): List {
  const before = sameComputer(list.computers, pairing);
  const taken = (id: string) => list.computers.some((line) => line.id === id);
  let id = before?.id ?? pairing.deviceId;
  while (!before && taken(id)) {
    id = `${id}_`;
  }
  const line: Line = {
    id,
    slot,
    device: pairing.deviceId,
    scheme: pairing.scheme,
    host: pairing.host,
    port: pairing.port,
    fp: pairing.fp ?? null,
    serverName: pairing.serverName,
    serverVersion: pairing.serverVersion,
    name: before?.name ?? null,
    pairedAt: pairing.pairedAt,
    revokedAt: null,
  };
  const old = before && before.slot !== null && before.slot !== slot ? [before.slot] : [];
  return {
    ...list,
    computers: before ? list.computers.map((row) => (row === before ? line : row)) : [...list.computers, line],
    current: list.current ?? id,
    adding: list.adding.filter((one) => one !== slot),
    dropping: [...without(list.dropping, old), ...old],
  };
}

const failed = () => new RemoteError("SERVER", "secure storage failed");

export class ConnectionStore {
  /** What the app goes by. What is stored is the same unless `saved` is false. */
  private list = EMPTY;
  private saved = true;
  private opened = false;
  private readonly entries = new Map<string, Pairing>();
  private readonly unread = new Set<string>();
  /** The one old entry is there and is not understood: it goes when a new pairing is kept, not before. */
  private odd = false;
  private last: Promise<unknown> = Promise.resolve();

  constructor(private readonly vault: Vault = deviceVault) {}

  /** The steps of two calls never mix. */
  private inTurn<T>(job: () => Promise<T>): Promise<T> {
    const next = this.last.then(job, job);
    this.last = next.catch(() => undefined);
    return next;
  }

  /** Reads what is paired, and finishes what an earlier run of the app left undone. Throws `StorageUnreadable`, and changes
   * nothing, when no pairing could be read and there may be one. */
  open(): Promise<Kept> {
    return this.inTurn(async () => {
      this.opened = false;
      this.entries.clear();
      this.unread.clear();
      this.odd = false;
      const text = await this.vault.get(LIST_KEY).catch(() => {
        throw new StorageUnreadable();
      });
      const known = listIn(text);
      const hidden = known ? await this.read(known) : await this.rebuild();
      if (this.entries.size === 0 && hidden) {
        throw new StorageUnreadable();
      }
      this.opened = true;
      await this.finish().catch(() => undefined);
      return this.kept();
    });
  }

  /** The list and the entries it names. True when a read failed that could have given a pairing. */
  private async read(known: List): Promise<boolean> {
    let list = known;
    let hidden = false;
    for (const line of known.computers) {
      if (line.slot !== null) {
        try {
          const pairing = pairingIn(await this.vault.get(keyOf(line.slot)));
          if (pairing) {
            this.entries.set(line.id, pairing);
          }
        } catch {
          this.unread.add(line.id);
          hidden = true;
        }
      }
    }
    // A pairing whose line was not written any more: the app ended in between, or that write failed.
    for (const slot of known.adding) {
      try {
        const pairing = pairingIn(await this.vault.get(entryKey(slot)));
        list = pairing ? this.take(list, pairing, slot) : { ...list, adding: without(list.adding, [slot]) };
      } catch {
        hidden = true;
      }
    }
    if (![...list.computers.map((line) => line.slot), ...list.dropping].includes("v1")) {
      try {
        const old = await this.vault.get(STORAGE_KEY);
        const pairing = pairingIn(old);
        this.odd = old !== null && pairing === null;
        if (pairing) {
          const moved = list.computers.some((line) => line.device === pairing.deviceId);
          list = moved ? { ...list, dropping: [...list.dropping, "v1"] } : this.take(list, pairing, "v1");
        }
      } catch {
        hidden = true;
      }
    }
    this.saved = list === known;
    this.list = list;
    return hidden;
  }

  /** No list, or one nobody understands: every entry is asked for. */
  private async rebuild(): Promise<boolean> {
    const found: { slot: Slot; pairing: Pairing }[] = [];
    try {
      for (let slot = 0; slot < SLOTS; slot += 1) {
        const pairing = pairingIn(await this.vault.get(entryKey(slot)));
        if (pairing) {
          found.push({ slot, pairing });
        }
      }
      const old = await this.vault.get(STORAGE_KEY);
      const pairing = pairingIn(old);
      this.odd = old !== null && pairing === null;
      if (pairing) {
        found.push({ slot: "v1", pairing });
      }
    } catch {
      return true;
    }
    this.list = EMPTY;
    // The newest pairing of a computer is the one that counts; of two copies of one, the one that is moved already.
    found.sort((a, b) => a.pairing.pairedAt.localeCompare(b.pairing.pairedAt) || Number(b.slot === "v1") - Number(a.slot === "v1"));
    for (const { slot, pairing } of found) {
      this.list = this.take(this.list, pairing, slot);
    }
    this.saved = found.length === 0;
    return false;
  }

  private take(list: List, pairing: Pairing, slot: Slot): List {
    const next = placed(list, pairing, slot);
    const line = next.computers.find((row) => row.slot === slot);
    if (line) {
      this.entries.set(line.id, pairing);
      this.unread.delete(line.id);
    }
    return next;
  }

  /** Writes one item and reads it back. */
  private async write(key: string, value: string): Promise<void> {
    await this.vault.set(key, value);
    if ((await this.vault.get(key)) !== value) {
      throw failed();
    }
  }

  private async save(list: List): Promise<void> {
    this.saved = false;
    await this.write(LIST_KEY, JSON.stringify(list));
    this.list = list;
    this.saved = true;
  }

  /** What is still to be done: the pairing of the old entry gets one of its own, and entries nobody names go. */
  private async finish(): Promise<void> {
    if (!this.saved) {
      await this.save(this.list);
    }
    const old = this.list.computers.find((line) => line.slot === "v1");
    const pairing = old && this.entries.get(old.id);
    if (pairing) {
      await this.keep(pairing);
    }
    await this.empty();
  }

  private async empty(): Promise<void> {
    if (!this.saved) {
      await this.save(this.list);
    }
    if (this.list.dropping.length > 0) {
      for (const slot of this.list.dropping) {
        await this.vault.remove(keyOf(slot));
      }
      await this.save({ ...this.list, dropping: [] });
    }
  }

  /** A pairing into an entry of its own and into the list. Until the list names it, what was there counts. */
  private async keep(pairing: Pairing): Promise<Line> {
    const list = this.list;
    const used = [...list.computers.map((line) => line.slot), ...list.adding, ...list.dropping];
    const slot = Array.from({ length: SLOTS }, (_, index) => index).find((index) => !used.includes(index));
    if (slot === undefined) {
      throw failed();
    }
    try {
      await this.save({ ...list, adding: [...list.adding, slot] });
      await this.write(entryKey(slot), JSON.stringify(pairing));
      const next = placed(this.list, pairing, slot);
      await this.save(this.odd ? { ...next, dropping: [...next.dropping, "v1"] } : next);
      this.odd = false;
    } catch {
      // What was there still counts. The half-written entry goes with the next list that is kept.
      this.list = { ...list, dropping: [...list.dropping, slot] };
      this.saved = false;
      await this.empty().catch(() => undefined);
      throw failed();
    }
    return this.list.computers.find((line) => line.slot === slot)!;
  }

  private kept(): Kept {
    const { computers, current } = this.list;
    return {
      computers: computers.map(({ slot: _slot, ...line }) => ({ ...line, pairing: this.entries.get(line.id) ?? null, unread: this.unread.has(line.id) })),
      current: computers.some((line) => line.id === current) ? current : (computers.find((line) => this.entries.has(line.id)) ?? computers[0])?.id ?? null,
    };
  }

  private change(job: () => Promise<void>): Promise<Kept> {
    return this.inTurn(async () => {
      if (!this.opened) {
        throw failed();
      }
      await job();
      return this.kept();
    });
  }

  /** The id of the computer in the list that this address means; a new pairing with it takes the place of the one before. */
  idOf(one: Address): string | null {
    return sameComputer(this.list.computers, one)?.id ?? null;
  }

  /** Whether one more computer has room; one that is in the list is paired again in its own line. */
  hasRoom(one: Address): boolean {
    return this.list.computers.length < MAX_COMPUTERS || this.idOf(one) !== null;
  }

  /** Keeps a new pairing. The one it took the place of is answered, so the computer can be told that it is not used any more.
   * What was there still counts when it throws. */
  async add(pairing: Pairing): Promise<{ kept: Kept; id: string; replaced: Pairing | null }> {
    let id = "";
    let replaced: Pairing | null = null;
    const kept = await this.change(async () => {
      if (!this.hasRoom(pairing)) {
        throw failed();
      }
      const line = await this.keep(pairing);
      id = line.id;
      replaced = this.entries.get(id) ?? null;
      this.entries.set(id, pairing);
      this.unread.delete(id);
      await this.empty().catch(() => undefined);
    });
    return { kept, id, replaced };
  }

  /** The computer does not accept `token` any more. Nothing happens when it was paired again since. Its line stays. */
  revoke(id: string, token: string, at: string): Promise<Kept> {
    return this.change(async () => {
      const line = this.list.computers.find((row) => row.id === id);
      if (!line || line.slot === null || this.entries.get(id)?.token !== token) {
        return;
      }
      this.entries.delete(id);
      const { slot } = line;
      // Also when it cannot be written now: the app goes by it, and every later write carries it.
      this.list = {
        ...this.list,
        computers: this.list.computers.map((row) => (row === line ? { ...line, slot: null, revokedAt: at } : row)),
        dropping: [...this.list.dropping, slot],
      };
      this.saved = false;
      await this.empty().catch(() => undefined);
    });
  }

  /** Takes a computer out of the list and its token off the device. Nothing changed when it throws. */
  async forget(id: string): Promise<{ kept: Kept; pairing: Pairing | null }> {
    let pairing: Pairing | null = null;
    const kept = await this.change(async () => {
      const list = this.list;
      const line = list.computers.find((row) => row.id === id);
      if (!line) {
        return;
      }
      const computers = without(list.computers, [line]);
      const next = computers.find((row) => this.entries.has(row.id)) ?? computers[0];
      await this.save({
        ...list,
        computers,
        current: list.current === id ? (next?.id ?? null) : list.current,
        dropping: line.slot === null ? list.dropping : [...list.dropping, line.slot],
      }).catch(() => {
        throw failed();
      });
      pairing = this.entries.get(id) ?? null;
      this.entries.delete(id);
      this.unread.delete(id);
      await this.empty().catch(() => undefined);
    });
    return { kept, pairing };
  }

  /** Turns the app to a computer. When it cannot be written the app goes by it until it is closed. */
  select(id: string): Promise<Kept> {
    return this.change(async () => {
      if (this.list.current !== id && this.list.computers.some((line) => line.id === id)) {
        this.list = { ...this.list, current: id };
        await this.save(this.list).catch(() => undefined);
      }
    });
  }

  /** What this device calls a computer; null: its own name. Nothing changed when it throws. */
  rename(id: string, name: string | null): Promise<Kept> {
    return this.change(async () => {
      await this.save({ ...this.list, computers: this.list.computers.map((line) => (line.id === id ? { ...line, name } : line)) }).catch(() => {
        throw failed();
      });
    });
  }
}

export const connectionStore = new ConnectionStore();
