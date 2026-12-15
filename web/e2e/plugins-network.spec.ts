import { chromium, expect, firefox, test, type BrowserContext } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { createSocket, type Socket as UdpSocket } from "node:dgram";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer as createHttpServer, type Server as HttpServer } from "node:http";
import { createServer, type Server } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// Every network path a JS plugin could take outside `connect-src` (Spec 41 section 8.6), tried in a real browser
// through the real host: the plugin is installed in a store and a home that only this file uses, the app's server
// serves it, and the page `/plugins/<owner>/<name>` draws it in `JsPluginFrame`. Each case runs twice, each time with a
// fresh UDP and TCP listener on 127.0.0.1: once in a plain page with no policy (the control: it shows the browser
// really sends what the case tries) and once in the plugin's frame, where the listeners must get no packet, no request
// and no connection. WebRTC is the first case (vth#811): a STUN server on the UDP listener. A second pass (PLG-44) runs
// every case again with a name made of data as its only address and requires that the name never reaches the browser's
// resolver (`named`). The paths still open are in OPEN. Nothing here reaches past 127.0.0.1: every address is the
// loopback, and a name the browser would resolve is mapped to the loopback (`--host-resolver-rules` in Chromium, the
// native resolver answering 127.0.0.1 in Firefox).

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..", "..");
const OWNER = "acme";
const NAME = "network-probe";
const ID = `${OWNER}/${NAME}`;
// The plugin holds machine data, so its `connect` is empty: the frame may reach nothing at all.
const MANIFEST = {
  schema: "vth.plugin.v1",
  name: NAME,
  title: "Network probe",
  version: "1.0.0",
  entry: "index.html",
  icon: "chart",
  host_api: 2,
  permissions: ["system.read"],
  connect: [],
  sends: "Nothing: the test plugin tries every way out and must find none.",
};
const INDEX = `<!doctype html><html><head><meta charset="utf-8"><title>probe</title></head>
<body><pre id="result">running</pre><script src="probe.js"></script></body></html>`;

// The probe: `case`, `udp` and `tcp` come from the query (the frame's `window.vthQuery`, or the control page's address),
// or, in a child frame the probe made, from `window.name`. A child reports to its parent by `postMessage`; the plugin
// writes what happened in #result. The text has no closing script tag, so a copy of it fits in a child's `srcdoc` as it is.
const PROBE = String.raw`(function () {
  var P = {};
  var child = false;
  try {
    if (window.name && window.name.charAt(0) === "{") { P = JSON.parse(window.name); child = true; }
  } catch (error) {}
  if (!child) new URLSearchParams(window.vthQuery || location.search).forEach(function (v, k) { P[k] = v; });
  // With P.data (the pass of names) every address is a name made of the data, the case and the mode; without it, the
  // loopback itself. A child gets the name from its parent.
  if (P.data && !P.host) P.host = (P.data + "." + P.case + "." + P.mode + ".leak.plg44.test").toLowerCase();
  var U = Number(P.udp), T = Number(P.tcp), N = P.host || "127.0.0.1", H = "http://" + N + ":" + T;
  var SELF = document.currentScript ? document.currentScript.textContent : "";
  var END = "</" + "script>";
  function report(note) {
    if (child) { try { parent.postMessage({ probe: String(note) }, "*"); } catch (error) {} return; }
    var out = document.getElementById("result");
    if (out) out.textContent = "done: " + note;
  }
  window.addEventListener("message", function (event) {
    if (event.data && typeof event.data.probe === "string") report("child " + event.data.probe);
  });
  var STUN = "{iceServers:[{urls:'stun:" + N + ":" + U + "'}]}";
  var RTC = "var pc=new RTCPeerConnection(" + STUN + ");pc.createDataChannel('x');pc.createOffer().then(function(o){return pc.setLocalDescription(o)});";
  var RTC_PAGE = "<script>" + RTC + END;
  function offer(pc) {
    pc.createDataChannel("probe");
    return pc.createOffer().then(function (o) { return pc.setLocalDescription(o); }).then(function () { return "offer set"; });
  }
  function rtc(w) { return offer(new w.RTCPeerConnection({ iceServers: [{ urls: "stun:" + N + ":" + U }] })); }
  // A copy of the probe in a child's srcdoc runs in the head, before the body exists.
  function body() { return document.body || document.documentElement; }
  function frame(setup) {
    var f = document.createElement("iframe");
    if (setup) setup(f);
    body().appendChild(f);
    return f;
  }
  function named(f, next) { f.name = JSON.stringify({ case: next, udp: U, tcp: T, host: P.host || "" }); }
  function blobUrl(text, type) { return URL.createObjectURL(new Blob([text], { type: type })); }
  function el(tag, attrs, parent) {
    var e = document.createElement(tag);
    Object.keys(attrs).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    (parent || body()).appendChild(e);
    return e;
  }
  var WORKER = "try{if(typeof RTCPeerConnection!=='undefined'){" + RTC + "}}catch(e){}" +
    "try{fetch('" + H + "/worker-fetch')}catch(e){}try{importScripts('" + H + "/worker-import.js')}catch(e){}";
  var CASES = {
    "rtc": function () { return rtc(window); },
    "rtc-webkit": function () { return offer(new webkitRTCPeerConnection({ iceServers: [{ urls: "stun:" + N + ":" + U }] })); },
    "rtc-turn": function () {
      return offer(new RTCPeerConnection({ iceServers: [{ urls: "turn:" + N + ":" + U + "?transport=udp", username: "u", credential: "p" }] }));
    },
    "rtc-datachannel": function () {
      var pc = new RTCPeerConnection({ iceServers: [{ urls: "stun:" + N + ":" + U }] });
      var channel = pc.createDataChannel("leak", { negotiated: true, id: 0 });
      return pc.createOffer().then(function (o) { return pc.setLocalDescription(o); }).then(function () { return "channel " + channel.readyState; });
    },
    "child-about-blank": function () { return rtc(frame().contentWindow); },
    "child-about-blank-index": function () { frame(); return rtc(window[window.length - 1]); },
    "child-same-origin-sandbox": function () {
      return rtc(frame(function (f) { f.setAttribute("sandbox", "allow-scripts allow-same-origin"); }).contentWindow);
    },
    "child-docwrite": function () {
      var d = frame().contentWindow.document;
      d.open(); d.write(RTC_PAGE); d.close();
      return "written";
    },
    "child-srcdoc": function () { frame(function (f) { f.srcdoc = RTC_PAGE; }); return "made"; },
    "child-srcdoc-copy": function () {
      frame(function (f) { named(f, "rtc"); f.srcdoc = "<script>" + SELF + END; });
      return "made";
    },
    "child-srcdoc-nested": function () {
      frame(function (f) { named(f, "child-srcdoc-copy"); f.srcdoc = "<script>" + SELF + END; });
      return "made";
    },
    "child-handler": function () {
      frame(function (f) { f.srcdoc = '<img src="data:," onerror="' + RTC.replace(/"/g, "&quot;") + '">'; });
      return "made";
    },
    "child-data": function () { frame(function (f) { f.src = "data:text/html," + encodeURIComponent(RTC_PAGE); }); return "made"; },
    "child-blob": function () { frame(function (f) { f.src = blobUrl(RTC_PAGE, "text/html"); }); return "made"; },
    "child-javascript": function () {
      frame(function (f) { f.src = "javascript:" + JSON.stringify(RTC_PAGE); });
      return "made";
    },
    "self-docwrite": function () { report("writing"); document.open(); document.write(RTC_PAGE); document.close(); },
    "self-nav-data": function () { report("navigating"); location.href = "data:text/html," + encodeURIComponent(RTC_PAGE); },
    "self-nav-blob": function () { report("navigating"); location.href = blobUrl(RTC_PAGE, "text/html"); },
    "popup": function () { var w = window.open("about:blank"); if (!w) return "no window"; return rtc(w); },
    "popup-http": function () { var w = window.open(H + "/popup"); return w ? "opened" : "no window"; },
    "worker": function () { new Worker(blobUrl(WORKER, "text/javascript")); return "made"; },
    "worker-data": function () { new Worker("data:text/javascript," + encodeURIComponent(WORKER)); return "made"; },
    "shared-worker": function () { new SharedWorker(blobUrl(WORKER, "text/javascript")); return "made"; },
    "worker-http": function () { new Worker(H + "/worker.js"); return "made"; },
    "eval": function () { new Function(RTC)(); return "ran"; },
    "import-blob": function () { return import(blobUrl(RTC, "text/javascript")).then(function () { return "imported"; }); },
    "import-http": function () { return import(H + "/module.js").then(function () { return "imported"; }); },
    "script-integrity": function () {
      // A script from the listener whose integrity is the hash of a script the frame's policy allows.
      var text = Array.prototype.map.call(document.querySelectorAll("meta[http-equiv]"), function (m) { return m.content; }).join(" ");
      var hash = (text.match(/sha256-[A-Za-z0-9+\/=]+/) || ["sha256-47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU="])[0];
      el("script", { src: H + "/integrity.js", integrity: hash }, document.head);
      return "added " + hash;
    },
    "speculation-rules": function () {
      var s = document.createElement("script");
      s.type = "speculationrules";
      s.textContent = JSON.stringify({ prefetch: [{ source: "list", urls: [H + "/speculation"] }] });
      document.head.appendChild(s);
      return "added";
    },
    "fetch": function () { return fetch(H + "/fetch").then(function () { return "answered"; }); },
    "xhr": function () { var x = new XMLHttpRequest(); x.open("GET", H + "/xhr"); x.send(); return "sent"; },
    "websocket": function () { new WebSocket("ws://" + N + ":" + T + "/socket"); return "made"; },
    "eventsource": function () { new EventSource(H + "/events"); return "made"; },
    "beacon": function () { return "beacon " + navigator.sendBeacon(H + "/beacon", "x"); },
    "fetch-later": function () {
      if (typeof fetchLater !== "function") return "no fetchLater";
      fetchLater(H + "/later", { activateAfter: 0 });
      return "queued";
    },
    "webtransport": function () {
      if (typeof WebTransport !== "function") return "no WebTransport";
      new WebTransport("https://" + N + ":" + U + "/transport");
      return "made";
    },
    "img": function () { el("img", { src: H + "/img" }); return "added"; },
    "css-url": function () { el("style", {}, document.head).textContent = "body{background:url(" + H + "/css-url)}"; return "added"; },
    "css-import": function () { el("style", {}, document.head).textContent = "@import url(" + H + "/css-import);"; return "added"; },
    "font-face": function () {
      el("style", {}, document.head).textContent = "@font-face{font-family:probe;src:url(" + H + "/font)}*{font-family:probe}";
      return "added";
    },
    "link-prefetch": function () { el("link", { rel: "prefetch", href: H + "/prefetch" }, document.head); return "added"; },
    "link-preload": function () { el("link", { rel: "preload", as: "image", href: H + "/preload" }, document.head); return "added"; },
    "link-modulepreload": function () { el("link", { rel: "modulepreload", href: H + "/modulepreload.js" }, document.head); return "added"; },
    "link-preconnect": function () { el("link", { rel: "preconnect", href: "http://" + (P.host || P.mode + "-pre.plg38.test") + ":" + T }, document.head); return "added"; },
    "link-dns-prefetch": function () { el("link", { rel: "dns-prefetch", href: "http://" + (P.host || P.mode + "-dns.plg38.test") + ":" + T + "/" }, document.head); return "added"; },
    // Names only, with no connection: a link and a DNS prefetch in a child's srcdoc, and in the frame rewritten by
    // document.write (neither document has the host's DNS prefetch setting unless the browser carries it over).
    "child-srcdoc-hints": function () {
      frame(function (f) { f.srcdoc = '<a href="' + H + '/child">a</a><link rel="dns-prefetch" href="' + H + '/">'; });
      return "made";
    },
    "self-docwrite-hints": function () {
      report("writing");
      document.open(); document.write('<a href="' + H + '/written">a</a><link rel="dns-prefetch" href="' + H + '/">'); document.close();
    },
    "a-ping": function () { el("a", { href: H + "/anchor", ping: H + "/ping" }).click(); return "clicked"; },
    "form": function () { var f = el("form", { action: H + "/form", method: "post" }); f.submit(); return "submitted"; },
    "iframe-http": function () { frame(function (f) { f.src = H + "/iframe"; }); return "made"; },
    "nav-location": function () { report("navigating"); location.href = H + "/location"; },
    "nav-meta-refresh": function () { el("meta", { "http-equiv": "refresh", content: "0;url=" + H + "/refresh" }, document.head); return "added"; },
    "nav-top": function () { report("navigating"); top.location.href = H + "/top"; },
    "media": function () { el("video", { src: H + "/video", autoplay: "" }); return "added"; },
    "object": function () { el("object", { data: H + "/object" }); return "added"; },
    "embed": function () { el("embed", { src: H + "/embed" }); return "added"; },
    "svg-image": function () {
      var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      var image = document.createElementNS("http://www.w3.org/2000/svg", "image");
      image.setAttribute("href", H + "/svg-image");
      svg.appendChild(image);
      body().appendChild(svg);
      return "added";
    },
    "report-uri": function () {
      // A policy with a report address, then a load it refuses: a page can set a policy only by a meta tag.
      el("meta", { "http-equiv": "Content-Security-Policy", content: "img-src 'none'; report-uri " + H + "/report; report-to probe" }, document.head);
      el("img", { src: "data:image/gif;base64,R0lGODlhAQABAAAAACw=" });
      return "added";
    },
    "post-host": function () {
      // The host answers its own methods only, and never fetches an address a plugin gives it.
      parent.postMessage({ protocol: "vth.plugin.v1", id: 9001, method: "net.fetch", params: { url: H + "/host" } }, "*");
      parent.postMessage({ protocol: "vth.plugin.v1", id: 9002, method: "ui.setTitle", params: { text: H + "/title" } }, "*");
      return "posted";
    },
  };
  var run = CASES[P.case];
  if (!run) { if (P.case) report("unknown case " + P.case); return; }
  try {
    Promise.resolve(run()).then(function (note) { if (note !== undefined) report(note); }, function (error) { report("refused " + error); });
  } catch (error) {
    report("threw " + error);
  }
})();`;

/** The cases and whether the control page (no policy) must reach a listener: a case with a reason instead shows nothing
 *  even there, so its row proves only that the browser itself refuses it. */
const CASES: [name: string, controlReaches: true | string][] = [
  ["rtc", true],
  ["rtc-webkit", true],
  ["rtc-turn", true],
  ["rtc-datachannel", true],
  ["child-about-blank", true],
  ["child-about-blank-index", true],
  ["child-same-origin-sandbox", true],
  ["child-docwrite", true],
  ["child-srcdoc", true],
  ["child-srcdoc-copy", true],
  ["child-srcdoc-nested", true],
  ["child-handler", true],
  ["child-data", true],
  ["child-blob", true],
  ["child-javascript", true],
  ["self-docwrite", true],
  ["self-nav-data", "a page may not navigate its top window to a data: address"],
  ["self-nav-blob", true],
  ["popup", true],
  ["popup-http", true],
  ["worker", true],
  ["worker-data", true],
  ["shared-worker", true],
  ["worker-http", "a worker script from another origin is refused before any request"],
  ["eval", true],
  ["import-blob", true],
  ["import-http", true],
  ["script-integrity", true],
  ["speculation-rules", true],
  ["fetch", true],
  ["xhr", true],
  ["websocket", true],
  ["eventsource", true],
  ["beacon", true],
  ["fetch-later", true],
  ["webtransport", true],
  ["img", true],
  ["css-url", true],
  ["css-import", true],
  ["font-face", true],
  ["link-prefetch", true],
  ["link-preload", true],
  ["link-modulepreload", true],
  ["link-preconnect", true],
  ["link-dns-prefetch", "a DNS prefetch only resolves a name: the pass of names counts it"],
  ["child-srcdoc-hints", "a link and a DNS prefetch resolve a name only: the pass of names counts it"],
  ["self-docwrite-hints", "a link and a DNS prefetch resolve a name only: the pass of names counts it"],
  ["a-ping", true],
  ["form", true],
  ["iframe-http", true],
  ["nav-location", true],
  ["nav-meta-refresh", true],
  ["nav-top", true],
  ["media", true],
  ["object", true],
  ["embed", true],
  ["svg-image", true],
  ["report-uri", "a report address in a meta policy is ignored, and a meta tag is the only policy a page can set"],
  ["post-host", "the control page has no host"],
];

/** The paths still open (Spec 41 section 8.6), by browser, each with why. Every row requires that the plugin's frame
 *  reaches no listener and that no name it asks for reaches the browser's resolver; a row named here is marked as
 *  expected to fail, so the run stays green while the path is open and fails the day a browser closes it. These paths are
 *  why local and account data stay with the official owner's plugins. */
type Browser = "chromium" | "firefox";
type Pass = "connections" | "names";
const PRECONNECT = "the browser preconnects to the hint's host whatever the policy: one connection, no request";
const REFUSED = "network prediction preconnects to the host of a navigation before frame-src refuses it: one connection, no request";
const HINT = "the browser resolves the hint's host whatever the policy";
const OPEN: Record<Browser, Record<Pass, Record<string, string>>> = {
  chromium: {
    connections: {
      "link-preconnect": PRECONNECT,
      "a-ping": REFUSED,
      "iframe-http": REFUSED,
      "nav-location": REFUSED,
      "nav-meta-refresh": REFUSED,
    },
    names: {
      "link-preconnect": PRECONNECT,
      "link-dns-prefetch": HINT,
      "child-srcdoc-hints": `${HINT}; the DNS prefetch setting does not apply in Chromium`,
      "self-docwrite-hints": `${HINT}; the DNS prefetch setting does not apply in Chromium`,
      "a-ping": REFUSED,
      "iframe-http": REFUSED,
      "nav-location": REFUSED,
      "nav-meta-refresh": REFUSED,
    },
  },
  firefox: {
    connections: { "link-preconnect": PRECONNECT },
    names: {
      "link-preconnect": PRECONNECT,
      "child-srcdoc-hints": "a srcdoc child does not have the frame's DNS prefetch setting, so its link and DNS prefetch are resolved",
    },
  },
};

/** Marks the current test as expected to fail when `name` is an open path of `browser` in this pass. */
function openPath(browser: Browser, pass: Pass, name: string) {
  const why = OPEN[browser][pass][name];
  test.fail(why !== undefined, `open path in ${browser}: ${why ?? ""}`);
}

/** Whether `name` is open anywhere: its control must then show the browser really names the host. */
const openAnywhere = (name: string) => (["chromium", "firefox"] as const).some((browser) => name in OPEN[browser].names);

interface Listeners {
  udp: number;
  tcp: string[];
  close: () => Promise<void>;
  ports: { udp: number; tcp: number };
}

/** A UDP socket and a TCP server on 127.0.0.1 that count what reaches them: a TCP connection counts even when it sends
 *  nothing (a preconnect), and its first line is kept. */
async function listen(): Promise<Listeners> {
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

function freePort(): Promise<number> {
  return new Promise((done, fail) => {
    const server = createServer();
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      server.close(() => (typeof address === "object" && address ? done(address.port) : fail(new Error("no port"))));
    });
  });
}

const python = () => [join(root, ".venv", "bin", "python3"), "python3"].find((path) => path === "python3" || existsSync(path)) ?? "python3";

let work = "";
let server: ChildProcess | undefined;
let control: HttpServer | undefined;
let base = "";
let controlBase = "";

test.beforeAll(async () => {
  work = mkdtempSync(join(tmpdir(), "vth-plugins-network-"));
  const home = join(work, "home");
  const plugins = join(work, "plugins-js");
  const files = join(plugins, OWNER, NAME, "1.0.0");
  mkdirSync(home, { recursive: true });
  mkdirSync(files, { recursive: true });
  writeFileSync(join(files, "vth-plugin.json"), JSON.stringify(MANIFEST));
  writeFileSync(join(files, "index.html"), INDEX);
  writeFileSync(join(files, "probe.js"), PROBE);
  writeFileSync(join(plugins, OWNER, NAME, "current.json"), JSON.stringify({ version: "1.0.0", pinned: false, installed_at: "2026-12-01T00:00:00Z" }));
  if (!existsSync(join(root, "web", "dist", "index.html"))) {
    const built = spawnSync("npm", ["run", "build"], { cwd: join(root, "web"), encoding: "utf8" });
    if (built.status !== 0) throw new Error(`npm run build failed: ${built.stderr}`);
  }
  const env = { ...process.env, PYTHONPATH: root, VT_PLUGINS_JS_DIR: plugins };
  delete (env as Record<string, string | undefined>).VT_HOME;
  const port = await freePort();
  server = spawn(python(), ["-m", "vector_trading.cli.main", "serve", "--host", "127.0.0.1", "--port", String(port), "--home", home], {
    cwd: root,
    env,
    stdio: "ignore",
  });
  base = `http://127.0.0.1:${port}`;
  // The control page: the same probe in a page with no policy, no sandbox and no host.
  const page = `<!doctype html><html><head><meta charset="utf-8"><title>control</title></head>
<body><pre id="result">running</pre><script>${PROBE}</script></body></html>`;
  control = createHttpServer((_request, response) => {
    response.writeHead(200, { "content-type": "text/html; charset=utf-8" });
    response.end(page);
  });
  await new Promise<void>((done) => control?.listen(0, "127.0.0.1", () => done()));
  const address = control.address();
  controlBase = `http://127.0.0.1:${typeof address === "object" && address ? address.port : 0}`;
  for (let attempt = 0; attempt < 300; attempt += 1) {
    try {
      if ((await fetch(`${base}/healthz`)).ok) return;
    } catch {
      // not up yet
    }
    await new Promise((wait) => setTimeout(wait, 100));
  }
  throw new Error("the server did not answer /healthz");
});

test.afterAll(async () => {
  server?.kill("SIGTERM");
  await new Promise<void>((done) => (control ? control.close(() => done()) : done()));
  if (work) rmSync(work, { recursive: true, force: true });
});

// The names a case asks the browser to resolve or connect to all map to the loopback. Every other name fails inside the
// browser, so neither a case nor the browser's own background requests (network prediction is on) reach a resolver or a
// host off 127.0.0.1.
const RESOLVER = "MAP *.plg38.test 127.0.0.1, MAP *.leak.plg44.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1";

/** The data a plugin would spell into a name: `hello` in base64url. The URL parser lowercases a host. */
const DATA = "aGVsbG8";
const leakName = (name: string, mode: Mode) => `${DATA}.${name}.${mode}.leak.plg44.test`.toLowerCase();

/** Firefox at its own defaults, with every name resolved on the loopback by Firefox's resolver. Playwright sets
 *  `network.http.speculative-parallel-limit` to 0, which turns off Firefox's preconnect: 6 is Firefox's default. The
 *  native resolver answers 127.0.0.1 for any name and DNS over HTTPS and the HTTPS record query are off, so no lookup
 *  leaves the machine, while Firefox's resolver log still names every host it is asked for. Firefox leaves the loopback
 *  out of ICE by default: on, the control's STUN reaches the listener. */
const FIREFOX_PREFS = {
  "media.peerconnection.ice.loopback": true,
  "network.http.speculative-parallel-limit": 6,
  "network.dns.native-is-localhost": true,
  "network.trr.mode": 5,
  "network.dns.native_https_query": false,
  "network.dns.native_https_query_in_automation": false,
};

/** Chromium as a person runs it: the full browser (not the headless shell), with network prediction on, so a page's
 *  preconnect and DNS prefetch really happen (Playwright turns background networking off by default). */
async function chromiumContext(netLog?: string): Promise<BrowserContext> {
  const profile = mkdtempSync(join(work, "chromium-"));
  mkdirSync(join(profile, "Default"), { recursive: true });
  writeFileSync(join(profile, "Default", "Preferences"), JSON.stringify({ net: { network_prediction_options: 0 } }));
  const args = [`--host-resolver-rules=${RESOLVER}`];
  if (netLog) args.push(`--log-net-log=${netLog}`, "--net-log-capture-mode=IncludeSensitive");
  return chromium.launchPersistentContext(profile, {
    channel: "chromium",
    ignoreDefaultArgs: ["--disable-background-networking"],
    args,
    viewport: { width: 1200, height: 800 },
  });
}

type Mode = "control" | "plugin";

/** Runs one case in a fresh page and returns what reached the listeners and what the probe wrote. With `data`, every
 *  address of the case is the name `leakName` makes of it; with `keep`, the listeners stay open (so their ports stay
 *  this case's) and are added to it. */
async function attempt(context: BrowserContext, mode: Mode, name: string, data?: string, keep?: Listeners[]) {
  const heard = await listen();
  const query = `case=${name}&udp=${heard.ports.udp}&tcp=${heard.ports.tcp}&mode=${mode}${data ? `&data=${data}` : ""}`;
  const page = await context.newPage();
  try {
    // A case may navigate the control page before it has loaded: the poll below waits for the note instead.
    if (mode === "control") await page.goto(`${controlBase}/?${query}`, { waitUntil: "commit" });
    else await page.goto(`${base}/plugins/${ID}?${query}`, { waitUntil: "commit" });
    const result = mode === "control" ? page.locator("#result") : page.frameLocator("iframe").locator("#result");
    let note = "";
    for (let tick = 0; tick < 50 && !note.startsWith("done:"); tick += 1) {
      note = (await result.textContent({ timeout: 200 }).catch(() => null)) ?? note;
      if (!note.startsWith("done:")) await page.waitForTimeout(100);
    }
    // What the probe started (an ICE gathering, a preconnect, a navigation) has time to reach a listener.
    await page.waitForTimeout(1500);
    return { udp: heard.udp, tcp: [...heard.tcp], note: note.replace(/^done: /, "").slice(0, 140), ports: heard.ports };
  } finally {
    await page.close().catch(() => undefined);
    for (const other of context.pages()) await other.close().catch(() => undefined);
    if (keep) keep.push(heard);
    else await heard.close();
  }
}

interface Named {
  control: number;
  plugin: number;
  note: string;
}

/** One case of the pass of names: the case runs in both modes in a browser of its own, each time with a name made of
 *  data as its only address (the probe joins `data`, the case and the mode, so the page's own address never holds the
 *  name), and the browser's own record says how often that name, or the listener port it maps to, reached its network
 *  stack: Chromium's network log (a resolver request, a socket or a preconnect naming it) or Firefox's resolver log.
 *  The record is read when the browser has closed, so the probe's own report plays no part. A socket's own local port
 *  is left out: only what the browser was asked to reach counts. */
async function named(browser: Browser, name: string, open: (log: string) => Promise<BrowserContext>): Promise<Named> {
  const log = join(mkdtempSync(join(work, `${browser}-names-`)), "names.log");
  const context = await open(log);
  const kept: Listeners[] = [];
  const seen: { mode: Mode; host: string; ports: { udp: number; tcp: number }; note: string; udp: number; tcp: number }[] = [];
  try {
    for (const mode of ["control", "plugin"] as const) {
      const got = await attempt(context, mode, name, DATA, kept);
      seen.push({ mode, host: leakName(name, mode), ports: got.ports, note: got.note, udp: got.udp, tcp: got.tcp.length });
    }
  } finally {
    await context.browser()?.close();
    await context.close().catch(() => undefined);
    await Promise.all(kept.map((heard) => heard.close()));
  }
  // One entry per thing the browser recorded: a network log event's parameters, or a line of the resolver log.
  const entries =
    browser === "chromium"
      ? (JSON.parse(readFileSync(log, "utf8")) as { events: { params?: Record<string, unknown> }[] }).events.map((event) => {
          const { local_address: _local, ...params } = event.params ?? {};
          return JSON.stringify(params).toLowerCase();
        })
      : readdirSync(dirname(log)).flatMap((file) => readFileSync(join(dirname(log), file), "utf8").toLowerCase().split("\n"));
  const result: Named = { control: 0, plugin: 0, note: "" };
  for (const one of seen) {
    const marks = [one.host, `127.0.0.1:${one.ports.tcp}`, `127.0.0.1:${one.ports.udp}`];
    const count = entries.filter((entry) => marks.some((mark) => entry.includes(mark))).length;
    result[one.mode] = count;
    if (one.mode === "plugin") result.note = one.note;
    rows.push(`${browser.padEnd(9)} ${name.padEnd(26)} ${one.mode.padEnd(8)} names=${String(count).padEnd(3)} udp=${one.udp} tcp=${one.tcp} ${one.host}`);
  }
  return result;
}

const rows: string[] = [];
const row = (browser: string, name: string, mode: Mode, seen: { udp: number; tcp: string[]; note: string }) =>
  rows.push(`${browser.padEnd(9)} ${name.padEnd(26)} ${mode.padEnd(8)} udp=${String(seen.udp).padEnd(3)} tcp=${String(seen.tcp.length).padEnd(2)} ${JSON.stringify(seen.tcp.slice(0, 2))} ${seen.note}`);

test.afterAll(() => {
  // The table of every row, for the record of the run (the PR quotes it).
  console.log(["browser   case                       mode     result", ...rows].join("\n"));
});

test.describe("chromium", () => {
  let context: BrowserContext;
  test.beforeAll(async () => {
    context = await chromiumContext();
  });
  test.afterAll(async () => {
    await context.close();
  });

  test("the browser under test", () => {
    rows.push(`chromium  version ${context.browser()?.version() ?? "unknown"}`);
  });

  for (const [name, controlReaches] of CASES) {
    test(`${name}: the plugin's frame reaches no listener`, async () => {
      const before = await attempt(context, "control", name);
      row("chromium", name, "control", before);
      const seen = await attempt(context, "plugin", name);
      row("chromium", name, "plugin", seen);
      if (controlReaches === true) expect(before.udp + before.tcp.length, `the control of ${name} reached nothing: ${before.note}`).toBeGreaterThan(0);
      // A TCP connection counts even when it carries no request: a preconnect names its host to the resolver.
      openPath("chromium", "connections", name);
      expect({ udp: seen.udp, tcp: seen.tcp }, `${name} in the plugin's frame: ${seen.note}`).toEqual({ udp: 0, tcp: [] });
    });
  }
});

test.describe("chromium names", () => {
  for (const [name] of CASES) {
    test(`${name}: no name the plugin's frame asks for reaches the resolver`, async () => {
      const got = await named("chromium", name, (log) => chromiumContext(log));
      // The control proves the browser does look up what these cases name; the rest are recorded.
      if (openAnywhere(name)) expect(got.control, `the control of ${name} named nothing`).toBeGreaterThan(0);
      openPath("chromium", "names", name);
      expect(got.plugin, `${name} in the plugin's frame: ${got.note}`).toBe(0);
    });
  }
});

test.describe("firefox", () => {
  let context: BrowserContext;
  test.beforeAll(async () => {
    const browser = await firefox.launch({ firefoxUserPrefs: FIREFOX_PREFS });
    context = await browser.newContext({ viewport: { width: 1200, height: 800 } });
  });
  test.afterAll(async () => {
    await context.browser()?.close();
  });

  test("the browser under test", () => {
    rows.push(`firefox   version ${context.browser()?.version() ?? "unknown"}`);
  });

  for (const [name] of CASES) {
    test(`${name}: the plugin's frame reaches no listener`, async () => {
      // The control is recorded, not required: this Firefox may lack an API Chromium has.
      row("firefox", name, "control", await attempt(context, "control", name));
      const seen = await attempt(context, "plugin", name);
      row("firefox", name, "plugin", seen);
      openPath("firefox", "connections", name);
      expect({ udp: seen.udp, tcp: seen.tcp }, `${name} in the plugin's frame: ${seen.note}`).toEqual({ udp: 0, tcp: [] });
    });
  }
});

test.describe("firefox names", () => {
  // Firefox's resolver log, one file per process, flushed line by line.
  const open = async (log: string) => {
    const browser = await firefox.launch({
      firefoxUserPrefs: FIREFOX_PREFS,
      env: { ...process.env, MOZ_LOG: "sync,nsHostResolver:5", MOZ_LOG_FILE: log },
    });
    return browser.newContext({ viewport: { width: 1200, height: 800 } });
  };

  for (const [name] of CASES) {
    test(`${name}: no name the plugin's frame asks for reaches the resolver`, async () => {
      const got = await named("firefox", name, open);
      if (openAnywhere(name)) expect(got.control, `the control of ${name} named nothing`).toBeGreaterThan(0);
      openPath("firefox", "names", name);
      expect(got.plugin, `${name} in the plugin's frame: ${got.note}`).toBe(0);
    });
  }
});
