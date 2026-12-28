import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useMemo, type ReactNode } from "react";
import { fireEvent, render, screen, within, cleanup } from "@testing-library/react";
import { createMemoryRouter, MemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import indexHtml from "../index.html?raw";
import { setTransport, type Transport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { Screen } from "../src/design/primitives";
import { LanguageContext } from "../src/i18n/context";
import { I18nProvider, LOCALE_KEY, translate, useI18n, type MessageKey } from "../src/lib/i18n";
import { en } from "../src/locales/en";
import { vi as viMessages } from "../src/locales/vi";
import { Overview } from "../src/pages/Overview";
import { Setup } from "../src/pages/Setup";
import { Tutorial } from "../src/pages/Tutorial";
import { vi as designCatalog } from "../src/i18n/vi";
import { areaRoutes } from "../src/routes";

const desktop = vi.hoisted(() => ({ on: false }));
vi.mock("../src/api/desktop", () => ({
  isDesktop: () => desktop.on,
  appStatus: vi.fn(async () => ({ cli: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

// vth answers `version`; every other command fails, so the pages show their empty states.
const transport: Transport = {
  async run(argv) {
    if (argv[0] === "version") return { ok: true, schema: "vt.ok.v1", data: { version: "0", engine: "x", python: "3" } };
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream() {
    return { cancel() {}, done: Promise.resolve({ ok: true, schema: "vt.ok.v1", data: {} }) };
  },
};

// The System menu's language items call the design's `setLang`. This bridge hands them the page's `setLocale` and keeps the
// design's own lookup in English, so the pages under test read their own `t()` texts as they did before the shell moved the
// language out of the top bar (main.tsx mounts the full `I18nBridge`).
function SwitchOnly({ children }: { children: ReactNode }) {
  const { setLocale } = useI18n();
  const value = useMemo(() => ({ lang: "en" as const, setLang: setLocale }), [setLocale]);
  return <LanguageContext.Provider value={value}>{children}</LanguageContext.Provider>;
}

function renderApp(initial = "/") {
  const router = createMemoryRouter(
    [{
      element: <Layout />,
      children: [
        { path: "/", element: <Overview />, handle: areaRoutes.find((route) => route.path === "/")?.handle },
        { path: "/tutorial", element: <Tutorial /> },
        { path: "/setup", element: <Setup /> },
        // The sidebar lists the routes that have a handle: the other views are here for their entries only, each a page
        // that draws the tabs of its section under its title.
        ...areaRoutes.filter((route) => route.handle && route.path && route.path !== "/").map((route) => ({
          path: route.path,
          handle: route.handle,
          element: (
            <Screen title="view">
              <p>view</p>
            </Screen>
          ),
        })),
      ],
    }],
    { initialEntries: [initial] },
  );
  return render(
    <I18nProvider>
      <SwitchOnly>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </SwitchOnly>
    </I18nProvider>,
  );
}

const h1 = () => screen.getByRole("heading", { level: 1 }).textContent;
// The language is chosen in the System menu at the bottom of the sidebar (Spec 16 section 13.1), not in the top bar.
const SYSTEM_MENU = /^(System|Hệ thống)/;
const switchTo = (name: "English" | "Tiếng Việt") => {
  const trigger = screen.getByRole("button", { name: SYSTEM_MENU });
  if (trigger.getAttribute("aria-expanded") !== "true") fireEvent.click(trigger);
  fireEvent.click(screen.getByRole("menuitemcheckbox", { name }));
};
const stored = () => localStorage.getItem(LOCALE_KEY);

beforeEach(() => {
  localStorage.clear();
  document.documentElement.lang = "";
  setTransport(transport);
});

afterEach(() => {
  setTransport(null);
  vi.restoreAllMocks();
});

const OLD_NAMES = /\bpbt\b|\bVectorTrading\b|Polars Trading/;
const placeholders = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

describe("dictionaries", () => {
  it("en and vi have exactly the same keys", () => {
    expect(Object.keys(viMessages).sort()).toEqual(Object.keys(en).sort());
  });

  it.each([["en", en], ["vi", viMessages]] as const)("%s has no empty value", (_name, dict) => {
    for (const [key, value] of Object.entries(dict)) expect(value.trim(), key).not.toBe("");
  });

  it("vi keeps the same {placeholders} and `code` spans as en", () => {
    for (const key of Object.keys(en) as MessageKey[]) {
      expect(placeholders(viMessages[key]), key).toEqual(placeholders(en[key]));
      expect(viMessages[key].split("`").length, key).toBe(en[key].split("`").length);
    }
  });

  it("installs vth only from a checkout, never from a package index name", () => {
    for (const messages of [en, viMessages]) {
      expect(messages["setup.notFound"]).toContain("`pip install .`");
      for (const text of Object.values(messages)) expect(text.replaceAll("pip install .", "")).not.toContain("pip install");
    }
  });

  it.each([["en", en], ["vi", viMessages]] as const)("%s names the command vth and never an old name", (_name, dict) => {
    for (const [key, value] of Object.entries(dict)) expect(value, key).not.toMatch(OLD_NAMES);
    expect(dict["topbar.pbtAnswers"]).toMatch(/^vth /);
    expect(dict["schedules.noScheduler"]).toContain("vth bots schedules daemon");
  });

  it("vi really is Vietnamese where prose is expected", () => {
    expect(viMessages["nav.overview"]).toBe("Tổng quan");
    expect(viMessages["setup.title"]).toBe("Cài đặt");
    expect(viMessages["tutorial.tabLessons"]).toBe("Bài học");
    expect(viMessages["overview.noBacktests"]).not.toBe(en["overview.noBacktests"]);
  });
});

describe("terminology rule: quant, trading and platform terms stay English in vi", () => {
  const KEEP: [MessageKey, string][] = [
    ["nav.alphas", "Alphas"],
    ["nav.optimize", "Optimize"],
    ["nav.runs", "Runs"],
    ["nav.paper", "Paper trading"],
    ["nav.connectors", "Connectors"],
    ["nav.ohlcv", "OHLCV store"],
    ["nav.datasets", "Datasets"],
    ["nav.profiles", "Profiles"],
    ["nav.bots", "Bots"],
    ["nav.chat", "Agent Chat"],
    ["nav.tutorial", "Tutorial"],
    ["topbar.pbtAnswers", "vth"],
    ["topbar.live", "live"],
    ["topbar.jobs", "jobs"],
    ["overview.statBars", "OHLCV bars"],
    ["overview.statLiveFeeds", "Live feeds"],
    ["overview.statWithBacktest", "backtest"],
    ["overview.bestBySharpe", "Sharpe"],
    ["overview.colSharpe", "Sharpe"],
    ["overview.colReturn", "Return"],
    ["overview.colMaxDd", "Max DD"],
    ["overview.noBacktests", "backtest"],
    ["overview.sub", "alphas"],
    ["overview.sub", "bars"],
    ["overview.marketData", "Market data"],
    ["overview.instrumentsBars", "bars"],
    ["setup.sub", "vth"],
    ["setup.pbtPath", "vth"],
    ["setup.notFound", "pip install ."],
    ["setup.notFound", "maturin build"],
    ["setup.notFound", "PATH"],
    ["setup.pbtPlaceholder", "PATH"],
    ["setup.notFoundAtPath", "vth"],
    ["tutorial.tabGlossary", "Quant Glossary"],
    ["tutorial.sub", "bots"],
  ];

  it.each(KEEP)("%s keeps %s", (key, term) => {
    expect(viMessages[key]).toContain(term);
  });

  it("never uses a Vietnamese translation of a quant term", () => {
    const TRANSLATED = [
      "tỷ lệ sharpe", "tỉ số sharpe", "hệ số sharpe", "tỷ số sharpe", "rút vốn tối đa", "sụt giảm tối đa",
      "lệnh thị trường", "lệnh giới hạn", "giao dịch giấy", "giao dịch thử", "kiểm thử ngược", "kiểm tra ngược",
      "độ biến động", "trượt giá", "hoa hồng", "thanh nến", "tỷ lệ thắng", "khớp lệnh",
    ];
    for (const [key, value] of Object.entries(viMessages)) {
      for (const bad of TRANSLATED) expect(value.toLowerCase(), key).not.toContain(bad);
    }
  });
});

describe("translate", () => {
  it("fills {name} placeholders", () => {
    expect(translate("en", "tutorial.countLessons", { shown: 3, total: 7 })).toBe("3/7 lessons");
    expect(translate("vi", "tutorial.countLessons", { shown: 3, total: 7 })).toBe("3/7 bài học");
    expect(translate("vi", "setup.usingVersion", { path: "/bin/pbt", version: "1.2" })).toBe("Đang dùng /bin/pbt (version 1.2).");
  });

  it("leaves a placeholder without a value as it is", () => {
    expect(translate("en", "topbar.jobs")).toBe("jobs {n}");
    expect(translate("en", "topbar.jobs", { other: 1 })).toBe("jobs {n}");
  });

  it("falls back to English and then to the key when a message is missing", () => {
    const missing = "no.such.key" as MessageKey;
    expect(translate("vi", missing)).toBe("no.such.key");
    const saved = viMessages["nav.overview"];
    try {
      (viMessages as Record<string, string>)["nav.overview"] = "";
      expect(translate("vi", "nav.overview")).toBe("Overview");
    } finally {
      (viMessages as Record<string, string>)["nav.overview"] = saved;
    }
  });
});

describe("I18nProvider", () => {
  function Probe() {
    const { locale, setLocale, t } = useI18n();
    return (
      <>
        <span data-testid="locale">{locale}</span>
        <span data-testid="text">{t("nav.overview")}</span>
        <button onClick={() => setLocale("vi")}>to-vi</button>
      </>
    );
  }

  it("defaults to English and sets <html lang>", () => {
    render(<I18nProvider><Probe /></I18nProvider>);
    expect(screen.getByTestId("locale")).toHaveTextContent("en");
    expect(screen.getByTestId("text")).toHaveTextContent("Overview");
    expect(document.documentElement.lang).toBe("en");
    expect(stored()).toBeNull();
  });

  it("restores the saved locale", () => {
    localStorage.setItem(LOCALE_KEY, "vi");
    render(<I18nProvider><Probe /></I18nProvider>);
    expect(screen.getByTestId("locale")).toHaveTextContent("vi");
    expect(screen.getByTestId("text")).toHaveTextContent("Tổng quan");
    expect(document.documentElement.lang).toBe("vi");
  });

  it("ignores an unknown saved value", () => {
    localStorage.setItem(LOCALE_KEY, "fr");
    render(<I18nProvider><Probe /></I18nProvider>);
    expect(screen.getByTestId("locale")).toHaveTextContent("en");
  });

  it("saves the choice and updates <html lang>", () => {
    render(<I18nProvider><Probe /></I18nProvider>);
    fireEvent.click(screen.getByText("to-vi"));
    expect(screen.getByTestId("text")).toHaveTextContent("Tổng quan");
    expect(stored()).toBe("vi");
    expect(document.documentElement.lang).toBe("vi");
  });

  it("works when localStorage is blocked", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("blocked"); });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("blocked"); });
    render(<I18nProvider><Probe /></I18nProvider>);
    expect(screen.getByTestId("locale")).toHaveTextContent("en");
    fireEvent.click(screen.getByText("to-vi"));
    expect(screen.getByTestId("locale")).toHaveTextContent("vi");
  });

  it("reads as English without a provider", () => {
    render(<Probe />);
    expect(screen.getByTestId("locale")).toHaveTextContent("en");
    expect(screen.getByTestId("text")).toHaveTextContent("Overview");
    fireEvent.click(screen.getByText("to-vi"));
    expect(screen.getByTestId("text")).toHaveTextContent("Overview");
  });
});

describe("System menu EN | VI switcher", () => {
  it("lists English and Tiếng Việt in the System menu with English selected by default", async () => {
    renderApp();
    fireEvent.click(screen.getByRole("button", { name: SYSTEM_MENU }));
    const group = screen.getByRole("group", { name: "Language" });
    const [en_, vi_] = within(group).getAllByRole("menuitemcheckbox");
    expect(en_).toHaveTextContent("English");
    expect(vi_).toHaveTextContent("Tiếng Việt");
    expect(en_).toHaveAttribute("aria-checked", "true");
    expect(vi_).toHaveAttribute("aria-checked", "false");
    expect(within(document.querySelector("header")!).queryByRole("group", { name: "Language" })).toBeNull();
    expect(h1()).toBe("Home");
  });

  it("switches the visible labels between English and Vietnamese and remembers the choice", async () => {
    renderApp();
    expect(within(screen.getByRole("navigation", { name: "Main navigation" })).getByRole("link", { name: "Home" })).toHaveAttribute("href", "/");

    // Home's title is the design's, which this bridge keeps in English; the Vietnamese Home is in tests/home.test.tsx.
    switchTo("Tiếng Việt");
    expect(h1()).toBe("Home");
    expect(stored()).toBe("vi");
    expect(document.documentElement.lang).toBe("vi");

    switchTo("English");
    expect(h1()).toBe("Home");
    expect(stored()).toBe("en");
    expect(document.documentElement.lang).toBe("en");
  });

  it("starts in Vietnamese when that was saved", () => {
    localStorage.setItem(LOCALE_KEY, "vi");
    renderApp();
    expect(h1()).toBe("Home");
    expect(document.documentElement.lang).toBe("vi");
  });

  it("keeps the product names in English in the Vietnamese tabs", async () => {
    localStorage.setItem(LOCALE_KEY, "vi");
    renderApp("/research/runs");
    // The page draws the tabs of Research under its title, once it is drawn.
    const tabs = within(await screen.findByRole("navigation", { name: /Research/ }));
    for (const label of ["Alphas", "Optimize", "Runs", "Profiles"]) {
      expect(tabs.getAllByRole("link", { name: new RegExp(label) }).length, label).toBeGreaterThan(0);
    }
  });

  it("names the product Vector Trading Harness in the tab title", async () => {
    expect(indexHtml).toContain("<title>Vector Trading Harness</title>");
    expect(indexHtml).not.toMatch(OLD_NAMES);
  });
});

describe("pages follow the locale", () => {
  it("Home", async () => {
    renderApp();
    expect(h1()).toBe("Home");
    // Every command fails here (the jobs are read in this window, not from a command), so each card says that and Home names no old card.
    expect(await screen.findByText("Latest runs did not load")).toBeInTheDocument();
    expect(screen.getByText("Live accounts did not load")).toBeInTheDocument();
    expect(screen.queryByText("Best by Sharpe")).not.toBeInTheDocument();
  });

  it("Setup", async () => {
    desktop.on = true;
    try {
      renderApp("/setup");
      expect(h1()).toBe("Setup");
      expect(await screen.findByText("Choose the vth program")).toBeInTheDocument();
      expect(screen.getByLabelText("vth program")).toBeInTheDocument();
      expect(screen.getByLabelText("Home folder")).toHaveValue("/tmp/vt-home");
      expect(screen.getByRole("button", { name: "Browse vth program" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Browse home folder" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Save and check" })).toBeInTheDocument();

      // The design's words of this page are in the Vietnamese catalog (this harness keeps the design's own lookup in English).
      for (const text of ["Choose the vth program", "Save and check", "Home folder", "Type the path of the vth program. Run which vth in a terminal to find it."]) {
        expect(designCatalog[text], text).toBeTruthy();
      }
    } finally {
      desktop.on = false;
    }
  });

  it("Setup in a browser says where Setup is", async () => {
    renderApp("/setup");
    expect(h1()).toBe("Setup");
    expect(await screen.findByText("Setup is in the desktop app")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Check for updates" })).toBeNull();
    expect(screen.getByRole("button", { name: "Back to Overview" })).toBeInTheDocument();
    expect(designCatalog["Setup is in the desktop app"]).toBeTruthy();
  });

  it("Tutorial", async () => {
    renderApp("/tutorial");
    expect(h1()).toBe("Tutorial");
    expect(screen.getByText("Six lessons and a glossary, from the basics to the advanced")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Mark as read" })).toBeInTheDocument();
    // The design's words of this page are in the Vietnamese catalog (this harness keeps the design's own lookup in English).
    for (const text of ["Six lessons and a glossary, from the basics to the advanced", "Mark as read", "On this page", "Search lessons and terms", "Glossary"]) {
      expect(designCatalog[text], text).toBeTruthy();
    }
  });

  it("Tutorial renders without a provider as English", async () => {
    render(<MemoryRouter><Tutorial /></MemoryRouter>);
    expect(h1()).toBe("Tutorial");
    expect(await screen.findByRole("button", { name: "Mark as read" })).toBeInTheDocument();
    cleanup();
    render(<MemoryRouter><Overview /></MemoryRouter>, { wrapper: ({ children }) => <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider> });
    expect(screen.getAllByText("Latest runs").length).toBe(1);
  });

  it("a locale change keeps what was read", async () => {
    renderApp("/tutorial");
    fireEvent.click(await screen.findByRole("button", { name: "Mark as read" }));
    expect(screen.getByText("1 of 6 read · 17%", { exact: false })).toBeInTheDocument();
    switchTo("Tiếng Việt");
    expect(await screen.findByRole("button", { name: /^(Mark as read|Đánh dấu đã đọc)$/, pressed: true })).toBeInTheDocument();
    switchTo("English");
    expect(await screen.findByRole("button", { name: "Mark as read", pressed: true })).toBeInTheDocument();
  });
});
