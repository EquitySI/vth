import { vi } from "vitest";
import { pluginKindOfCatalog, type CatalogItem, type CatalogListing, type ChangeJobState, type ChangeOffers, type ChangePrepared, type ChangeRequest, type JsPluginItem, type PluginsApi } from "../../api/plugins";
import type { ProfileSource } from "../../api/profiles";
import { ApiError } from "../../design/contract/common";
import type { ProfileRow } from "../../design/contract/profiles";

// Test data of the Plugins screens: a catalog of every kind (an official plugin, a community plugin with a withdrawn
// version, a package, a built-in profile, a community profile and a dataset), what a Linux PC offers, and a fake API
// whose every call the tests can see.

export const SHA = "3f9a7c1e0b2d4f6a8c0e2b4d6f8a0c2e4b6d8f0a";
export const SHA2 = "0123456789abcdef0123456789abcdef01234567";

const version = (v: string, over: Partial<CatalogItem["versions"][number]> = {}) => ({ version: v, yanked: false, folder: null, commit: null, built_in: null, installed: false, ...over });

/** An entry of the listing; its `plugin_kind` follows its `kind` unless `over` names one. */
export function item(over: Partial<CatalogItem>): CatalogItem {
  return {
    plugin_kind: pluginKindOfCatalog(over.kind ?? "js"),
    id: "equitysi/yahoo-chart",
    owner: "equitysi",
    tier: "official",
    name: "yahoo-chart",
    title: "Yahoo chart",
    kind: "js",
    summary: "Candles of any Yahoo symbol.",
    tags: ["chart"],
    license: "MIT",
    support_url: "https://github.com/EquitySI/vth-community/issues",
    hosts: [],
    permissions: ["market.read"],
    cover: { url: "/api/v1/plugins/assets/github/" + SHA + "/plugins/equitysi/yahoo-chart/assets/cover.png", alt: "A candle chart of one symbol" },
    source: "github",
    repo_url: "https://github.com/EquitySI/vth-community",
    folder: null,
    wheels: [],
    latest: "1.1.0",
    versions: [version("1.0.0", { folder: "plugins/equitysi/yahoo-chart/1.0.0" }), version("1.1.0", { folder: "plugins/equitysi/yahoo-chart/1.1.0" })],
    installed: false,
    current: null,
    pinned: false,
    update_available: false,
    ...over,
  };
}

export const YAHOO = item({});
export const DNSE = item({
  id: "kimnt93/dnse-data",
  owner: "kimnt93",
  tier: "community",
  name: "dnse-data",
  title: "DNSE data",
  summary: "OHLCV explorer for DNSE datasets.",
  latest: "1.2.0",
  versions: [version("1.0.0", { yanked: true, folder: "plugins/kimnt93/dnse-data/1.0.0" }), version("1.2.0", { folder: "plugins/kimnt93/dnse-data/1.2.0" })],
});
export const EXEC = item({
  id: "equitysi.exec",
  name: "vector-trading-exec",
  title: "Execution algorithms",
  kind: "execution",
  summary: "TWAP, VWAP and iceberg child orders.",
  permissions: [],
  folder: "execution/equitysi.exec",
  latest: "0.1.0",
  versions: [version("0.1.0", { commit: SHA2 })],
});
export const BUILT_IN = item({
  id: "equitysi/binance-spot",
  name: "binance-spot",
  title: "Binance spot",
  kind: "profile",
  summary: "The market profile of Binance spot.",
  permissions: [],
  latest: "1.0.0",
  versions: [version("1.0.0", { built_in: "binance_spot" })],
});
export const TIGHT = item({
  id: "kimnt93/vn-tight",
  owner: "kimnt93",
  tier: "community",
  name: "vn-tight",
  title: "VN tight",
  kind: "profile",
  summary: "HOSE with a tight price band.",
  permissions: [],
  latest: "1.0.0",
  versions: [version("1.0.0", { folder: "profiles/kimnt93/vn-tight/1.0.0" })],
});
export const VN30 = item({
  id: "equitysi/vn30-1d",
  name: "vn30-1d",
  title: "VN30 daily",
  kind: "dataset",
  summary: "Daily bars of the VN30 basket since 2015.",
  permissions: [],
  hosts: ["https://api.dnse.com.vn"],
  latest: "1.0.0",
  versions: [version("1.0.0", { folder: "datasets/equitysi/vn30-1d/1.0.0" })],
});

/** The row `vth profiles list` gives for TIGHT once it is installed: a spot profile with a 2 bps taker fee. */
export const TIGHT_ROW: ProfileRow & ProfileSource = {
  id: "vn_tight",
  builtin: false,
  file: "vn_tight.yaml",
  valid: true,
  problems: [],
  profile: {
    market_id: "vn_tight",
    description: null,
    currency: "VND",
    timezone: "Asia/Ho_Chi_Minh",
    allow_short: false,
    max_leverage: 1,
    lot_size: 100,
    min_qty: 100,
    min_notional: 0,
    tick_size: 10,
    taker_fee_bps: 2,
    maker_fee_bps: 2,
  },
  kind: "spot",
  profile_hash: "0123456789abcdef",
  settlement_days: null,
  tier: "community",
  owner: "kimnt93",
  plugin: "kimnt93/vn-tight",
};

export function listing(entries: CatalogItem[] = [YAHOO, DNSE, EXEC, BUILT_IN, TIGHT, VN30]): CatalogListing {
  return { schema: "vt.plugins.catalog.v1", kind: "all", revision: SHA, checked_at: "2026-12-15T09:00:00Z", changes: "terminal", reason: null, entries };
}

const TERMINAL = { changes: "terminal" as const, reason: "no_terminal", message: "type vth plugins install <id> on your own terminal" };
const PAIR = { changes: "pair" as const, reason: "not_ui_session", message: "pair this page: the code shows on the terminal that runs vth serve" };

export function offers(over: Partial<ChangeOffers> = {}): ChangeOffers {
  return {
    schema: "vt.plugins.changes.v1",
    local: true,
    install_mode: "pip_wheel",
    git: "2.47",
    kinds: { js: { changes: "click", reason: null, message: null }, python: TERMINAL, profile: TERMINAL, dataset: TERMINAL },
    ui_session: { paired: false, expires_at: null, can_pair: false },
    confirm_seconds: 120,
    ...over,
  };
}

/** A server in the foreground of its terminal: a package, a profile and a dataset change after a pairing. */
export function pairable(over: Partial<ChangeOffers> = {}): ChangeOffers {
  return offers({ kinds: { js: { changes: "click", reason: null, message: null }, python: PAIR, profile: PAIR, dataset: PAIR }, ui_session: { paired: false, expires_at: null, can_pair: true }, ...over });
}

export function prepared(request: ChangeRequest, over: Partial<ChangePrepared["review"]> = {}, expires = "2099-01-01T00:00:00Z"): ChangePrepared {
  const remove = request.action === "remove";
  return {
    confirm_id: "confirm-1",
    expires_at: expires,
    review: {
      kind: "js",
      name: request.name,
      from_version: null,
      to_version: remove ? null : (request.version ?? "1.1.0"),
      commit: remove ? null : SHA,
      source_url: "https://github.com/EquitySI/vth-community",
      manifest: remove ? null : { permissions: ["market.read"], connect: ["wss://stream.example.com"], sends: "The symbols you chart, to the stream.", host_api: 1 },
      widened: { permissions: [], hosts: [] },
      yanked: false,
      runs_code: false,
      files: 3,
      size_bytes: 61_440,
      ...over,
    },
  };
}

export function refused(code: string, reason: string, message: string): ApiError {
  return new ApiError({ code, message, problems: [{ field: "reason", message: reason }], retryable: false, command: null });
}

/** A fake of every call; `review` shapes what `prepare` answers. */
export function fakeApi(data: { catalog?: CatalogListing; offers?: ChangeOffers; review?: (request: ChangeRequest) => ChangePrepared; profiles?: (ProfileRow & ProfileSource)[] } = {}) {
  const api = {
    catalog: vi.fn(async () => data.catalog ?? listing()),
    offers: vi.fn(async () => data.offers ?? offers()),
    entry: vi.fn(async (id: string, _of: { version: string }) => ({ id, kind: "js" as const, title: "x", description: null, changelog: null, cover: null, screenshots: [] })),
    prepare: vi.fn(async (request: ChangeRequest) => (data.review ? data.review(request) : prepared(request))),
    apply: vi.fn(async (_confirm: string) => ({ job_id: "job-1" })),
    job: vi.fn(async (_id: string): Promise<ChangeJobState> => ({ state: "succeeded", stage: "verify", result: null, error: null })),
    cancel: vi.fn(async (_id: string): Promise<ChangeJobState> => ({ state: "running", stage: "stage", cancel: "requested", result: null, error: null })),
    pin: vi.fn(async (_name: string, version: string | null, _kind?: string) => ({ pinned: version !== null, version })),
    pair: vi.fn(async () => ({ pairing: "terminal" as const, expires_at: "2099-01-01T00:02:00Z" })),
    confirm: vi.fn(async (_code: string) => ({ paired: true as const, expires_at: "2099-01-01T00:15:00Z", can_pair: true })),
    installedJs: vi.fn(async (): Promise<JsPluginItem[]> => []),
    profiles: vi.fn(async (): Promise<(ProfileRow & ProfileSource)[]> => data.profiles ?? []),
  } satisfies PluginsApi;
  return api;
}
