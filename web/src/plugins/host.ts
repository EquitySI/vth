import type { JsDataset, JsHistory, JsHistoryQuery } from "../api/plugins";
import { JsPluginError } from "../api/plugins";
import {
  BROKER_EVERY_MS,
  MAX_MESSAGE_BYTES,
  OFFICIAL_OWNER,
  PROTOCOL,
  QUERY_KEYS_MAX,
  QUERY_VALUE_MAX,
  RateLimit,
  SYSTEM_METRICS,
  SYSTEM_SAMPLE_EVERY_MS,
  USAGE_SUMMARY_EVERY_MS,
  VIEW_RENDER_PER_SECOND,
  WORKER_HOST_API,
  checkMarketWords,
  checkPluginEvent,
  checkRequest,
  checkViewEvent,
  grantsLocalData,
  idOf,
  sizeOf,
  viewControls,
  viewEventMessage,
  type ErrorCode,
  type LocalDataPermission,
  type Request,
  type Runtime,
} from "./protocol";
import { validateView, type ViewControl, type ViewIssue } from "./viewSchema";
import { gatewayBrokerReads, type BrokerReads } from "./shim/broker";
import { gatewayReads, project, type LocalReads } from "./shim/local";

/** The host of one plugin tab (Spec 41 sections 8.4, 8.6, 8.7 and 8.8): it answers the eight calls of host API 1, for a
 *  plugin that declares host API 2 and holds the permission the six calls of local data, for one that declares host
 *  API 3 and holds `broker.read` the five reads of a connected account, and for a worker plugin (host API 4) the view
 *  and the query. The tab gives it the reply channel, the clock and the reads; the runtime is the one the tab started,
 *  never a claim of the plugin. Read-only: there is no call that sends, changes or removes an order, or reads a
 *  credential, a token or a file; the local and account reads go through the page's own gateway call and the answer
 *  reaches the plugin only by the reply channel. */

export interface HostReads {
  datasets: () => Promise<JsDataset[]>;
  history: (query: JsHistoryQuery) => Promise<JsHistory>;
  /** The reads of host API 2; the page's gateway reads when a tab gives none. */
  local?: LocalReads;
  /** The reads of host API 3; the page's gateway reads when a tab gives none. */
  broker?: BrokerReads;
}

/** What a tab shows of its plugin: `running` and `disconnected` are what the plugin says (`vth.ui.setStatus`); the host
 *  derives `blocked` (the frame's policy stopped a load or connection) and `crashed` (an error, a dropped message, or
 *  30 s without a message). Those two stay until `retry` or a new frame. */
export type RunState = "loading" | "running" | "disconnected" | "blocked" | "crashed";
export interface Run {
  state: RunState;
  detail: string | null;
  /** `blocked`: the origin the plugin tried to reach, when the browser names one. */
  origin?: string | undefined;
}

/** `https://x.example/y` as its origin; undefined for anything else the browser names (`inline`, `eval`, `data`). */
const originOf = (text: string): string | undefined => /^(?:https?|wss?):\/\/[^\s/?#@]+/i.exec(text)?.[0];

/** The silence after which an iframe plugin is `crashed`: the shim says `alive` every 10 s. A worker plugin has no shim
 *  of its own that says it: its tab pings it (`worker/watchdog.ts`). */
export const SILENCE_MS = 30_000;

export interface HostOptions {
  /** The owner and the name of the plugin id `<owner>/<name>` (Spec 41 section 8.5). */
  owner: string;
  name: string;
  version: string;
  permissions: readonly string[];
  /** The `host_api` the manifest declares (1 to 3); without it, 3 when `broker.read` is held, 2 when a local-data
   *  permission is held, else 1. A worker plugin has host API 4 whatever this says. */
  hostApi?: number;
  /** The runtime the tab started for the plugin: `worker` only from the tab that runs the plugin's code in a Worker
   *  (`worker/WorkerPluginFrame.tsx`). It decides who is served local data (`grantsLocalData`). Default `iframe`. */
  runtime?: Runtime;
  theme: () => "light" | "dark";
  reads: HostReads;
  /** Send one message to the plugin. */
  reply: (message: Record<string, unknown>) => void;
  setTitle: (text: string) => void;
  /** The run state changed. */
  onRun?: (run: Run) => void;
  /** The plugin asked for this query (`vth.ui.setQuery`): the page replaces the address with it. */
  setQuery?: (params: Record<string, string>) => void;
  /** The plugin read a LIVE account: the tab shows the banner "LIVE account, read only". */
  onLive?: () => void;
  now?: () => number;
  /** How often a subscription reads the dataset again, in milliseconds. */
  pollMs?: number;
  /** Whether the browser tab is shown; local-data subscriptions send nothing while it is not. */
  visible?: () => boolean;
  /** Calls back when the browser tab is shown again; returns the function that stops the listening. */
  onVisible?: (callback: () => void) => () => void;
  /** A worker plugin: the query of the address, for `vth.ui.getQuery()`. */
  query?: () => Record<string, string>;
  /** A worker plugin sent a tree the host accepted: draw it. */
  onView?: (tree: unknown) => void;
  /** A worker plugin sent a tree the host refused (the rule and the place); the last good one stays. */
  onViewRefused?: (refusal: ViewRefusal) => void;
}

/** Why the host did not draw a tree: a rule of `vth.view.v1` (`ViewIssue`), or `rate` for an 11th tree in a second. */
export interface ViewRefusal {
  rule: ViewIssue["rule"] | "rate";
  path: string;
  message: string;
}

export interface Host {
  /** One message that came from the plugin's frame. */
  handle: (data: unknown) => void;
  /** The person pressed Retry now: the plugin hears `retry`, and `blocked` and `crashed` are cleared. */
  retry: () => void;
  /** A control of the drawn view was used: the plugin hears `view.event` when `data` is `{key, value}` of a control of
   *  the last accepted tree, and nothing otherwise. Says whether it was sent. */
  viewEvent: (data: unknown) => boolean;
  setTheme: (theme: "light" | "dark") => void;
  dispose: () => void;
}

export const MAX_SUBSCRIPTIONS = 8;
const POLL_MS = 5000;
/** How often a usage subscription looks for a new turn. */
export const USAGE_POLL_MS = 5000;

const pageVisible = () => typeof document === "undefined" || document.visibilityState !== "hidden";
const pageListener = (callback: () => void): (() => void) => {
  if (typeof document === "undefined") return () => undefined;
  const changed = () => {
    if (document.visibilityState !== "hidden") callback();
  };
  document.addEventListener("visibilitychange", changed);
  return () => document.removeEventListener("visibilitychange", changed);
};

const asError = (error: unknown): { code: ErrorCode; message: string } => {
  if (error instanceof JsPluginError) {
    const known: ErrorCode[] = ["PERMISSION", "NOT_FOUND", "INVALID", "RATE_LIMITED", "TOO_LARGE", "INTERNAL", "UNAVAILABLE"];
    return { code: known.find((code) => code === error.code) ?? "INTERNAL", message: error.message.slice(0, 500) };
  }
  return { code: "INTERNAL", message: "the host could not answer" };
};

interface Subscription {
  kind: "market" | "system" | "usage" | "broker";
  timer: ReturnType<typeof setInterval>;
  /** A tick that found the tab hidden: it runs when the tab is shown again. */
  missed?: boolean;
  tick?: () => void;
}

/** The query of an address as `vth.ui.getQuery()` gives it: the keys and values `vth.ui.setQuery` may write, at most 20. */
export function queryParams(search: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [key, value] of new URLSearchParams(search)) {
    if (Object.keys(out).length >= QUERY_KEYS_MAX) break;
    if (/^[A-Za-z0-9_-]{1,40}$/.test(key) && value.length <= QUERY_VALUE_MAX && !Object.hasOwn(out, key)) out[key] = value;
  }
  return out;
}

const refusalOf = (params: unknown): ViewRefusal => {
  const tree = typeof params === "object" && params !== null && !Array.isArray(params) ? (params as { tree?: unknown }).tree : undefined;
  const first = validateView(tree)[0];
  return first ? { rule: first.rule, path: first.path, message: first.message } : { rule: "type", path: "/", message: "params is {tree}" };
};

export function createHost(options: HostOptions): Host {
  const now = options.now ?? Date.now;
  const limit = new RateLimit();
  const runtime: Runtime = options.runtime ?? "iframe";
  const viewLimit = new RateLimit(VIEW_RENDER_PER_SECOND);
  let controls: ReadonlyMap<string, ViewControl> = new Map();
  const subscriptions = new Map<string, Subscription>();
  let counter = 0;
  let closed = false;
  let reported: Run = { state: "loading", detail: null };
  let stuck: Run | null = null;
  let lastSeen = now();
  const publish = () => options.onRun?.(stuck ?? reported);
  const stick = (state: "blocked" | "crashed", detail: string, origin?: string) => {
    if (stuck?.state === "crashed" || (stuck && state === "blocked")) return;
    stuck = { state, detail: detail.slice(0, 300), ...(origin === undefined ? {} : { origin }) };
    publish();
  };
  const watchdog =
    runtime === "iframe"
      ? setInterval(() => {
          if (now() - lastSeen > SILENCE_MS) stick("crashed", "The plugin sent nothing for 30 seconds.");
        }, 5000)
      : undefined;
  publish();

  const send = (message: Record<string, unknown>) => {
    if (!closed) options.reply({ protocol: PROTOCOL, ...message });
  };
  const fail = (id: number, code: ErrorCode, message: string) => send({ id, error: { code, message } });
  const needsMarket = options.permissions.includes("market.read");
  const holdsLocal = options.permissions.some((permission) => permission === "system.read" || permission === "usage.read");
  const holdsBroker = options.permissions.includes("broker.read");
  // An iframe plugin never has host API 4, whatever its item says: the view and the query are a worker's only.
  const hostApi = runtime === "worker" ? WORKER_HOST_API : Math.min(options.hostApi ?? (holdsBroker ? 3 : holdsLocal ? 2 : 1), 3);
  const grants = (permission: LocalDataPermission) => grantsLocalData(options.owner, runtime, permission);
  const sampleLimit = new RateLimit(1, SYSTEM_SAMPLE_EVERY_MS);
  const summaryLimit = new RateLimit(1, USAGE_SUMMARY_EVERY_MS);
  const visible = options.visible ?? pageVisible;
  let reads: LocalReads | null = options.reads.local ?? null;
  const pluginId = `${options.owner}/${options.name}`;
  const localReads = (): LocalReads => (reads ??= gatewayReads(pluginId, now));
  const brokerLimit = new RateLimit(1, BROKER_EVERY_MS);
  let accountReads: BrokerReads | null = options.reads.broker ?? null;
  const brokerReads = (): BrokerReads => (accountReads ??= gatewayBrokerReads(pluginId));
  // The environment of each account the host has seen, so that a read of a LIVE one shows the banner.
  const environments = new Map<string, "SANDBOX" | "LIVE">();
  const listAccounts = async () => {
    const rows = await brokerReads().accounts();
    for (const row of rows) environments.set(row.account_id, row.environment);
    return rows;
  };
  const reading = async (accountId: string) => {
    if (!environments.has(accountId)) await listAccounts();
    if (environments.get(accountId) === "LIVE") options.onLive?.();
  };
  // Local-data subscriptions wait while the tab is hidden and send one event at once when it is shown again.
  const stopListening = (options.onVisible ?? pageListener)(() => {
    for (const found of subscriptions.values()) {
      if (found.missed) found.tick?.();
    }
  });

  const subscribe = async (id: number, dataset: string, symbols: string[]) => {
    if (subscriptions.size >= MAX_SUBSCRIPTIONS) return fail(id, "INVALID", `at most ${MAX_SUBSCRIPTIONS} subscriptions`);
    const found = (await options.reads.datasets()).find((row) => row.id === dataset);
    if (!found) return fail(id, "NOT_FOUND", `dataset '${dataset}' does not exist`);
    const subscription = `sub-${++counter}`;
    const last = new Map<string, string>();
    let reading = false;
    const read = async (first: boolean) => {
      if (reading || closed) return;
      reading = true;
      try {
        const bars = await options.reads.history({ dataset, symbols, limit: Math.min(5000, symbols.length * 2) });
        for (let row = 0; row < bars.datetime.length; row += 1) {
          const symbol = bars.symbol[row] as string;
          const end = bars.datetime[row] as string;
          const seen = last.get(symbol);
          if (seen !== undefined && end <= seen) continue;
          last.set(symbol, end);
          if (first) continue;
          send({
            event: "bar",
            subscription,
            data: {
              symbol,
              interval: found.interval,
              end,
              open: bars.open[row],
              high: bars.high[row],
              low: bars.low[row],
              close: bars.close[row],
              volume: bars.volume[row],
            },
          });
        }
      } catch {
        // The next poll tries again; a failed read says nothing to the plugin.
      } finally {
        reading = false;
      }
    };
    await read(true);
    subscriptions.set(subscription, { kind: "market", timer: setInterval(() => void read(false), options.pollMs ?? POLL_MS) });
    send({ id, result: subscription });
  };

  /** One subscription of local or account data: `read` is called each interval, and a tab that is hidden skips the tick. */
  const watch = (kind: "system" | "usage" | "broker", every: number, read: () => Promise<void>): string => {
    const subscription = `sub-${++counter}`;
    let reading = false;
    const found: Subscription = { kind, timer: setInterval(() => found.tick?.(), every) };
    found.tick = () => {
      if (!visible()) {
        found.missed = true;
        return;
      }
      found.missed = false;
      if (reading || closed) return;
      reading = true;
      read()
        .catch(() => undefined) // the next tick tries again; a failed read says nothing to the plugin
        .finally(() => {
          reading = false;
        });
    };
    subscriptions.set(subscription, found);
    return subscription;
  };

  const runLocal = async (request: Extract<Request, { method: `system.${string}` | `usage.${string}` }>): Promise<void> => {
    const { id } = request;
    const need = request.method.startsWith("system.") ? "system.read" : "usage.read";
    // A plugin that declares host API 1 sees nothing of host API 2, as for an unknown method.
    if (hostApi < 2) return fail(id, "NOT_FOUND", "unknown method");
    if (!options.permissions.includes(need)) return fail(id, "PERMISSION", `the manifest does not ask for ${need}`);
    if (!grants(need)) return fail(id, "PERMISSION", `${need} is granted to plugins of ${OFFICIAL_OWNER} only`);
    switch (request.method) {
      case "system.sample": {
        if (!sampleLimit.take(now())) return fail(id, "RATE_LIMITED", "system.sample: at most 1 call per second");
        return send({ id, result: project(await localReads().system(), request.params.metrics ?? SYSTEM_METRICS) });
      }
      case "usage.summary":
        if (!summaryLimit.take(now())) return fail(id, "RATE_LIMITED", "usage.summary: at most 1 call per 2 seconds");
        return send({ id, result: await localReads().usage(request.params) });
      case "system.subscribe": {
        if (subscriptions.size >= MAX_SUBSCRIPTIONS) return fail(id, "INVALID", `at most ${MAX_SUBSCRIPTIONS} subscriptions`);
        const { metrics, interval_ms: interval } = request.params;
        await localReads().system(); // refuses at once when this build cannot sample
        if (subscriptions.size >= MAX_SUBSCRIPTIONS) return fail(id, "INVALID", `at most ${MAX_SUBSCRIPTIONS} subscriptions`);
        const subscription = watch("system", interval, async () => {
          send({ event: "system", subscription, data: project(await localReads().system(), metrics) });
        });
        return send({ id, result: subscription });
      }
      case "usage.subscribe": {
        if (subscriptions.size >= MAX_SUBSCRIPTIONS) return fail(id, "INVALID", `at most ${MAX_SUBSCRIPTIONS} subscriptions`);
        const query = request.params;
        let seen = (await localReads().usage(query)).revision;
        if (subscriptions.size >= MAX_SUBSCRIPTIONS) return fail(id, "INVALID", `at most ${MAX_SUBSCRIPTIONS} subscriptions`);
        const subscription = watch("usage", USAGE_POLL_MS, async () => {
          const summary = await localReads().usage(query);
          if (summary.revision === seen) return;
          seen = summary.revision;
          send({ event: "usage", subscription, data: summary });
        });
        return send({ id, result: subscription });
      }
      case "system.unsubscribe":
      case "usage.unsubscribe": {
        const kind = request.method === "system.unsubscribe" ? "system" : "usage";
        const found = subscriptions.get(request.params.subscription);
        if (found?.kind === kind) {
          clearInterval(found.timer);
          subscriptions.delete(request.params.subscription);
        }
        return send({ id, result: null });
      }
    }
  };

  const runBroker = async (request: Extract<Request, { method: `broker.${string}` }>): Promise<void> => {
    const { id } = request;
    // A plugin that declares host API 1 or 2 sees nothing of host API 3, as for an unknown method.
    if (hostApi < 3) return fail(id, "NOT_FOUND", "unknown method");
    if (!holdsBroker) return fail(id, "PERMISSION", "the manifest does not ask for broker.read");
    if (!grants("broker.read")) return fail(id, "PERMISSION", `broker.read is granted to plugins of ${OFFICIAL_OWNER} only`);
    if (request.method === "broker.unsubscribe") {
      const found = subscriptions.get(request.params.subscription);
      if (found?.kind === "broker") {
        clearInterval(found.timer);
        subscriptions.delete(request.params.subscription);
      }
      return send({ id, result: null });
    }
    if (!brokerLimit.take(now())) return fail(id, "RATE_LIMITED", `${request.method}: at most 1 call per second`);
    switch (request.method) {
      case "broker.accounts":
        return send({ id, result: await listAccounts() });
      case "broker.snapshot": {
        const result = await brokerReads().snapshot(request.params.account_id);
        await reading(request.params.account_id);
        return send({ id, result });
      }
      case "broker.quote": {
        const result = await brokerReads().quote(request.params.account_id, request.params.symbol);
        await reading(request.params.account_id);
        return send({ id, result });
      }
      case "broker.subscribe": {
        if (subscriptions.size >= MAX_SUBSCRIPTIONS) return fail(id, "INVALID", `at most ${MAX_SUBSCRIPTIONS} subscriptions`);
        const { account_id: accountId, interval_ms: interval } = request.params;
        await brokerReads().snapshot(accountId); // refuses at once an account that is not there
        await reading(accountId);
        if (subscriptions.size >= MAX_SUBSCRIPTIONS) return fail(id, "INVALID", `at most ${MAX_SUBSCRIPTIONS} subscriptions`);
        const subscription = watch("broker", interval, async () => {
          send({ event: "broker", subscription, data: await brokerReads().snapshot(accountId) });
        });
        return send({ id, result: subscription });
      }
    }
  };

  const run = async (request: Request): Promise<void> => {
    const { id } = request;
    if (request.method.startsWith("broker.")) {
      return runBroker(request as Extract<Request, { method: `broker.${string}` }>);
    }
    if (request.method.startsWith("system.") || request.method.startsWith("usage.")) {
      return runLocal(request as Extract<Request, { method: `system.${string}` | `usage.${string}` }>);
    }
    if (request.method.startsWith("market.") && request.method !== "market.unsubscribe" && !needsMarket) {
      return fail(id, "PERMISSION", "the manifest does not ask for market.read");
    }
    if (request.method === "market.history" || request.method === "market.subscribe") {
      // The closed vocabulary: a dataset and symbols the host itself listed, or INVALID before any read.
      const refused = checkMarketWords(request, await options.reads.datasets());
      if (refused !== null) return fail(id, "INVALID", refused);
    }
    switch (request.method) {
      case "hello":
        if (reported.state === "loading") {
          reported = { state: "running", detail: null };
          publish();
        }
        return send({
          id,
          result: {
            host_api: hostApi,
            theme: options.theme(),
            owner: options.owner,
            name: options.name,
            version: options.version,
            ...(runtime === "worker" ? { runtime } : {}),
          },
        });
      case "market.datasets":
        return send({ id, result: await options.reads.datasets() });
      case "market.history":
        return send({ id, result: await options.reads.history(request.params) });
      case "market.subscribe":
        return subscribe(id, request.params.dataset, request.params.symbols);
      case "market.unsubscribe": {
        const found = subscriptions.get(request.params.subscription);
        if (found?.kind === "market") {
          clearInterval(found.timer);
          subscriptions.delete(request.params.subscription);
        }
        return send({ id, result: null });
      }
      case "ui.setTitle":
        options.setTitle(request.params.text);
        return send({ id, result: null });
      case "ui.setStatus":
        reported = { state: request.params.state, detail: request.params.detail ?? null };
        publish();
        return send({ id, result: null });
      case "ui.setQuery":
        options.setQuery?.(request.params.params);
        return send({ id, result: null });
      case "ui.getQuery":
        return send({ id, result: options.query?.() ?? {} });
      case "view.render":
        controls = viewControls(request.params.tree);
        options.onView?.(request.params.tree);
        return send({ id, result: null });
    }
  };

  return {
    handle(data) {
      if (closed) return;
      lastSeen = now();
      const id = idOf(data);
      if (!limit.take(now())) {
        stick("crashed", "The plugin sent more than 50 messages in a second; the host dropped one.");
        if (id !== null) fail(id, "RATE_LIMITED", "at most 50 messages per second");
        return;
      }
      if (sizeOf(data) > MAX_MESSAGE_BYTES) {
        stick("crashed", "The plugin sent a message over 1 MB; the host dropped it.");
        if (id !== null) fail(id, "TOO_LARGE", "a message is at most 1 MB");
        return;
      }
      const seen = checkPluginEvent(data);
      if (seen) {
        if (seen.event === "violation") stick("blocked", `The policy of the frame stopped ${seen.data || "a load"}.`, originOf(seen.data));
        else if (seen.event === "error") stick("crashed", seen.data || "The plugin threw an error.");
        return;
      }
      const view = hostApi === WORKER_HOST_API && typeof data === "object" && data !== null && (data as { method?: unknown }).method === "view.render";
      if (view && !viewLimit.take(now())) {
        options.onViewRefused?.({ rule: "rate", path: "/", message: `at most ${VIEW_RENDER_PER_SECOND} views per second` });
        if (id !== null) fail(id, "RATE_LIMITED", `view.render: at most ${VIEW_RENDER_PER_SECOND} views per second`);
        return;
      }
      const checked = checkRequest(data, { hostApi });
      if (!checked.ok) {
        if (view && checked.id !== null) options.onViewRefused?.(refusalOf((data as { params?: unknown }).params));
        // A request with an id is answered with INVALID and the plugin can handle it; one without is dropped.
        if (checked.id !== null) fail(checked.id, "INVALID", checked.message);
        else stick("crashed", `The host dropped a message: ${checked.message}.`);
        return;
      }
      run(checked.request).catch((error: unknown) => {
        const { code, message } = asError(error);
        fail(checked.request.id, code, message);
      });
    },
    retry() {
      if (closed) return;
      lastSeen = now();
      stuck = null;
      reported = { state: "running", detail: null };
      publish();
      send({ event: "retry" });
    },
    viewEvent(data) {
      if (closed) return false;
      const event = checkViewEvent(data, controls);
      if (event === null) return false;
      options.reply(viewEventMessage(event));
      return true;
    },
    setTheme(theme) {
      send({ event: "theme", data: theme });
    },
    dispose() {
      closed = true;
      stopListening();
      if (watchdog !== undefined) clearInterval(watchdog);
      for (const { timer } of subscriptions.values()) clearInterval(timer);
      subscriptions.clear();
    },
  };
}
