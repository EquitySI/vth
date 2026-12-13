import type { JsDataset, JsHistory, JsHistoryQuery } from "../api/plugins";
import { JsPluginError } from "../api/plugins";
import { MAX_MESSAGE_BYTES, PROTOCOL, RateLimit, checkPluginEvent, checkRequest, idOf, sizeOf, type ErrorCode, type Request } from "./protocol";

/** The host of one plugin tab (Spec 41 section 8.4): it answers the six calls of host API 1 and nothing else. It
 *  never touches the DOM; the tab gives it the reply channel, the clock and the reads. Read-only: there is no call
 *  that orders, reads an account, a token or a file, or reaches the gateway. */

export interface HostReads {
  datasets: () => Promise<JsDataset[]>;
  history: (query: JsHistoryQuery) => Promise<JsHistory>;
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
  name: string;
  version: string;
  permissions: readonly string[];
  theme: () => "light" | "dark";
  reads: HostReads;
  /** Send one message to the plugin. */
  reply: (message: Record<string, unknown>) => void;
  setTitle: (text: string) => void;
  /** The run state changed. */
  onRun?: (run: Run) => void;
  /** The plugin asked for this query (`vth.ui.setQuery`): the page replaces the address with it. */
  setQuery?: (params: Record<string, string>) => void;
  now?: () => number;
  /** How often a subscription reads the dataset again, in milliseconds. */
  pollMs?: number;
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

const asError = (error: unknown): { code: ErrorCode; message: string } => {
  if (error instanceof JsPluginError) {
    const known: ErrorCode[] = ["PERMISSION", "NOT_FOUND", "INVALID", "RATE_LIMITED", "TOO_LARGE", "INTERNAL"];
    return { code: known.find((code) => code === error.code) ?? "INTERNAL", message: error.message.slice(0, 500) };
  }
  return { code: "INTERNAL", message: "the host could not answer" };
};

interface Subscription {
  timer: ReturnType<typeof setInterval>;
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
    subscriptions.set(subscription, { timer: setInterval(() => void read(false), options.pollMs ?? POLL_MS) });
    send({ id, result: subscription });
  };

  const run = async (request: Request): Promise<void> => {
    const { id } = request;
    if (request.method.startsWith("market.") && request.method !== "market.unsubscribe" && !needsMarket) {
      return fail(id, "PERMISSION", "the manifest does not ask for market.read");
    }
    switch (request.method) {
      case "hello":
        if (reported.state === "loading") {
          reported = { state: "running", detail: null };
          publish();
        }
        return send({ id, result: { host_api: 1, theme: options.theme(), name: options.name, version: options.version } });
      case "market.datasets":
        return send({ id, result: await options.reads.datasets() });
      case "market.history":
        return send({ id, result: await options.reads.history(request.params) });
      case "market.subscribe":
        return subscribe(id, request.params.dataset, request.params.symbols);
      case "market.unsubscribe": {
        const found = subscriptions.get(request.params.subscription);
        if (found) clearInterval(found.timer);
        subscriptions.delete(request.params.subscription);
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
      clearInterval(watchdog);
      for (const { timer } of subscriptions.values()) clearInterval(timer);
      subscriptions.clear();
    },
  };
}
