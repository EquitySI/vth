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
import type { Envelope, CliEvent, Transport } from "../src/api/transport";
import type { RunsPage } from "../src/api/types";
import type { Pairing } from "../src/connection/store";
import { readFileSync, existsSync } from "node:fs";
import { join } from "node:path";
import { createInterface } from "node:readline";

export interface ChatStreamResult {
  envelope: Envelope;
  events: CliEvent[];
  deltas: string[];
  callId: string | null;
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

export async function listRuns(transport: Transport): Promise<RunsPage> {
  const envelope = (await transport.run(argv.runsList({ pageSize: 5 }))) as Envelope<RunsPage>;
  const page = unwrap(envelope);
  if (typeof page.total !== "number" || !Array.isArray(page.items)) {
    throw new Error("runs list returned an unexpected shape");
  }
  return page;
}

export function waitForEvent(
  events: CliEvent[],
  predicate: (event: CliEvent) => boolean,
  timeoutMs = 15000
): Promise<CliEvent> {
  const existing = events.find(predicate);
  if (existing) {
    return Promise.resolve(existing);
  }
  return new Promise((resolve, reject) => {
    const started = Date.now();
    const timer = setInterval(() => {
      const match = events.find(predicate);
      if (match) {
        clearInterval(timer);
        resolve(match);
      } else if (Date.now() - started > timeoutMs) {
        clearInterval(timer);
        reject(new Error("timed out waiting for a stream event"));
      }
    }, 10);
  });
}

export async function sendChat(
  transport: Transport,
  text: string,
  harness: string
): Promise<ChatStreamResult> {
  const events: CliEvent[] = [];
  const deltas: string[] = [];
  const handle = transport.stream(argv.chatSendNew(text, { harness }), (event) => {
    events.push(event);
    if (event.event === "delta" && typeof event.text === "string") {
      deltas.push(event.text);
    }
  });
  const callId = await handle.callId;
  const envelope = await handle.done;
  return { envelope, events, deltas, callId };
}

export interface SlowChat {
  events: CliEvent[];
  deltas: string[];
  callId: Promise<string | null>;
  done: Promise<Envelope>;
  cancel(): Promise<void>;
  waitForFirstDelta(): Promise<void>;
}

export function startSlowChat(transport: Transport, text: string, harness: string): SlowChat {
  const events: CliEvent[] = [];
  const deltas: string[] = [];
  const handle = transport.stream(argv.chatSendNew(text, { harness }), (event) => {
    events.push(event);
    if (event.event === "delta" && typeof event.text === "string") {
      deltas.push(event.text);
    }
  });
  return {
    events,
    deltas,
    callId: handle.callId,
    done: handle.done,
    cancel: () => handle.cancel(),
    waitForFirstDelta: async () => {
      await waitForEvent(events, (event) => event.event === "delta");
    },
  };
}

export interface DetachedChat extends SlowChat {
  /** Drops the connection the way a phone that loses its network does: no cancel route. */
  drop(): void;
  /** The highest `seq` received so far (Spec 30 section 11.4). */
  lastSeq(): number;
}

/** A `chat send` stream; the app's transport starts it detached (Spec 30 section 11.2). */
export function startDetachedChat(transport: Transport, text: string, harness: string): DetachedChat {
  const controller = new AbortController();
  const events: CliEvent[] = [];
  const deltas: string[] = [];
  const handle = transport.stream(
    argv.chatSendNew(text, { harness }),
    (event) => {
      events.push(event);
      if (event.event === "delta" && typeof event.text === "string") {
        deltas.push(event.text);
      }
    },
    { signal: controller.signal }
  );
  handle.done.catch(() => undefined);
  return {
    events,
    deltas,
    callId: handle.callId,
    done: handle.done,
    cancel: () => handle.cancel(),
    waitForFirstDelta: async () => {
      await waitForEvent(events, (event) => event.event === "delta");
    },
    drop: () => controller.abort(),
    lastSeq: () =>
      events.reduce((max, event) => (typeof event.seq === "number" && event.seq > max ? event.seq : max), 0),
  };
}

/**
 * Cancels a call with the route the app's StreamHandle.cancel() uses, but without aborting the
 * local response, so the stream's `cancelled` and `error` events can be observed.
 */
export async function cancelCall(
  target: Target,
  token: string,
  callId: string
): Promise<{ call_id: string; cancelled: boolean }> {
  const base = `${target.scheme}://${target.host}:${target.port}`;
  const response = await fetch(`${base}/api/v1/cli/${callId}/cancel`, {
    method: "POST",
    headers: {
      authorization: `Bearer ${token}`,
      "content-type": "application/json",
    },
    body: "{}",
    redirect: "error",
  });
  if (!response.ok) {
    throw new Error(`cancel returned HTTP ${response.status}`);
  }
  return (await response.json()) as { call_id: string; cancelled: boolean };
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
