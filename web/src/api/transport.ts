/** How a command reaches `vth`: through the gateway over HTTP (browser) or a Tauri command (app).
 *  Nothing else in the UI knows which one is in use. */

export interface CliError {
  code: string;
  message: string;
  details?: { problems?: string[] } & Record<string, unknown>;
}

export interface Envelope<T = unknown> {
  ok: boolean;
  schema: string;
  data?: T;
  error?: CliError;
  warnings?: string[];
}

export type CliEvent = { event: string } & Record<string, any>;

export interface StreamHandle {
  /** Asks the command to stop; the stream then ends with a `cancelled` and an `error` event. */
  cancel(): void;
  /** The final envelope (`result` or `error` event) of the command. */
  done: Promise<Envelope>;
}

export interface Transport {
  run(argv: string[], stdin?: string): Promise<Envelope>;
  stream(argv: string[], onEvent: (e: CliEvent) => void, stdin?: string): StreamHandle;
}

const BASE = "/api/v1/cli";

/** Every gateway call says it comes from this UI. A laptop's browser paired with `vth serve --remote` holds its
 * token in an HttpOnly cookie the server set: the browser sends it with each same-origin call and no script here
 * can read it. The server takes a call of /api/ on that cookie only with this header, which a page of another
 * site cannot add. */
export const REQUESTED_BY = { "X-Requested-By": "vth-web" } as const;

const post = (url: string, body: unknown, signal?: AbortSignal) =>
  fetch(url, {
    method: "POST",
    credentials: "same-origin",
    headers: { "content-type": "application/json", ...REQUESTED_BY },
    body: JSON.stringify(body),
    signal,
  });

/** The gateway answered 401: this browser is not paired (any more) with the main it was served from. */
export class NotPairedError extends Error {
  readonly status = 401;
  constructor() {
    super("this browser is no longer paired with the main; pair it again with a new code");
    this.name = "NotPairedError";
  }
}

/** Reloading shows the server's sign-in page: an unpaired browser never gets the UI, so it never runs open. */
const reloadPage = () => {
  if (typeof window !== "undefined") window.location.reload();
};
let onNotPaired: () => void = reloadPage;

/** Replaces what a 401 does (tests); `null` restores the reload. */
export function setNotPairedHandler(handler: (() => void) | null) {
  onNotPaired = handler ?? reloadPage;
}

function checked(response: Response): Response {
  if (response.status === 401) {
    onNotPaired();
    throw new NotPairedError();
  }
  if (!response.ok) throw new Error(`the gateway failed (${response.status})`);
  return response;
}

function asEnvelope(event: CliEvent): Envelope {
  const { event: _name, ...rest } = event;
  return rest as unknown as Envelope;
}

export const httpTransport: Transport = {
  async run(argv, stdin) {
    const response = checked(await post(BASE, { argv, stdin: stdin ?? null }));
    return (await response.json()) as Envelope;
  },

  stream(argv, onEvent, stdin) {
    const controller = new AbortController();
    let callId = "";
    const done = (async () => {
      const response = checked(await post(`${BASE}/stream`, { argv, stdin: stdin ?? null }, controller.signal));
      if (!response.body) throw new Error(`the gateway failed (${response.status})`);
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let final: Envelope | null = null;
      for (;;) {
        const { value, done: finished } = await reader.read();
        if (finished) break;
        buffer += decoder.decode(value, { stream: true });
        let cut = buffer.indexOf("\n");
        while (cut >= 0) {
          const line = buffer.slice(0, cut).trim();
          buffer = buffer.slice(cut + 1);
          cut = buffer.indexOf("\n");
          if (!line) continue;
          const event = JSON.parse(line) as CliEvent;
          if (event.event === "start" && typeof event.call_id === "string") callId = event.call_id;
          if (event.event === "result" || event.event === "error") final = asEnvelope(event);
          onEvent(event);
        }
      }
      if (!final) throw new Error("the command ended without a result");
      return final;
    })();
    return {
      done,
      cancel() {
        if (callId) void post(`${BASE}/${callId}/cancel`, {});
        else controller.abort();
      },
    };
  },
};

let current: Transport | null = null;

/** Replaces the transport (tests, or the desktop app). */
export function setTransport(t: Transport | null) {
  current = t;
}

export async function transport(): Promise<Transport> {
  if (current) return current;
  if (typeof window !== "undefined" && "__TAURI_INTERNALS__" in window) {
    const { tauriTransport } = await import("./transport-tauri");
    current = tauriTransport;
  } else {
    current = httpTransport;
  }
  return current;
}
