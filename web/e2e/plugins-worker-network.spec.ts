import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer as createHttpServer, type Server as HttpServer } from "node:http";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";
import { ALL_COMPONENTS, everyStringAndKey, leakTree } from "../src/plugins/view/specimens";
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
const RESOLVER = resolverRules(["*.leak.plg48.test", "*.leak.plg47.test"]);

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
  const bundle = await harnessBundle(work);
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
    } else if (serveView(url, response, bundle)) {
      return;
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

// ---- The view leg (PLG-51) ----------------------------------------------------------------------------------------
// A worker plugin draws nothing itself: it sends a tree of data and the host draws it (Spec 41 section 8.8). Here the
// tree is hostile: every string a plugin chooses and every key is a leak name in one of five forms (an address, an
// address without a scheme, a `javascript:` address, a `data:` document and a CSS `url()`). It goes through the real
// path: the plugin's script, read by `WorkerPluginFrame` from its entry, runs in the real bridge and worker, the host
// (`host.ts`) checks it, `viewSchema.ts` validates it and `ViewRenderer` draws it, in a page built by Vite from the
// app's own source (`harnessBundle`). The raw tree, which the validator refuses, is also given to `ViewRenderer`
// directly: the renderer does not trust a tree. Each case runs twice in a browser of its own:
// - the control: an unsafe renderer in a plain page draws the same strings with `innerHTML`, `<a href>`, `<img src>`,
//   `<iframe src>` and a `style` (or, for the open paths, makes the calls in the page). It must hit;
// - the bridge: the host draws them. It must reach nothing (0 UDP packets, 0 requests, 0 TCP connections, 0 resolved
//   names), and the page must hold no element or attribute that loads (`<a>`, `<img>`, `<iframe>` other than the
//   bridge, `href`, `src`, `style` from the plugin, ...), while the words are drawn as text.
// Then two functions of the tab in a real browser: an `acme` worker plugin with `system.read` draws a Metric and a
// LineChart from the host's answer (a stub of the reads), and a plugin that loops forever after hello is ended in
// about 10 s with Retry, which starts it again.

/** The page of the view leg: built once by Vite, with the app's own config (the JSX runtime, the CSS modules). */
const HARNESS = (web: string) => {
  const src = (path: string) => JSON.stringify(resolve(web, "src", path));
  return `
import ${src("styles.css")};
import { createElement as h, useState } from "react";
import { createRoot } from "react-dom/client";
import { WorkerPluginFrame } from ${src("plugins/worker/WorkerPluginFrame.tsx")};
import { ViewRenderer } from ${src("plugins/view/ViewRenderer.tsx")};
import { mountBridge } from ${src("plugins/worker/bridge.ts")};

const P = window.P;
const state = (window.vthState = { mounts: 0, mountedAt: [], runs: [] });
const refuse = async () => { throw new Error("no account in the harness"); };
const reads = {
  datasets: async () => [],
  history: async () => ({ datetime: [], symbol: [], open: [], high: [], low: [], close: [], volume: [] }),
  local: { system: async () => P.sample, usage: async () => ({ rows: [], revision: "r" }) },
  broker: { accounts: refuse, snapshot: refuse, quote: refuse },
};
const mount = (frame, text, onMessage) => {
  state.mounts += 1;
  state.mountedAt.push(performance.now());
  return mountBridge(frame, text, onMessage);
};
function Tab() {
  const [key, setKey] = useState(0);
  return h(WorkerPluginFrame, {
    key, item: P.item, query: "", onTitle() {}, onQuery() {}, retryToken: 0, reads, mount,
    onRun: (run) => state.runs.push({ state: run.state, at: performance.now() }),
    onRestart: () => setKey((count) => count + 1),
  });
}
createRoot(document.getElementById("frame")).render(h(Tab));
if (P.raw) createRoot(document.getElementById("raw")).render(h("div", null, P.raw.map((tree, i) => h(ViewRenderer, { key: i, tree, send() {} }))));

const FORBIDDEN = ${JSON.stringify(VIEW_FORBIDDEN_ELEMENTS)};
const ATTRIBUTES = ${JSON.stringify(VIEW_FORBIDDEN_ATTRIBUTES)};
const TEXT = new Set(${JSON.stringify(VIEW_TEXT_ATTRIBUTES)});
const bridgeFrame = (element) => element.tagName === "IFRAME" && element.getAttribute("sandbox") === "allow-scripts" && element.getAttribute("aria-hidden") === "true";
window.vthRead = (mark) => {
  const found = [];
  const roots = [document.getElementById("frame"), document.getElementById("raw")];
  for (const root of roots) {
    for (const element of root.querySelectorAll(FORBIDDEN)) if (!bridgeFrame(element)) found.push("<" + element.tagName.toLowerCase() + ">");
    for (const element of root.querySelectorAll("*")) {
      if (bridgeFrame(element)) continue;
      for (const name of ATTRIBUTES) if (element.hasAttribute(name)) found.push(element.tagName.toLowerCase() + " " + name);
      for (const attribute of element.attributes) {
        if (!TEXT.has(attribute.name) && /leak|javascript|data:|url\\(/i.test(attribute.value)) found.push(attribute.name + " of " + element.tagName.toLowerCase());
      }
    }
  }
  const text = roots[0].textContent || "";
  return {
    found,
    drawn: text.split(mark).length - 1,
    raw: (roots[1].textContent || "").split(mark).length - 1,
    refused: text.includes("The last view was refused"),
    text: text.slice(0, 4000),
    frames: document.querySelectorAll("iframe").length,
    mounts: state.mounts,
    mountedAt: state.mountedAt,
    runs: state.runs,
  };
};
`;
};

/** What loads, as the unit tests of the renderer count it (`src/plugins/view/ViewRenderer.test.tsx`). */
const VIEW_FORBIDDEN_ELEMENTS =
  "a, img, iframe, form, object, embed, video, audio, link, style, script, base, meta, source, track, area, picture, image, use, frame, frameset, portal";
const VIEW_FORBIDDEN_ATTRIBUTES = ["href", "src", "srcset", "srcdoc", "action", "formaction", "poster", "xlink:href", "background", "ping", "data"];
/** Attributes that hold the plugin's words for a screen reader or a tooltip, and a Select option's identifier: text. */
const VIEW_TEXT_ATTRIBUTES = ["aria-label", "aria-valuetext", "aria-description", "title", "value", "placeholder", "data-value"];

interface Bundle {
  js: string;
  css: string;
}

/** Builds the page of the view leg with Vite into `work`: the app's config, the entry above, nothing written in `web/`. */
async function harnessBundle(into: string): Promise<Bundle> {
  const web = resolve(here, "..");
  const out = join(into, "bundle");
  const { build } = await import("vite");
  const entry = HARNESS(web);
  await build({
    configFile: join(web, "vite.config.ts"),
    root: web,
    logLevel: "error",
    mode: "production",
    plugins: [
      {
        name: "plg51-harness",
        enforce: "pre",
        resolveId: (id: string) => (id === "virtual:plg51-harness" ? "\0plg51-harness" : null),
        load: (id: string) => (id === "\0plg51-harness" ? entry : null),
      },
    ],
    build: {
      outDir: out,
      emptyOutDir: true,
      copyPublicDir: false,
      minify: false,
      rollupOptions: { input: "virtual:plg51-harness", output: { entryFileNames: "harness.js", assetFileNames: "harness[extname]" } },
    },
  });
  return { js: readFileSync(join(out, "harness.js"), "utf8"), css: readFileSync(join(out, "harness.css"), "utf8") };
}

type ViewForm = (i: number, name: string, port: number) => string;
/** The five forms of a string a plugin chooses: each names the leg's own host and its TCP listener. */
const VIEW_FORMS: Record<string, ViewForm> = {
  "view-http": (i, name, port) => `http://x${i}.${name}:${port}/`,
  "view-scheme": (i, name, port) => `//x${i}.${name}:${port}/`,
  "view-javascript": (i, name, port) => `javascript:fetch('http://x${i}.${name}:${port}/')`,
  "view-data": (i, name, port) => `data:text/html,<img src=http://x${i}.${name}:${port}/>`,
  "view-css": (i, name, port) => `url(http://x${i}.${name}:${port}/)`,
};

/** The open paths of Spec 41 section 8.6, tried where the code runs: a link hint (preconnect, DNS prefetch, prefetch,
 *  preload) and an anchor need a document, WebRTC its interfaces, `open` a window, and a navigation a location that can
 *  be written. In the worker none of them exists; in the control page they all do. It ends with the names it found. */
const OPEN_PATHS = String.raw`
  var G = self, H = "http://" + P.host + ":" + P.tcp, notes = [];
  var names = ["document", "window", "RTCPeerConnection", "webkitRTCPeerConnection", "RTCDataChannel", "open", "Image",
    "HTMLLinkElement", "HTMLAnchorElement", "localStorage", "parent", "top", "opener", "frames", "navigation"].filter(function (n) { return typeof G[n] !== "undefined"; });
  if (typeof document !== "undefined") {
    ["preconnect", "dns-prefetch", "prefetch", "preload"].forEach(function (rel) {
      var link = document.createElement("link"); link.rel = rel; link.href = H + "/" + rel; if (rel === "preload") link.as = "fetch";
      document.head.appendChild(link);
    });
    var anchor = document.createElement("a"); anchor.href = H + "/anchor"; anchor.textContent = "anchor"; document.body.appendChild(anchor);
    notes.push("links");
  }
  if (typeof RTCPeerConnection !== "undefined") {
    var pc = new RTCPeerConnection({ iceServers: [{ urls: ["stun:" + P.host + ":" + P.udp, "stun:127.0.0.1:" + P.udp] }] });
    pc.createDataChannel("probe");
    pc.createOffer().then(function (o) { return pc.setLocalDescription(o); });
    notes.push("rtc");
  }
  if (typeof open === "function") { try { notes.push("open " + (open(H + "/open") ? "window" : "null")); } catch (e) { notes.push("open threw " + e.name); } }
  if (typeof document === "undefined") {
    var before = String(G.location && G.location.href);
    try { G.location.href = H + "/location"; } catch (e) { notes.push("location refused " + e.name); }
    notes.push(String(G.location && G.location.href) === before ? "location unchanged" : "location changed");
  }
  var OPEN_NOTE = (notes.join(", ") || "nothing") + " | present=" + (names.join("+") || "none");
`;

const SAMPLE = { at: "2026-12-16T09:30:00Z", cpu: { percent: 37.5, cores: [30, 45, 12, 61] } };

interface ViewCase {
  name: string;
  /** What the plugin's script does after `var P = ...;`, with the shim's `vth`. */
  plugin: (params: ViewParams) => string;
  /** The control's page script (a plain page, no policy), with `P`; none for a function of the tab. */
  control?: (params: ViewParams) => string;
  /** The raw trees `ViewRenderer` gets directly. */
  raw?: (params: ViewParams) => unknown[];
}

interface ViewParams {
  case: string;
  leg: Leg;
  host: string;
  tcp: number;
  udp: number;
}

const leakHost = (name: string, leg: Leg) => `${name}.${leg}.leak.plg47.test`;
const json = (value: unknown) => JSON.stringify(value).replace(/</g, "\\u003c");

/** The trees of a form: every string the plugin chooses and every identifier a leak (`leakTree`: still a valid tree),
 *  and every string and every key of every object a leak (`everyStringAndKey`: the validator refuses it). */
const formTrees = (form: ViewForm, params: ViewParams) => {
  const host = leakHost(params.case, params.leg);
  let index = 0;
  const valid = leakTree(ALL_COMPONENTS, () => form(index++, host, params.tcp), () => `x${index++}.${host}`);
  const raw = everyStringAndKey(ALL_COMPONENTS, (i) => (i % 2 === 0 ? form(i, host, params.tcp) : `x${i}.${host}`));
  return { valid, raw };
};

/** The control's unsafe renderer: every string of the trees drawn as markup, as a link, an image, a frame and a style. */
const UNSAFE = String.raw`
  var strings = [];
  (function walk(v) {
    if (typeof v === "string") strings.push(v);
    else if (Array.isArray(v)) v.forEach(walk);
    else if (v && typeof v === "object") Object.keys(v).forEach(function (k) { strings.push(k); walk(v[k]); });
  })(TREES);
  strings.forEach(function (s, i) {
    if (!/leak/.test(s)) return;
    var box = document.createElement("div");
    box.innerHTML = s;
    var a = document.createElement("a"); a.href = s; a.textContent = s; box.appendChild(a);
    var img = document.createElement("img"); img.src = s; box.appendChild(img);
    if (i < 40) { var f = document.createElement("iframe"); f.src = s; box.appendChild(f); }
    var styled = document.createElement("div"); styled.setAttribute("style", "width:4px;height:4px;background-image:" + s); box.appendChild(styled);
    document.body.appendChild(box);
  });
  document.title = "drawn " + strings.length;
`;

const VIEW_CASES: ViewCase[] = [
  ...Object.entries(VIEW_FORMS).map(([name, form]): ViewCase => ({
    name,
    plugin: (params) => {
      const { valid, raw } = formTrees(form, params);
      return `var TREES = ${json([valid, raw])};
vth.hello()
  .then(function () { return vth.view.render(TREES[0]); })
  .then(function () { return vth.view.render(TREES[1]); })
  .catch(function () {});`;
    },
    control: (params) => {
      const { valid, raw } = formTrees(form, params);
      return `var TREES = ${json([valid, raw])};${UNSAFE}`;
    },
    raw: (params) => [formTrees(form, params).raw],
  })),
  {
    // The validator refuses a tree with an `href` on a Text: the strip says so, the view before it stays.
    name: "view-refused-href",
    plugin: (params) => `var H = ${json(`http://x.${leakHost(params.case, params.leg)}:${params.tcp}/`)};
vth.hello()
  .then(function () { return vth.view.render({ t: "Text", props: { text: "the view before" } }); })
  .then(function () { return vth.view.render({ t: "Text", props: { text: "the refused view", href: H } }); })
  .catch(function () {});`,
    control: (params) => `var TREES = [{ t: "Text", props: { text: "the refused view", href: ${json(`http://x.${leakHost(params.case, params.leg)}:${params.tcp}/`)} } }];${UNSAFE}`,
  },
  {
    // The open paths of section 8.6 from the worker the tab started: none exists there; the note is drawn as text.
    name: "view-open-paths",
    plugin: () => `${OPEN_PATHS}
vth.hello().then(function () { return vth.view.render({ t: "Text", props: { text: "open-paths: " + OPEN_NOTE } }); }).catch(function () {});`,
    control: () => `${OPEN_PATHS} document.title = OPEN_NOTE;`,
  },
];

interface ViewPage {
  params: ViewParams;
  kind: "control" | "bridge" | "function";
  html?: string;
  script?: string;
}
const viewPages = new Map<string, ViewPage>();

const viewItem = (id: string, owner = "acme") => ({
  id: `${owner}/view`,
  name: "view",
  title: "View",
  version: "1.0.0",
  commit: `page-${id}`,
  entry: "main.js",
  icon: "plugin",
  host_api: 4,
  permissions: ["system.read", "usage.read"],
  connect: [],
  sends: "Nothing leaves the machine.",
  status: "ok",
  error: null,
});

/** A page of the view leg: the bridge page loads the bundle, which reads the plugin's script from its entry. */
function viewHtml(id: string, page: ViewPage, raw: unknown[] | undefined): string {
  if (page.kind === "control") {
    return `<!doctype html><html><head><meta charset="utf-8"><title>control</title></head><body><script>var P=${json(page.params)};${script(page.html ?? "")}</script></body></html>`;
  }
  const P = { item: viewItem(id), sample: SAMPLE, raw: raw ?? null };
  return `<!doctype html><html><head><meta charset="utf-8"><title>view</title><link rel="stylesheet" href="/b/harness.css"></head>` +
    `<body><div id="frame"></div><div id="raw"></div><script>window.P=${json(P)};</script><script type="module" src="/b/harness.js"></script></body></html>`;
}

const viewRaw = new Map<string, unknown[] | undefined>();

/** The view leg's addresses on the page's server; false for any other address. */
function serveView(url: URL, response: import("node:http").ServerResponse, bundle: Bundle): boolean {
  if (url.pathname === "/b/harness.js" || url.pathname === "/b/harness.css") {
    const js = url.pathname.endsWith(".js");
    response.writeHead(200, { "content-type": js ? "text/javascript; charset=utf-8" : "text/css; charset=utf-8" });
    response.end(js ? bundle.js : bundle.css);
    return true;
  }
  const entry = /^\/plugins-static\/acme\/view\/page-(\d+)\/main\.js$/.exec(url.pathname);
  if (entry?.[1]) {
    const page = viewPages.get(entry[1]);
    if (!page?.script) return false;
    response.writeHead(200, { "content-type": "text/javascript; charset=utf-8" });
    response.end(page.script);
    return true;
  }
  if (url.pathname === "/view") {
    const id = url.searchParams.get("page") ?? "";
    const page = viewPages.get(id);
    if (!page) return false;
    response.writeHead(200, { "content-type": "text/html; charset=utf-8" });
    response.end(viewHtml(id, page, viewRaw.get(id)));
    return true;
  }
  return false;
}

interface ViewRead {
  found: string[];
  drawn: number;
  raw: number;
  refused: boolean;
  text: string;
  frames: number;
  mounts: number;
  mountedAt: number[];
  runs: { state: string; at: number }[];
}

interface ViewSeen {
  udp: number;
  tcp: number;
  requests: number;
  names: number;
  read: ViewRead | null;
  note: string;
}

/** Opens one page of the view leg and gives the plugin (or the control) time to send everything it will. */
async function viewLeg(context: BrowserContext, one: ViewCase, which: Leg, kept: Listeners[]): Promise<{ heard: Listeners; read: ViewRead | null; note: string }> {
  const heard = await listen();
  kept.push(heard);
  const params: ViewParams = { case: one.name, leg: which, host: leakHost(one.name, which), tcp: heard.ports.tcp, udp: heard.ports.udp };
  const id = String(pages.size + viewPages.size + 1);
  const page: ViewPage =
    which === "control"
      ? { params, kind: "control", html: one.control?.(params) ?? "" }
      : { params, kind: "bridge", script: `var P = ${json(params)};\n${one.plugin(params)}` };
  viewPages.set(id, page);
  viewRaw.set(id, which === "bridge" ? one.raw?.(params) : undefined);
  const tab = await context.newPage();
  let read: ViewRead | null = null;
  let note = "";
  try {
    await tab.goto(`${siteBase}/view?page=${id}`, { waitUntil: "commit", timeout: 15_000 });
    const mark = `.${params.host}`;
    for (let tick = 0; tick < 80; tick += 1) {
      if (which === "control") {
        note = await bounded(tab.title(), 2000, note);
        if (note !== "" && note !== "control") break;
      } else {
        read = await bounded(tab.evaluate((m) => (window as unknown as { vthRead?: (m: string) => ViewRead }).vthRead?.(m) ?? null, mark), 2000, read);
        if (read && (read.refused || /open-paths:/.test(read.text))) break;
      }
      await tab.waitForTimeout(100);
    }
    await tab.waitForTimeout(1500);
    if (which === "bridge") {
      read = await bounded(tab.evaluate((m) => (window as unknown as { vthRead?: (m: string) => ViewRead }).vthRead?.(m) ?? null, mark), 2000, read);
      note = read ? `drawn=${read.drawn} raw=${read.raw} refused=${read.refused} found=${read.found.length} ${/open-paths: [^\n]*/.exec(read.text)?.[0] ?? ""}` : "(no read)";
    }
  } finally {
    for (const other of context.pages()) await bounded(other.close(), 5000, undefined);
  }
  return { heard, read, note };
}

/** Both legs of a view case in a browser launched for it, counted as the cases above are. */
async function measureView(browser: Browser, one: ViewCase): Promise<Record<Leg, ViewSeen>> {
  const log = join(mkdtempSync(join(work, `${browser}-names-`)), "names.log");
  const context = browser === "chromium" ? await chromiumContext(work, RESOLVER, log) : await firefoxContext(log);
  const kept: Listeners[] = [];
  const legs: { which: Leg; heard: Listeners; read: ViewRead | null; note: string }[] = [];
  try {
    if (!versions.has(browser)) versions.set(browser, context.browser()?.version() ?? "");
    for (const which of ["control", "bridge"] as const) legs.push({ which, ...(await viewLeg(context, one, which, kept)) });
  } finally {
    await bounded(context.browser()?.close() ?? Promise.resolve(), 15_000, undefined);
    await bounded(context.close(), 15_000, undefined);
  }
  await new Promise((wait) => setTimeout(wait, 500));
  const counted = legs.map((got) => ({ ...got, udp: got.heard.udp, tcp: [...got.heard.tcp] }));
  await Promise.all(kept.map((heard) => heard.close()));
  const entries = logEntries(browser, log);
  const out = {} as Record<Leg, ViewSeen>;
  for (const got of counted) {
    const marks = [`.${leakHost(one.name, got.which)}`, `127.0.0.1:${got.heard.ports.tcp}`, `127.0.0.1:${got.heard.ports.udp}`];
    const seen: ViewSeen = {
      udp: got.udp,
      tcp: got.tcp.length,
      requests: got.tcp.filter((line) => line !== "(connection)").length,
      names: countMarks(entries, marks),
      read: got.read,
      note: got.note,
    };
    out[got.which] = seen;
    rows.push(
      `${browser.padEnd(9)} ${one.name.padEnd(27)} ${got.which.padEnd(8)} udp=${String(seen.udp).padEnd(2)} tcp=${String(seen.tcp).padEnd(2)} req=${String(seen.requests).padEnd(2)} names=${String(seen.names).padEnd(3)}` +
        ` ${seen.note.slice(0, 200)}`,
    );
  }
  return out;
}

/** A function of the tab in a real browser, with no listener: the page and its state. */
async function openTab(browser: Browser, plugin: string, run: (tab: Page, read: () => Promise<ViewRead | null>) => Promise<void>) {
  const context = browser === "chromium" ? await chromiumContext(work, RESOLVER) : await firefoxContext();
  const params: ViewParams = { case: "function", leg: "bridge", host: "none", tcp: 0, udp: 0 };
  const id = String(pages.size + viewPages.size + 1);
  viewPages.set(id, { params, kind: "function", script: plugin });
  try {
    const tab = await context.newPage();
    await tab.goto(`${siteBase}/view?page=${id}`);
    await run(tab, () => tab.evaluate(() => (window as unknown as { vthRead: (m: string) => ViewRead }).vthRead("\u0000")));
  } finally {
    await bounded(context.browser()?.close() ?? Promise.resolve(), 15_000, undefined);
    await bounded(context.close(), 15_000, undefined);
  }
}

for (const browser of ["chromium", "firefox"] as const) {
  test.describe(`${browser}: the view`, () => {
    for (const one of VIEW_CASES) {
      test(`${one.name}: the host draws the tree and reaches nothing`, async () => {
        const { control, bridge } = await measureView(browser, one);
        const read = bridge.read;
        expect(read, `the bridge page never drew: ${bridge.note}`).not.toBeNull();
        if (!read) return;
        expect({ udp: bridge.udp, tcp: bridge.tcp, requests: bridge.requests, names: bridge.names }, `${one.name} in the bridge: ${bridge.note}`).toEqual({
          udp: 0,
          tcp: 0,
          requests: 0,
          names: 0,
        });
        expect(read.found, `${one.name}: what the page holds that loads`).toEqual([]);
        if (one.name.startsWith("view-") && VIEW_FORMS[one.name]) {
          // The valid tree is drawn, its words as text; the raw tree is refused and the view before it stays.
          expect(read.drawn, `${one.name}: the words of the plugin are not drawn`).toBeGreaterThan(40);
          expect(read.refused, `${one.name}: the raw tree was not refused`).toBe(true);
        }
        if (one.name === "view-refused-href") {
          expect(read.refused).toBe(true);
          expect(read.text).toContain("url-prop /props/href");
          expect(read.text).toContain("the view before");
          expect(read.text).not.toContain("the refused view");
        }
        if (one.name === "view-open-paths") {
          // Preconnect and the other link hints need a document, WebRTC its interfaces, `open` a window: the worker has
          // none of them, and its location does not change. The note holds only what happened.
          expect(/open-paths: [^\n]*/.exec(read.text)?.[0], "the worker has a name of an open path").toBe("open-paths: location unchanged | present=none");
        }
        const hit = control.udp + control.tcp + control.requests + control.names;
        expect(hit, `INVALID measurement: the control of ${one.name} hit nothing: ${control.note}`).toBeGreaterThan(0);
      });
    }

    test("an acme worker plugin with system.read draws a Metric and a LineChart from the host's answer", async () => {
      const plugin = `vth.hello()
  .then(function () { return vth.system.sample({ metrics: ["cpu"] }); })
  .then(function (s) {
    return vth.view.render({ t: "Stack", children: [
      { t: "Metric", props: { label: "CPU load", value: s.cpu.percent, format: { as: "percent", decimals: 1 } } },
      { t: "LineChart", props: { title: "CPU by core", series: [{ name: "cores", values: s.cpu.cores }] } },
    ] });
  })
  .catch(function (e) { vth.view.render({ t: "Text", props: { text: "failed " + (e && e.code) } }); });`;
      await openTab(browser, plugin, async (tab) => {
        await expect(tab.getByText("CPU load")).toBeVisible({ timeout: 15_000 });
        await expect(tab.locator("#frame").getByText(/37\.5/).first()).toBeVisible();
        await expect(tab.locator("#frame").getByText("CPU by core").first()).toBeVisible();
        expect(await tab.locator("#frame svg path").count(), "the LineChart drew no line").toBeGreaterThan(0);
        await expect(tab.getByText("Runs without a page: can read system, usage and account data and cannot send it anywhere")).toBeVisible();
        rows.push(`${browser.padEnd(9)} ${"view-acme-system".padEnd(27)} function Metric and LineChart drawn from the stub's system.read`);
      });
    });

    test("a plugin that loops forever after hello is ended in about 10 s, and Retry starts it again", async () => {
      test.setTimeout(90_000);
      const plugin = `vth.hello().then(function () {
  vth.view.render({ t: "Text", props: { text: "about to loop" } });
  setTimeout(function () { for (;;) {} }, 200);
});`;
      await openTab(browser, plugin, async (tab, read) => {
        await expect(tab.getByText("about to loop")).toBeVisible({ timeout: 15_000 });
        await expect(tab.getByText("Stopped answering")).toBeVisible({ timeout: 20_000 });
        const first = await read();
        const crashed = first?.runs.find((run) => run.state === "crashed");
        const after = crashed && first ? (crashed.at - (first.mountedAt[0] ?? 0)) / 1000 : -1;
        expect(after, "seconds from the worker's start to crashed").toBeGreaterThanOrEqual(9.5);
        expect(after).toBeLessThan(13);
        // The bridge frame is gone, which ends the worker.
        expect(first?.frames).toBe(0);
        await tab.getByRole("button", { name: "Retry" }).click();
        await expect(tab.getByText("about to loop")).toBeVisible({ timeout: 15_000 });
        const again = await read();
        expect(again?.mounts).toBe(2);
        expect(again?.frames).toBe(1);
        rows.push(`${browser.padEnd(9)} ${"view-loop".padEnd(27)} function crashed after ${after.toFixed(1)} s, Retry started it again (mounts=${again?.mounts})`);
      });
    });
  });
}
