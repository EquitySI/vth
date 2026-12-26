import type { Pairing } from "../../../connection/store";

// A paired PC for the tests of the root layout: it answers `me`, `pair` and the commands, and counts what reached it.

export const PAIRING: Pairing = {
  scheme: "http",
  host: "127.0.0.1",
  port: 8765,
  token: "device-token",
  deviceId: "d_1",
  deviceName: "Phone",
  serverName: "workstation",
  serverVersion: "0.1.0",
  homeLabel: "trading",
  pairedAt: "2026-11-22T04:30:00Z",
};

const SERVER = { name: "workstation", version: "0.1.0", home_label: "trading" };

export interface Pc {
  /** False: the PC revoked the phone, and every request of it answers 401. */
  known: boolean;
  /** False: the code the person typed is not the PC's. */
  codeIsRight: boolean;
  /** Holds the answer of `me` until it is called. */
  hold: Promise<void> | null;
  calls: string[];
}

export function newPc(): Pc {
  return { known: true, codeIsRight: true, hold: null, calls: [] };
}

const answer = (status: number, body: unknown) => ({
  ok: status >= 200 && status < 300,
  status,
  headers: { get: () => null },
  json: async () => body,
});

/** `fetch` as this PC answers it. */
export function fetchOf(pc: Pc) {
  return async (url: string, init?: { body?: string }) => {
    const path = url.replace(/^https?:\/\/[^/]+/, "");
    pc.calls.push(path);
    // An answer takes time, so the screen is drawn while the request runs.
    await new Promise((resolve) => setTimeout(resolve, 5));
    if (path === "/api/v1/remote/pair") {
      return pc.codeIsRight
        ? answer(200, { device_id: "d_2", token: "new-token", scope: "mobile", server: SERVER })
        : answer(401, { error: { kind: "PAIR_CODE_INVALID", message: "wrong code" } });
    }
    if (path === "/api/v1/remote/me") {
      await pc.hold;
    }
    if (!pc.known) {
      return answer(401, { error: { kind: "UNAUTHORIZED", message: "unauthorized" } });
    }
    if (path === "/api/v1/remote/me") {
      return answer(200, { device_id: "d_1", name: "Phone", platform: "ios", scope: "mobile", created: "", last_seen: "", server: SERVER });
    }
    const { argv = [] } = JSON.parse(init?.body ?? "{}") as { argv?: string[] };
    return answer(200, argv[0] === "alerts" ? { ok: true, schema: "", data: { unread: 0, total: 0, worst: null, newest: null, next: null, items: [] } } : { ok: true, schema: "", data: {} });
  };
}
