/**
 * Typed calls for the alerts (Spec 30 sections 14.7 and 14.8).
 *
 * Each function sends one argv through the shared `Transport` to the paired PC and returns the
 * envelope's `data`, or throws `CommandError` for an `ok: false` envelope (`ALERT_NOT_FOUND`,
 * `CONFIG_ERROR`) and `RemoteError` for a refused or failed call. `argv.ts` owns the literals.
 * Nothing is stored: the answers live in the app's memory.
 */
import { argv } from "../../api/argv";
import { CommandError, RemoteError, unwrap } from "../../api/errors";
import type { Envelope, RunOptions, Transport } from "../../api/transport";
import type { AlertsList, AlertsQuery, AlertsReadResult } from "../../api/types";

/** `alerts list`; `limit: 0` answers the counts with no items (the badge's call). */
export async function listAlerts(
  transport: Transport,
  query: AlertsQuery,
  options?: RunOptions
): Promise<AlertsList> {
  const envelope = await transport.run(argv.alertsList(query), options);
  return unwrap<AlertsList>(envelope as Envelope<AlertsList>);
}

/** `alerts read`: one alert, or with `through` that alert and every older unread one. */
export async function readAlerts(
  transport: Transport,
  id: string,
  through: boolean,
  options?: RunOptions
): Promise<AlertsReadResult> {
  const envelope = await transport.run(argv.alertsRead(id, through), options);
  return unwrap<AlertsReadResult>(envelope as Envelope<AlertsReadResult>);
}

/** The PC runs a vth without alerts: its allow-list refused the command (403). */
export function isForbidden(error: unknown): boolean {
  return error instanceof RemoteError && error.kind === "FORBIDDEN_COMMAND";
}

/** The alert was deleted by retention or replaced by a newer one of its kind and object. */
export function isAlertNotFound(error: unknown): boolean {
  return error instanceof CommandError && error.code === "ALERT_NOT_FOUND";
}
