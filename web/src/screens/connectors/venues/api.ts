import { accountStatus, commandCall, fieldsBody, type AccountView, type AuthStep, type ChangeResult, type Descriptor, type Environment, type FieldSpec } from "../../../api/connectors";
import { ApiError } from "../../../design/contract/common";
import { connectApi, type ConnectOutcome } from "../connect";
import { challengeOf, type Challenge, type CodeEntry } from "../otp";

// The calls of /live/connectors (the venues): `connectors venues` and `connectors list` for the rows, and `connectors add`,
// `auth` and `remove` for a new connection. Secrets go to the service on stdin only (`--fields-file -`), never in the
// arguments, the address or the browser's storage, and nothing here keeps them after the call.
//
// Test before save: `connectors test` signs in once with the fields and keeps nothing (no account, no secret, no draft).
// Save is `connectors add --verify`: the account is kept only once the venue accepted the credentials, with the code step
// the venue asks for next.

export type VenueKind = "stock" | "crypto_spot" | "test" | "unknown";
export type VenueSource = "official" | "community";
/** `not_loaded`: the plugin is installed and could not be loaded; `detail` is its error. */
export type VenueReadiness = "ready" | "needs_setup" | "not_installed" | "not_loaded";
export type ConnectionMode = "live" | "test";

/** The plugin of a connector of the venue that is not installed (`services/plugin_starter.py`). */
export interface MissingPlugin {
  mode: ConnectionMode;
  connector: string;
  /** Its id in the catalog, as the install section lists it. */
  plugin: string;
  /** False while the catalog does not list it yet: there is no install to offer. */
  listed: boolean;
  /** "The connector 'x' is in the plugin 'y'. Run: ..." */
  message: string;
}

/** One installed connector of a venue: test money or real money, and the fields its form declares. */
export interface VenueConnector {
  connector: string;
  mode: ConnectionMode;
  fields: FieldSpec[];
  /** The venue asks for a code after the credentials. */
  asks: boolean;
}

export interface ConnectorVenue {
  id: string;
  name: string;
  kind: VenueKind;
  source: VenueSource;
  /** The owner of a community connector; null for an official one. */
  plugin: string | null;
  region: string;
  readiness: VenueReadiness;
  /** Why it is not ready; null when ready. */
  detail: string | null;
  /** The package to install for live; null when installed. */
  package: string | null;
  accounts: number;
  /** Its installed connectors, as the server lists them: those with test money first. */
  connectors: VenueConnector[];
  /** The connectors of the venue whose plugin is not installed. */
  missing: MissingPlugin[];
  /** The modes whose connector has no right to order: it reads the account only. */
  readsOnly: ConnectionMode[];
  /** Its package was installed after vth started: nothing to install, and no connector until a restart. */
  restart?: boolean | undefined;
}

/** A row of `connectors venues` (`services/connector_venues.py`). */
interface VenueWire {
  venue: string;
  name: string;
  group: string;
  region: string;
  sandbox: string | null;
  live: string;
  readiness: Exclude<VenueReadiness, "not_loaded">;
  detail: string | null;
  package: string | null;
  accounts: number;
  fields: FieldSpec[];
  auth_steps: AuthStep[];
  sandbox_fields: FieldSpec[];
  sandbox_auth_steps: AuthStep[];
  owner: string | null;
  tier: VenueSource;
  /** An older server leaves these two out. */
  missing?: { connector: string; environment: Environment; plugin: string; listed: boolean; message: string }[];
  reads_only?: Environment[];
  restart_pending?: boolean;
}

const modeOfEnvironment = (environment: Environment): ConnectionMode => (environment === "LIVE" ? "live" : "test");
/** A package has the id `owner.name` in the catalog. */
const catalogId = (plugin: string): string => plugin.replace("/", ".");

const asks = (steps: readonly AuthStep[]): boolean => steps.some((step) => step.kind === "challenge");
/** The words of a venue that needs nothing but its first connection, as the server says them. */
export const NO_ACCOUNT = "No account yet: add one.";
const RESTART = "Installed. Restart vth to load it.";
const connectorOf = (connector: string, mode: ConnectionMode, fields: FieldSpec[], steps: readonly AuthStep[]): VenueConnector => ({ connector, mode, fields, asks: asks(steps) });
const ofDescriptor = (d: Descriptor): VenueConnector => connectorOf(d.id, d.kind === "live" ? "live" : "test", d.fields, d.auth_steps);
const testFirst = (rows: VenueConnector[]): VenueConnector[] => [...rows.filter((row) => row.mode === "test"), ...rows.filter((row) => row.mode === "live")];

/** A venue of the server's table. `others` are the installed connectors the list has for it beside the two of its row (a
 * second test system of the venue): they are offered as the server lists them. */
export function venueOf(row: VenueWire, others: readonly Descriptor[] = []): ConnectorVenue {
  const connectors: VenueConnector[] = [];
  if (row.sandbox && (row.sandbox_fields.length > 0 || row.sandbox_auth_steps.length > 0)) {
    connectors.push(connectorOf(row.sandbox, "test", row.sandbox_fields, row.sandbox_auth_steps));
  }
  connectors.push(...others.map(ofDescriptor));
  if (row.readiness !== "not_installed") {
    connectors.push(connectorOf(row.live, "live", row.fields, row.auth_steps));
  }
  // The row's word is about its live connector: a venue whose test connector is installed can be used, so it is not
  // "not installed" beside a working connection. What is missing is still said, and offered to install.
  const usable = row.readiness === "not_installed" && connectors.length > 0;
  // Its package was installed after vth started: there is nothing to install, and vth has to be started again.
  const restart = row.restart_pending === true && row.readiness === "not_installed" && !usable;
  const readiness = restart ? "needs_setup" : usable ? (row.accounts > 0 ? "ready" : "needs_setup") : row.readiness;
  return {
    id: row.venue,
    name: row.name,
    kind: row.group === "stock_brokers" ? "stock" : "crypto_spot",
    source: row.tier,
    plugin: row.tier === "community" ? row.owner : null,
    region: row.region,
    readiness,
    detail: restart ? RESTART : usable ? (readiness === "ready" ? null : NO_ACCOUNT) : row.detail,
    package: row.package,
    accounts: row.accounts,
    connectors: testFirst(connectors),
    missing: (row.missing ?? []).map(({ connector, environment, plugin, listed, message }) => ({ mode: modeOfEnvironment(environment), connector, plugin: catalogId(plugin), listed, message })),
    readsOnly: (row.reads_only ?? []).map(modeOfEnvironment),
    restart,
  };
}

/** A venue the server's table does not have, from the installed connectors the list gives for it: a plugin's own venue, or
 * a bundled test connector (`fake`, `fake-otp`), which has no network and no money. */
export function pluginVenueOf(id: string, descriptors: readonly Descriptor[], accounts: number): ConnectorVenue {
  const first = descriptors.find((d) => d.kind === "live") ?? descriptors[0];
  const test = first?.kind === "test";
  const source = first?.tier ?? "official";
  return {
    id,
    name: first?.name ?? id,
    kind: test ? "test" : first?.capabilities.markets.some((market) => /crypto/i.test(market)) ? "crypto_spot" : "stock",
    source,
    plugin: source === "community" ? (first?.owner ?? null) : null,
    region: test ? "No network, no money" : "",
    readiness: accounts > 0 ? "ready" : "needs_setup",
    detail: accounts > 0 ? null : NO_ACCOUNT,
    package: null,
    accounts,
    connectors: testFirst(descriptors.map(ofDescriptor)),
    missing: [],
    readsOnly: [],
  };
}

/** A connector plugin that is installed and could not be loaded: none of its connectors is served, and the row says why. */
export const brokenVenueOf = (d: Descriptor): ConnectorVenue => ({
  id: d.id,
  name: d.name,
  kind: "unknown",
  source: d.tier ?? "community",
  plugin: d.tier === "official" ? null : (d.owner ?? null),
  region: "",
  readiness: "not_loaded",
  detail: d.error ?? null,
  package: null,
  accounts: 0,
  connectors: [],
  missing: [],
  readsOnly: [],
});

/** Every row of the page: the table's venues, the venues only a plugin has, the bundled test connectors, then the plugins
 * that could not be loaded. No venue is known here: all of it is what the server lists. */
export function venuesOf(rows: readonly VenueWire[], list: readonly Descriptor[], accounts: readonly AccountView[]): ConnectorVenue[] {
  const installed = list.filter((d) => !d.error && d.installed !== false);
  const venueIdOf = (d: Descriptor) => d.venue ?? d.id;
  const known = new Set(rows.map((row) => row.venue));
  const own = [...new Set(installed.map(venueIdOf).filter((id) => !known.has(id)))].map((id) => {
    const descriptors = installed.filter((d) => venueIdOf(d) === id);
    return pluginVenueOf(id, descriptors, accounts.filter((account) => descriptors.some((d) => d.id === account.connector)).length);
  });
  return [
    ...rows.map((row) => venueOf(row, installed.filter((d) => venueIdOf(d) === row.venue && d.id !== row.live && d.id !== row.sandbox))),
    ...own.filter((venue) => venue.kind !== "test"),
    ...own.filter((venue) => venue.kind === "test"),
    ...list.filter((d) => d.error).map(brokenVenueOf),
  ];
}

/** The installed connector of the venue with this id; null when it has none. */
export const connectorFor = (venue: ConnectorVenue | undefined, connector: string): VenueConnector | null =>
  venue?.connectors.find((item) => item.connector === connector) ?? null;

/** What the form sends to test or save a connection. Values are as typed; none is read back. */
export interface ConnectionRequest {
  venue: string;
  connector: string;
  name: string;
  values: Record<string, string>;
}

export type TestResult = { ok: boolean; message: string };

/** Saved and signed in, or saved while the venue asks for a code. A refused sign-in saves nothing: `save` rejects. */
export type SaveOutcome = { kind: "saved"; account: AccountView } | { kind: "challenge"; challenge: Challenge; key: string };

export interface ConnectorVenuesApi {
  venues: (signal?: AbortSignal) => Promise<ConnectorVenue[]>;
  /** The names in use: a new connection never takes one. */
  taken: (signal?: AbortSignal) => Promise<string[]>;
  /** `connectors test`: signs in once with the fields and keeps nothing. Rejects with the venue's refusal. */
  test: (request: ConnectionRequest) => Promise<TestResult>;
  save: (request: ConnectionRequest) => Promise<SaveOutcome>;
  verify: (key: string, entry: CodeEntry) => Promise<ConnectOutcome>;
  resend: (key: string, entry: CodeEntry) => Promise<Challenge>;
}

/** `connectors add CONNECTOR --account NAME --verify`, the fields on stdin: kept only once the venue accepted them. */
const add = (request: ConnectionRequest) => {
  const body = fieldsBody(request.values);
  return commandCall<VerifiedAdd>(
    ["connectors", "add", request.connector, "--account", request.name, "--verify", ...(body ? ["--fields-file", "-"] : [])],
    body,
  );
};

/** The venue's answers to a sign-in that are a failed test, not a test that did not run. */
const REFUSALS = new Set(["CONNECTOR_AUTH_FAILED", "CONNECTOR_AUTH_REQUIRED", "CONNECTOR_RATE_LIMITED"]);

/** What `connectors add --verify` answers: the account, and the code step the venue asks for next (null: signed in). */
type VerifiedAdd = ChangeResult & { step?: AuthStep | null };

async function accountsNow(): Promise<AccountView[]> {
  return (await commandCall<{ accounts: AccountView[] }>(["connectors", "accounts"])).accounts;
}

export const connectorVenuesApi: ConnectorVenuesApi = {
  async venues() {
    const [venues, list, accounts] = await Promise.all([
      commandCall<{ venues: VenueWire[] }>(["connectors", "venues"]),
      commandCall<{ connectors: Descriptor[] }>(["connectors", "list"]),
      accountsNow(),
    ]);
    return venuesOf(venues.venues, list.connectors, accounts);
  },
  async taken() {
    return (await accountsNow()).map((account) => account.key);
  },
  async test(request) {
    const body = fieldsBody(request.values);
    let result: { authenticated: boolean; step: AuthStep | null };
    try {
      result = await commandCall<{ authenticated: boolean; step: AuthStep | null }>(
        ["connectors", "test", request.connector, "--account", request.name, ...(body ? ["--fields-file", "-"] : [])],
        body,
      );
    } catch (error) {
      // The venue's no is the test's answer; a field the command refused is said under that field.
      if (error instanceof ApiError && REFUSALS.has(error.view.code)) {
        return { ok: false, message: error.view.message };
      }
      throw error;
    }
    return {
      ok: true,
      message: result.authenticated
        ? "The venue accepted the credentials. Nothing was kept: save to add the connection."
        : "The venue accepted the credentials and asks for a code, which Save asks for. Nothing was kept.",
    };
  },
  async save(request) {
    const done = await add(request);
    if (done.step && done.step.kind === "challenge") {
      return { kind: "challenge", challenge: challengeOf(done.step), key: done.key };
    }
    const account = done.account ?? (await accountsNow()).find((row) => row.key === done.key);
    if (!account) {
      throw new ApiError({ code: "NOT_FOUND", message: `${done.key} was saved but is not listed. Refresh the page.`, problems: [], retryable: true, command: "connectors accounts" });
    }
    return { kind: "saved", account };
  },
  verify: (key, entry) => connectApi.verify(key, entry),
  resend: (key, entry) => connectApi.resend(key, entry),
};

/** Whether a saved account signed in (its status reads as on the accounts page). */
export const signedIn = (account: AccountView): boolean => !["needs_auth", "unavailable"].includes(accountStatus(account));
