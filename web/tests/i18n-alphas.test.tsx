import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { DeviceProvider } from "../src/design/primitives";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { traceTranslations, translate } from "../src/i18n/translate";
import { I18nProvider, LOCALE_KEY, type Locale } from "../src/lib/i18n";
import { alphasRoutes } from "../src/routes/alphas";
import { body } from "./fixtures/research";

// The alpha screens (S-04 to S-06) in both languages: English stays the default, the Vietnamese follows `vt-locale`, and
// every text of the screens has a Vietnamese entry unless it is a quant, trading or platform term or data. The texts are read
// from the page in English and looked up as the Vietnamese page would look them up.

vi.mock("../src/components/Chart", () => ({ Chart: () => <div data-testid="chart" /> }));
vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const LINE = { total_return: 0.1834, sharpe_ratio: 1.42, max_drawdown: -0.0912, fee_rate: 0.0042, turnover: 12.3, win_rate: 0.54, round_trips: 132, cagr: 0.21, trades: 214 };
const UNIVERSE = { bar: "1d", markets: ["binance_spot"], filter: { search: "", categories: [], top: 2, min_value: null }, include: [], exclude: [] };
const row = (name: string, over: Record<string, unknown> = {}) => ({
  name, description: `${name} here`, file: `${name}.py`, source_hash: "96786eea6d99ed9c", modified: "2026-12-06T04:59:14Z", error: null, data: null,
  params: [{ name: "fast", type: "int", default: 8, choices: null }], runs: 3, succeeded: 3,
  last_run: { id: "r_67341871", created: "2026-12-06T04:59:14Z", state: "succeeded", dataset: "sample_panel", profile: "binance_spot" },
  metrics_run: "r_67341871", metrics: LINE, best_sharpe: 1.42, profiles: ["binance_spot"], datasets: ["sample_panel"], ...over,
});
const LIBRARY = [
  row("ema_cross"),
  row("rev_alpha"),
  row("uni_alpha", { data: { universe: UNIVERSE } }),
  row("none_alpha", { runs: 0, succeeded: 0, metrics: null, metrics_run: null, last_run: null, best_sharpe: null }),
  row("broken_alpha", { error: "SyntaxError: line 12", metrics: null, metrics_run: null, runs: 0, succeeded: 0, last_run: null, best_sharpe: null }),
];
const RUN = (id: string, over: Record<string, unknown> = {}) => ({
  id, kind: "backtest", alpha: "ema_cross", source_hash: "96786eea6d99ed9c", dataset: "sample_panel", profile: "binance_spot", state: "succeeded",
  created: "2026-12-06T04:59:14Z", duration_ms: 160, error: null, dataset_fingerprint: "0c632e6881ecf70c", request: {}, metrics: LINE, diagnostics: null, events: null, book: null, ...over,
});
const MARKET = {
  id: "binance_spot", broker: "binance", broker_name: "Binance", type: "spot", currency: "USDT",
  symbols: [{ symbol: "BTCUSDT", name: "Bitcoin", category: null, rank: 1, value_per_day: 9e6 }, { symbol: "ETHUSDT", name: "Ether", category: null, rank: 2, value_per_day: 5e6 }],
  default_count: 2, added: [], removed: [], changed: null, downloaded: { "1d": ["BTCUSDT"], "1m": [] },
};
const member = (alpha: string, run: string, sharpe: number, total_return: number) => ({ alpha, run, sharpe, total_return, days: 63, mean_abs_corr: 0.22 });

const transport: Transport = {
  async run(argv) {
    const key = argv.slice(0, 2).join(" ");
    if (key === "alphas library") return ok({ items: LIBRARY });
    if (key === "alphas auto-eval") return ok({ enabled: false });
    if (key === "alphas show") {
      if (argv[2] === "gone_alpha") return fail("ALPHA_NOT_FOUND", "no alpha named 'gone_alpha'");
      return ok({ name: argv[2], description: `${argv[2]} here`, file: `${argv[2]}.py`, source_hash: "96786eea6d99ed9c", data: null, lookback: 24, tags: ["trend"], params: [{ name: "fast", type: "int", default: 8, choices: [4, 8] }], universe: argv[2] === "uni_alpha" ? UNIVERSE : null });
    }
    if (key === "alphas source") return ok({ name: argv[2], path: `alphas/${argv[2]}.py`, etag: "96786eea6d99ed9c", source: "@register_alpha()\ndef f(df):\n    return df" });
    if (key === "runs list") {
      const none = argv[argv.indexOf("--alpha") + 1] === "none_alpha";
      return ok({ total: none ? 0 : 2, page: 1, page_size: 20, items: none ? [] : [RUN("r_67341871"), RUN("r_failed00", { state: "failed", metrics: null })] });
    }
    if (key === "runs series") return ok({ datetime: ["2024-01-02T00:00:00Z", "2024-02-01T00:00:00Z", "2024-03-01T00:00:00Z"], equity: [10000, 10400, 11834] });
    if (key === "profiles list") return ok({ items: [{ id: "binance_spot", valid: true, profile: { currency: "USDT" } }] });
    if (key === "data markets") return ok({ items: [MARKET] });
    if (key === "alphas pool") {
      const asked = argv.slice(2).filter((word) => !word.startsWith("--"));
      const alphas = asked.filter((name) => name !== "none_alpha");
      return ok({
        alphas, runs: {}, missing: asked.filter((name) => name === "none_alpha"), matrix: alphas.map((_, i) => alphas.map((__, j) => (i === j ? 1 : -0.22))), counts: [],
        dates: ["2024-01-01", "2024-03-03"], curves: Object.fromEntries(alphas.map((name) => [name, [0, 0.1]])),
        pool: { curve: [0, 0.15], days: 63, sharpe: 1.61, annual_return: 0.19, total_return: 0.152, mdd: -0.071, start: "2024-01-01", end: "2024-03-03" },
        members: alphas.map((name) => member(name, "r_67341871", 1.42, 0.18)), suggestions: asked.includes("rev_alpha") ? [] : [{ alpha: "rev_alpha", run: "r_5a0b9c12", sharpe: 0.9, total_return: 0.07, pool_corr: 0.04, mean_abs_corr: 0.06, max_corr: 0.11 }],
        candidates: 1,
      });
    }
    return fail("offline", "not served");
  },
  stream() {
    return { cancel() {}, done: new Promise(() => undefined) };
  },
};

/** `?open=` is the pane of a tablet; a PC opens the alpha's own page. */
function renderAt(locale: Locale, address: string, library: Record<string, unknown>[] = LIBRARY) {
  localStorage.setItem(LOCALE_KEY, locale);
  setTransport({ ...transport, run: (argv, stdin) => (argv[0] === "alphas" && argv[1] === "library" ? Promise.resolve(ok({ items: library })) : transport.run(argv, stdin)) });
  const list = alphasRoutes.filter((route) => route.path === "/research/alphas");
  return render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <DeviceProvider value={address.includes("open=") ? { platform: "app", widthClass: "tablet" } : { platform: "pc", widthClass: "tabletWide" }}>
            <RouterProvider router={createMemoryRouter(list, { initialEntries: [address] })} />
          </DeviceProvider>
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.restoreAllMocks();
});

const NAMED = ["aria-label", "title", "placeholder", "alt", "data-label"];
const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));

function textsOf(root: ParentNode): string[] {
  const found = new Set<string>();
  // The words of one element are one text, as the translator reads them.
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no], script, style")) continue;
    const own = [...element.childNodes].filter((node) => node.nodeType === Node.TEXT_NODE).map((node) => node.textContent ?? "").join("").replace(/\s+/g, " ").trim();
    if (own !== "") found.add(own);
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

function exempt(text: string): boolean {
  // A turnover such as 12.3x is a figure.
  const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text.replace(/\d[\d.,]*x\b/g, " "));
  if (!/\p{L}/u.test(rest)) return true;
  // A bar size (1d, 1m) is data.
  return /^(Ctrl|Cmd|Alt|Shift|Esc|Enter|Tab|[A-Z])( [A-Z0-9]+)*$/.test(text) || /^\d+[md]$/.test(text);
}

/** Ids, names, errors and values of the fake PC are data. */
const DATA = [
  "r_", "ema_cross", "rev_alpha", "uni_alpha", "none_alpha", "broken_alpha", "gone_alpha", "sample_panel", "binance_spot", "binance_spot_1d", "USDT", "BTCUSDT", "ETHUSDT",
  "SyntaxError", "fast 8", "fast", "96786eea6d99ed9c", "2026-12-06T04:59:14Z", "register_alpha", "alphas/", ".py", "trend", "YYYY-MM-DD", "Binance Spot", "return df", "def f",
];
/** The catalog has an entry for the text, even one that reads the same ("Sharpe ratio"). */
function inCatalog(text: string): boolean {
  const seen = new Set<string>();
  traceTranslations(seen);
  try {
    translate(text, "vi");
  } finally {
    traceTranslations(null);
  }
  return seen.size > 0;
}

function missing(texts: readonly string[]): string[] {
  return texts.map((text) => text.replace(/\u200b/g, "")).filter((text) => !exempt(text) && !DATA.some((item) => text.includes(item)) && !inCatalog(text)).sort();
}

const findings = async (address: string, ready: () => Promise<unknown>, library?: Record<string, unknown>[]) => {
  renderAt("en", address, library);
  await ready();
  await new Promise((resolve) => setTimeout(resolve, 50));
  return missing(textsOf(document.body));
};

const library = () => screen.findByRole("table", { name: "Alphas" });

describe("English stays the default", () => {
  it("Alphas", async () => {
    renderAt("en", "/research/alphas");
    expect(await library()).toBeTruthy();
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Alphas");
    expect(screen.getByRole("button", { name: /New alpha/ })).toBeTruthy();
    expect(screen.getByText("ema_cross")).toBeTruthy();
    expect(body()).toContain("5 alphas, 3 with a backtest. Runs of the last 7 days.");
    expect(screen.getByRole("radio", { name: /Library/ })).toBeTruthy();
    expect(screen.getByRole("radio", { name: /Pool/ })).toBeTruthy();
    expect(screen.getByRole("searchbox", { name: "Search alphas" })).toBeTruthy();
  });
});

describe("every text of the alpha screens has a Vietnamese entry", () => {
  it("the library, with an alpha with a universe, one with no backtest and one that does not load", async () => {
    expect((await findings("/research/alphas", library)).join(" | ")).toBe("");
  });

  it("the library with two alphas ticked, and with a search that matches none", async () => {
    renderAt("en", "/research/alphas?pool=ema_cross");
    await library();
    expect(missing(textsOf(document.body)).join(" | ")).toBe("");
    cleanup();
    expect((await findings("/research/alphas?q=nothing", () => screen.findByText("No alphas match"))).join(" | ")).toBe("");
  });

  it("the empty library", async () => {
    expect((await findings("/research/alphas", () => screen.findByText("No alphas"), [])).join(" | ")).toBe("");
  });

  it("the detail of an alpha over instruments, of one with a universe, of one with no backtest, and of one that is gone", async () => {
    const out: string[] = [];
    for (const name of ["ema_cross", "uni_alpha", "none_alpha"]) {
      out.push(...(await findings(`/research/alphas?open=${name}`, () => screen.findByText(name === "none_alpha" ? "No backtest of this alpha yet" : name === "uni_alpha" ? "1 symbol is not downloaded" : "Latest backtest"))).map((text) => `${name}: ${text}`));
      cleanup();
    }
    expect(out.join(" | ")).toBe("");
    expect((await findings("/research/alphas?open=gone_alpha", () => screen.findByText("There is no alpha named gone_alpha"))).join(" | ")).toBe("");
  });

  it("the pool of two alphas, of one, of none, and with a ticked alpha that has no backtest", async () => {
    const out: string[] = [];
    for (const address of ["/research/alphas?view=pool&pool=ema_cross,uni_alpha", "/research/alphas?view=pool&pool=ema_cross", "/research/alphas?view=pool", "/research/alphas?view=pool&pool=ema_cross,none_alpha"]) {
      out.push(...(await findings(address, () => screen.findByRole("radio", { name: /Pool/ }).then(() => new Promise((resolve) => setTimeout(resolve, 300))))).map((text) => `${address}: ${text}`));
      cleanup();
    }
    expect(out.join(" | ")).toBe("");
  });
});

describe("Vietnamese", () => {
  it("the library switches its chrome and keeps the quant terms", async () => {
    renderAt("vi", "/research/alphas");
    expect(await library()).toBeTruthy();
    expect(translate("Alphas", "vi")).not.toBe("");
    expect(body()).not.toContain("No alphas match");
    expect(body()).not.toContain("Evaluate alphas automatically");
    expect(body()).toContain("ema_cross");
    for (const term of ["Sharpe", "MDD"]) {
      expect(screen.getAllByText(term).length, term).toBeGreaterThan(0);
    }
  });

  it("the detail is in Vietnamese and keeps names and code as they are", async () => {
    renderAt("vi", "/research/alphas?open=ema_cross");
    expect(await screen.findByText(/register_alpha/)).toBeTruthy();
    expect(screen.queryByText("Latest backtest")).toBeNull();
    expect(body()).not.toContain("Open in Studio");
  });

  it("the pool is in Vietnamese and keeps its own Sharpe name", async () => {
    renderAt("vi", "/research/alphas?view=pool&pool=ema_cross,uni_alpha");
    await screen.findByRole("region", { name: /Correlation of the pool|Tương quan/ });
    expect(body()).not.toContain("The pool is empty");
    expect(body()).not.toContain("Suggestions");
    expect(body()).toContain("Sharpe");
  });
});
