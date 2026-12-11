import type {
  AccountRow,
  Capability,
  ConnectorInfo,
  ConnectorSlot,
  ConnectorsView,
  Environment,
  VenueCard,
  VenueGroup,
  VenueRow,
} from "../../design/contract/connectors";

// The account center of Spec 16 section 18.18, built from the two commands `connectors list` and
// `connectors accounts`: no new command is sent, so the tablet and the phone read it too. The rules
// are the spec's; the tests in center.test.ts walk each one.

/** The two groups of the venue table, and the third that holds the accounts of the bundled test connectors (`fake`,
 * `fake-otp`): it exists only while such an account does. */
export type GroupKey = VenueGroup | "test_connectors";

export const GROUP_LABEL: Record<GroupKey, string> = {
  stock_brokers: "Stock brokers",
  crypto_exchanges: "Crypto exchanges",
  test_connectors: "Test connectors",
};

/** An account as its card lists it: with the connector it sits under (see `placedUnder`). */
export type PlacedAccount = VenueCard["accounts"][number] & { connector: string };

/** A venue card, its accounts placed by their own environment. `test`: a bundled test connector, which has no venue row. */
export type PlacedCard = Omit<VenueCard, "accounts"> & { accounts: PlacedAccount[]; test: boolean };

export interface PlacedGroup {
  group: GroupKey;
  label: string;
  connected: number;
  venues: PlacedCard[];
}

export interface PlacedCenter {
  groups: PlacedGroup[];
  accounts: number;
}

const GROUPS: VenueGroup[] = ["stock_brokers", "crypto_exchanges"];

/** An account that makes its venue Connected: halted keeps the venue connected. */
export function connects(account: Pick<AccountRow, "status">): boolean {
  return account.status === "ready" || account.status === "live" || account.status === "halted";
}

function slotOf(id: string | null, environment: Environment, built: boolean, connectors: readonly ConnectorInfo[]): ConnectorSlot | null {
  if (id === null) {
    return null;
  }
  const connector = connectors.find((item) => item.id === id);
  return { id, environment, built, installed: built && (connector?.installed ?? false), install: connector?.install ?? null };
}

/** The venue an account belongs to: the `venue` of its connector. */
function venueOf(account: AccountRow, connectors: readonly ConnectorInfo[]): string {
  return connectors.find((item) => item.id === account.connector)?.venue ?? account.connector.replace(/-sandbox$/, "");
}

/** The connector an account is listed under. An account made before the split (Spec 34 section 12.4) has a venue id such as
 * `bybit` for its connector and `SANDBOX` for its environment: it is test money, so it sits under the venue's sandbox
 * connector (`bybit-sandbox`), never on the venue's live row. Everything else sits under its own connector. */
export function placedUnder(account: Pick<AccountRow, "connector" | "environment">, row: Pick<VenueRow, "live" | "sandbox"> | undefined): string {
  return row?.sandbox && account.environment === "SANDBOX" && account.connector === row.live ? row.sandbox : account.connector;
}

function cardOf(row: VenueRow, view: ConnectorsView): PlacedCard {
  const built = row.state === "built";
  const accounts = view.accounts.filter((account) => venueOf(account, view.connectors) === row.venue);
  const sandbox = slotOf(row.sandbox, "SANDBOX", built, view.connectors);
  const live = slotOf(row.live, "LIVE", built, view.connectors) ?? { id: row.live, environment: "LIVE" as const, built, installed: false, install: null };
  const connected = accounts.some(connects);
  let reason: VenueCard["reason"] = null;
  if (!connected) {
    if (!built) {
      reason = "planned";
    } else if (accounts.length > 0) {
      reason = "needs_auth";
    } else if (!(sandbox?.installed ?? false) && !live.installed) {
      reason = "not_installed";
    } else {
      reason = "no_account";
    }
  }
  const environments: Environment[] = ["SANDBOX", "LIVE"];
  return {
    venue: row.venue,
    name: row.name,
    region: row.region,
    state: connected ? "connected" : "not_connected",
    reason,
    connected_env: environments.filter((environment) => accounts.some((account) => connects(account) && account.environment === environment)),
    sandbox,
    live,
    capabilities: row.capabilities,
    market_data: row.market_data,
    accounts: accounts.map((account) => ({
      key: account.key,
      account: account.account,
      environment: account.environment,
      status: account.status,
      strategy: account.strategy,
      connector: placedUnder(account, row),
    })),
    test: false,
  };
}

/** One card for a bundled test connector that holds accounts: no venue row, no capabilities, nothing to install. */
function testCardOf(venue: string, view: ConnectorsView): PlacedCard {
  const accounts = view.accounts.filter((account) => venueOf(account, view.connectors) === venue);
  const connected = accounts.some(connects);
  const environments: Environment[] = ["SANDBOX", "LIVE"];
  const slot = (environment: Environment): ConnectorSlot => ({ id: venue, environment, built: true, installed: true, install: null });
  return {
    venue,
    name: view.connectors.find((item) => item.venue === venue)?.name ?? venue,
    region: "No network, no money",
    state: connected ? "connected" : "not_connected",
    reason: connected ? null : "needs_auth",
    connected_env: environments.filter((environment) => accounts.some((account) => connects(account) && account.environment === environment)),
    sandbox: slot("SANDBOX"),
    live: slot("LIVE"),
    capabilities: { spot: "no", perpetual: "no", margin: "no", short: "no" },
    market_data: { source: null, public: false },
    accounts: accounts.map((account) => ({ key: account.key, account: account.account, environment: account.environment, status: account.status, strategy: account.strategy, connector: account.connector })),
    test: true,
  };
}

/** Connected first, then built, then planned; by name within each. */
function rank(card: PlacedCard): number {
  return card.state === "connected" ? 0 : card.reason === "planned" ? 2 : 1;
}

export function buildAccountCenter(view: ConnectorsView): PlacedCenter {
  const groups: PlacedGroup[] = GROUPS.map((group) => {
    const venues = view.venues
      .filter((row) => row.group === group)
      .map((row) => cardOf(row, view))
      .sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name, "en"));
    return { group, label: GROUP_LABEL[group], connected: venues.filter((card) => card.state === "connected").length, venues };
  });
  const listed = new Set(view.venues.map((row) => row.venue));
  const tests = [...new Set(view.accounts.map((account) => venueOf(account, view.connectors)).filter((venue) => !listed.has(venue)))].sort();
  if (tests.length > 0) {
    const venues = tests.map((venue) => testCardOf(venue, view));
    groups.push({ group: "test_connectors", label: GROUP_LABEL.test_connectors, connected: venues.filter((card) => card.state === "connected").length, venues });
  }
  return { groups, accounts: view.accounts.length };
}

const CAPABILITY_WORD: Record<keyof VenueRow["capabilities"], string> = {
  spot: "Spot",
  perpetual: "Perpetuals",
  margin: "Margin",
  short: "Short",
};

/** "Spot, Perpetuals later": a `yes` is the word, a `later` adds "later", a `no` is left out. */
export function capabilityWords(capabilities: VenueRow["capabilities"], group: GroupKey): string[] {
  const words: string[] = [];
  for (const key of ["spot", "perpetual", "margin", "short"] as const) {
    const value: Capability = capabilities[key];
    if (value === "no") {
      continue;
    }
    const word = key === "spot" && group === "stock_brokers" ? "Stocks" : CAPABILITY_WORD[key];
    words.push(value === "later" ? `${word} later` : word);
  }
  return words;
}

export function marketDataLine(card: Pick<VenueCard, "market_data">): string {
  return card.market_data.source === null ? "No public market data in vth" : `Market data: ${card.market_data.source}`;
}

const MARKS: Record<string, string> = {
  dnse: "DN",
  ssi: "SS",
  alpaca: "AL",
  ibkr: "IB",
  binance: "BN",
  okx: "OK",
  bybit: "BY",
  bitget: "BG",
  gate: "GT",
  htx: "HT",
};

/** The two-letter mark of a venue: its initials in a neutral tile, never a logo. */
export function markOf(venue: Pick<VenueCard, "venue" | "name">): string {
  const known = MARKS[venue.venue];
  if (known) {
    return known;
  }
  const words = venue.name.split(/[\s.]+/).filter(Boolean);
  return (words.length > 1 ? words.map((word) => word.charAt(0)).join("") : venue.name).slice(0, 2).toUpperCase();
}
