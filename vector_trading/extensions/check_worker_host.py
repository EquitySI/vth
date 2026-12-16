"""The worker mock host of the community checker (``check_worker.py``, Spec 41 section 8.8).

``HOST_SOURCE`` is a Node.js module. ``check_worker`` writes it to a scratch folder and runs it on
one version of a worker plugin:

    node host.mjs --entry <version>/<entry> --manifest <version>/vth-plugin.json --owner <owner>

It runs the entry in a ``worker_threads`` worker (no jsdom, no document), as one classic script
(``vm.runInThisContext``: an ``import`` or ``export`` statement does not parse, a dynamic
``import()`` fails), with a ``vth`` object of host API 4 over the worker's port, and answers every
call from fixtures. Before the plugin runs, the worker loses the names a browser worker does not
have (``process``, ``Buffer``, ``global``) and every network name (``fetch``, ``XMLHttpRequest``,
``WebSocket``, ``EventSource``, ``WebTransport``, ``importScripts``, ``Worker``, ``SharedWorker``)
becomes a stub that records the call and connects nowhere: nothing reaches a network.

It asserts: the script starts and calls ``vth.view.render`` within 2 seconds; it calls only the
methods its permissions open, with a valid ``ui.setStatus`` state and at most 10 views a second;
when a view holds a control (``Button``, ``Select``, ``Toggle``), the host sends one ``view.event``
for the first one and the plugin answers it with a new view within 2 seconds; no uncaught error;
and at the end it still answers the host's ping (a blocked loop does not).
Output, one JSON object a line: ``{"kind": "render", "tree": ...}`` for every view (the checker
validates it against ``vth.view.v1`` in Python) and ``{"kind": "finding", "message": ...}``. Exit 0,
or 2 on a usage error.
"""

from __future__ import annotations

from typing import Final

__all__ = ["HOST_SOURCE"]

HOST_SOURCE: Final = r"""
import fs from "node:fs";
import path from "node:path";
import { Worker } from "node:worker_threads";

const PROTOCOL = "vth.plugin.v1";
const START_MS = 2000;
const EVENT_MS = 2000;
const SETTLE_MS = 300;
const PING_MS = 1000;
const VIEWS_PER_SECOND = 10;
const NEEDS = {
  market: "market.read",
  system: "system.read",
  usage: "usage.read",
  broker: "broker.read",
};
const STATES = new Set(["running", "disconnected"]);
const CONTROLS = new Set(["Button", "Select", "Toggle"]);
const ALWAYS_BLOCKED = new Set(["importScripts", "Worker", "SharedWorker"]);
const SYMBOLS = ["AAA", "BBB"];
const AT = "2026-01-02T00:00:00Z";

const BOOT = `
const { parentPort, workerData } = require("node:worker_threads");
const vm = require("node:vm");
const post = (m) => parentPort.postMessage(m);
const HIDDEN = ["process", "Buffer", "global", "require", "module", "exports", "__filename",
  "__dirname"];
for (const name of HIDDEN) delete globalThis[name];
const blocked = (name) => function () {
  post({ blocked: name });
  if (name === "fetch") return Promise.reject(new TypeError("Failed to fetch"));
  throw new TypeError(name + " is not available to a worker plugin here");
};
const NETWORK = ["fetch", "XMLHttpRequest", "WebSocket", "EventSource", "WebTransport",
  "importScripts", "Worker", "SharedWorker"];
for (const name of NETWORK) globalThis[name] = blocked(name);
globalThis.self = globalThis;
const P = "vth.plugin.v1";
let n = 0;
const pending = new Map();
const subs = new Map();
const themes = [];
const retries = [];
const events = [];
parentPort.on("message", (m) => {
  if (m.vth === "ping") post({ vth: "pong", n: m.n });
  else if (typeof m.id === "number") {
    const p = pending.get(m.id);
    pending.delete(m.id);
    if (!p) return;
    if (m.error) {
      const err = new Error(m.error.message);
      err.code = m.error.code;
      p.reject(err);
    } else p.resolve(m.result);
  } else if (m.event === "view.event") events.forEach((cb) => cb(m.data));
  else if (m.event === "theme") themes.forEach((cb) => cb(m.data));
  else if (m.event === "retry") retries.forEach((cb) => cb());
  else if (subs.has(m.subscription)) subs.get(m.subscription)(m.data);
});
function send(method, params) {
  return new Promise((resolve, reject) => {
    const id = ++n;
    pending.set(id, { resolve, reject });
    post(params === undefined ? { protocol: P, id, method } : { protocol: P, id, method, params });
  });
}
const watch = (method, q, cb) => send(method, q).then((id) => {
  if (typeof cb === "function") subs.set(id, cb);
  return id;
});
const stop = (method, id) => {
  subs.delete(id);
  return send(method, { subscription: id });
};
globalThis.vth = {
  hello: () => send("hello"),
  market: {
    datasets: () => send("market.datasets"),
    history: (q) => send("market.history", q),
    subscribe: (q, cb) => watch("market.subscribe", q, cb),
    unsubscribe: (id) => stop("market.unsubscribe", id),
  },
  system: {
    sample: (q) => send("system.sample", q),
    subscribe: (q, cb) => watch("system.subscribe", q, cb),
    unsubscribe: (id) => stop("system.unsubscribe", id),
  },
  usage: {
    summary: (q) => send("usage.summary", q),
    subscribe: (q, cb) => watch("usage.subscribe", q, cb),
    unsubscribe: (id) => stop("usage.unsubscribe", id),
  },
  broker: {
    accounts: () => send("broker.accounts"),
    snapshot: (q) => send("broker.snapshot", q),
    quote: (q) => send("broker.quote", q),
    subscribe: (q, cb) => watch("broker.subscribe", q, cb),
    unsubscribe: (id) => stop("broker.unsubscribe", id),
  },
  ui: {
    setTitle: (text) => send("ui.setTitle", { text }),
    setStatus: (s) => send("ui.setStatus", s),
    setQuery: (params) => send("ui.setQuery", { params }),
    getQuery: () => send("ui.getQuery"),
    onTheme: (cb) => { themes.push(cb); },
    onRetry: (cb) => { retries.push(cb); },
  },
  view: {
    render: (tree) => send("view.render", { tree }),
    onEvent: (cb) => { events.push(cb); },
  },
};
vm.runInThisContext(workerData.text, { filename: workerData.filename });
`;

function args(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i += 2) {
    const [key, value] = [argv[i], argv[i + 1]];
    if (!["--entry", "--manifest", "--owner"].includes(key) || value === undefined) return null;
    out[key.slice(2)] = value;
  }
  return out.entry && out.manifest && out.owner !== undefined ? out : null;
}

const emit = (line) => process.stdout.write(JSON.stringify(line) + "\n");

function history(symbols, limit) {
  const out = { datetime: [], symbol: [], open: [], high: [], low: [], close: [], volume: [] };
  const wanted = Array.isArray(symbols) && symbols.length > 0 ? symbols : SYMBOLS;
  for (const symbol of wanted.filter((s) => SYMBOLS.includes(s))) {
    for (let day = 0; day < Math.min(limit ?? 30, 30); day += 1) {
      const close = 100 + day;
      out.datetime.push(new Date(Date.UTC(2026, 0, 2 + day)).toISOString().replace(".000Z", "Z"));
      out.symbol.push(symbol);
      out.open.push(close - 0.5);
      out.high.push(close + 1);
      out.low.push(close - 1);
      out.close.push(close);
      out.volume.push(1000 + day);
    }
  }
  return out;
}

const SAMPLE = {
  at: AT,
  cpu: { percent: 12.5, cores: [10, 15] },
  memory: { used: 4e9, total: 16e9, percent: 25, swap_used: 0, swap_total: 2e9 },
  disk: [{ mount: "/", fs: "ext4", used: 1e11, total: 5e11 }],
  network: { rx_bytes_per_s: 1200, tx_bytes_per_s: 800 },
  process: { pid: 4242, cpu_percent: 1.5, rss: 2e8, threads: 12, uptime_s: 3600 },
};
const USAGE = {
  rows: [{
    key: "2026-01-02", turns: 3, input_tokens: 1200, output_tokens: 300, cache_tokens: 0,
    cost_usd: 0.02, cost_known: true,
  }],
  revision: "r1",
};

/** The first control of a tree that is not disabled, and the value a person's click sends. */
function firstControl(node, depth = 0) {
  if (node === null || typeof node !== "object" || depth > 64) return null;
  const props = node.props && typeof node.props === "object" ? node.props : {};
  if (CONTROLS.has(node.t) && typeof node.key === "string" && props.disabled !== true) {
    if (node.t === "Button") return { key: node.key, value: true };
    if (node.t === "Toggle") return { key: node.key, value: props.value !== true };
    const options = Array.isArray(props.options) ? props.options.map((o) => o && o.value) : [];
    const other = options.find((v) => typeof v === "string" && v !== props.value);
    if (other !== undefined) return { key: node.key, value: other };
  }
  for (const child of Array.isArray(node.children) ? node.children : []) {
    const found = firstControl(child, depth + 1);
    if (found !== null) return found;
  }
  return null;
}

function main() {
  const options = args(process.argv.slice(2));
  if (options === null) {
    process.stderr.write("usage: host.mjs --entry <file> --manifest <file> --owner <owner>\n");
    return 2;
  }
  const manifest = JSON.parse(fs.readFileSync(options.manifest, "utf8"));
  const held = new Set(manifest.permissions ?? []);
  const connected = (manifest.connect ?? []).length > 0;
  const text = fs.readFileSync(options.entry, "utf8");
  const seen = new Set();
  const find = (message) => {
    if (!seen.has(message)) {
      seen.add(message);
      emit({ kind: "finding", message });
    }
  };
  let query = {};
  let renders = 0;
  const times = [];
  let subscription = 0;
  let event = null;
  let done = false;
  let closing = false;
  let worker = null;
  const timers = [];
  const later = (ms, fn) => timers.push(setTimeout(fn, ms));
  const end = () => {
    done = true;
    timers.forEach(clearTimeout);
    worker.terminate();
  };
  // Before it ends, the host pings the worker as the real host does every 5 s: a worker whose loop
  // is blocked does not answer, and the real host ends it after 10 s.
  const finish = () => {
    if (done || closing) return;
    closing = true;
    timers.forEach(clearTimeout);
    worker.postMessage({ vth: "ping", n: 1 });
    later(PING_MS, () => {
      find("does not answer the host's ping: its loop is blocked, and the host ends a worker "
        + "that does not answer for 10 s.");
      end();
    });
  };
  const reply = (id, result) => worker.postMessage({ protocol: PROTOCOL, id, result });
  const refuse = (id, code, message) =>
    worker.postMessage({ protocol: PROTOCOL, id, error: { code, message } });
  const notify = (name, data, subscription) =>
    worker.postMessage({ protocol: PROTOCOL, event: name, subscription, data });
  const push = (sub, data) => later(50, () => notify(sub.split("-")[0], data, sub));
  const subscribe = (id, kind, data) => {
    subscription += 1;
    const sub = `${kind}-${subscription}`;
    reply(id, sub);
    push(sub, data);
  };

  function render(id, params) {
    const now = Date.now();
    times.push(now);
    while (times.length > 0 && times[0] <= now - 1000) times.shift();
    if (times.length > VIEWS_PER_SECOND) {
      find(`calls vth.view.render more than ${VIEWS_PER_SECOND} times a second; the host `
        + "answers RATE_LIMITED.");
      return refuse(id, "RATE_LIMITED", "at most 10 views a second");
    }
    const tree = params && typeof params === "object" ? params.tree : undefined;
    emit({ kind: "render", tree: tree === undefined ? null : tree });
    renders += 1;
    reply(id, null);
    if (event === null) {
      const control = firstControl(tree);
      if (control !== null) {
        event = { renders: Infinity, answered: false };
        later(100, () => {
          event.renders = renders;
          notify("view.event", { key: control.key, value: control.value });
          later(EVENT_MS, () => {
            if (event.answered) return;
            const key = JSON.stringify(control.key);
            const value = JSON.stringify(control.value);
            find(`did not answer the view.event {key: ${key}, value: ${value}} with a new view `
              + `within ${EVENT_MS / 1000} s; answer it in vth.view.onEvent with vth.view.render.`);
            finish();
          });
        });
      }
    } else if (renders > event.renders && !event.answered) {
      event.answered = true;
      later(SETTLE_MS, finish);
    }
  }

  function answer(m) {
    const { id, method, params } = m;
    const space = String(method).split(".")[0];
    if (NEEDS[space] && !held.has(NEEDS[space])) {
      find(`calls ${method} without the permission ${NEEDS[space]}.`);
      return refuse(id, "PERMISSION", `${method} needs ${NEEDS[space]}`);
    }
    switch (method) {
      case "hello":
        return reply(id, {
          host_api: 4, theme: "light", owner: options.owner, name: manifest.name,
          version: manifest.version, runtime: "worker",
        });
      case "market.datasets":
        return reply(id, [
          { id: "fixture.daily", source: "fixture", market: "fixture", interval: "1d",
            symbols: SYMBOLS },
        ]);
      case "market.history":
        return reply(id, history(params && params.symbols, params && params.limit));
      case "market.subscribe":
        return subscribe(id, "bar", {
          datetime: AT, symbol: SYMBOLS[0], open: 100, high: 101, low: 99, close: 100.5,
          volume: 1000,
        });
      case "system.sample":
        return reply(id, SAMPLE);
      case "system.subscribe":
        return subscribe(id, "system", SAMPLE);
      case "usage.summary":
        return reply(id, USAGE);
      case "usage.subscribe":
        return subscribe(id, "usage", USAGE);
      case "market.unsubscribe":
      case "system.unsubscribe":
      case "usage.unsubscribe":
      case "broker.unsubscribe":
      case "ui.setQuery":
        if (method === "ui.setQuery") query = (params && params.params) || {};
        return reply(id, null);
      case "broker.accounts":
      case "broker.snapshot":
      case "broker.quote":
      case "broker.subscribe":
        return refuse(id, "UNAVAILABLE", "no account is connected in the mock host");
      case "ui.setTitle":
        if (typeof (params && params.text) !== "string" || params.text.length > 80) {
          find("calls vth.ui.setTitle without a text of at most 80 characters.");
          return refuse(id, "INVALID", "text is a string of at most 80 characters");
        }
        return reply(id, null);
      case "ui.setStatus":
        if (!params || !STATES.has(params.state)) {
          const state = JSON.stringify(params && params.state);
          find(`calls vth.ui.setStatus with state ${state}; state is "running" or "disconnected".`);
          return refuse(id, "INVALID", "state is running or disconnected");
        }
        return reply(id, null);
      case "ui.getQuery":
        return reply(id, query);
      case "view.render":
        return render(id, params);
      default:
        find(`calls ${JSON.stringify(method)}, which is not a method of host API 4.`);
        return refuse(id, "INVALID", "unknown method");
    }
  }

  worker = new Worker(BOOT, {
    eval: true,
    workerData: { text, filename: path.basename(options.entry) },
    resourceLimits: { maxOldGenerationSizeMb: 256 },
    env: {},
    stdout: true,
    stderr: true,
  });
  worker.stdout.resume();
  worker.stderr.resume();
  worker.on("message", (m) => {
    if (done || m === null || typeof m !== "object") return;
    if (m.vth === "pong") return end();
    if (typeof m.blocked === "string") {
      if (ALWAYS_BLOCKED.has(m.blocked) || !connected) {
        find(`calls ${m.blocked}, which a worker plugin may not use here.`);
      }
      return;
    }
    if (m.protocol === PROTOCOL && typeof m.id === "number") answer(m);
  });
  worker.on("error", (err) => {
    find(`stopped with an uncaught error: ${String((err && err.message) || err).slice(0, 200)}`);
    end();
  });
  worker.on("exit", () => {
    done = true;
    timers.forEach(clearTimeout);
  });
  later(START_MS, () => {
    if (renders === 0) {
      find(`draws no view within ${START_MS / 1000} s of starting; call vth.view.render(tree) `
        + "first, a loading view if the data is not there yet.");
      finish();
    } else if (event === null) {
      finish();
    }
  });
  return 0;
}

process.exitCode = main();
"""
