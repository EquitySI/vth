import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useMemo, type ReactNode } from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { createMemoryRouter, MemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import indexHtml from "../index.html?raw";
import { setTransport, type Transport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { LanguageContext } from "../src/i18n/context";
import { I18nProvider, LOCALE_KEY, translate, useI18n, type MessageKey } from "../src/lib/i18n";
import { en } from "../src/locales/en";
import { vi as viMessages } from "../src/locales/vi";
import { Overview } from "../src/pages/Overview";
import { Setup } from "../src/pages/Setup";
import { Tutorial } from "../src/pages/Tutorial";
import { areaRoutes } from "../src/routes";

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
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
        // The sidebar lists the routes that have a handle: the other views are here for their entries only.
        ...areaRoutes.filter((route) => route.handle && route.path && route.path !== "/").map((route) => ({ path: route.path, handle: route.handle, element: <p>view</p> })),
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
    expect(h1()).toBe("Overview");
  });

  it("switches the visible labels between English and Vietnamese and remembers the choice", async () => {
    renderApp();
    expect(within(screen.getByRole("navigation", { name: "Main navigation" })).getByRole("link", { name: "Home" })).toHaveAttribute("href", "/");

    switchTo("Tiếng Việt");
    expect(h1()).toBe("Tổng quan");
    expect(stored()).toBe("vi");
    expect(document.documentElement.lang).toBe("vi");

    switchTo("English");
    expect(h1()).toBe("Overview");
    expect(stored()).toBe("en");
    expect(document.documentElement.lang).toBe("en");
  });

  it("starts in Vietnamese when that was saved", () => {
    localStorage.setItem(LOCALE_KEY, "vi");
    renderApp();
    expect(h1()).toBe("Tổng quan");
  });

  it("keeps the product names in English in the Vietnamese sidebar", () => {
    localStorage.setItem(LOCALE_KEY, "vi");
    renderApp();
    const nav = within(screen.getByRole("navigation", { name: "Main navigation" }));
    fireEvent.click(nav.getByRole("button", { name: "Research" }));
    fireEvent.click(nav.getByRole("button", { name: "Live trading" }));
    for (const label of ["Alphas", "Optimize", "Runs", "Profiles", "Paper", "Accounts", "All bots", "Chat"]) {
      expect(nav.getAllByRole("link", { name: new RegExp(label) }).length, label).toBeGreaterThan(0);
    }
  });

  it("names the product Vector Trading Harness in the tab title", async () => {
    expect(indexHtml).toContain("<title>Vector Trading Harness</title>");
    expect(indexHtml).not.toMatch(OLD_NAMES);
  });
});

describe("pages follow the locale", () => {
  it("Overview", async () => {
    renderApp();
    expect(h1()).toBe("Overview");
    expect(screen.getByText("With a backtest")).toBeInTheDocument();
    expect(screen.getByText("Best by Sharpe")).toBeInTheDocument();
    expect(screen.getByText("Recent runs")).toBeInTheDocument();
    expect(screen.getByText("Market data")).toBeInTheDocument();
    expect(screen.getByText("No backtests yet. Open an alpha and run one.")).toBeInTheDocument();

    switchTo("Tiếng Việt");
    expect(h1()).toBe("Tổng quan");
    expect(screen.getByText(viMessages["overview.sub"])).toBeInTheDocument();
    expect(screen.getByText("Đã có backtest")).toBeInTheDocument();
    expect(screen.getByText("Tốt nhất theo Sharpe")).toBeInTheDocument();
    expect(screen.getByText("Runs gần đây")).toBeInTheDocument();
    expect(screen.getByText("Chưa có backtest nào. Hãy mở một alpha và chạy backtest.")).toBeInTheDocument();
    expect(screen.getByText("Trạng thái")).toBeInTheDocument();
    expect(screen.getByText("Thời gian")).toBeInTheDocument();
    // terms stay English
    expect(screen.getAllByText("Sharpe").length).toBeGreaterThan(0);
    expect(screen.getByText("Max DD")).toBeInTheDocument();
    expect(screen.getByText("OHLCV bars")).toBeInTheDocument();
    expect(screen.queryByText("With a backtest")).not.toBeInTheDocument();
  });

  it("Setup", async () => {
    renderApp("/setup");
    expect(h1()).toBe("Setup");
    expect(await screen.findByText(/vth was not found\. Install it with/)).toBeInTheDocument();
    expect(screen.getByText("pip install .").tagName).toBe("CODE");
    expect(screen.getByText("Path of vth")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("search PATH")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Browse…" })).toHaveLength(2);

    switchTo("Tiếng Việt");
    expect(h1()).toBe("Cài đặt");
    expect(screen.getByText(/Không tìm thấy vth\. Hãy cài bằng/)).toBeInTheDocument();
    expect(screen.getByText("pip install .").tagName).toBe("CODE");
    expect(screen.getByText("maturin build").tagName).toBe("CODE");
    expect(screen.getByText("Đường dẫn của vth")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("tìm trong PATH")).toBeInTheDocument();
    expect(screen.getByText("Thư mục dữ liệu (alphas, datasets, runs)")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Chọn…" })).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Lưu và kiểm tra" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Lưu và kiểm tra" }));
    expect(await screen.findByText("Không tìm thấy vth tại đường dẫn đó.")).toBeInTheDocument();
  });

  it("Tutorial chrome", () => {
    renderApp("/tutorial");
    expect(h1()).toBe("Tutorial");
    expect(screen.getByRole("tab", { name: /Lessons/ })).toBeInTheDocument();
    expect(screen.getByLabelText("Search tutorial")).toHaveAttribute("placeholder", "Search lessons, key terms and content…");
    expect(screen.getByRole("group", { name: "Level" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "All levels" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "All topics" })).toBeInTheDocument();
    expect(screen.getByTestId("tutorial-count")).toHaveTextContent(/^\d+\/\d+ lessons$/);
    expect(within(screen.getByTestId("tutorial-reader")).getByRole("button", { name: /Next/ })).toBeInTheDocument();

    switchTo("Tiếng Việt");
    expect(screen.getByText(viMessages["tutorial.sub"])).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Bài học/ })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Quant Glossary/ })).toBeInTheDocument();
    expect(screen.getByLabelText("Tìm trong tutorial")).toHaveAttribute("placeholder", "Tìm bài học, thuật ngữ chính và nội dung…");
    expect(screen.getByRole("group", { name: "Cấp độ" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Chủ đề" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Tất cả cấp độ" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Tất cả chủ đề" })).toBeInTheDocument();
    expect(screen.getByTestId("tutorial-count")).toHaveTextContent(/^\d+\/\d+ bài học$/);
    expect(screen.getByRole("navigation", { name: "Mục lục bài học" })).toBeInTheDocument();
    const reader = within(screen.getByTestId("tutorial-reader"));
    expect(reader.getByRole("button", { name: /Tiếp/ })).toBeInTheDocument();
    expect(reader.getByRole("button", { name: /Trước/ })).toBeDisabled();
    expect(reader.getAllByRole("button", { name: "Sao chép code" }).length).toBeGreaterThan(0);
    expect(reader.getByText(/phút đọc$/)).toBeInTheDocument();
    expect(reader.getByLabelText("Thuật ngữ chính")).toBeInTheDocument();
    expect(reader.getByRole("navigation", { name: "Điều hướng bài học" })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Tìm trong tutorial"), { target: { value: "zzz-no-such-lesson-zzz" } });
    expect(screen.getByText("Không có bài học nào khớp với bộ lọc này.")).toBeInTheDocument();
    expect(screen.getByText("Hãy chọn cấp độ, chủ đề hoặc từ khoá khác để xem bài học.")).toBeInTheDocument();
    expect(screen.getByTestId("tutorial-count")).toHaveTextContent(/^0\/\d+ bài học$/);

    fireEvent.click(screen.getByRole("tab", { name: /Quant Glossary/ }));
    expect(screen.getByLabelText("Tìm trong tutorial")).toHaveAttribute("placeholder", "Tìm thuật ngữ trong glossary…");
    expect(screen.getByText("Không có thuật ngữ nào khớp với bộ lọc này.")).toBeInTheDocument();
    expect(screen.getByTestId("tutorial-count")).toHaveTextContent(/^0\/\d+ thuật ngữ$/);

    switchTo("English");
    expect(screen.getByText("No glossary term matches these filters.")).toBeInTheDocument();
  });

  it("Tutorial copy button follows the locale", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    localStorage.setItem(LOCALE_KEY, "vi");
    renderApp("/tutorial?lesson=03-first-alpha-backtest");
    const [button] = screen.getAllByRole("button", { name: "Sao chép code" });
    fireEvent.click(button!);
    expect(await screen.findAllByRole("button", { name: "Đã sao chép" })).not.toHaveLength(0);
  });

  it("render without a provider as English", () => {
    render(<MemoryRouter><Tutorial /></MemoryRouter>);
    expect(h1()).toBe("Tutorial");
    expect(screen.getByLabelText("Search tutorial")).toBeInTheDocument();
    render(<MemoryRouter><Overview /></MemoryRouter>, { wrapper: ({ children }) => <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider> });
    expect(screen.getAllByText("Best by Sharpe").length).toBe(1);
  });

  it("a locale change does not remount the page state", () => {
    renderApp("/tutorial");
    fireEvent.change(screen.getByLabelText("Search tutorial"), { target: { value: "backtest" } });
    switchTo("Tiếng Việt");
    expect(screen.getByLabelText("Tìm trong tutorial")).toHaveValue("backtest");
    switchTo("English");
    expect(screen.getByLabelText("Search tutorial")).toHaveValue("backtest");
  });
});
