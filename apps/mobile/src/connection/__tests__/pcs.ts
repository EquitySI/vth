import * as SecureStore from "expo-secure-store";
import type { Pairing } from "../store";

// Several computers for the tests: each answers at its own address, knows the tokens it gave out, and counts what reached it.

export interface FakePc {
  name: string;
  /** The tokens it accepts. */
  tokens: Set<string>;
  /** The date it says with a refusal; null: it does not know the token at all. */
  revokedAt: string | null;
  /** It does not answer. */
  down: boolean;
  /** The code it accepts; every other one gets `answer`. */
  code: string;
  answer: Record<string, unknown>;
  /** Holds every answer until it is done. */
  hold: Promise<void> | null;
  /** The chats it lists. */
  chats: unknown[];
  /** Answers of commands, by their first words; anything else is an empty answer. */
  data: Record<string, unknown>;
  /** Answers every command itself, as a whole computer in memory does (`world`); null: `chats` and `data` do. */
  run: ((argv: string[], options: { requestId?: string; stdin?: string }) => Promise<unknown>) | null;
  /** `<path> <token>` of each request, in order; a command is `<its words> <token>`. */
  calls: string[];
  /** The whole argv of each command. */
  sent: string[][];
}

export const newPc = (name: string, ...tokens: string[]): FakePc => ({
  name,
  tokens: new Set(tokens),
  revokedAt: null,
  down: false,
  code: "ABCD2345",
  answer: { answer: "PAIR_CODE_WRONG", tries_left: 4 },
  hold: null,
  chats: [],
  data: {},
  run: null,
  calls: [],
  sent: [],
});

const respond = (status: number, body: unknown) => ({ ok: status < 300, status, headers: { get: () => null }, json: async () => body });

/** The network: the computers by `host:port`. */
export function networkOf(pcs: Record<string, FakePc>): typeof fetch {
  let given = 0;
  return (async (url: string, init: { headers?: Record<string, string>; body?: string; signal?: AbortSignal } = {}) => {
    const [, address = "", path = ""] = /^https?:\/\/([^/]+)(.*)$/.exec(url) ?? [];
    const pc = pcs[address];
    const token = (init.headers?.["authorization"] ?? "").replace("Bearer ", "");
    const body = JSON.parse(init.body ?? "{}") as { argv?: string[]; code?: string; stdin?: string; request_id?: string };
    const words = body.argv?.slice(0, body.argv.findIndex((word) => word.startsWith("-")) >>> 0).join(" ");
    pc?.calls.push(`${words ?? path.replace("/api/v1/remote/", "")} ${token}`.trim());
    if (body.argv) {
      pc?.sent.push(body.argv);
    }
    // As the real one: a request that is given up fails at once, whatever the computer does.
    const stopped = new Promise<never>((_resolve, reject) => init.signal?.addEventListener("abort", () => reject(new Error("Aborted"))));
    await Promise.race([pc?.hold, stopped]);
    if (!pc || pc.down) {
      throw new Error("Could not connect to the server.");
    }
    const server = { name: pc.name, version: "0.3.0", home_label: "trading" };
    if (path === "/api/v1/remote/pair") {
      if (body.code !== pc.code) {
        return respond(401, { error: { kind: "PAIR_CODE_INVALID", message: "no", details: pc.answer } });
      }
      given += 1;
      pc.tokens.add(`${pc.name}-token-${given}`);
      return respond(200, { device_id: `d_${pc.name}_${given}`, token: `${pc.name}-token-${given}`, scope: "mobile", server });
    }
    if (!pc.tokens.has(token)) {
      const details = pc.revokedAt ? { revoked_at: pc.revokedAt } : undefined;
      return respond(401, { error: { kind: pc.revokedAt ? "DEVICE_REVOKED" : "UNAUTHORIZED", message: "refused", details } });
    }
    if (path === "/api/v1/remote/me") {
      return respond(200, { device_id: "d", name: "Phone", platform: "ios", scope: "mobile", created: "", last_seen: "", server });
    }
    if (path === "/api/v1/remote/unpair") {
      pc.tokens.delete(token);
      return respond(200, {});
    }
    if (pc.run && body.argv) {
      return respond(200, await pc.run(body.argv, { requestId: body.request_id, stdin: body.stdin }));
    }
    return respond(200, { ok: true, schema: "", data: words === "chat sessions list" ? { items: pc.chats } : (pc.data[words ?? ""] ?? {}) });
  }) as unknown as typeof fetch;
}

export const pairingWith = (name: string, host: string, token: string, more: Partial<Pairing> = {}): Pairing => ({
  scheme: "http",
  host,
  port: 8765,
  token,
  deviceId: `d_${name}`,
  deviceName: "Pixel 8",
  serverName: name,
  serverVersion: "0.3.0",
  homeLabel: "trading",
  pairedAt: "2026-12-01T04:30:00.000Z",
  ...more,
});

/** `expo-secure-store` as an object that a test reads and fills; `jest.mock("expo-secure-store")` comes first. */
export function secureItems(items: Record<string, string> = {}): Record<string, string> {
  (SecureStore.getItemAsync as jest.Mock).mockImplementation(async (key: string) => items[key] ?? null);
  (SecureStore.setItemAsync as jest.Mock).mockImplementation(async (key: string, value: string) => void (items[key] = value));
  (SecureStore.deleteItemAsync as jest.Mock).mockImplementation(async (key: string) => void delete items[key]);
  return items;
}
