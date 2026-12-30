import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as CATALOG } from "../src/i18n/vi";
import { I18nProvider, LOCALE_KEY, type Locale } from "../src/lib/i18n";
import { Profiles } from "../src/pages/Profiles";
import { profilesRoutes } from "../src/routes/profiles";
import { GENERAL_LIMITS, limitsOf } from "../src/screens/profiles/words";

// Profiles (S-16, Spec 16 section 18.16) on a fake transport: the table and the open profile from `profiles list`, the
// validator over `profiles validate -` (the YAML on stdin, as before), the address, the loading parts, and every text in
// English and in Vietnamese.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ cli: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code: "STORE_ERROR", message } });

const rules = (over: Record<string, unknown>) => ({
  market_id: "binance_spot",
  description: "Binance spot",
  currency: "USDT",
  timezone: "UTC",
  allow_short: false,
  max_leverage: 1,
  lot_size: 0.00001,
  min_qty: 0.00001,
  min_notional: 5,
  tick_size: null,
  taker_fee_bps: 10,
  maker_fee_bps: 10,
  ...over,
});

const SPOT = { id: "binance_spot", builtin: true, file: "binance_spot.yaml", valid: true, problems: [], profile: rules({}) };
const PERP = {
  id: "binance_perp",
  builtin: true,
  file: "binance_perp.yaml",
  valid: true,
  problems: [],
  profile: rules({ market_id: "binance_perp", description: "Binance perpetual", allow_short: true, max_leverage: 5, taker_fee_bps: 4, maker_fee_bps: 2 }),
  kind: "future",
  profile_hash: "0123456789abcdef",
};
const STOCK = {
  id: "vn_stock",
  builtin: true,
  file: "vn_stock.yaml",
  valid: true,
  problems: [],
  profile: rules({ market_id: "vn_stock", description: "Vietnam stocks", currency: "VND", lot_size: 100, min_notional: 0 }),
  kind: "stock",
  settlement_days: 2,
  profile_hash: "fedcba9876543210",
};
const BROKEN = {
  id: "my_market",
  builtin: false,
  file: "my_market.yaml",
  valid: false,
  problems: ["lot_size: must be > 0, got 0", "profile is not valid YAML: nope"],
  profile: null,
};
// A file a plugin installed (`services/dataset_tier.py`): community, with the plugin's owner.
const COMMUNITY = {
  ...SPOT,
  id: "acme_spot",
  builtin: false,
  file: "acme_spot.yaml",
  profile: rules({ market_id: "acme_spot", description: "Acme spot" }),
  tier: "community",
  owner: "acme",
  plugin: "acme/acme-profiles",
};

interface Pc {
  items: unknown[];
  sent: { argv: string[]; stdin: string | undefined }[];
  delay: number;
  failing: string | null;
  validation: { valid: boolean; problems: string[]; profile: unknown };
}

const pc = (over: Partial<Pc> = {}): Pc => ({
  items: [SPOT, PERP, STOCK, BROKEN],
  sent: [],
  delay: 0,
  failing: null,
  validation: { valid: true, problems: [], profile: rules({ market_id: "my_exchange" }) },
  ...over,
});

function install(state: Pc): void {
  const transport: Transport = {
    async run(argv, stdin) {
      state.sent.push({ argv, stdin });
      if (state.delay > 0) await new Promise((done) => setTimeout(done, state.delay));
      if (state.failing) return fail(state.failing);
      if (argv[0] === "profiles" && argv[1] === "list") return ok({ items: state.items });
      if (argv[0] === "profiles" && argv[1] === "validate") return ok(state.validation);
      return fail(`unexpected ${argv.join(" ")}`);
    },
    stream: () => ({ cancel() {}, done: Promise.resolve(ok({})) }),
  };
  setTransport(transport);
}

let where = "";
function Where() {
  const location = useLocation();
  where = `${location.pathname}${location.search}`;
  return null;
}

async function open(state: Pc, entry = "/research/profiles", locale: Locale = "en") {
  install(state);
  localStorage.setItem(LOCALE_KEY, locale);
  render(
    <I18nProvider>
      <I18nBridge>
        <MemoryRouter initialEntries={[entry]}>
          <Profiles />
          <Where />
        </MemoryRouter>
      </I18nBridge>
    </I18nProvider>,
  );
  await pass(50);
}

async function pass(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

beforeEach(() => {
  localStorage.clear();
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-06T10:00:00Z"));
});
afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
});

describe("the address", () => {
  it("is /profiles, with its view in the sidebar's table", () => {
    const route = profilesRoutes.find((candidate) => candidate.path === "/research/profiles");
    expect(route?.handle).toMatchObject({ section: "research", view: "profiles" });
  });
});

describe("loading", () => {
  it("draws the list's own search, its table busy and the open profile, then the data", async () => {
    install(pc({ delay: 500 }));
    render(
      <I18nProvider>
        <I18nBridge>
          <MemoryRouter>
            <Profiles />
          </MemoryRouter>
        </I18nBridge>
      </I18nProvider>,
    );
    expect(screen.getByRole("searchbox", { name: "Search profiles" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Profiles" })).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByRole("status", { name: "Loading the filters" })).toBeNull();
    expect(screen.getByRole("status", { name: "Loading the open profile" })).toBeInTheDocument();
    await pass(600);
    expect(screen.getByRole("table", { name: "Profiles" })).not.toHaveAttribute("aria-busy");
  });
});

describe("the list", () => {
  it("lists the built-in and custom profiles from `profiles list`, a row with no kind as spot", async () => {
    const state = pc();
    await open(state);
    expect(state.sent.map((call) => call.argv)).toEqual([["profiles", "list"]]);
    const table = screen.getByRole("table", { name: "Profiles" });
    for (const id of ["binance_spot", "binance_perp", "vn_stock", "my_market"]) {
      expect(within(table).getByText(id)).toBeInTheDocument();
    }
    expect(screen.getByText(/3 built-in, 1 custom, 1 does not load/)).toBeInTheDocument();
    // The first row has no `kind`: it reads as spot, and its settlement is "-", never 0.
    const spot = within(table).getByText("binance_spot").closest("tr") as HTMLElement;
    expect(within(spot).getByText("Spot")).toBeInTheDocument();
    expect(within(spot).queryByText("0")).toBeNull();
    const stock = within(table).getByText("vn_stock").closest("tr") as HTMLElement;
    expect(within(stock).getByText("T+2")).toBeInTheDocument();
  });

  it("opens the first profile's rules beside the table and the one named in the address", async () => {
    await open(pc(), "/research/profiles?profile=binance_perp");
    const sheet = screen.getByRole("region", { name: "Rules of binance_perp" });
    expect(within(sheet).getByText("Binance perpetual")).toBeInTheDocument();
    expect(within(sheet).getByText(/Backtest with this profile/)).toBeInTheDocument();
  });

  it("says only what every profile leaves out of a market whose profile left the core", async () => {
    for (const id of ["binance_perp", "vn_stock_hose", "vn_stock_hnx", "vn_stock_upcom", "vn_futures_vn30", "binance_spot"]) {
      expect(limitsOf(id), id).toEqual({ own: [], general: GENERAL_LIMITS });
    }
    expect(GENERAL_LIMITS).toHaveLength(5);
    await open(pc(), "/research/profiles?profile=binance_perp");
    const sheet = screen.getByRole("region", { name: "Rules of binance_perp" });
    expect(within(sheet).queryByText("Not modelled")).toBeNull();
  });

  it("shows the problems of a file that does not load, by field", async () => {
    await open(pc(), "/research/profiles?profile=my_market");
    const sheet = screen.getByRole("region", { name: "Rules of my_market" });
    expect(within(sheet).getByText("The file does not load (2 problems)")).toBeInTheDocument();
    expect(within(sheet).getByText("lot_size")).toBeInTheDocument();
    expect(within(sheet).getByText("must be > 0, got 0")).toBeInTheDocument();
    // A line with no field is the profile's own.
    expect(within(sheet).getByText("profile")).toBeInTheDocument();
  });

  it("keeps the view in the address: the open profile, the picks and the kind", async () => {
    await open(pc());
    fireEvent.click(screen.getByRole("button", { name: /Open the rules of vn_stock/ }));
    expect(where).toBe("/research/profiles?profile=vn_stock");
    fireEvent.click(screen.getByRole("checkbox", { name: "Compare binance_spot" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Compare binance_perp" }));
    expect(decodeURIComponent(where)).toBe("/research/profiles?compare=binance_spot,binance_perp");
    expect(screen.getByText("Differences")).toBeInTheDocument();
  });

  it("says where each profile comes from and filters by it in the address", async () => {
    await open(pc({ items: [SPOT, COMMUNITY] }));
    const table = screen.getByRole("table", { name: "Profiles" });
    const spot = within(table).getByText("binance_spot").closest("tr") as HTMLElement;
    expect(within(spot).getByText("Official")).toBeInTheDocument();
    const community = within(table).getByText("acme_spot").closest("tr") as HTMLElement;
    expect(within(community).getByText("Community")).toBeInTheDocument();
    expect(within(community).getByRole("button", { name: /^acme\. / })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Filter( \d+)?$/ }));
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Community (1)" }));
    expect(where).toBe("/research/profiles?source=community");
    expect(within(screen.getByRole("table", { name: "Profiles" })).queryByText("binance_spot")).toBeNull();
    expect(within(screen.getByRole("table", { name: "Profiles" })).getByText("acme_spot")).toBeInTheDocument();
  });

  it("counts the official and the community profiles under the title", async () => {
    await open(pc({ items: [SPOT, PERP, COMMUNITY] }));
    expect(screen.getByText(/2 built-in, 1 custom\. 2 Official, 1 Community\. Updated/)).toBeInTheDocument();
  });

  it("says which plugin a community profile came from, and opens it", async () => {
    await open(pc({ items: [SPOT, COMMUNITY] }), "/research/profiles?profile=acme_spot");
    const sheet = screen.getByRole("region", { name: "Rules of acme_spot" });
    expect(within(sheet).getByText("Community profile from the plugin acme/acme-profiles")).toBeInTheDocument();
    fireEvent.click(within(sheet).getByRole("button", { name: "Open its plugin" }));
    expect(where).toBe("/plugins/acme/acme-profiles");
    cleanup();
    await open(pc({ items: [SPOT, COMMUNITY] }), "/research/profiles?profile=binance_spot");
    expect(screen.queryByText(/^Community profile from the plugin/)).toBeNull();
  });

  it("calls the profile of an official plugin official, and that of any other community, in both languages", async () => {
    const official = { ...COMMUNITY, id: "binance_perp", tier: "official", owner: "equitysi", plugin: "equitysi/binance-perp" };
    const words = {
      en: ["Official profile from the plugin binance-perp", "Community profile from the plugin acme/acme-profiles"],
      vi: ["Profile chính thức từ plugin binance-perp", "Profile cộng đồng từ plugin acme/acme-profiles"],
    } as const;
    for (const locale of ["en", "vi"] as const) {
      for (const [at, id] of [official.id, COMMUNITY.id].entries()) {
        await open(pc({ items: [official, COMMUNITY] }), `/research/profiles?profile=${id}`, locale);
        expect(screen.getByText(words[locale][at]!)).toBeInTheDocument();
        expect(screen.queryByText(words[locale][1 - at]!)).toBeNull();
        cleanup();
      }
    }
    for (const text of ["An official profile", "A community profile"]) {
      const body = `${text} is a YAML file of rules: fees, lot size, leverage and sessions, with no code.`;
      expect(translate(body, "vi")).not.toBe(body);
    }
  });

  it("says that nothing matches and clears the filters", async () => {
    await open(pc(), "/research/profiles?q=zzzz");
    expect(screen.getByText("No profile matches")).toBeInTheDocument();
    press("Clear filters");
    expect(where).toBe("/research/profiles");
    expect(screen.getByRole("table", { name: "Profiles" })).toBeInTheDocument();
  });

  it("an error shows the message and Retry reads again", async () => {
    const state = pc({ failing: "database is locked" });
    await open(state);
    expect(screen.getByRole("alert")).toHaveTextContent("database is locked");
    state.failing = null;
    press("Try again");
    await pass(50);
    expect(screen.getByRole("table", { name: "Profiles" })).toBeInTheDocument();
  });
});

describe("the validator", () => {
  const YAML = "market_id: my_exchange\ncurrency: USDT\n";

  it("sends the text on stdin as `profiles validate -`, as before, and shows the rules of a valid profile", async () => {
    const state = pc();
    await open(state);
    press("Check a profile");
    const dialog = screen.getByRole("dialog", { name: "Check a profile" });
    fireEvent.change(within(dialog).getByRole("textbox", { name: "Profile (YAML)" }), { target: { value: YAML } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Validate" }));
    await pass(50);
    expect(state.sent.filter((call) => call.argv[1] === "validate")).toEqual([{ argv: ["profiles", "validate", "-"], stdin: YAML }]);
    expect(within(dialog).getByText("The profile is valid")).toBeInTheDocument();
  });

  it("lists every problem of an invalid profile by field", async () => {
    const state = pc({ validation: { valid: false, problems: ["lot_size: must be > 0, got 0", "taker_fee_bps: must be >= 0"], profile: null } });
    await open(state);
    press("Check a profile");
    const dialog = screen.getByRole("dialog", { name: "Check a profile" });
    fireEvent.change(within(dialog).getByRole("textbox", { name: "Profile (YAML)" }), { target: { value: "lot_size: 0" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Validate" }));
    await pass(50);
    expect(within(dialog).getByText("The profile is invalid (2 problems)")).toBeInTheDocument();
    expect(within(dialog).getByText("taker_fee_bps")).toBeInTheDocument();
    expect(within(dialog).getByText("must be >= 0")).toBeInTheDocument();
  });

  it("sends nothing for an empty text and says what to do", async () => {
    const state = pc();
    await open(state);
    press("Check a profile");
    const dialog = screen.getByRole("dialog", { name: "Check a profile" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Validate" }));
    expect(within(dialog).getByText("Paste the YAML of a profile.")).toBeInTheDocument();
    expect(state.sent.filter((call) => call.argv[1] === "validate")).toHaveLength(0);
  });

  it("takes no second press while it checks, and shows a failure verbatim", async () => {
    const state = pc();
    await open(state);
    state.delay = 300;
    press("Check a profile");
    const dialog = screen.getByRole("dialog", { name: "Check a profile" });
    fireEvent.change(within(dialog).getByRole("textbox", { name: "Profile (YAML)" }), { target: { value: YAML } });
    const validate = within(dialog).getByRole("button", { name: "Validate" });
    fireEvent.click(validate);
    fireEvent.click(validate);
    state.failing = "the profile is too big";
    await pass(400);
    expect(state.sent.filter((call) => call.argv[1] === "validate")).toHaveLength(1);
    expect(within(dialog).getByText(/the profile is too big/)).toBeInTheDocument();
  });
});

// Every text of the screen has a Vietnamese entry unless it is a quant, trading or platform term (src/i18n/terms.ts) or
// data: read from the page in English, each text looked up in the catalog as the Vietnamese page would look it up.
const NAMED = ["aria-label", "title", "placeholder", "alt", "data-label"];
const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));

function textsOf(root: ParentNode): string[] {
  const found = new Set<string>();
  const walker = document.createTreeWalker(root as Node, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
    if (text !== "" && !node.parentElement?.closest("[translate=no], script, style")) found.add(text);
  }
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no]")) continue;
    for (const name of NAMED) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  return [...found];
}

describe("the list pattern", () => {
  const rowOf = (id: string) => within(screen.getByRole("table", { name: "Profiles" })).getByText(id).closest("tr") as HTMLElement;
  const menuOf = (id: string) => {
    fireEvent.click(within(rowOf(id)).getByRole("button", { name: `Actions of ${id}` }));
    return screen.getAllByRole("menuitem").map((item) => (item.textContent ?? "").replace(/Enter$/, "").trim());
  };
  const pick = (name: string) => fireEvent.click(screen.getByRole("menuitem", { name: new RegExp(`^${name}( Enter)?$`) }));
  const many = (n: number) => Array.from({ length: n }, (_, i) => ({ ...SPOT, id: `spot_${String(i).padStart(2, "0")}`, file: `spot_${i}.yaml` }));

  it("says a file that does not load in the Valid column, with why, and it cannot be ticked", async () => {
    await open(pc());
    const broken = rowOf("my_market");
    expect(within(broken).getByRole("button", { name: /^Does not load\. / })).toBeInTheDocument();
    expect(within(broken).getByRole("checkbox", { name: "Compare my_market" })).toBeDisabled();
    expect(within(rowOf("binance_spot")).getByText("Yes")).toBeInTheDocument();
  });

  it("has a row menu: compare it, start a backtest with it, copy its id", async () => {
    await open(pc());
    expect(menuOf("binance_spot")).toEqual(["Open", "Compare with others", "Start a backtest with it", "Copy id"]);
    pick("Compare with others");
    expect(decodeURIComponent(where)).toBe("/research/profiles?compare=binance_spot");
    menuOf("binance_spot");
    expect(screen.getByRole("menuitem", { name: /^Remove from the comparison/ })).toBeInTheDocument();
    pick("Start a backtest with it");
    expect(where).toBe("/research/runs/book?profile=binance_spot");
  });

  it("a broken file's menu offers neither", async () => {
    await open(pc());
    menuOf("my_market");
    expect(screen.getByRole("menuitem", { name: /^Compare with others/ })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("menuitem", { name: /^Start a backtest with it/ })).toHaveAttribute("aria-disabled", "true");
  });

  it("the selection bar counts the picks, says what is left and shows the differences", async () => {
    await open(pc(), "/research/profiles?compare=binance_spot");
    expect(screen.getByText("Tick one more to compare.")).toBeInTheDocument();
    cleanup();
    await open(pc(), "/research/profiles?profile=vn_stock&compare=binance_spot,binance_perp");
    press("Show differences");
    expect(decodeURIComponent(where)).toBe("/research/profiles?compare=binance_spot,binance_perp");
    expect(screen.getByText("Differences")).toBeInTheDocument();
    cleanup();
    const three = [SPOT, PERP, { ...SPOT, id: "other_spot", file: "other_spot.yaml" }, STOCK];
    await open(pc({ items: three }), "/research/profiles?compare=binance_spot,binance_perp,other_spot");
    expect(screen.getByText("That is the most Compare takes (3).")).toBeInTheDocument();
    expect(within(rowOf("vn_stock")).getByRole("checkbox", { name: "Compare vn_stock" })).toBeDisabled();
  });

  it("pages the list: 20 rows, then the rest; a filter goes back to the first page", async () => {
    await open(pc({ items: many(25) }));
    const table = () => screen.getByRole("table", { name: "Profiles" });
    expect(within(table()).getByText("spot_19")).toBeInTheDocument();
    expect(within(table()).queryByText("spot_20")).toBeNull();
    press("Next page");
    expect(within(table()).getByText("spot_24")).toBeInTheDocument();
    expect(within(table()).queryByText("spot_00")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /^Filter( \d+)?$/ }));
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Spot" }));
    expect(within(table()).getByText("spot_00")).toBeInTheDocument();
  });

  it("has a Vietnamese entry for the menu and the selection bar", async () => {
    await open(pc(), "/research/profiles?compare=binance_spot");
    menuOf("vn_stock");
    expect(missing(textsOf(document.body))).toEqual([]);
  });
});

// Data is not translated: an id, a file name and the text a profile's own file said.
const DATA = new Set<string>([...[SPOT, PERP, STOCK, BROKEN].flatMap((row) => [row.id, row.file]), ...BROKEN.problems, "T+2", "Binance spot", "Binance perpetual", COMMUNITY.id, COMMUNITY.file, "Acme spot", "acme", "acme. Why", "Vietnam stocks", PERP.profile_hash, STOCK.profile_hash, "market_id: my_exchange\ncurrency: USDT\ntimezone: UTC", "market_id: x", "lot_size: 0"]);

function missing(texts: readonly string[]): string[] {
  const exempt = (text: string) => {
    if (DATA.has(text) || /^[a-z0-9]+(_[a-z0-9]+)+$/.test(text)) return true;
    const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
    return !/\p{L}/u.test(rest) || text === "Tiếng Việt" || text in CATALOG || /^https?:\/\//.test(text);
  };
  return texts.filter((text) => !exempt(text) && translate(text, "vi") === text).sort();
}

describe("English stays the default", () => {
  it("Profiles", async () => {
    await open(pc());
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Profiles");
    expect(screen.getByRole("button", { name: /Open the rules of binance_spot/ })).toBeInTheDocument();
  });
});

describe("Vietnamese", () => {
  it("the page, the open profile, the differences and the validator have an entry for every text", async () => {
    await open(pc(), "/research/profiles?profile=my_market");
    expect(missing(textsOf(document.body))).toEqual([]);
    cleanup();
    await open(pc(), "/research/profiles?profile=vn_stock");
    expect(missing(textsOf(document.body))).toEqual([]);
    press("Check a profile");
    const dialog = screen.getByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Validate" }));
    expect(missing(textsOf(document.body))).toEqual([]);
    const box = within(dialog).getByRole("textbox", { name: "Profile (YAML)" });
    fireEvent.change(box, { target: { value: "market_id: x" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Validate" }));
    await pass(50);
    expect(missing(textsOf(document.body))).toEqual([]);
    cleanup();
    const invalid = pc({ validation: { valid: false, problems: ["lot_size: must be > 0, got 0"], profile: null } });
    await open(invalid, "/research/profiles");
    press("Check a profile");
    fireEvent.change(screen.getByRole("textbox", { name: "Profile (YAML)" }), { target: { value: "lot_size: 0" } });
    fireEvent.click(screen.getByRole("button", { name: "Validate" }));
    await pass(50);
    expect(missing(textsOf(document.body))).toEqual([]);
    cleanup();
    const down = pc();
    await open(down, "/research/profiles");
    press("Check a profile");
    fireEvent.change(screen.getByRole("textbox", { name: "Profile (YAML)" }), { target: { value: "lot_size: 0" } });
    down.failing = "the gateway is down";
    fireEvent.click(screen.getByRole("button", { name: "Validate" }));
    await pass(50);
    expect(missing(textsOf(document.body)).filter((text) => !text.includes("the gateway is down"))).toEqual([]);
    cleanup();
    await open(pc(), "/research/profiles?compare=binance_spot,binance_perp");
    expect(missing(textsOf(document.body))).toEqual([]);
    cleanup();
    await open(pc({ items: [SPOT, COMMUNITY] }), "/research/profiles?profile=acme_spot&source=community&q=zzzz");
    expect(missing(textsOf(document.body))).toEqual([]);
    cleanup();
    await open(pc({ items: [SPOT, COMMUNITY] }), "/research/profiles?profile=acme_spot");
    expect(missing(textsOf(document.body))).toEqual([]);
  });

  it("shows the words in Vietnamese", async () => {
    await open(pc(), "/research/profiles", "vi");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Hồ sơ");
    expect(screen.getByRole("table", { name: "Hồ sơ" })).toBeInTheDocument();
  });
});
