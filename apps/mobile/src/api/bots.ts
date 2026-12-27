/**
 * How a screen sends one of the phone's allow-listed commands, built by `argv.ts`: a read, a change that goes out once
 * under the name of its tap, and a schedule that is run now. A failure rejects with an `ApiError` the screen shows. The open
 * chat has its own: `screens/chat/client.ts` and `screens/chat/send.ts`.
 */
import { ApiError } from "../design/contract/common";
import { argv } from "./argv";
import { errorViewOf, unwrap } from "./errors";
import type { Envelope, Transport } from "./transport";

/** The most chats a list reads (Spec 30 section 6.10.9). */
export const SESSIONS = 100;

/** A value that follows a flag (`--bot`, `--harness`): one that starts with a hyphen would be read as another flag. */
export function flagValue(value: string, args: string[]): string {
  if (value.startsWith("-")) {
    throw new ApiError({ code: "USAGE", message: `"${value}" is not an id.`, problems: [], retryable: false, command: args.slice(0, 2).join(" ") });
  }
  return value;
}

/** One command of the paired PC and its data; a failure is the `ApiError` a screen shows. */
export async function read<T>(transport: Transport, args: string[], signal: AbortSignal | undefined): Promise<T> {
  try {
    const envelope = await transport.run(args, signal ? { signal } : undefined);
    return unwrap<T>(envelope as Envelope<T>);
  } catch (error) {
    throw error instanceof ApiError ? error : new ApiError(errorViewOf(error, args));
  }
}

/** One changing command: sent once, with the name of the tap that asked for it, so the computer never runs it twice. */
export async function change<T>(transport: Transport, args: string[], requestId: string, stdin?: string): Promise<T> {
  try {
    return unwrap<T>((await transport.run(args, { requestId, ...(stdin === undefined ? {} : { stdin }) })) as Envelope<T>);
  } catch (error) {
    throw new ApiError(errorViewOf(error, args));
  }
}

/** Runs the schedule now on the PC and resolves when its turn has ended (`bots schedules run`, streamed). */
export function runScheduleNow(transport: Transport, botId: string, id: string, signal?: AbortSignal, requestId?: string): Promise<void> {
  const args = argv.scheduleRun(botId, id);
  const handle = transport.stream(args, () => undefined, requestId === undefined ? undefined : { requestId });
  signal?.addEventListener("abort", () => void handle.cancel(), { once: true });
  return handle.done.then(
    (envelope) => {
      if (!envelope.ok) {
        throw new ApiError({ code: envelope.error?.code ?? "COMMAND_ERROR", message: envelope.error?.message ?? "The run did not start.", problems: [], retryable: false, command: "bots schedules" });
      }
    },
    (error: unknown) => {
      throw error instanceof ApiError ? error : new ApiError(errorViewOf(error, args));
    },
  );
}
