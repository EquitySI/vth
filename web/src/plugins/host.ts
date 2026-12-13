import type { JsDataset, JsHistory, JsHistoryQuery } from "../api/plugins";
import { JsPluginError } from "../api/plugins";
import { MAX_MESSAGE_BYTES, PROTOCOL, RateLimit, checkRequest, idOf, sizeOf, type ErrorCode, type Request } from "./protocol";

/** The host of one plugin tab (Spec 41 section 8.4): it answers the six calls of host API 1 and nothing else. It
 *  never touches the DOM; the tab gives it the reply channel, the clock and the reads. Read-only: there is no call
 *  that orders, reads an account, a token or a file, or reaches the gateway. */

export interface HostReads {
  datasets: () => Promise<JsDataset[]>;
  history: (query: JsHistoryQuery) => Promise<JsHistory>;
}

export interface HostOptions {
  name: string;
  version: string;
  permissions: readonly string[];
  theme: () => "light" | "dark";
  reads: HostReads;
  /** Send one message to the plugin. */
  reply: (message: Record<string, unknown>) => void;
  setTitle: (text: string) => void;
  now?: () => number;
  /** How often a subscription reads the dataset again, in milliseconds. */
  pollMs?: number;
}

export interface Host {
  /** One message that came from the plugin's frame. */
  handle: (data: unknown) => void;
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
    }
  };

  return {
    handle(data) {
      if (closed) return;
      const id = idOf(data);
      if (!limit.take(now())) {
        if (id !== null) fail(id, "RATE_LIMITED", "at most 50 messages per second");
        return;
      }
      if (sizeOf(data) > MAX_MESSAGE_BYTES) {
        if (id !== null) fail(id, "TOO_LARGE", "a message is at most 1 MB");
        return;
      }
      const checked = checkRequest(data);
      if (!checked.ok) {
        if (checked.id !== null) fail(checked.id, "INVALID", checked.message);
        return;
      }
      run(checked.request).catch((error: unknown) => {
        const { code, message } = asError(error);
        fail(checked.request.id, code, message);
      });
    },
    setTheme(theme) {
      send({ event: "theme", data: theme });
    },
    dispose() {
      closed = true;
      for (const { timer } of subscriptions.values()) clearInterval(timer);
      subscriptions.clear();
    },
  };
}
