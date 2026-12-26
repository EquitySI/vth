import { ApiError } from "../../design/contract/common";
import { argv } from "../../api/argv";
import { errorViewOf } from "../../api/errors";
import type { Transport } from "../../api/transport";
import type { AlertsList, AlertsQuery, AlertsReadResult } from "../../api/types";
import { listAlerts, readAlerts } from "../../features/alerts/api";

// The two calls of the Alerts screen (Spec 30 sections 14.7 and 14.8): `alerts list` and `alerts read`. A failure is an
// ApiError that carries the CLI's own code, so the screen can tell "this PC has no alerts" (FORBIDDEN_COMMAND) and "that
// alert was replaced" (ALERT_NOT_FOUND) from the rest.

export interface AlertsApi {
  list(query: AlertsQuery, signal?: AbortSignal): Promise<AlertsList>;
  /** One alert, or with `through` that alert and every older unread one. */
  read(id: string, through: boolean): Promise<AlertsReadResult>;
}

export function createAlertsApi(transport: Transport): AlertsApi {
  return {
    async list(query, signal) {
      try {
        return await listAlerts(transport, query, signal ? { signal } : undefined);
      } catch (error) {
        throw error instanceof ApiError ? error : new ApiError(errorViewOf(error, argv.alertsList(query)));
      }
    },
    async read(id, through) {
      try {
        return await readAlerts(transport, id, through);
      } catch (error) {
        throw error instanceof ApiError ? error : new ApiError(errorViewOf(error, argv.alertsRead(id, through)));
      }
    },
  };
}
