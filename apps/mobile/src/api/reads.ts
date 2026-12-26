/**
 * Which request the app may send a second time (FINAL-49): one that only reads, once more, and only when the
 * connection dropped. The PC may have run a command whose answer was lost, so whatever changes something goes out once
 * and the person decides what comes next. This file is the only place that decides it.
 */
import { RemoteError } from "./errors";

/** The commands of the app that only read. A command that is not here counts as changing. */
const READS: ReadonlySet<string> = new Set([
  "alerts list",
  "alphas library",
  "alphas list",
  "alphas show",
  "alphas source",
  "bots list",
  "bots memory list",
  "bots memory show",
  "bots schedules list",
  "bots schedules runs",
  "bots schedules show",
  "bots schedules status",
  "bots show",
  "chat harnesses list",
  "chat models",
  "chat reasoning",
  "chat search",
  "chat sessions list",
  "chat sessions show",
  "connectors account",
  "connectors accounts",
  "connectors doctor",
  "connectors fills",
  "connectors instruments",
  "connectors list",
  "connectors orders",
  "connectors show",
  "data list",
  "data preview",
  "data show",
  "data stats",
  "departments list",
  "live drift",
  "paper status",
  "paper table",
  "runs compare",
  "runs list",
  "runs series",
  "runs show",
  "runs steps",
  "version",
]);

/** The words before the first option or `--` are the command; what a person typed stands behind `--`. */
export function onlyReads(argv: readonly string[]): boolean {
  const option = argv.findIndex((word) => word.startsWith("-"));
  const command = argv.slice(0, option < 0 ? argv.length : option).join(" ");
  // `chat models --refresh` makes the PC ask the harness again and keep the answer.
  return READS.has(command) && !argv.includes("--refresh");
}

/**
 * How the two platforms name a connection that was there and dropped. The clients give the app a text and no code: iOS
 * NSURLErrorNetworkConnectionLost, Android the texts of OkHttp and of the socket. A PC that cannot be reached, a
 * timeout and a wrong certificate are other errors.
 */
const DROPPED = /network connection was lost|unexpected end of stream|connection reset|software caused connection abort|broken pipe/i;

export function isDroppedConnection(error: unknown): boolean {
  return !(error instanceof RemoteError) && DROPPED.test(String((error as Error | null)?.message));
}

/** The answer of a request that only reads: `send` runs once more, never twice, when the connection dropped. Both
 * share the time limit and the caller's stop of `signal`. */
export async function sendRead<T>(send: () => Promise<T>, signal: AbortSignal): Promise<T> {
  try {
    return await send();
  } catch (error) {
    if (signal.aborted || !isDroppedConnection(error)) {
      throw error;
    }
    return await send();
  }
}
