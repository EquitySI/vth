import type { IsoTime } from "./common";
import type { AccountRow, Challenge } from "./connectors";

// The venues a connection can be made to (UX-07c): who offers the connector, what the venue asks for and in which steps.
// The app serves the official connectors; a community connector (from an installed plugin) and the schema of a venue
// nobody has yet are drawn as examples. The form is drawn from the venue's own schema, never per venue.

export type VenueKind = "crypto_spot" | "crypto_perp" | "stock" | "futures";
/** Official: made by EquitySI. Community: a connector of an installed plugin. */
export type VenueSource = "official" | "community";
/** Ready: a connection can be added. Not installed: the package is missing. Needs setup: installed, but something is missing on this PC. */
export type VenueReadiness = "ready" | "not_installed" | "needs_setup";

/** The kinds of field a venue declares. `secret` and `password` are masked; `otp` is the code of a challenge. */
export type FieldKind = "text" | "password" | "secret" | "otp" | "select";

export interface VenueFieldOption {
  value: string;
  label: string;
}

export interface VenueField {
  name: string;
  label: string;
  kind: FieldKind;
  required: boolean;
  /** A regular expression the value must match; null for any. */
  pattern: string | null;
  help: string;
  placeholder: string;
  /** For `select`. */
  options?: VenueFieldOption[] | undefined;
}

export type VenueStep =
  | { id: "credentials"; fields: VenueField[] }
  /** The venue asks for a code: the ways it can send one, its length and how long it lives. */
  | { id: "challenge"; ways: { value: string; label: string }[]; digits: number; expires_s: number }
  | { id: "complete" };

export interface ConnectorVenue {
  id: string;
  name: string;
  kind: VenueKind;
  source: VenueSource;
  /** The plugin of a community connector (`owner/name`); null for an official one. */
  plugin: string | null;
  readiness: VenueReadiness;
  /** What the status is about: why a package or a setup is missing. Null when ready. */
  detail: string | null;
  /** The package to install; null when installed. */
  package: string | null;
  /** The connections made on it. */
  accounts: number;
  /** The label of its test environment ("Sandbox", "Paper"); null: the venue has none, live only. */
  test_mode: string | null;
  /** The steps of its form; null while its package is not installed: it lists no fields. */
  steps: VenueStep[] | null;
  /** Something the app does not serve yet: a community connector, or a form no venue has today. */
  example: boolean;
  /** A line before the fields (IBKR: the gateway runs on this PC). */
  note: string | null;
}

export type ConnectionMode = "live" | "test";

/** What the form sends to test or save a connection. */
export interface ConnectionRequest {
  venue: string;
  name: string;
  mode: ConnectionMode;
  /** By field name; a secret goes as typed and is never read back. */
  values: Record<string, string>;
}

export interface TestResult {
  ok: boolean;
  message: string;
}

/** `connectors add`: saved at once, or the venue asks for a code before the connection is complete. */
export type SaveOutcome = { kind: "saved"; account: AccountRow } | { kind: "challenge"; challenge: Challenge; draft: string };

/** A venue changed while the page was open: its package installed. The row is what it is now, its steps included. */
export type VenueEvent = { type: "venue"; venue: ConnectorVenue; at: IsoTime };

export interface ConnectorVenuesApi {
  venues: (signal?: AbortSignal) => Promise<ConnectorVenue[]>;
  /** Checks the credentials without saving them. Rejects with the problems of the fields it refuses. */
  test: (request: ConnectionRequest, signal?: AbortSignal) => Promise<TestResult>;
  save: (request: ConnectionRequest, signal?: AbortSignal) => Promise<SaveOutcome>;
  /** Rejects with OTP_WRONG (its message says the tries left) or OTP_EXPIRED. */
  verify: (draft: string, challenge: string, code: string, signal?: AbortSignal) => Promise<AccountRow>;
  resend: (draft: string, challenge: string, way: string, signal?: AbortSignal) => Promise<Challenge>;
  /** A package installs or a venue changes while the page is open. Returns the stop. */
  subscribe: (onEvent: (event: VenueEvent) => void) => () => void;
}
