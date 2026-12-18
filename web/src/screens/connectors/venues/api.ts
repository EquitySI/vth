import { accountStatus, commandCall, fieldsBody, type AccountView, type AuthStep, type ChangeResult, type Descriptor, type FieldSpec } from "../../../api/connectors";
import { ApiError } from "../../../design/contract/common";
import { connectApi, type ConnectOutcome } from "../connect";
import type { Challenge, CodeEntry } from "../otp";

// The calls of /live/connectors (the venues): `connectors venues` and `connectors list` for the rows, and `connectors add`,
// `auth` and `remove` for a new connection. Secrets go to the service on stdin only (`--fields-file -`), never in the
// arguments, the address or the browser's storage, and nothing here keeps them after the call.
//
// Test before save: no command checks credentials without storing them, so Test adds a draft account under a generated
// name no account has, signs it in with the stored fields (the venue's own host, as Connect does), and removes that draft
// at once, whatever the venue said. A draft that could not be removed is said by its name so the person can delete it.

export type VenueKind = "stock" | "crypto_spot" | "test";
export type VenueSource = "official" | "community";
export type VenueReadiness = "ready" | "needs_setup" | "not_installed";
export type ConnectionMode = "live" | "test";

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
}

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

export type TestResult = { ok: boolean; message: string; draft: string; left: boolean };

/** Saved and signed in, saved while the venue refused the sign-in (the account page signs it in later), or saved while the
 * venue asks for a code. */
export type SaveOutcome = { kind: "saved"; account: AccountView; refused: string | null } | { kind: "challenge"; challenge: Challenge; key: string };

export interface ConnectorVenuesApi {
  venues: (signal?: AbortSignal) => Promise<ConnectorVenue[]>;
  /** The names in use: a new connection and a draft never take one. */
  taken: (signal?: AbortSignal) => Promise<string[]>;
  /** Test on a draft account named `draft` (see `draftName`); the draft is removed before the answer. */
  test: (request: ConnectionRequest, draft: string) => Promise<TestResult>;
  save: (request: ConnectionRequest) => Promise<SaveOutcome>;
  verify: (key: string, entry: CodeEntry) => Promise<ConnectOutcome>;
  resend: (key: string, entry: CodeEntry) => Promise<Challenge>;
  /** `connectors remove KEY --yes`: only ever a draft this page made. */
  remove: (key: string) => Promise<void>;
}

/** A name for a test draft that no account has: `draft-` and a random part, checked against the names in use. */
export function draftName(taken: readonly string[], connector: string, random: () => number = Math.random): string {
  for (let tries = 0; tries < 100; tries += 1) {
    const name = `draft-${Math.floor(random() * 36 ** 8)
      .toString(36)
      .padStart(8, "0")}`;
    if (!taken.includes(`${connector}:${name}`) && !taken.includes(name)) {
      return name;
    }
  }
  throw new ApiError({ code: "DRAFT_NAME", message: "No free name for a test draft was found. Try again.", problems: [], retryable: true, command: null });
}

const add = (request: ConnectionRequest, account: string) => {
  const body = fieldsBody(request.values);
  return commandCall<ChangeResult>(["connectors", "add", request.connector, "--account", account, ...(body ? ["--fields-file", "-"] : [])], body);
};

const remove = async (key: string): Promise<void> => {
  await commandCall<ChangeResult>(["connectors", "remove", key, "--yes"]);
};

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
  async test(request, name) {
    const draft = `${request.connector}:${name}`;
    // `connectors add` refuses a name that exists, so a draft never replaces an account.
    await add(request, name);
    let result: { ok: boolean; message: string };
    try {
      const outcome = await connectApi.connect(draft);
      result =
        outcome.kind === "connected"
          ? { ok: true, message: "The venue accepted the credentials. Nothing was kept: save to add the connection." }
          : { ok: true, message: "The venue accepted the credentials and asks for a code, which Save asks for. Nothing was kept." };
    } catch (error) {
      result = { ok: false, message: error instanceof ApiError ? error.view.message : "The venue did not answer." };
    }
    try {
      await remove(draft);
      return { ...result, draft, left: false };
    } catch {
      return { ...result, draft, left: true };
    }
  },
  async save(request) {
    const done = await add(request, request.name);
    let outcome: ConnectOutcome;
    try {
      outcome = await connectApi.connect(done.key);
    } catch (error) {
      const account = done.account ?? (await accountsNow()).find((row) => row.key === done.key);
      if (!account) {
        throw error;
      }
      return { kind: "saved", account, refused: error instanceof ApiError ? error.view.message : "The venue did not answer." };
    }
    if (outcome.kind === "challenge") {
      return { kind: "challenge", challenge: outcome.challenge, key: done.key };
    }
    return { kind: "saved", account: outcome.account, refused: null };
  },
  verify: (key, entry) => connectApi.verify(key, entry),
  resend: (key, entry) => connectApi.resend(key, entry),
  remove,
};

/** Whether a saved account signed in (its status reads as on the accounts page). */
export const signedIn = (account: AccountView): boolean => accountStatus(account) !== "needs_auth";
