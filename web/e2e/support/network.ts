import { chromium, firefox, type BrowserContext } from "@playwright/test";
import { createSocket, type Socket as UdpSocket } from "node:dgram";
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { createServer, type Server } from "node:net";
import { dirname, join } from "node:path";

// What the network harnesses of the plugin runtimes share (Spec 41 section 8.6): listeners on 127.0.0.1 that count what
// reaches them, the browsers as a person runs them, and the browsers' own record of every name they resolve, read after
// the browser has closed. Nothing here reaches past 127.0.0.1.

export type Browser = "chromium" | "firefox";

export interface Listeners {
  udp: number;
  tcp: string[];
  close: () => Promise<void>;
  ports: { udp: number; tcp: number };
}

/** A UDP socket and a TCP server on 127.0.0.1 that count what reaches them: a TCP connection counts even when it sends
 *  nothing (a preconnect), and its first line is kept. */
export async function listen(): Promise<Listeners> {
  const udp: UdpSocket = createSocket("udp4");
  const seen = { udp: 0, tcp: [] as string[] };
  udp.on("message", () => {
    seen.udp += 1;
  });
  await new Promise<void>((done) => udp.bind(0, "127.0.0.1", () => done()));
  const tcp: Server = createServer((socket) => {
    const index = seen.tcp.push("(connection)") - 1;
    socket.once("data", (chunk) => {
      seen.tcp[index] = chunk.toString("latin1").split("\r\n")[0] ?? "";
      // An empty answer: a navigation stays where it is, and no browser tries again.
      socket.end("HTTP/1.1 204 No Content\r\nConnection: close\r\nContent-Length: 0\r\n\r\n");
    });
    socket.on("error", () => undefined);
    setTimeout(() => socket.destroy(), 1000);
  });
  await new Promise<void>((done) => tcp.listen(0, "127.0.0.1", () => done()));
  const tcpAddress = tcp.address();
  return {
    get udp() {
      return seen.udp;
    },
    get tcp() {
      return seen.tcp;
    },
    ports: { udp: udp.address().port, tcp: typeof tcpAddress === "object" && tcpAddress ? tcpAddress.port : 0 },
    close: async () => {
      udp.close();
      await new Promise<void>((done) => tcp.close(() => done()));
    },
  };
}

export function freePort(): Promise<number> {
  return new Promise((done, fail) => {
    const server = createServer();
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      server.close(() => (typeof address === "object" && address ? done(address.port) : fail(new Error("no port"))));
    });
  });
}

/** Chromium's resolver rules: each pattern of `names` (such as `*.leak.plg44.test`) maps to the loopback and every other
 *  name fails inside the browser, so neither a case nor the browser's own background requests (network prediction is
 *  on) reach a resolver or a host off 127.0.0.1. */
export const resolverRules = (names: readonly string[]): string =>
  [...names.map((name) => `MAP ${name} 127.0.0.1`), "MAP * ~NOTFOUND", "EXCLUDE 127.0.0.1"].join(", ");

/** Firefox at its own defaults, with every name resolved on the loopback by Firefox's resolver. Playwright sets
 *  `network.http.speculative-parallel-limit` to 0, which turns off Firefox's preconnect: 6 is Firefox's default. The
 *  native resolver answers 127.0.0.1 for any name and DNS over HTTPS and the HTTPS record query are off, so no lookup
 *  leaves the machine, while Firefox's resolver log still names every host it is asked for. Firefox leaves the loopback
 *  out of ICE by default: on, the control's STUN reaches the listener. */
export const FIREFOX_PREFS = {
  "media.peerconnection.ice.loopback": true,
  "network.http.speculative-parallel-limit": 6,
  "network.dns.native-is-localhost": true,
  "network.trr.mode": 5,
  "network.dns.native_https_query": false,
  "network.dns.native_https_query_in_automation": false,
};

/** Chromium as a person runs it: the full browser (not the headless shell), with network prediction on, so a page's
 *  preconnect and DNS prefetch really happen (Playwright turns background networking off by default). Its profile is a
 *  new folder in `work`; with `netLog`, the browser writes its network log there, sensitive fields (host names) kept. */
export async function chromiumContext(work: string, rules: string, netLog?: string): Promise<BrowserContext> {
  const profile = mkdtempSync(join(work, "chromium-"));
  mkdirSync(join(profile, "Default"), { recursive: true });
  writeFileSync(join(profile, "Default", "Preferences"), JSON.stringify({ net: { network_prediction_options: 0 } }));
  const args = [`--host-resolver-rules=${rules}`];
  if (netLog) args.push(`--log-net-log=${netLog}`, "--net-log-capture-mode=IncludeSensitive");
  return chromium.launchPersistentContext(profile, {
    channel: "chromium",
    ignoreDefaultArgs: ["--disable-background-networking"],
    args,
    viewport: { width: 1200, height: 800 },
  });
}

/** Firefox at `FIREFOX_PREFS`; with `resolverLog`, its resolver log (one file per process in that folder, flushed line
 *  by line). */
export async function firefoxContext(resolverLog?: string): Promise<BrowserContext> {
  const browser = await firefox.launch({
    firefoxUserPrefs: FIREFOX_PREFS,
    ...(resolverLog ? { env: { ...process.env, MOZ_LOG: "sync,nsHostResolver:5", MOZ_LOG_FILE: resolverLog } } : {}),
  });
  return browser.newContext({ viewport: { width: 1200, height: 800 } });
}

/** What the browser recorded, one entry per thing, lowercased, read when the browser has closed: a network log event's
 *  parameters in Chromium (a socket's own local port left out: only what the browser was asked to reach counts), or a
 *  line of the resolver log in Firefox. */
export function logEntries(browser: Browser, log: string): string[] {
  if (browser === "chromium") {
    return (JSON.parse(readFileSync(log, "utf8")) as { events: { params?: Record<string, unknown> }[] }).events.map((event) => {
      const { local_address: _local, ...params } = event.params ?? {};
      return JSON.stringify(params).toLowerCase();
    });
  }
  return readdirSync(dirname(log)).flatMap((file) => readFileSync(join(dirname(log), file), "utf8").toLowerCase().split("\n"));
}

/** How many entries name one of `marks` (a host, or `127.0.0.1:<port>` of a listener). */
export const countMarks = (entries: readonly string[], marks: readonly string[]): number =>
  entries.filter((entry) => marks.some((mark) => entry.includes(mark))).length;
