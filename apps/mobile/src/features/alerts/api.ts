/**
 * The read of the alerts' counts (Spec 30 section 14.7).
 *
 * Each function sends one argv through the shared `Transport` to the paired PC and returns the
 * envelope's `data`, or throws `CommandError` for an `ok: false` envelope (`ALERT_NOT_FOUND`,
 * `CONFIG_ERROR`) and `RemoteError` for a refused or failed call. `argv.ts` owns the literals.
 * Nothing is stored: the answers live in the app's memory.
 */
import { argv } from "../../api/argv";
import { RemoteError, unwrap } from "../../api/errors";
import type { Envelope, RunOptions, Transport } from "../../api/transport";
import type { AlertsList, AlertsQuery } from "../../api/types";

/** `alerts list`; `limit: 0` answers the counts with no items (the badge's call). */
export async function listAlerts(
  transport: Transport,
  query: AlertsQuery,
  options?: RunOptions
): Promise<AlertsList> {
  const envelope = await transport.run(argv.alertsList(query), options);
  return unwrap<AlertsList>(envelope as Envelope<AlertsList>);
}

/** The PC runs a vth without alerts: its allow-list refused the command (403). */
export function isForbidden(error: unknown): boolean {
  return error instanceof RemoteError && error.kind === "FORBIDDEN_COMMAND";
}
