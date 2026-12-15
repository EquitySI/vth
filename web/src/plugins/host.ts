import type { JsDataset, JsHistory, JsHistoryQuery } from "../api/plugins";
import { JsPluginError } from "../api/plugins";
import {
  BROKER_EVERY_MS,
  MAX_MESSAGE_BYTES,
  OFFICIAL_OWNER,
  PROTOCOL,
  RateLimit,
  SYSTEM_METRICS,
  SYSTEM_SAMPLE_EVERY_MS,
  USAGE_SUMMARY_EVERY_MS,
  checkPluginEvent,
  checkRequest,
  idOf,
  sizeOf,
  type ErrorCode,
  type Request,
} from "./protocol";
import { gatewayBrokerReads, type BrokerReads } from "./shim/broker";
import { gatewayReads, project, type LocalReads } from "./shim/local";

/** The host of one plugin tab (Spec 41 sections 8.4, 8.6 and 8.7): it answers the eight calls of host API 1, for a
 *  plugin that declares host API 2 and holds the permission the six calls of local data, and for one that declares host
 *  API 3 and holds `broker.read` the five reads of a connected account. The tab gives it the reply channel, the clock
 *  and the reads. Read-only: there is no call that sends, changes or removes an order, or reads a credential, a token or
 *  a file; the local and account reads go through the page's own gateway call and the answer reaches the plugin only by
 *  the reply channel. */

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
}

/** The silence after which a plugin is `crashed`: the shim says `alive` every 10 s. */
export const SILENCE_MS = 30_000;

export interface HostOptions {
  /** The owner and the name of the plugin id `<owner>/<name>` (Spec 41 section 8.5). */
  owner: string;
  name: string;
  version: string;
  permissions: readonly string[];
  /** The `host_api` the manifest declares (1 or 2); without it, 2 when a local-data permission is held, else 1. */
  hostApi?: number;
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
}

export interface Host {
  /** One message that came from the plugin's frame. */
  handle: (data: unknown) => void;
  /** The person pressed Retry now: the plugin hears `retry`, and `blocked` and `crashed` are cleared. */
  retry: () => void;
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

export function createHost(options: HostOptions): Host {
  const now = options.now ?? Date.now;
  const limit = new RateLimit();
  const subscriptions = new Map<string, Subscription>();
  let counter = 0;
  let closed = false;
  let reported: Run = { state: "loading", detail: null };
  let stuck: Run | null = null;
  let lastSeen = now();
  const publish = () => options.onRun?.(stuck ?? reported);
  const stick = (state: "blocked" | "crashed", detail: string) => {
    if (stuck?.state === "crashed" || (stuck && state === "blocked")) return;
    stuck = { state, detail: detail.slice(0, 300) };
    publish();
  };
  const watchdog = setInterval(() => {
    if (now() - lastSeen > SILENCE_MS) stick("crashed", "The plugin sent nothing for 30 seconds.");
  }, 5000);
  publish();

  const send = (message: Record<string, unknown>) => {
    if (!closed) options.reply({ protocol: PROTOCOL, ...message });
  };
  const fail = (id: number, code: ErrorCode, message: string) => send({ id, error: { code, message } });
  const needsMarket = options.permissions.includes("market.read");
  const holdsLocal = options.permissions.some((permission) => permission === "system.read" || permission === "usage.read");
  const holdsBroker = options.permissions.includes("broker.read");
  const hostApi = options.hostApi ?? (holdsBroker ? 3 : holdsLocal ? 2 : 1);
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
    if (options.owner !== OFFICIAL_OWNER) return fail(id, "PERMISSION", `${need} is granted to plugins of ${OFFICIAL_OWNER} only`);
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
    if (options.owner !== OFFICIAL_OWNER) return fail(id, "PERMISSION", `broker.read is granted to plugins of ${OFFICIAL_OWNER} only`);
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
    switch (request.method) {
      case "hello":
        if (reported.state === "loading") {
          reported = { state: "running", detail: null };
          publish();
        }
        return send({ id, result: { host_api: hostApi, theme: options.theme(), owner: options.owner, name: options.name, version: options.version } });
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
        if (seen.event === "violation") stick("blocked", `The policy of the frame stopped ${seen.data || "a load"}.`);
        else if (seen.event === "error") stick("crashed", seen.data || "The plugin threw an error.");
        return;
      }
      const checked = checkRequest(data);
      if (!checked.ok) {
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
    setTheme(theme) {
      send({ event: "theme", data: theme });
    },
    dispose() {
      closed = true;
      stopListening();
      clearInterval(watchdog);
      for (const { timer } of subscriptions.values()) clearInterval(timer);
      subscriptions.clear();
    },
  };
}
