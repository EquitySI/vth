/**
 * Typed calls for the connector read surface (Spec 33 D11, Spec 30 section 6.4).
 *
 * Every function sends exactly one argv through the shared `Transport` against `/api/v1/cli`
 * and returns the envelope's `data` (or throws `CommandError` for an `ok: false` envelope).
 * `argv.ts` owns the literals. The one write is `haltAccount` (Spec 30 section 13.2): it sends
 * `connectors halt` and nothing else; resume, enable, disable, submit and cancel have no call here.
 */
import { argv } from "../../api/argv";
import { CommandError, RemoteError, unwrap } from "../../api/errors";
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

/** The change document of `vt.connectors.change.v1`; `account` is the redacted account view. */
export interface ConnectorChange {
  action: string;
  key: string;
  account: ConnectorAccount | null;
  removed: boolean;
  canceled: boolean;
  client_order_id: string | null;
  reason: string | null;
}

/**
 * Halt one account from this device: one `connectors halt` call whose reason names the device.
 * It resolves only when the PC says this account is halted (`action` "halt", the same key and
 * `account.halted` true) and throws otherwise, so the screen never shows a halt that is not
 * confirmed. A failure is a `CommandError` (the CLI's message and problems) or a `RemoteError`.
 */
export async function haltAccount(
  transport: Transport,
  key: string,
  deviceName: string
): Promise<ConnectorChange> {
  const change = await read<ConnectorChange>(transport, argv.connectorsHalt(key, deviceName));
  if (change.action !== "halt" || change.key !== key || change.account?.halted !== true) {
    throw new CommandError("HALT_NOT_CONFIRMED", `The PC did not report ${key} as halted.`, [
      "Check the account on the PC.",
    ]);
  }
  return change;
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
    fix: `Fix: add "${name}" to the PC remote allow-list (MOBILE, Spec 30 section 4.1) and restart 'vth serve --remote'.`,
  };
}
