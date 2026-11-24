/**
 * Typed calls for the connector read surface (Spec 33 D11, Spec 30 section 6.4).
 *
 * Every function sends exactly one argv through the shared `Transport` against `/api/v1/cli`
 * and returns the envelope's `data` (or throws `CommandError` for an `ok: false` envelope).
 * `argv.ts` owns the literals; this module never builds a write path.
 */
import { argv } from "../../api/argv";
import { RemoteError, unwrap } from "../../api/errors";
import type { Envelope, Transport } from "../../api/transport";
import type {
  ConnectorAccount,
  ConnectorAccounts,
  ConnectorDescriptor,
  ConnectorDoctor,
  ConnectorFillsPage,
  ConnectorInstruments,
  ConnectorOrders,
  ConnectorSnapshot,
} from "../../api/types";

async function read<T>(transport: Transport, args: string[]): Promise<T> {
  const envelope = await transport.run(args);
  return unwrap<T>(envelope as Envelope<T>);
}

export async function listConnectors(transport: Transport): Promise<ConnectorDescriptor[]> {
  const data = await read<{ connectors: ConnectorDescriptor[] }>(
    transport,
    argv.connectorsList()
  );
  return data.connectors;
}

export async function showConnector(
  transport: Transport,
  id: string
): Promise<ConnectorDescriptor> {
  return read<ConnectorDescriptor>(transport, argv.connectorsShow(id));
}

/** Every account of the paired home, redacted; needs no venue call. */
export async function listAccounts(transport: Transport): Promise<ConnectorAccount[]> {
  const data = await read<ConnectorAccounts>(transport, argv.connectorsAccounts());
  return data.accounts;
}

export async function getDoctor(transport: Transport, key: string): Promise<ConnectorDoctor> {
  return read<ConnectorDoctor>(transport, argv.connectorsDoctor(key));
}

export async function getAccount(
  transport: Transport,
  key: string
): Promise<ConnectorSnapshot> {
  return read<ConnectorSnapshot>(transport, argv.connectorsAccount(key));
}

export async function getInstruments(
  transport: Transport,
  target: string,
  search?: string
): Promise<ConnectorInstruments> {
  return read<ConnectorInstruments>(
    transport,
    argv.connectorsInstruments(target, search)
  );
}

export async function getOrders(
  transport: Transport,
  key: string,
  openOnly = true
): Promise<ConnectorOrders> {
  return read<ConnectorOrders>(transport, argv.connectorsOrders(key, openOnly));
}

export async function getFills(
  transport: Transport,
  key: string,
  since?: string | null
): Promise<ConnectorFillsPage> {
  return read<ConnectorFillsPage>(transport, argv.connectorsFills(key, since));
}

/** A refused argv as the remote scope reports it (HTTP 403, Spec 30 section 3.3). */
export interface ScopeRefusal {
  code: "FORBIDDEN_COMMAND";
  command: string;
  reason: string;
  message: string;
  /** The exact thing to change on the PC, shown verbatim next to the code. */
  fix: string;
}

/**
 * The `FORBIDDEN_COMMAND` shape of a scope refusal, or `null` for any other failure.
 * The screen shows `code` and `fix` verbatim instead of a spinner or a generic error.
 */
export function scopeRefusal(error: unknown): ScopeRefusal | null {
  if (!(error instanceof RemoteError) || error.kind !== "FORBIDDEN_COMMAND") {
    return null;
  }
  const command = error.details.command || "";
  const reason = error.details.reason || "command";
  const name = command || "this command";
  return {
    code: "FORBIDDEN_COMMAND",
    command,
    reason,
    message: error.message,
    fix: `Fix: add "${name}" to the PC remote allow-list (MOBILE, Spec 30 section 4.1) and restart 'pbt serve --remote'.`,
  };
}
