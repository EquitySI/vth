import type { CliEvent, Envelope } from "./transport";
import { RemoteError } from "./errors";

export function asEnvelope(event: CliEvent): Envelope {
  const { event: _name, ...rest } = event;
  return rest as unknown as Envelope;
}

export interface NdjsonParserOptions {
  onEvent: (event: CliEvent) => void;
  onCallId?: (callId: string) => void;
}

export class NdjsonParser {
  private decoder = new TextDecoder("utf-8");
  private buffer = "";
  private callIdFound = false;
  private finalEnvelope: Envelope | null = null;
  private isDone = false;

  constructor(private options: NdjsonParserOptions) {}

  public feed(chunk: Uint8Array): Envelope | null {
    if (this.isDone) return this.finalEnvelope;

    this.buffer += this.decoder.decode(chunk, { stream: true });
    this.processLines();
    return this.finalEnvelope;
  }

  public finish(): Envelope {
    if (this.isDone && this.finalEnvelope) {
      return this.finalEnvelope;
    }

    this.buffer += this.decoder.decode();
    this.processLines();

    if (!this.finalEnvelope) {
      throw new RemoteError(
        "BAD_RESPONSE",
        "the connection closed before the command finished",
        200
      );
    }
    return this.finalEnvelope;
  }

  private processLines(): void {
    let newlineIdx = this.buffer.indexOf("\n");
    while (newlineIdx >= 0) {
      const line = this.buffer.slice(0, newlineIdx).trim();
      this.buffer = this.buffer.slice(newlineIdx + 1);
      newlineIdx = this.buffer.indexOf("\n");

      if (!line) continue;

      let parsed: unknown;
      try {
        parsed = JSON.parse(line);
      } catch (err: any) {
        this.isDone = true;
        throw new RemoteError(
          "BAD_RESPONSE",
          `Invalid JSON line in NDJSON stream: ${err.message}`,
          200
        );
      }

      if (
        typeof parsed !== "object" ||
        parsed === null ||
        Array.isArray(parsed)
      ) {
        this.isDone = true;
        throw new RemoteError(
          "BAD_RESPONSE",
          "NDJSON line is not a JSON object",
          200
        );
      }

      const event = parsed as CliEvent;
      if (
        event.event === "start" &&
        typeof event.call_id === "string" &&
        !this.callIdFound
      ) {
        this.callIdFound = true;
        this.options.onCallId?.(event.call_id);
      }

      if (event.event === "result" || event.event === "error") {
        this.finalEnvelope = asEnvelope(event);
        this.isDone = true;
        this.options.onEvent(event);
        return;
      }

      this.options.onEvent(event);
    }
  }
}

export async function parseNdjsonStream(
  stream: ReadableStream<Uint8Array>,
  onEvent: (event: CliEvent) => void,
  onCallId?: (callId: string) => void
): Promise<Envelope> {
  const parser = new NdjsonParser({ onEvent, onCallId });
  const reader = stream.getReader();

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      if (value) {
        const finalEnv = parser.feed(value);
        if (finalEnv) {
          // Finished receiving result/error event, cancel remaining reader
          try {
            await reader.cancel();
          } catch {
            // ignore
          }
          return finalEnv;
        }
      }
    }
    return parser.finish();
  } catch (err) {
    try {
      await reader.cancel();
    } catch {
      // ignore
    }
    throw err;
  }
}
