import type { Decimal, IsoTime } from "./common";
import type { AccountStrategy } from "./strategies";

// The data of the account center (Spec 16 section 18.18, S-18) and Account detail with halt (section
// 18.19, S-19). Money limits, balances and prices are Decimal strings, shown as given and never
// re-rounded (D5 of Spec 33). The venue table is Spec 33 section 15.5, the sandbox and live split is
// Spec 34 section 12.

export type Environment = "SANDBOX" | "LIVE";
/** `unavailable`: no installed connector serves the account (its plugin was removed); it can only be removed. */
export type AccountStatus = "needs_auth" | "ready" | "halted" | "live" | "unavailable";
/** Why an account is unavailable, in the PC's words, and the plugin that would serve it again. */
export interface AccountUnavailable {
  reason: string;
  plugin: string;
}
export type ConnectorKind = "sandbox" | "live" | "test";

export interface ConnectorHalf {
  environment: Environment;
  side: "core" | "external";
  module: string;
  version: string;
}

/** One row of `connectors list` (`vt.connectors.list.v1`), with the additive fields of Spec 34 section 12.3. */
export interface ConnectorInfo {
  id: string;
  name: string;
  description: string;
  capabilities: { environments: Environment[]; order_types: ("MARKET" | "LIMIT")[] };
  halves: ConnectorHalf[];
  kind: ConnectorKind;
  /** The venue both `binance` and `binance-sandbox` belong to. */
  venue: string;
  installed: boolean;
  /** The package that ships a live connector that is not installed; null when it is installed. */
  install: string | null;
}

export type VenueGroup = "stock_brokers" | "crypto_exchanges";
/** `yes`: built or in the first connector; `later`: the venue offers it, vth adds it later; `no`: the venue does not. */
export type Capability = "yes" | "later" | "no";

/** One row of the additive `venues` array of `connectors list` (Spec 33 section 15.5): ten rows. */
export interface VenueRow {
  venue: string;
  name: string;
  group: VenueGroup;
  region: string;
  /** The sandbox connector id; null when the venue has no test environment. */
  sandbox: string | null;
  live: string;
  state: "built" | "planned";
  capabilities: { spot: Capability; perpetual: Capability; margin: Capability; short: Capability };
  market_data: { source: string | null; public: boolean };
}

/** `connectors list`: the connectors and the venue table. */
export interface ConnectorsList {
  connectors: ConnectorInfo[];
  venues: VenueRow[];
}

export interface AccountRow {
  /** "<connector>:<account>". */
  key: string;
  connector: string;
  account: string;
  environment: Environment;
  status: AccountStatus;
  live_enabled: boolean;
  halted: boolean;
  caps_currency: string | null;
  max_order_value: Decimal | null;
  max_orders_per_day: number | null;
  max_notional_per_day: Decimal | null;
  session: { present: boolean; expires_at: IsoTime | null };
  authenticated_at: IsoTime | null;
  updated_at: IsoTime;
  /** The version the account runs and a pending change (Spec 16 section 18.18); null: it never ran a version. */
  strategy: AccountStrategy | null;
  /** The last health check: ok, warning (a check failed) or unchecked. Left out: unchecked. */
  health?: AccountHealth | undefined;
  /** Set when `status` is `unavailable`. */
  unavailable?: AccountUnavailable | null | undefined;
}

/** What the last health check of an account found. */
export type AccountHealth = "ok" | "warning" | "unchecked";

/** The two commands together: what the account center is built from. */
export interface ConnectorsView extends ConnectorsList {
  accounts: AccountRow[];
}

// What the screen builds from `ConnectorsView` (Spec 16 section 18.18; the rules are in
// `screens/connectors/center.ts`).

export interface AccountCenterView {
  /** Always both groups, stock brokers first. */
  groups: VenueGroupView[];
  /** Accounts of every venue; 0 is the empty state. */
  accounts: number;
}

export interface VenueGroupView {
  group: VenueGroup;
  label: string;
  connected: number;
  /** Connected first, then built, then planned; by name within each. */
  venues: VenueCard[];
}

export interface VenueCard {
  venue: string;
  name: string;
  region: string;
  state: "connected" | "not_connected";
  /** The first reason that applies; null when connected. */
  reason: "planned" | "needs_auth" | "not_installed" | "no_account" | null;
  /** The environments of its connected accounts. */
  connected_env: Environment[];
  /** Null: the venue has no test environment. */
  sandbox: ConnectorSlot | null;
  live: ConnectorSlot;
  capabilities: VenueRow["capabilities"];
  market_data: VenueRow["market_data"];
  // `strategy` is of the account's row of `connectors accounts` (Spec 16 section 18.18): the card shows its version line.
  accounts: { key: string; account: string; environment: Environment; status: AccountStatus; strategy: AccountStrategy | null }[];
}

export interface ConnectorSlot {
  id: string;
  environment: Environment;
  /** False while the venue is planned. */
  built: boolean;
  /** False for a live connector whose package is missing. */
  installed: boolean;
  install: string | null;
}

/** A field `connectors add` asks for: the `FieldSpec` of Spec 33 section 3, as `connectors show <id>` returns it. */
export interface ConnectorField {
  name: string;
  label: string;
  kind: "text" | "password" | "secret" | "otp" | "select";
  required: boolean;
  /** Typed masked, stored encrypted and never shown again. */
  secret: boolean;
  /** A regular expression the value must match; null for any. */
  pattern: string | null;
  help: string;
  placeholder: string;
  /** The choices of a `select`, and the one used when nothing is chosen. */
  options?: string[] | undefined;
  default?: string | null | undefined;
}

export interface ConnectorForm {
  fields: ConnectorField[];
  /** GAP: Spec 33 section 15.2 notes in prose that IBKR takes no secret and that vth never sees its password; `connectors show`
   * returns no such text, so the form reads it from here. Null for a connector with nothing to add. */
  note: string | null;
}

/** `connectors add <connector> --account <name>` and one value per field of the connector: the connector decides the environment. */
export interface AddAccountRequest {
  connector: string;
  account: string;
  /** By `ConnectorField.name`. */
  fields: Record<string, string>;
}

export type ConnectorsEvent = {
  type: "account_status";
  key: string;
  status: AccountStatus;
  halted: boolean;
  updated_at: IsoTime;
};

export interface ConnectorsApi {
  /** `connectors list`: the connectors and the venue table. */
  list: (signal?: AbortSignal) => Promise<ConnectorsList>;
  /** `connectors accounts`. It fails on its own: the cards then stay with no state. */
  accounts: (signal?: AbortSignal) => Promise<AccountRow[]>;
  /** `connectors show <connector>`: the fields the Add account dialog asks for. */
  form: (connector: string, signal?: AbortSignal) => Promise<ConnectorForm>;
  /** Rejects with the command's `problems` (field and message) when an argument is refused; nothing is created then. */
  addAccount: (request: AddAccountRequest, signal?: AbortSignal) => Promise<AccountRow>;
  /** A status the PC reports while the screen is open (an account halted from another device). Returns the stop. */
  subscribe: (onEvent: (event: ConnectorsEvent) => void) => () => void;
}

// ------------------------------------------------------------------------------------------ account detail

/** Why a figure is null, by the name of its field: a reason of Spec 33 section 10.3 (`no_mark`, `stale_mark`, ...). */
export type UnknownFigures = Readonly<Record<string, string>>;

export interface AccountPosition {
  symbol: string;
  qty: Decimal;
  avg_price: Decimal;
  /** Null when the venue has no price of it. */
  market_price: Decimal | null;
  market_value: Decimal | null;
  // The figures of Spec 33 section 10.3; an older vth leaves them out.
  /** The size of `market_value`, without its sign. */
  notional?: Decimal | null | undefined;
  unrealized_pnl?: Decimal | null | undefined;
  /** When the mark was read. */
  mark_at?: IsoTime | null | undefined;
  /** Null: the venue gives no average price, and `avg_price` is not one. */
  average_source?: "venue" | null | undefined;
  unknown?: UnknownFigures | undefined;
}

/** The sums over the positions, in the account's currency. */
export interface AccountTotals {
  notional: Decimal | null;
  unrealized_pnl: Decimal | null;
  unknown: UnknownFigures;
}

/** The trading day of an account (`day` of `connectors account KEY --day`). */
export interface AccountDay {
  /** The day, `YYYY-MM-DD` in `timezone`. */
  date: string;
  timezone: string;
  realized_pnl: Decimal | null;
  total_pnl: Decimal | null;
  /** False: a fee is in another currency, and the figures are before fees. */
  fees_included: boolean | null;
  unknown: UnknownFigures;
}

/** `connectors account KEY --day`: balances, positions and the profit and loss of the day, read from the venue. */
export interface AccountSnapshot {
  currency: string;
  cash: Decimal;
  equity: Decimal;
  buying_power: Decimal;
  at: IsoTime;
  positions: AccountPosition[];
  /** Left out by an older vth. */
  totals?: AccountTotals | null | undefined;
  /** Left out by an older vth, and for a paired computer, which may not ask for it. */
  day?: AccountDay | null | undefined;
}

export interface OpenOrder {
  client_order_id: string;
  venue_order_id: string | null;
  symbol: string;
  side: "BUY" | "SELL";
  type: "MARKET" | "LIMIT";
  qty: Decimal;
  filled_qty: Decimal;
  limit_price: Decimal | null;
  status: string;
  updated_at: IsoTime;
}

export interface AccountFill {
  fill_id: string;
  client_order_id: string;
  symbol: string;
  side: "BUY" | "SELL";
  qty: Decimal;
  /** Null when the venue gave no price or no fee for this fill. */
  price: Decimal | null;
  fee: Decimal | null;
  fee_currency: string;
  at: IsoTime;
  /** `order`: the venue lists no executions, so the fill was taken from the order itself. */
  source?: string | null | undefined;
}

export interface DoctorCheck {
  name: string;
  ok: boolean;
  detail: string;
  /** What to do when the check fails; empty when it passed. */
  fix: string;
}

/** `live drift KEY` (`vt.live.drift.v1`). A null number is shown as - with its reason, never as 0. */
export interface DriftReport {
  alert: "ok" | "alert" | "unknown";
  weighted_bps: number | null;
  fill_rate: number | null;
  orders: number;
  sent: number;
  /** GAP: one reason for the block. Spec 16 section 18.19 shows a null value with its reason and its block has
   * no field for it; `vt.live.drift.v1` holds reasons per value (`fills.reasons`, Spec 33 section 10.2). */
  reason: string | null;
}

/** The account as the detail reads it: the row of `connectors accounts` and `can_halt` of section 18.19. */
export interface AccountHead extends AccountRow {
  /** False when the account is already halted (Spec 16 section 18.19): every other account can be halted. */
  can_halt: boolean;
  /** GAP: the row carries the connector id only; the name ("Binance Spot") comes from `connectors list`. */
  connector_name: string;
}

export type AccountEvent =
  | {
      type: "order_filled";
      /** The open order that left the book. */
      client_order_id: string;
      fill: AccountFill;
      snapshot: AccountSnapshot;
      drift: DriftReport;
    }
  | { type: "status"; head: AccountHead };

/** What an event of `connectors watch` says to read again: `orders` (the open orders, the fills, the drift) or `account` (the
 * account with its limits, the money and the holdings). An event carries no value. */
export type AccountPart = "orders" | "account";

/** Each read below loads and fails on its own: they call the venue or a journal separately (Spec 16 section 18.19). */
export interface AccountDetailApi {
  head: (key: string, signal?: AbortSignal) => Promise<AccountHead>;
  snapshot: (key: string, signal?: AbortSignal) => Promise<AccountSnapshot>;
  openOrders: (key: string, signal?: AbortSignal) => Promise<OpenOrder[]>;
  /** The newest `limit` fills. */
  fills: (key: string, limit: number, signal?: AbortSignal) => Promise<AccountFill[]>;
  doctor: (key: string, signal?: AbortSignal) => Promise<DoctorCheck[]>;
  /** Null: no drift report yet for this account. */
  drift: (key: string, signal?: AbortSignal) => Promise<DriftReport | null>;
  /** `connectors halt KEY`: the answer is the account, halted. Allowed on every platform (D-111). */
  halt: (key: string, signal?: AbortSignal) => Promise<AccountHead>;
  /** `connectors resume KEY`: PC only. */
  resume: (key: string, signal?: AbortSignal) => Promise<AccountHead>;
  /** Live changes while the page is open: an order fills, the status changes. Returns the stop. */
  subscribe: (key: string, onEvent: (event: AccountEvent) => void) => () => void;
  /** `connectors watch KEY`: the parts that changed, until the stop it returns. `onEnd` says that it ended by itself, with
   * false when the connector has no stream: only then does another try not help. */
  watch: (key: string, onChanged: (parts: AccountPart[]) => void, onEnd: (streams: boolean) => void) => () => void;
}

export interface ChallengeWay {
  value: string;
  label: string;
}

/** A code the venue asked for: the way it was sent, how many digits, when it ends. */
export interface Challenge {
  id: string;
  way: string;
  ways: ChallengeWay[];
  digits: number;
  expires_at: IsoTime;
}
