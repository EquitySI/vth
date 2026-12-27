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

export type VenueKind = "stock" | "crypto_spot" | "test";
export type VenueSource = "official" | "community";
export type VenueReadiness = "ready" | "needs_setup" | "not_installed";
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

/** One environment of a venue a connection can be made on: its connector and the fields its form declares. */
export interface VenueMode {
  connector: string;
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
  /** The label of its test environment; null when the venue has none. */
  test_mode: string | null;
  modes: Record<ConnectionMode, VenueMode | null>;
  /** The connectors of the venue whose plugin is not installed. */
  missing: MissingPlugin[];
  /** The modes whose connector has no right to order: it reads the account only. */
  readsOnly: ConnectionMode[];
}

/** A row of `connectors venues` (`services/connector_venues.py`). */
interface VenueWire {
  venue: string;
  name: string;
  group: string;
  region: string;
  sandbox: string | null;
  live: string;
  readiness: VenueReadiness;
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
}

const modeOfEnvironment = (environment: Environment): ConnectionMode => (environment === "LIVE" ? "live" : "test");
/** A package has the id `owner.name` in the catalog. */
const catalogId = (plugin: string): string => plugin.replace("/", ".");

const asks = (steps: readonly AuthStep[]): boolean => steps.some((step) => step.kind === "challenge");
const modeOf = (connector: string, fields: FieldSpec[], steps: AuthStep[]): VenueMode => ({ connector, fields, asks: asks(steps) });

export function venueOf(row: VenueWire): ConnectorVenue {
  const live = row.readiness === "not_installed" ? null : modeOf(row.live, row.fields, row.auth_steps);
  const test = row.sandbox && (row.sandbox_fields.length > 0 || row.sandbox_auth_steps.length > 0) ? modeOf(row.sandbox, row.sandbox_fields, row.sandbox_auth_steps) : null;
  return {
    id: row.venue,
    name: row.name,
    kind: row.group === "stock_brokers" ? "stock" : "crypto_spot",
    source: row.tier,
    plugin: row.tier === "community" ? row.owner : null,
    region: row.region,
    readiness: row.readiness,
    detail: row.detail,
    package: row.package,
    accounts: row.accounts,
    test_mode: test ? "Sandbox" : null,
    modes: { live, test },
    missing: (row.missing ?? []).map(({ connector, environment, plugin, listed, message }) => ({ mode: modeOfEnvironment(environment), connector, plugin: catalogId(plugin), listed, message })),
    readsOnly: (row.reads_only ?? []).map(modeOfEnvironment),
  };
}

/** A bundled test connector (`fake`, `fake-otp`): no venue row, no network, no money. */
export function testVenueOf(descriptor: Descriptor, accounts: number): ConnectorVenue {
  return {
    id: descriptor.id,
    name: descriptor.name,
    kind: "test",
    source: "official",
    plugin: null,
    region: "No network, no money",
    readiness: accounts > 0 ? "ready" : "needs_setup",
    detail: accounts > 0 ? null : "No account yet: add one.",
    package: null,
    accounts,
    test_mode: "Test",
    modes: { live: null, test: modeOf(descriptor.id, descriptor.fields, descriptor.auth_steps) },
    missing: [],
    readsOnly: [],
  };
}

/** The connector a connection is made on, for the mode chosen. */
export const modeFor = (venue: ConnectorVenue | undefined, mode: ConnectionMode): VenueMode | null => venue?.modes[mode] ?? null;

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
    const tests = list.connectors.filter((descriptor) => descriptor.kind === "test" && descriptor.installed !== false);
    const used = (id: string) => accounts.filter((account) => account.connector === id).length;
    return [...venues.venues.map(venueOf), ...tests.map((descriptor) => testVenueOf(descriptor, used(descriptor.id)))];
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
export const signedIn = (account: AccountView): boolean => accountStatus(account) !== "needs_auth";
