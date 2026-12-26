import AsyncStorage from "@react-native-async-storage/async-storage";

// When each computer last answered, and how it called itself then: shown while it does not answer. Kept in the ordinary
// store of the device, away from the list of the pairings: it is written often, and losing it costs only these words.

export const SEEN_KEY = "vt.computers.seen.v1";

export interface Seen {
  at: string;
  name: string;
  version: string;
}

/** Not written more often than this for one computer. */
const EVERY_MS = 60_000;

export class SeenStore {
  private all: Record<string, Seen> = {};
  private written: Record<string, number> = {};

  async load(): Promise<void> {
    try {
      const kept: unknown = JSON.parse((await AsyncStorage.getItem(SEEN_KEY)) ?? "{}");
      if (typeof kept === "object" && kept !== null) {
        const rows = Object.entries(kept as Record<string, Partial<Seen>>).filter(([, row]) => [row?.at, row?.name, row?.version].every((text) => typeof text === "string"));
        this.all = { ...(Object.fromEntries(rows) as Record<string, Seen>), ...this.all };
      }
    } catch {
      // Nothing is known of earlier times.
    }
  }

  of(id: string): Seen | null {
    return this.all[id] ?? null;
  }

  keep(id: string, seen: Seen): void {
    const now = Date.parse(seen.at);
    const before = this.all[id];
    this.all = { ...this.all, [id]: seen };
    if (now - (this.written[id] ?? -EVERY_MS) >= EVERY_MS || before?.version !== seen.version || before.name !== seen.name) {
      this.written[id] = now;
      this.write();
    }
  }

  drop(id: string): void {
    const { [id]: _gone, ...rest } = this.all;
    this.all = rest;
    this.write();
  }

  private write(): void {
    AsyncStorage.setItem(SEEN_KEY, JSON.stringify(this.all)).catch(() => undefined);
  }
}
