// Ported from web/src/api/transport.ts (Spec 30 Section 6.3)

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
  /**
   * The text the command reads on its standard input. The PC takes it for `bots soul set` and `bots schedules add`
   * alone, which need it, and refuses it for every other command (Spec 30 Section 3.9).
   */
  stdin?: string;
  /** Names one tap, 8 to 128 characters: the PC runs a second request with the same id not again. */
  requestId?: string;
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
  /** A `chat send` stream is started detached: it keeps running on the PC when the connection drops (Spec 30 section 11). */
  stream(argv: string[], onEvent: (event: CliEvent) => void, options?: RunOptions): StreamHandle;
  /** Re-attaches to a detached call of this phone and replays the events after `after` (Spec 30 section 11.5). */
  attach?(callId: string, after: number, onEvent: (event: CliEvent) => void, options?: RunOptions): StreamHandle;
}
