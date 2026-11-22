// Ported from web/src/api/transport.ts (without stdin, which remote mode refuses; see Spec 30 Section 6.3)

export interface CliError {
  code: string;
  message: string;
  details?: { problems?: string[]; command?: string } & Record<string, unknown>;
}

export interface Envelope<T = unknown> {
  ok: boolean;
  schema: string;
  data?: T;
  error?: CliError;
  warnings?: string[];
}

export type CliEvent = { event: string } & Record<string, unknown>;

export interface RunOptions {
  timeoutMs?: number;
  signal?: AbortSignal;
}

export interface StreamHandle {
  /** Resolves with the call id once the first event arrived, or null if the stream failed first. */
  callId: Promise<string | null>;
  /** Asks the PC to stop the call (cancel route); before the call id is known it aborts the request. */
  cancel(): Promise<void>;
  /** The final envelope (from the `result` or `error` event). Rejects with a RemoteError on a transport failure. */
  done: Promise<Envelope>;
}

export interface Transport {
  run(argv: string[], options?: RunOptions): Promise<Envelope>;
  stream(argv: string[], onEvent: (event: CliEvent) => void, options?: RunOptions): StreamHandle;
}
