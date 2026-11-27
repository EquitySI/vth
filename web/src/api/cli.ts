/** The one client of the core: it runs `vth` commands and returns their `data`.
 *  Every page uses this module (Spec 28, WEB-00). */
import { type CliEvent, type Envelope, type StreamHandle, transport } from "./transport";

export type { CliEvent, Envelope } from "./transport";

/** A failed command. `kind` is the CLI error code (`ALPHA_NOT_FOUND`, `CONFIG_ERROR`, ...). */
export class ApiError extends Error {
  constructor(
    public kind: string,
    message: string,
    public problems: string[] = [],
    public status = 0,
  ) {
    super(message);
  }
}

export function errorText(e: unknown): string {
  if (e instanceof ApiError) {
    return e.problems.length ? `${e.message}\n- ${e.problems.join("\n- ")}` : e.message;
  }
  return e instanceof Error ? e.message : String(e);
}

/** The data of a successful envelope, or an ApiError for a failed one. */
export function unwrapEnvelope<T>(envelope: Envelope<T>): T {
  if (!envelope.ok || envelope.data === undefined) {
    const error = envelope.error;
    throw new ApiError(error?.code ?? "ERROR", error?.message ?? "the command failed", error?.details?.problems ?? []);
  }
  return envelope.data;
}

/** Runs `vth <argv>` and returns its data. `stdin` is the text a command reads (`-`). */
export async function run<T = unknown>(argv: (string | number | null | undefined | false)[], stdin?: string): Promise<T> {
  const t = await transport();
  return unwrapEnvelope<T>((await t.run(clean(argv), stdin)) as Envelope<T>);
}

/** Runs a streaming command (`--ndjson` events). */
export async function stream(
  argv: (string | number | null | undefined | false)[],
  onEvent: (e: CliEvent) => void,
  stdin?: string,
): Promise<StreamHandle> {
  const t = await transport();
  return t.stream(clean(argv), onEvent, stdin);
}

function clean(argv: (string | number | null | undefined | false)[]): string[] {
  return argv.filter((a) => a !== null && a !== undefined && a !== false).map(String);
}

/** `--name value` for a value that is set, nothing otherwise. */
export const opt = (name: string, value: unknown): string[] =>
  value === undefined || value === null || value === "" ? [] : [`--${name}`, String(value)];

/** `--name` when the flag is true. */
export const flag = (name: string, on: unknown): string[] => (on ? [`--${name}`] : []);

/** `--param k=v` for each entry. */
export const params = (p: Record<string, unknown> | undefined): string[] =>
  Object.entries(p ?? {}).flatMap(([k, v]) => ["--param", `${k}=${typeof v === "string" ? v : JSON.stringify(v)}`]);
