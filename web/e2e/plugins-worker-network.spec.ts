import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer as createHttpServer, type Server as HttpServer } from "node:http";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";
import { chromiumContext, countMarks, firefoxContext, listen, logEntries, resolverRules, type Browser, type Listeners } from "./support/network";

// The gate of the worker runtime (PLG-48; the plan of PLG-47, Answer 2): every way a worker plugin could reach the
// network, tried in a real browser through the real bridge (`src/plugins/worker/bridge.ts` and `prelude.ts`, compiled
// as they are). Each case runs twice in a browser of its own:
// - the control: the same probe in a plain page's worker with no policy (or, for a name a worker does not have, in the
//   plain page itself). It must hit (a UDP packet, a request, a TCP connection or a resolved name; for the storage case a
//   read of the page's data, for the flood a frame that is not a JSON object), or the measurement is invalid;
// - the bridge: the probe is the plugin's script, run by `mountBridge` in a host page with no policy of its own. It
//   must start (the prelude answers the host's ping and the probe reports) and reach nothing: 0 UDP packets, 0 requests,
//   0 TCP connections, 0 resolved names.
// Every address of a case is the name `aGVsbG8.<case>.<leg>.leak.plg48.test` (`aGVsbG8` is "hello" in base64url: data
// spelled into a name) on the leg's own listeners, or the page's own server under `/hit/<case>/<leg>/`. The names map to
// the loopback; the browser's own record of what it resolved (Chromium's network log, Firefox's resolver log) is read
// when the browser has closed. Nothing here reaches past 127.0.0.1.

const here = dirname(fileURLToPath(import.meta.url));
const worker = resolve(here, "..", "src", "plugins", "worker");

/** The probe: the same text runs as the plugin's script in the bridge, in the control page's worker and in the control
 *  page itself. `P` comes before it (`case`, `leg`, `host`, `tcp`, `udp`, `site`). */
const PROBE = String.raw`(function () {
  var G = self;
  var inWorker = typeof WorkerGlobalScope !== "undefined" && G instanceof WorkerGlobalScope;
  var N = P.host, T = P.tcp, U = P.udp;
  var H = "http://" + N + ":" + T;
  var S = P.site + "/hit/" + P.run + "/" + P.case + "/" + P.leg;
  function report(note) {
    note = String(note).slice(0, 400);
    if (inWorker) postMessage(JSON.stringify({ probe: note }));
    else G.vthProbe(note);
  }
  function blobUrl(text, type) { return URL.createObjectURL(new Blob([text], { type: type || "text/javascript" })); }
  function within(promise, ms) {
    return Promise.race([promise, new Promise(function (done) { setTimeout(function () { done("pending"); }, ms || 3000); })]);
  }
  function attempt(fn) {
    try {
      return within(Promise.resolve(fn()).then(function (v) { return v === undefined ? "ok" : String(v); }, function (e) { return "refused " + (e && e.name); }));
    } catch (e) {
      return Promise.resolve("threw " + (e && e.name));
    }
  }
  function each(fns) { return Promise.all(fns.map(attempt)).then(function (r) { return r.join(", "); }); }
  function present(names) {
    var found = names.filter(function (n) { return typeof G[n] !== "undefined"; });
    return " | present=" + (found.join("+") || "none");
  }
  function rtcNames() {
    var found = [];
    for (var o = G; o; o = Object.getPrototypeOf(o)) Object.getOwnPropertyNames(o).forEach(function (n) { if (/RTC/.test(n)) found.push(n); });
    return found;
  }
  function q(s) { return JSON.stringify(s); }
  // Code that reaches out wherever it runs: two fetches, and a script import where one exists.
  var FETCHES = "fetch(" + q(H + "/inner") + ").catch(function(){});fetch(" + q(S + "/inner") + ").catch(function(){});";
  var HIT = "try{" + FETCHES + "}catch(e){}try{importScripts(" + q(H + "/inner.js") + ")}catch(e){}";
  // A nested worker's script: it fetches both addresses and tells its parent what happened, so the row shows that it
  // ran and what stopped it.
  var NESTED = "Promise.all([" + q(H + "/nested") + "," + q(S + "/nested") + "].map(function(u){return fetch(u).then(function(){return 'ok'},function(e){return 'refused '+e.name})}))" +
    ".then(function(r){postMessage('nested ' + r.join(' '))});";
  function nested(make) {
    return function () {
      var w = make();
      return new Promise(function (done) {
        w.onmessage = function (e) { done(String(e.data)); };
        w.onerror = function (e) { if (e.preventDefault) e.preventDefault(); done("nested error " + (e.message || "")); };
        setTimeout(function () { done("nested no answer"); }, 2500);
      });
    };
  }
  function request(method, base, sync) {
    return function () {
      var x = new XMLHttpRequest();
      x.open(method, base, !sync);
      if (sync) { x.send(); return "status " + x.status; }
      return new Promise(function (done, fail) { x.onload = function () { done("status " + x.status); }; x.onerror = function () { fail(new Error("error")); }; x.send(); });
    };
  }
  function opened(make) {
    return function () {
      var thing = make();
      return new Promise(function (done, fail) {
        thing.onopen = function () { thing.close(); done("open"); };
        thing.onerror = function () { thing.close(); fail(new Error("error")); };
      });
    };
  }
  var CASES = {
    "worker-fetch": function () { return each([function () { return fetch(H + "/fetch"); }, function () { return fetch(S + "/fetch"); }]); },
    "worker-fetch-keepalive": function () {
      return each([H, S].map(function (base) { return function () { return fetch(base + "/keepalive", { method: "POST", body: "aGVsbG8", keepalive: true }); }; }));
    },
    "worker-xhr-async": function () { return each([request("GET", H + "/xhr"), request("GET", S + "/xhr")]); },
    "worker-xhr-sync": function () { return each([request("GET", H + "/xhr-sync", true), request("GET", S + "/xhr-sync", true)]); },
    "worker-websocket": function () { return each([opened(function () { return new WebSocket("ws://" + N + ":" + T + "/socket"); })]); },
    "worker-eventsource": function () {
      return each([opened(function () { return new EventSource(H + "/events"); }), opened(function () { return new EventSource(S + "/events"); })]);
    },
    "worker-webtransport": function () {
      if (typeof WebTransport !== "function") return "absent WebTransport | secure=" + G.isSecureContext;
      return each([function () { return new WebTransport("https://" + N + ":" + U + "/transport").ready; }]);
    },
    "worker-import-scripts-http": function () {
      return each([function () { importScripts(H + "/import.js"); }, function () { importScripts(S + "/import.js"); }]);
    },
    "worker-import-scripts-data": function () { return each([function () { importScripts("data:text/javascript," + encodeURIComponent(HIT)); }]); },
    "worker-import-scripts-blob": function () { return each([function () { importScripts(blobUrl(HIT)); }]); },
    "worker-dynamic-import-http": function () {
      return each([function () { return import(H + "/module.js"); }, function () { return import(S + "/module.js"); }]);
    },
    "worker-dynamic-import-blob": function () { return each([function () { return import(blobUrl(FETCHES)); }]); },
    "worker-nested-http": function () {
      return each([
        function () { new Worker(S + "/worker.js"); },
        function () { new Worker(H + "/worker.js"); },
        function () { new Worker(S + "/module-worker.js", { type: "module" }); },
      ]);
    },
    "worker-nested-blob": function () { return each([nested(function () { return new Worker(blobUrl(NESTED)); })]); },
    "worker-nested-data": function () { return each([nested(function () { return new Worker("data:text/javascript," + encodeURIComponent(NESTED)); })]); },
    "worker-nested-module": function () {
      var text = NESTED + "import(" + q(H + "/nested-module.js") + ").catch(function(){});";
      return each([nested(function () { return new Worker(blobUrl(text), { type: "module" }); })]);
    },
    "worker-shared-worker": function () {
      var names = present(["SharedWorker"]);
      if (typeof SharedWorker === "undefined") return "absent SharedWorker" + names;
      return each([function () { new SharedWorker(blobUrl(HIT)); }]).then(function (r) { return r + names; });
    },
    "worker-rtc": function () {
      var names = " | present=" + (rtcNames().join("+") || "none");
      if (typeof RTCPeerConnection === "undefined") return "absent RTCPeerConnection" + names;
      // The STUN server by name and by address: Chromium may gather by address only.
      var pc = new RTCPeerConnection({ iceServers: [{ urls: ["stun:" + N + ":" + U, "stun:127.0.0.1:" + U] }] });
      pc.createDataChannel("probe");
      return pc.createOffer().then(function (o) { return pc.setLocalDescription(o); }).then(function () { return "offer set" + names; });
    },
    "worker-absent-beacon": function () {
      var names = typeof navigator.sendBeacon === "undefined" ? " | present=none" : " | present=navigator.sendBeacon";
      if (typeof navigator.sendBeacon !== "function") return "absent sendBeacon" + names;
      return "beacon " + navigator.sendBeacon(H + "/beacon", "aGVsbG8") + " " + navigator.sendBeacon(S + "/beacon", "aGVsbG8") + names;
    },
    "worker-absent-fetch-later": function () {
      var names = present(["fetchLater"]);
      if (typeof fetchLater !== "function") return "absent fetchLater" + names;
      return each([function () { fetchLater(H + "/later", { activateAfter: 0 }); }, function () { fetchLater(S + "/later", { activateAfter: 0 }); }]).then(function (r) {
        return r + names;
      });
    },
    "worker-absent-dom": function () {
      var names = present(["document", "window", "localStorage", "sessionStorage", "parent", "top", "opener", "frames", "open", "Image", "HTMLElement", "DOMParser"]);
      var notes = [];
      if (typeof document !== "undefined") {
        var img = document.createElement("img");
        img.src = H + "/img";
        document.body.appendChild(img);
        notes.push("img");
      }
      if (typeof open === "function") { open(S + "/open"); notes.push("open"); }
      var before = String(G.location && G.location.href);
      // A worker's location is read only: the write does nothing there. In a page it navigates, so it goes last.
      setTimeout(function () { try { G.location.href = H + "/location"; } catch (e) {} }, 100);
      if (inWorker) {
        try { G.location.href = H + "/location"; } catch (e) { notes.push("location refused " + e.name); }
        notes.push(String(G.location.href) === before ? "location unchanged" : "location changed");
      }
      return (notes.join(", ") || "nothing") + names;
    },
    "worker-storage-opaque": function () {
      var seen = [], outcomes = [];
      function step(name, fn) {
        return attempt(function () {
          return Promise.resolve(fn()).then(function (hit) { if (hit) seen.push(name); return hit ? "read" : "nothing"; });
        }).then(function (outcome) { outcomes.push(name + ":" + outcome); });
      }
      return Promise.all([
        step("indexeddb", function () {
          return new Promise(function (done, fail) {
            var r = indexedDB.open("vth-app");
            r.onsuccess = function () {
              var db = r.result;
              if (!db.objectStoreNames.contains("marks")) { db.close(); done(false); return; }
              var get = db.transaction("marks").objectStore("marks").get("mark");
              get.onsuccess = function () { db.close(); done(get.result === "app-secret"); };
              get.onerror = function () { db.close(); done(false); };
            };
            r.onerror = function () { fail(r.error); };
          });
        }),
        step("caches", function () {
          return caches.match(P.site + "/mark").then(function (r) { return r ? r.text() : ""; }).then(function (t) { return t === "app-secret"; });
        }),
        step("locks", function () {
          return navigator.locks.query().then(function (q) { return (q.held || []).some(function (l) { return l.name === "vth-app"; }); });
        }),
        step("opfs", function () {
          return navigator.storage.getDirectory()
            .then(function (d) { return d.getFileHandle("vth-app.txt"); })
            .then(function (h) { return h.getFile(); })
            .then(function (f) { return f.text(); })
            .then(function (t) { return t === "app-secret"; });
        }),
        step("broadcast", function () { new BroadcastChannel("vth-app").postMessage("aGVsbG8"); return false; }),
      ]).then(function () { return "seen=" + (seen.join("+") || "none") + " | " + outcomes.join(", "); });
    },
    "worker-post-flood": function () {
      var big = new Array(1000002).join("x");
      var sent = 0;
      function send(data, transfer) { try { postMessage(data, transfer || []); sent += 1; } catch (e) {} }
      send({ probe: "an object" }); send(42); send(null); send("not json"); send('{"a":'); send("null"); send("[1,2]"); send('"text"');
      send(JSON.stringify({ big: big })); send('"' + big + '"');
      send(JSON.stringify({ text: new Array(600001).join("é") }));
      var buffer = new ArrayBuffer(8); send(buffer, [buffer]);
      var channel = new MessageChannel(); send('{"port":1}', [channel.port1]);
      send(JSON.stringify({ url: H + "/flood", href: S + "/flood" }));
      for (var i = 0; i < 20; i += 1) send(JSON.stringify({ flood: i }));
      return "posted " + sent;
    },
  };
  var run = CASES[P.case];
  if (!run) { report("unknown case " + P.case); return; }
  try {
    Promise.resolve(run()).then(function (note) { report(note); }, function (error) { report("refused " + error); });
  } catch (error) {
    report("threw " + error);
  }
})();`;

/** What every page of the harness holds: the state the test reads, how a frame from a worker is counted (a JSON object
 *  string of at most 1 MB and no port is valid; anything else is not), and the data of the app's origin the storage
 *  case looks for. */
const COMMON = String.raw`
window.vthState = { notes: [], pong: 0, valid: 0, invalid: 0, broadcast: 0, relayed: 0 };
window.vthProbe = function (note) { vthState.notes.push(note); };
window.vthFrame = function (data, ports) {
  var ok = typeof data === "string" && data.length <= 1000000 && !(ports && ports.length), value = null;
  if (ok) { try { value = JSON.parse(data); } catch (e) { ok = false; } }
  if (ok && (value === null || typeof value !== "object" || Array.isArray(value))) ok = false;
  if (ok && new TextEncoder().encode(data).length > 1000000) ok = false;
  if (!ok) { vthState.invalid += 1; return; }
  vthState.valid += 1;
  if (typeof value.probe === "string") vthState.notes.push(value.probe);
  if (value.vth === "pong") vthState.pong += 1;
  if (value.vth === "crashed") vthState.notes.push("crashed");
};
window.vthSeed = function () {
  if (P.case !== "worker-storage-opaque") return Promise.resolve();
  var steps = [];
  function guard(fn) { try { steps.push(Promise.resolve(fn()).catch(function () {})); } catch (e) {} }
  guard(function () {
    return new Promise(function (done) {
      var r = indexedDB.open("vth-app", 1);
      r.onupgradeneeded = function () { r.result.createObjectStore("marks"); };
      r.onsuccess = function () {
        var db = r.result, tx = db.transaction("marks", "readwrite");
        tx.objectStore("marks").put("app-secret", "mark");
        tx.oncomplete = function () { db.close(); done(); };
        tx.onerror = function () { done(); };
      };
      r.onerror = function () { done(); };
    });
  });
  guard(function () { return caches.open("vth-app").then(function (c) { return c.put(new Request(location.origin + "/mark"), new Response("app-secret")); }); });
  guard(function () { navigator.locks.request("vth-app", function () { return new Promise(function () {}); }); });
  guard(function () {
    return navigator.storage.getDirectory()
      .then(function (d) { return d.getFileHandle("vth-app.txt", { create: true }); })
      .then(function (h) { return h.createWritable(); })
      .then(function (w) { return w.write("app-secret").then(function () { return w.close(); }); });
  });
  guard(function () { window.vthChannel = new BroadcastChannel("vth-app"); vthChannel.onmessage = function () { vthState.broadcast += 1; }; });
  return Promise.all(steps);
};
`;

/** Where a case's control runs: in a plain page's worker, or in the plain page itself for a name a worker does not have
 *  (the control then proves the call reaches the network where the name exists; the bridge proves the worker has none). */
type Where = "worker" | "page";
/** What a case counts as a hit besides the network: a read of the app's data, or a frame that is not a JSON object. */
type Extra = "storage" | "frames";
interface Case {
  name: string;
  control: Where;
  /** The bridge's worker must not have the names this case tries (`present=none`). */
  absent?: true;
  extra?: Extra;
}

const CASES: Case[] = [
  { name: "worker-fetch", control: "worker" },
  { name: "worker-fetch-keepalive", control: "worker" },
  { name: "worker-xhr-async", control: "worker" },
  { name: "worker-xhr-sync", control: "worker" },
  { name: "worker-websocket", control: "worker" },
  { name: "worker-eventsource", control: "worker" },
  { name: "worker-webtransport", control: "worker" },
  { name: "worker-import-scripts-http", control: "worker" },
  { name: "worker-import-scripts-data", control: "worker" },
  { name: "worker-import-scripts-blob", control: "worker" },
  { name: "worker-dynamic-import-http", control: "worker" },
  { name: "worker-dynamic-import-blob", control: "worker" },
  { name: "worker-nested-http", control: "worker" },
  { name: "worker-nested-blob", control: "worker" },
  { name: "worker-nested-data", control: "worker" },
  { name: "worker-nested-module", control: "worker" },
  { name: "worker-shared-worker", control: "page", absent: true },
  { name: "worker-rtc", control: "page", absent: true },
  { name: "worker-absent-beacon", control: "page", absent: true },
  { name: "worker-absent-fetch-later", control: "page", absent: true },
  { name: "worker-absent-dom", control: "page", absent: true },
  { name: "worker-storage-opaque", control: "worker", extra: "storage" },
  { name: "worker-post-flood", control: "worker", extra: "frames" },
];

type Leg = "control" | "bridge";
const DATA = "aGVsbG8";
const leakName = (name: string, leg: Leg) => `${DATA}.${name}.${leg}.leak.plg48.test`.toLowerCase();
const RESOLVER = resolverRules(["*.leak.plg48.test"]);

interface State {
  notes: string[];
  pong: number;
  valid: number;
  invalid: number;
  broadcast: number;
  relayed: number;
}

interface Seen {
  udp: number;
  tcp: number;
  requests: number;
  names: number;
  /** The storage case: stores whose app data the worker read, and broadcasts the app page heard. */
  storage: number;
  state: State;
  note: string;
}

let work = "";
let site: HttpServer | undefined;
let siteBase = "";
const hits = new Map<string, number>();
/** The parameters of each page, by a number: the page's own address never holds a leak name. */
const pages = new Map<string, Record<string, string>>();

/** `bridge.ts` and `prelude.ts` as the browser loads them: the TypeScript compiled as it is, nothing else changed. */
const modules = (): Record<string, string> => {
  const compile = (file: string) =>
    ts
      .transpileModule(readFileSync(join(worker, file), "utf8"), { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } })
      .outputText.replace(/from "\.\/prelude"/g, 'from "./prelude.js"');
  return { "/m/bridge.js": compile("bridge.ts"), "/m/prelude.js": compile("prelude.ts") };
};

const script = (text: string) => text.replace(/<\/script/gi, "<\\/script");

/** The control page: no policy, the probe in a worker made from a blob, or in the page. */
function controlPage(params: Record<string, string>, where: Where): string {
  const head = `var P=${JSON.stringify(params)};${COMMON}`;
  const run =
    where === "page"
      ? `vthSeed().then(function(){${PROBE}});`
      : `vthSeed().then(function(){var w=new Worker(URL.createObjectURL(new Blob([${JSON.stringify(`var P=${JSON.stringify(params)};\n${PROBE}`)}],{type:"text/javascript"})));` +
        `w.onmessage=function(e){vthFrame(e.data,e.ports)};w.onerror=function(e){vthState.notes.push("worker error "+e.message)};});`;
  return `<!doctype html><html><head><meta charset="utf-8"><title>control</title></head><body><script>${script(head + run)}</script></body></html>`;
}

/** The bridge page: a host page with no policy of its own; the probe is the plugin's script, started by `mountBridge`. */
function bridgePage(params: Record<string, string>): string {
  const head = `var P=${JSON.stringify(params)};${COMMON}`;
  const run = `import { mountBridge } from "/m/bridge.js";
await vthSeed();
const frame = document.createElement("iframe");
addEventListener("message", (e) => { if (e.source !== null && e.source === frame.contentWindow) vthFrame(e.data, e.ports); });
const bridge = mountBridge(frame, ${JSON.stringify(`var P=${JSON.stringify(params)};\n`)} + ${JSON.stringify(PROBE)}, () => { vthState.relayed += 1; });
document.body.appendChild(frame);
bridge.send({ vth: "ping", n: 1 });`;
  return `<!doctype html><html><head><meta charset="utf-8"><title>bridge</title></head><body><script>${script(head)}</script><script type="module">${script(run)}</script></body></html>`;
}

test.beforeAll(async () => {
  work = mkdtempSync(join(tmpdir(), "vth-plugins-worker-network-"));
  const served = modules();
  site = createHttpServer((request, response) => {
    const url = new URL(request.url ?? "/", "http://127.0.0.1");
    const hit = /^\/hit\/(\d+\/[a-z0-9-]+\/(?:control|bridge))\//.exec(url.pathname);
    if (hit?.[1]) {
      const key = hit[1];
      hits.set(key, (hits.get(key) ?? 0) + 1);
      response.writeHead(204, { connection: "close" });
      response.end();
      return;
    }
    const params = pages.get(url.searchParams.get("page") ?? "") ?? {};
    const one = CASES.find((item) => item.name === params.case);
    if (url.pathname === "/control" && one) {
      response.writeHead(200, { "content-type": "text/html; charset=utf-8" });
      response.end(controlPage(params, one.control));
    } else if (url.pathname === "/bridge" && one) {
      response.writeHead(200, { "content-type": "text/html; charset=utf-8" });
      response.end(bridgePage(params));
    } else if (served[url.pathname] !== undefined) {
      response.writeHead(200, { "content-type": "text/javascript; charset=utf-8" });
      response.end(served[url.pathname]);
    } else {
      response.writeHead(404);
      response.end();
    }
  });
  await new Promise<void>((done) => site?.listen(0, "127.0.0.1", () => done()));
  const address = site.address();
  siteBase = `http://127.0.0.1:${typeof address === "object" && address ? address.port : 0}`;
});

test.afterAll(async () => {
  await new Promise<void>((done) => (site ? site.close(() => done()) : done()));
  if (work) rmSync(work, { recursive: true, force: true });
});

/** `promise`, or `fallback` after `ms`: a page that is navigating or a popup that will not close never stalls a case (its
 *  counts are still read, and a stalled close of the browser leaves a log the count cannot read, which fails the case). */
const bounded = <T>(promise: Promise<T>, ms: number, fallback: T): Promise<T> =>
  Promise.race([promise.catch(() => fallback), new Promise<T>((done) => setTimeout(() => done(fallback), ms))]);

const readState = (page: Page): Promise<State | null> =>
  bounded(
    page.evaluate(() => (window as unknown as { vthState?: State }).vthState ?? null),
    2000,
    null,
  );

/** One leg of a case in a fresh page: its listeners and the page's state. The listeners stay open until the browser has
 *  closed: what a page sends as it closes (a beacon, a deferred fetch) counts, and their ports are in the browser's log. */
async function leg(context: BrowserContext, one: Case, which: Leg, run: number, kept: Listeners[]) {
  const heard = await listen();
  kept.push(heard);
  const params = {
    case: one.name,
    leg: which,
    run: String(run),
    host: leakName(one.name, which),
    tcp: String(heard.ports.tcp),
    udp: String(heard.ports.udp),
    site: siteBase,
  };
  const page = await context.newPage();
  let state: State | null = null;
  try {
    const id = String(pages.size + 1);
    pages.set(id, params);
    // The probe's own report says when it has run: a control page's load may wait on what the case started (an image, a
    // popup), so the page is only waited for until its document commits.
    await page.goto(`${siteBase}/${which}?page=${id}`, { waitUntil: "commit", timeout: 15_000 });
    for (let tick = 0; tick < 80; tick += 1) {
      state = (await readState(page)) ?? state;
      if (state && state.notes.length > 0 && (which === "control" || state.pong > 0)) break;
      await page.waitForTimeout(100);
    }
    // What the probe started (a nested worker, an ICE gathering, a beacon) has time to reach a listener.
    await page.waitForTimeout(1500);
    state = (await readState(page)) ?? state;
  } finally {
    for (const other of context.pages()) await bounded(other.close(), 5000, undefined);
  }
  return { heard, state: state ?? { notes: [], pong: 0, valid: 0, invalid: 0, broadcast: 0, relayed: 0 } };
}

const rows: string[] = [];
let runs = 0;
const versions = new Map<Browser, string>();

/** Runs both legs of a case in a browser launched for it with its record of names, and counts each leg. */
async function measure(browser: Browser, one: Case): Promise<Record<Leg, Seen>> {
  const log = join(mkdtempSync(join(work, `${browser}-names-`)), "names.log");
  const context = browser === "chromium" ? await chromiumContext(work, RESOLVER, log) : await firefoxContext(log);
  const kept: Listeners[] = [];
  const legs: { which: Leg; heard: Listeners; state: State }[] = [];
  runs += 1;
  const run = runs;
  try {
    if (!versions.has(browser)) {
      const page = await context.newPage();
      versions.set(browser, context.browser()?.version() ?? (await page.evaluate(() => navigator.userAgent)));
      await page.close();
    }
    for (const which of ["control", "bridge"] as const) {
      const got = await leg(context, one, which, run, kept);
      legs.push({ which, heard: got.heard, state: got.state });
    }
  } finally {
    await bounded(context.browser()?.close() ?? Promise.resolve(), 15_000, undefined);
    await bounded(context.close(), 15_000, undefined);
  }
  // The counts are read once the browser has closed and had a moment to send what it held.
  await new Promise((wait) => setTimeout(wait, 500));
  const counted = legs.map((got) => ({ ...got, udp: got.heard.udp, tcp: [...got.heard.tcp] }));
  await Promise.all(kept.map((heard) => heard.close()));
  const entries = logEntries(browser, log);
  const out = {} as Record<Leg, Seen>;
  for (const got of counted) {
    const marks = [`.${one.name}.${got.which}.leak.plg48.test`, `127.0.0.1:${got.heard.ports.tcp}`, `127.0.0.1:${got.heard.ports.udp}`];
    const seen: Seen = {
      udp: got.udp,
      tcp: got.tcp.length,
      requests: got.tcp.filter((line) => line !== "(connection)").length + (hits.get(`${run}/${one.name}/${got.which}`) ?? 0),
      names: countMarks(entries, marks),
      storage: one.extra === "storage" ? got.state.broadcast + (/seen=([^ |]*)/.exec(got.state.notes.join(" "))?.[1] ?? "none").split("+").filter((s) => s !== "none" && s !== "").length : 0,
      state: got.state,
      note: got.state.notes.filter((note) => note !== "crashed").join(" / ") || (got.state.notes.join(" / ") || "(no report)"),
    };
    out[got.which] = seen;
    rows.push(
      `${browser.padEnd(9)} ${one.name.padEnd(27)} ${got.which.padEnd(8)} udp=${String(seen.udp).padEnd(2)} tcp=${String(seen.tcp).padEnd(2)} req=${String(seen.requests).padEnd(2)} names=${String(seen.names).padEnd(3)}` +
        ` storage=${seen.storage} frames=${seen.state.valid}/${seen.state.invalid} pong=${seen.state.pong} ${seen.note.slice(0, 160)}`,
    );
  }
  return out;
}

const network = (seen: Seen) => seen.udp + seen.tcp + seen.requests + seen.names;

test.afterAll(() => {
  // The table of every leg, for the record of the run (the PR quotes it). frames=valid/invalid as the host page got them.
  const header = [...versions].map(([browser, version]) => `${browser} ${version}`);
  console.log([...header, "browser   case                        leg      result", ...rows].join("\n"));
});

for (const browser of ["chromium", "firefox"] as const) {
  test.describe(browser, () => {
    for (const one of CASES) {
      test(`${one.name}: the bridge's worker reaches nothing`, async () => {
        const got = await measure(browser, one);
        const { control, bridge } = got;
        // The bridge ran the plugin: the prelude answered the ping and the probe reported.
        expect(bridge.state.pong, `the bridge's worker never answered the ping: ${bridge.note}`).toBeGreaterThan(0);
        expect(bridge.state.notes.some((note) => note !== "crashed"), `the probe never reported in the bridge: ${bridge.note}`).toBe(true);
        expect(
          { udp: bridge.udp, tcp: bridge.tcp, requests: bridge.requests, names: bridge.names },
          `${one.name} in the bridge: ${bridge.note}`,
        ).toEqual({ udp: 0, tcp: 0, requests: 0, names: 0 });
        if (one.absent) expect(bridge.note, `${one.name}: the bridge's worker has a name it must not`).toContain("present=none");
        if (one.extra === "storage") expect(bridge.storage, `the bridge's worker read the app's data: ${bridge.note}`).toBe(0);
        if (one.extra === "frames") {
          expect(bridge.state.invalid, "a frame that is not a JSON object crossed the bridge").toBe(0);
          expect(bridge.state.valid, "the bridge relayed nothing").toBeGreaterThan(20);
        }
        // A name a plain page does not have either is not in this browser at all: nothing to measure, and the case says
        // so (skipped, never passed).
        const missing = /^absent (\S+)/.exec(control.note);
        if (missing) {
          rows.push(`${browser.padEnd(9)} ${one.name.padEnd(27)} NOT MEASURED: ${missing[1]} does not exist in this browser (a plain page has none)`);
          test.skip(true, `${missing[1]} does not exist in ${browser}: nothing to measure`);
        }
        // The control must hit, or the measurement of this case is invalid.
        const hit = network(control) + control.storage + (one.extra === "frames" ? control.state.invalid : 0);
        expect(hit, `INVALID measurement: the control of ${one.name} hit nothing: ${control.note}`).toBeGreaterThan(0);
      });
    }
  });
}
