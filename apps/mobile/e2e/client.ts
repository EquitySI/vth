// Mobile E2E client (Spec 30 section 8.3).
//
// Runs the app's own API modules under Node against a real `vth serve --remote`. The Transport,
// argv builders, NDJSON parser, pairing functions and error mapping are the ones the app ships;
// this file only adds the orchestration and the few assertions the scenario needs.
import { argv } from "../src/api/argv";
import { RemoteError, unwrap } from "../src/api/errors";
import {
  me,
  pair,
  type MeResponse,
  type PairResponse,
  type PairingOptions,
  type Target,
} from "../src/api/pairing";
import type { Envelope, RunOptions, Transport } from "../src/api/transport";
import type { RunsPage } from "../src/api/types";
import type { Computers } from "../src/connection/computers";
import type { Pairing } from "../src/connection/store";
import { readFileSync, existsSync } from "node:fs";
import { registerHooks } from "node:module";
import { join } from "node:path";
import { createInterface } from "node:readline";

/** The paired phone the steps act as, and the texts it sends. */
export interface Phone {
  home: string;
  target: Target;
  pairing: Pairing;
  transport: Transport;
  code: string;
  deviceName: string;
  platform: "ios" | "android";
  chatText: string;
  slowText: string;
}

/** Two computers of one device, in the app's own list of them. */
export interface TwoComputers {
  computers: Computers;
  /** The one of the phone's first pairing, which the PC revokes at the end. */
  first: string;
  /** The one that keeps working. */
  second: string;
}

export function check(condition: unknown, message: string): asserts condition {
  if (!condition) {
    throw new Error(message);
  }
}

export function argValue(name: string): string {
  const index = process.argv.indexOf(name);
  if (index < 0 || index + 1 >= process.argv.length) {
    throw new Error(`missing ${name}`);
  }
  return process.argv[index + 1];
}

export function milestone(event: string, fields: Record<string, unknown> = {}): void {
  process.stdout.write(`${JSON.stringify({ event, ...fields })}\n`);
}

export type RequiredEnvName =
  | "VT_E2E_PAIR_CODE"
  | "VT_E2E_PAIR_LINK"
  | "VT_E2E_APP_LINK"
  | "VT_E2E_CHAT_TEXT"
  | "VT_E2E_SLOW_TEXT"
  | "VT_E2E_DEVICE_NAME"
  | "VT_E2E_PLATFORM"
  | "VT_E2E_SERVER_NAME"
  | "VT_E2E_SECOND_LINK"
  | "VT_E2E_SECOND_CODE"
  | "VT_E2E_TLS_LINK"
  | "VT_E2E_TLS_APP_LINK"
  | "VT_E2E_TLS_CODE"
  | "VT_E2E_TLS_CERT"
  | "VT_E2E_TLS_FP";

// Static reads keep the Expo env-var lint rule satisfied; the values are test-only settings.
const E2E_ENV: Record<RequiredEnvName, string | undefined> = {
  VT_E2E_PAIR_CODE: process.env.VT_E2E_PAIR_CODE,
  VT_E2E_PAIR_LINK: process.env.VT_E2E_PAIR_LINK,
  VT_E2E_APP_LINK: process.env.VT_E2E_APP_LINK,
  VT_E2E_CHAT_TEXT: process.env.VT_E2E_CHAT_TEXT,
  VT_E2E_SLOW_TEXT: process.env.VT_E2E_SLOW_TEXT,
  VT_E2E_DEVICE_NAME: process.env.VT_E2E_DEVICE_NAME,
  VT_E2E_PLATFORM: process.env.VT_E2E_PLATFORM,
  VT_E2E_SERVER_NAME: process.env.VT_E2E_SERVER_NAME,
  VT_E2E_SECOND_LINK: process.env.VT_E2E_SECOND_LINK,
  VT_E2E_SECOND_CODE: process.env.VT_E2E_SECOND_CODE,
  VT_E2E_TLS_LINK: process.env.VT_E2E_TLS_LINK,
  VT_E2E_TLS_APP_LINK: process.env.VT_E2E_TLS_APP_LINK,
  VT_E2E_TLS_CODE: process.env.VT_E2E_TLS_CODE,
  VT_E2E_TLS_CERT: process.env.VT_E2E_TLS_CERT,
  VT_E2E_TLS_FP: process.env.VT_E2E_TLS_FP,
};

export function requiredEnv(name: RequiredEnvName): string {
  const value = E2E_ENV[name];
  if (!value) {
    throw new Error(`missing environment variable ${name}`);
  }
  return value;
}

export function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

let stdinLines: AsyncIterator<string> | null = null;

/** The next line the orchestrator writes on stdin: a new pairing code, or `revoked`. */
export async function readSignal(): Promise<string> {
  stdinLines ??= createInterface({ input: process.stdin })[Symbol.asyncIterator]();
  const next = await stdinLines.next();
  if (next.done) {
    throw new Error("stdin closed before the orchestrator's signal");
  }
  return next.value.trim();
}

export function targetFromArgs(host: string, port: string): Target {
  const parsed = Number.parseInt(port, 10);
  if (!Number.isInteger(parsed) || parsed < 1 || parsed > 65535) {
    throw new Error(`bad port: ${port}`);
  }
  return { scheme: "http", host, port: parsed };
}

export async function pairDevice(
  target: Target,
  code: string,
  deviceName: string,
  platform: "ios" | "android",
  options?: PairingOptions
): Promise<{ pairing: Pairing; response: PairResponse }> {
  const response = await pair(target, code, deviceName, platform, options);
  if (response.scope !== "mobile") {
    throw new Error(`unexpected scope: ${response.scope}`);
  }
  if (!/^d_[0-9a-f]{10}$/.test(response.device_id)) {
    throw new Error(`unexpected device id: ${response.device_id}`);
  }
  if (!/^[A-Za-z0-9_-]{43}$/.test(response.token)) {
    throw new Error("the server returned a token with an unexpected shape");
  }
  const pairing: Pairing = {
    scheme: target.scheme,
    host: target.host,
    port: target.port,
    ...(target.fp ? { fp: target.fp } : {}),
    token: response.token,
    deviceId: response.device_id,
    deviceName,
    serverName: response.server.name,
    serverVersion: response.server.version,
    homeLabel: response.server.home_label,
    pairedAt: new Date().toISOString(),
  };
  return { pairing, response };
}

export async function whoAmI(
  pairing: Pairing,
  options?: PairingOptions
): Promise<MeResponse> {
  return me(pairing, options);
}

/** The two native stores of the app, in memory: Node has neither. */
const NATIVE_STORES: Record<string, string> = {
  "expo-secure-store": "export const AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY = 0;",
  "@react-native-async-storage/async-storage":
    "const kept = new Map(); export default { getItem: async (key) => kept.get(key) ?? null, setItem: async (key, value) => void kept.set(key, value) };",
};

/** The app's own list of computers, on a device whose secure store holds `stored`. Its requests are the app's. */
export async function computersOf(stored: Map<string, string>): Promise<Computers> {
  registerHooks({
    resolve: (specifier, context, next) => {
      const source = NATIVE_STORES[specifier];
      return source === undefined ? next(specifier, context) : { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true };
    },
  });
  const { Computers: List } = await import("../src/connection/computers");
  const { ConnectionStore } = await import("../src/connection/store");
  const store = new ConnectionStore({
    get: async (key) => stored.get(key) ?? null,
    set: async (key, value) => void stored.set(key, value),
    remove: async (key) => void stored.delete(key),
  });
  return new List({ jitter: () => 1, store });
}

/** Waits until the list of computers says so. */
export async function until(ready: () => boolean, message: string): Promise<void> {
  for (let waited = 0; !ready(); waited += 50) {
    check(waited < 10_000, message);
    await delay(50);
  }
}

export async function listRuns(transport: Transport): Promise<RunsPage> {
  const envelope = (await transport.run(argv.runsList({ pageSize: 5 }))) as Envelope<RunsPage>;
  const page = unwrap(envelope);
  if (typeof page.total !== "number" || !Array.isArray(page.items)) {
    throw new Error("runs list returned an unexpected shape");
  }
  return page;
}

/** The error of a command the PC's scope must refuse; a command that goes through is a failure. */
export async function expectRefused(
  transport: Transport,
  args: string[],
  options?: RunOptions
): Promise<RemoteError> {
  try {
    await transport.run(args, options);
  } catch (error) {
    if (error instanceof RemoteError) {
      return error;
    }
    throw error;
  }
  throw new Error(`${args.slice(0, 2).join(" ")} was not refused`);
}

export async function expectForbidden(transport: Transport): Promise<RemoteError> {
  try {
    await transport.run(["backtest", "--alpha", "x"]);
  } catch (error) {
    if (error instanceof RemoteError) {
      return error;
    }
    throw error;
  }
  throw new Error("the forbidden command was not refused");
}

export interface AuditCheck {
  lines: number;
  tokenAbsent: boolean;
  codeAbsent: boolean;
  chatTextAbsent: boolean;
  bearerAbsent: boolean;
  storeTokenAbsent: boolean;
}

export function checkAudit(
  home: string,
  token: string,
  code: string,
  texts: string[]
): AuditCheck {
  const remote = join(home, "remote");
  const audit = readFileSync(join(remote, "audit.log"), "utf8");
  const lines = audit.split("\n").filter((line) => line.trim().length > 0);

  const database = ["remote.sqlite3", "remote.sqlite3-wal"]
    .map((name) => join(remote, name))
    .filter((path) => existsSync(path))
    .map((path) => readFileSync(path).toString("utf8"))
    .join("");

  return {
    lines: lines.length,
    tokenAbsent: !audit.includes(token),
    codeAbsent: !audit.includes(code) && !audit.includes(code.replace("-", "")),
    chatTextAbsent: texts.every((text) => !audit.includes(text)),
    bearerAbsent: !/authorization|bearer/i.test(audit),
    storeTokenAbsent: !database.includes(token),
  };
}
