import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cancelJob, dismissJob, startJob } from "../src/api/jobs";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { idError } from "../src/components/bots/idError";
import { orderProblem } from "../src/components/connectors/orderProblem";
import { JobsTray } from "../src/components/JobsTray";
import { I18nBridge } from "../src/i18n";
import { I18nProvider, LOCALE_KEY, translate, type Locale, type MessageKey, type Translate } from "../src/lib/i18n";
import { en } from "../src/locales/en";
import { TERMS } from "../src/i18n/terms";
import { traceTranslations, translate as translateWords } from "../src/i18n/translate";
import { vi as viMessages } from "../src/locales/vi";
import { BotDock } from "../src/components/dock/BotDock";
import { Bots } from "../src/pages/Bots";
import { BotWorkspace } from "../src/pages/BotWorkspace";
import { Chat } from "../src/pages/Chat";
import { Connectors } from "../src/pages/Connectors";
import { Paper } from "../src/pages/Paper";
import { Schedules } from "../src/pages/Schedules";
import { FIXTURE_BOTS_LIST, FIXTURE_DEPARTMENTS_LIST, FIXTURE_MEMORY_LIST } from "./fixtures/bots";
import { FIXTURE_SCHEDULE_HOURLY, FIXTURE_SCHEDULE_MORNING } from "./fixtures/schedules";

vi.mock("../src/components/Chart", () => ({ Chart: () => null }));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });

const PAPER_STATUS = {
  session: { id: "s1", started_at: "2026-01-01T00:00:00Z", alpha: "ema_cross", profile: "binance_spot", feed: "dataset:btc_1d", interval: "1d", max_order_value: 2000, max_orders_per_bar: 50, strategy: null },
  control_state: "running",
  flatten_on_stop: false,
  stop_file: false,
  last_bar: "2026-01-01T00:00:00Z",
  equity: 100000,
  cash: 90000,
  drawdown: -0.01,
  metrics: { total_return: 0.0234, sharpe_ratio: 1.4, max_drawdown: -0.03, fee_rate: 0.001, turnover: 4.2, win_rate: 0.5, round_trips: 8 },
  members: [],
  residual: null,
  counts: { bars: 12, fills: 0, decisions: 0 },
  positions: [],
  events: [],
};

/** What `paper status` answers: null is a PC with no session. */
let paperAnswer: typeof PAPER_STATUS | null = PAPER_STATUS;

const CONNECTOR = {
  id: "demo",
  name: "Demo venue",
  version: "1.0",
  description: "A venue for tests",
  fields: [],
  auth_steps: [],
  capabilities: {
    markets: ["spot"],
    order_types: ["MARKET", "LIMIT"],
    tifs: ["DAY"],
    environments: ["SANDBOX", "LIVE"],
    supports_cancel: true,
    supports_partial_fill: true,
    supports_stream: false,
    instrument_source: "static",
    notes: "",
  },
};

const ACCOUNT = {
  key: "demo:main",
  connector: "demo",
  account: "main",
  environment: "SANDBOX",
  version: 1,
  fields: [],
  session: { present: true },
  live_enabled: false,
  max_order_value: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  halted: false,
};

const SNAPSHOT = { key: "demo:main", account_id: "a", environment: "SANDBOX", currency: "USDT", cash: "10", equity: "10", buying_power: "10", positions: [], at: "2026-01-01T00:00:00Z" };

const transport: Transport = {
  async run(argv) {
    const [a, b, c] = argv;
    if (a === "paper" && b === "status") return paperAnswer === null ? { ok: false, schema: "vt.error.v1", error: { code: "PAPER_ERROR", message: "there is no paper state" } } : ok(paperAnswer);
    if (a === "paper" && b === "table") return ok({ name: c, columns: {} });
    if (a === "connectors" && b === "list") return ok({ connectors: [CONNECTOR] });
    if (a === "connectors" && b === "accounts") return ok({ accounts: [ACCOUNT] });
    if (a === "connectors" && b === "account") return ok(SNAPSHOT);
    if (a === "connectors" && b === "orders") return ok({ open_orders: [], history: [] });
    if (a === "connectors" && b === "fills") return ok({ fills: [] });
    if (a === "connectors" && b === "instruments") return ok({ instruments: [] });
    if (a === "connectors" && b === "doctor") return ok({ key: "demo:main", ok: true, checks: [] });
    if (a === "bots" && b === "list") return ok(FIXTURE_BOTS_LIST);
    if (a === "bots" && b === "show") return ok(FIXTURE_BOTS_LIST.items.find((bot) => bot.id === argv.at(-1)) ?? FIXTURE_BOTS_LIST.items[0]);
    if (a === "bots" && b === "memory" && c === "list") return ok(FIXTURE_MEMORY_LIST);
    if (a === "bots" && b === "profile") return ok({ bot: "father", template: null, files: { "AGENTS.md": { text: "# Father", bytes: 8, sha256: "a".repeat(64), default: false }, "SOUL.md": { text: "Calm.", bytes: 5, sha256: "b".repeat(64), default: true }, "MEMORY.md": { text: "# Memory", bytes: 8, sha256: "c".repeat(64), default: true } }, skills: [] });
    if (a === "bots" && b === "skills") return ok({ bot_id: "father", items: [] });
    if (a === "bots" && b === "templates") return ok({ items: [{ id: "quant-researcher", version: 1, name: "Quant Researcher", description: "Finds, writes and tunes alphas; explains runs", skills: [] }], total: 1 });
    if (a === "departments" && b === "list") return ok(FIXTURE_DEPARTMENTS_LIST);
    if (a === "bots" && b === "schedules" && c === "list") {
      const items = [FIXTURE_SCHEDULE_MORNING, FIXTURE_SCHEDULE_HOURLY];
      return ok({ items, total: items.length, scheduler: { enabled: true, running: false } });
    }
    if (a === "chat" && b === "harnesses") return ok({ items: [] });
    if (a === "chat" && (b === "sessions" || b === "session")) return ok({ items: [] });
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream() {
    // A job that never ends, so the tray keeps showing it as running.
    return { cancel() {}, done: new Promise<Envelope>(() => {}) };
  },
};

function renderIn(locale: Locale, ui: ReactElement, initial = "/", bridged = false) {
  localStorage.setItem(LOCALE_KEY, locale);
  const page = (
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[initial]}>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
  // The accounts screens are the design's: they translate through the bridge (English text as the key).
  return render(<I18nProvider>{bridged ? <I18nBridge>{page}</I18nBridge> : page}</I18nProvider>);
}

const body = () => document.body.textContent ?? "";
const h1 = () => screen.getByRole("heading", { level: 1 }).textContent;
const noRawKeys = () => expect(body()).not.toMatch(/\b(paper|connectors|live|jobsTray|bots|botWs|botChat|activity|settings|editor|instructions|memory|skills|files|schedules|chat)\.[a-z]+[A-Z]\w*/);

beforeEach(() => {
  localStorage.clear();
  setTransport(transport);
});

afterEach(() => {
  setTransport(null);
  vi.restoreAllMocks();
});

const PREFIXES = ["paper.", "connectors.", "live.", "jobsTray.", "bots.", "botWs.", "botChat.", "activity.", "settings.", "editor.", "instructions.", "memory.", "skills.", "files.", "schedules.", "chat."];
const operationKeys = () => (Object.keys(en) as MessageKey[]).filter((k) => PREFIXES.some((p) => k.startsWith(p)));

describe("operations dictionaries", () => {
  it("cover a real set of keys", () => {
    expect(operationKeys().length).toBeGreaterThan(450);
  });

  it("en and vi have the same keys and no empty value", () => {
    expect(Object.keys(viMessages).sort()).toEqual(Object.keys(en).sort());
    for (const key of Object.keys(en) as MessageKey[]) {
      expect(en[key].trim(), `en ${key}`).not.toBe("");
      expect(viMessages[key].trim(), `vi ${key}`).not.toBe("");
    }
  });

  it("vi keeps the {placeholders}, `code` spans and **bold** spans of en", () => {
    const names = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    for (const key of operationKeys()) {
      expect(names(viMessages[key]), key).toEqual(names(en[key]));
      expect(viMessages[key].split("`").length, key).toBe(en[key].split("`").length);
      expect(viMessages[key].split("**").length, key).toBe(en[key].split("**").length);
    }
  });

  it("keeps quant, trading and platform terms in English", () => {
    const KEEP: [MessageKey, string][] = [
      ["paper.title", "Paper trading"],
      ["paper.sub", "order"],
      ["paper.drawdown", "Drawdown"],
      ["paper.equity", "Equity"],
      ["paper.fills", "Fills"],
      ["paper.flatten", "flatten"],
      ["paper.flattenTitle", "position"],
      ["paper.follow", "vth data live"],
      ["connectors.sub", "SANDBOX"],
      ["connectors.sub", "LIVE"],
      ["connectors.sub", "dry run"],
      ["connectors.halt", "Halt"],
      ["connectors.haltAbout", "order"],
      ["connectors.recentFills", "Fills"],
      ["connectors.positions", "Positions"],
      ["connectors.orderTicket", "Order ticket"],
      ["connectors.limitPrice", "Limit price"],
      ["connectors.problemLimitPrice", "limit order"],
      ["connectors.instrumentLimits", "min notional"],
      ["bots.title", "Bots"],
      ["bots.chiefOfStaff", "Chief of staff"],
      ["chat.title", "Agent Chat"],
      ["schedules.title", "Schedules"],
      ["schedules.noScheduler", "vth serve"],
      ["settings.accessAbout", "paper status"],
    ];
    for (const [key, term] of KEEP) expect(viMessages[key], `${key} keeps ${term}`).toContain(term);
  });

  it("never translates a quant or trading term into Vietnamese", () => {
    const TRANSLATED = [
      "tỷ lệ sharpe", "rút vốn tối đa", "sụt giảm tối đa", "giao dịch giấy", "giao dịch mô phỏng", "lệnh thị trường",
      "lệnh giới hạn", "lệnh dừng", "khớp lệnh", "đặt lệnh", "trượt giá", "hoa hồng", "vị thế", "đòn bẩy",
      "bước giá", "tỷ lệ thắng", "công tắc ngắt", "lịch biểu",
    ];
    for (const key of operationKeys()) {
      for (const bad of TRANSLATED) expect(viMessages[key].toLowerCase(), key).not.toContain(bad);
    }
  });

  it("translates the problems that the API layer reports in English", () => {
    const t: Translate = (key, vars) => translate("vi", key, vars);
    expect(idError(t, "ID is required")).toBe("ID là bắt buộc");
    expect(idError(t, "ID 'father' is reserved")).toBe("ID 'father' đã được dành riêng");
    expect(idError(t, "something new")).toBe("something new");
    expect(orderProblem(t, "quantity must be a multiple of 0.001")).toBe("quantity phải là bội số của 0.001");
    expect(orderProblem(t, "order value is below the minimum notional 5")).toBe("giá trị order thấp hơn min notional 5");
    expect(orderProblem(t, "a limit order needs a positive price")).toBe("limit order cần giá dương");
    expect(orderProblem(t, "something new")).toBe("something new");
    const enT: Translate = (key, vars) => translate("en", key, vars);
    expect(orderProblem(enT, "quantity is above the maximum 9")).toBe("quantity is above the maximum 9");
  });
});

const NAMED = ["aria-label", "title", "placeholder", "alt", "data-label"];
const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));

/** Every text a person can read or hear in `root`; the words of one element are one text, as the translator reads them. */
function textsOf(root: ParentNode): string[] {
  const found = new Set<string>();
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no], script, style")) continue;
    const own = [...element.childNodes].filter((node) => node.nodeType === Node.TEXT_NODE).map((node) => node.textContent ?? "").join("").replace(/\s+/g, " ").trim();
    if (own !== "") found.add(own);
    for (const name of NAMED) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  return [...found];
}

/** Nothing to translate: figures, terms, ids and the values of the fake PC. */
const PAPER_DATA = ["ema_cross", "rev_demo", "crypto_core", "binance_spot", "dataset:btc_1d", "BTCUSDT", "ORDER_REDUCED", "s1"];
function wordsMissing(texts: readonly string[]): string[] {
  return texts
    .map((text) => text.replace(/\u200b/g, ""))
    .filter((text) => {
      const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text.replace(/\d[\d.,]*x\b/g, " "));
      if (!/\p{L}/u.test(rest) || PAPER_DATA.some((item) => text.includes(item))) return false;
      const seen = new Set<string>();
      traceTranslations(seen);
      try {
        translateWords(text, "vi");
      } finally {
        traceTranslations(null);
      }
      return seen.size === 0;
    })
    .sort();
}

describe("operations pages", () => {
  it("Paper stays English by default", async () => {
    renderIn("en", <Paper />, "/", true);
    expect(await screen.findByRole("heading", { level: 1, name: "Paper" })).toBeTruthy();
    expect(await screen.findByText("Events")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Stop and flatten" })).toBeTruthy();
    expect(body()).toContain("ema_cross on binance_spot, 1d bars");
    noRawKeys();
  });

  it("Paper switches to Vietnamese and keeps trading terms", async () => {
    renderIn("vi", <Paper />, "/", true);
    expect(await screen.findByRole("heading", { level: 1, name: "Paper" })).toBeTruthy();
    expect(await screen.findByText("Sự kiện")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Dừng và đóng vị thế" })).toBeTruthy();
    for (const text of ["Drawdown hiện tại", "Tiền mặt"]) expect(screen.getByText(text), text).toBeTruthy();
    expect(body()).toContain("Sharpe");
    expect(body()).not.toContain("Events");
    noRawKeys();
  });

  it("every text of Paper has a Vietnamese entry, in each of its states", async () => {
    const states: [string, Partial<typeof PAPER_STATUS> | "none"][] = [
      ["running with positions and events", {
        positions: [{ symbol: "BTCUSDT", qty: 1, avg_price: 100, market_value: 110 }],
        counts: { bars: 12, fills: 2, decisions: 1 },
        events: [{ at: "2026-01-01T00:00:00Z", code: "ORDER_REDUCED", details: { symbol: "BTCUSDT", limit: 2000 } }],
      } as never],
      ["a version's session", {
        session: { ...PAPER_STATUS.session, alpha: "crypto_core@3", strategy: { name: "crypto_core", version: 3 } },
        members: [{ alpha: "ema_cross", weight: 0.6, contribution: 0.02 }, { alpha: "rev_demo", weight: 0.4, contribution: null }],
        residual: 0.003,
      } as never],
      ["paused", { control_state: "paused" }],
      ["stopped", { control_state: "stopped", stop_file: true, flatten_on_stop: true }],
      ["too short to compute", { metrics: { total_return: 0.01, sharpe_ratio: null, max_drawdown: 0, fee_rate: 0, turnover: 0, win_rate: null, round_trips: 0 } } as never],
      ["no session", "none"],
    ];
    for (const [name, over] of states) {
      paperAnswer = over === "none" ? null : { ...PAPER_STATUS, ...over };
      renderIn("en", <Paper />, "/", true);
      await screen.findByRole("heading", { level: 1, name: "Paper" });
      await screen.findByText(over === "none" ? "No paper session" : "Events");
      await new Promise((resolve) => setTimeout(resolve, 30));
      // The drift card under the screen is the app's own component and reads the app's `t()` catalog.
      const screenOnly = document.body.cloneNode(true) as HTMLElement;
      screenOnly.querySelector('section[aria-label="Drift & slippage"]')?.remove();
      expect(wordsMissing(textsOf(screenOnly)).map((text) => `${name}: ${text}`)).toEqual([]);
      cleanup();
    }
    paperAnswer = PAPER_STATUS;
  });

  it("Accounts in English: the center and an account's detail", async () => {
    renderIn("en", <Connectors />, "/", true);
    expect(h1()).toBe("Accounts");
    expect(await screen.findByRole("button", { name: "Add account" })).toBeTruthy();
    cleanup();
    renderIn("en", <Connectors />, "/connectors?account=demo:main", true);
    expect(await screen.findByText("Balances and positions")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Halt account demo:main" })).toBeTruthy();
    noRawKeys();
  });

  it("Accounts in Vietnamese keeps Halt, dry run, order and SANDBOX terms", async () => {
    renderIn("vi", <Connectors />, "/connectors?account=demo:main", true);
    expect(await screen.findByText("Số dư và vị thế")).toBeTruthy();
    expect(screen.getByRole("button", { name: /^Halt/ })).toBeTruthy();
    expect(body()).not.toContain("Balances and positions");
    noRawKeys();
  });

  it("Bots in Vietnamese", async () => {
    renderIn("vi", <Bots />, "/bots", true);
    expect(await screen.findByRole("heading", { level: 2, name: "Chief of staff" })).toBeTruthy();
    expect(h1()).toBe("Bots");
    expect(screen.getByRole("button", { name: "Bot mới" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Lịch chạy" })).toBeTruthy();
    expect(screen.getByRole("heading", { level: 2, name: "Chưa có phòng ban" })).toBeTruthy();
    expect(body()).toContain("4 bot trong 1 phòng ban");
    expect(body()).toContain("Không chat được");
    expect(body()).not.toContain("No department");
    fireEvent.click(screen.getByRole("button", { name: "Bot mới" }));
    expect(await screen.findByRole("button", { name: "Tạo bot" })).toBeTruthy();
    expect(await screen.findByText("Việc bot làm")).toBeTruthy();
    expect(body()).not.toContain("Create bot");
    noRawKeys();
  });

  it("BotWorkspace translates its tabs, its buttons and the words of Enable and Disable", async () => {
    renderIn(
      "vi",
      <Routes><Route path="/bots/:id" element={<BotWorkspace />} /></Routes>,
      "/bots/helper",
      true,
    );
    expect(await screen.findByRole("tab", { name: "Tổng quan" })).toBeTruthy();
    for (const name of [/^Hồ sơ/, /^Kỹ năng/, /^Bộ nhớ/, /^File/]) expect(screen.getByRole("tab", { name }), String(name)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Cài đặt" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Bật Helper" })).toBeTruthy();
    expect(body()).toContain("Helper đang tắt");
    expect(body()).toContain("Bật lại bằng nút Bật.");
    expect(body()).not.toContain("is off");
    noRawKeys();
  });

  it("Schedules in Vietnamese", async () => {
    renderIn("vi", <I18nBridge><Schedules /></I18nBridge>);
    expect(await screen.findByRole("table", { name: "Lịch chạy" })).toBeTruthy();
    expect(h1()).toBe("Lịch chạy");
    expect(screen.getByRole("button", { name: "Tạm dừng hết" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Lịch mới" })).toBeTruthy();
    expect(screen.getByText("Trình lập lịch không chạy, nên lịch chạy không được kích hoạt.")).toBeTruthy();
    expect(body()).not.toContain("Pause all");
    noRawKeys();
  });

  it("Chat in English and Vietnamese", async () => {
    const first = renderIn("en", <Chat />, "/", true);
    expect(await screen.findByText("No conversations yet")).toBeTruthy();
    expect(h1()).toBe("Chat");
    expect(screen.getByRole("button", { name: "New chat" })).toBeTruthy();
    noRawKeys();
    first.unmount();

    renderIn("vi", <Chat />, "/", true);
    expect(await screen.findByText("Chưa có hội thoại nào")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Chat mới" })).toBeTruthy();
    expect(body()).not.toContain("No conversations yet");
    noRawKeys();
  });

  it("every text of Chat and the Bot Dock has a Vietnamese entry", async () => {
    const session = { id: "s_1", harness: "claude", model: "m1", reasoning: null, conversation_id: null, title: "Morning check", created_at: "2026-11-30T09:00:00Z", updated_at: "2026-11-30T09:30:00Z", message_count: 2, bot_id: "analyst", schedule_id: "morning-report", home: false, home_until: null };
    const stored = [
      { id: "m_1", session_id: "s_1", role: "user", content: "How did paper do overnight?", created_at: "2026-11-30T09:29:40Z", harness: "claude", context: { url: "/paper", kind: "page", summary: ["page /paper"], bytes: 420, truncated: false, redacted: 0, sent_to: "claude", text: "x" } },
      { id: "m_2", session_id: "s_1", role: "assistant", content: "Equity is up.", created_at: "2026-11-30T09:30:00Z" },
    ];
    const harness = { name: "claude", display_name: "Claude", status: "ready", detected: true, path: "/bin/claude", version: "1", enabled: true, default_model: "m1", extra_args: [], login_hint: null };
    const chatTransport: Transport = {
      async run(argv) {
        const [a, b, c] = argv;
        if (a === "bots" && b === "list") return ok(FIXTURE_BOTS_LIST);
        if (a === "chat" && b === "harnesses") return ok({ items: [harness, { ...harness, name: "codex", display_name: "Codex", status: "not_detected", detected: false }] });
        if (a === "chat" && b === "models") return ok({ harness: c, items: [{ id: "m1", name: "M1", is_default: true }], source: "static" });
        if (a === "chat" && b === "sessions" && c === "list") return ok({ items: [session] });
        if (a === "chat" && b === "sessions" && c === "show") return ok({ session, messages: stored });
        if (a === "chat" && b === "sessions" && c === "home") return ok({ session: { ...session, home: true, title: "Home" }, created: false });
        if (a === "remote" && b === "status") return ok({ running: true, server: { name: "workstation" }, devices: { active: 0 }, pending_codes: 0 });
        if (a === "runs" && b === "list") return ok({ total: 1, page: 1, page_size: 5, items: [{ id: "r_1", alpha: "mom_demo", dataset: "sample_panel", kind: "backtest" }] });
        if (a === "data" && b === "list") return ok({ items: [{ id: "sample_panel", interval: "1m", rows: 7500 }] });
        if (a === "bots" && b === "schedules") return ok({ items: [{ bot_id: "analyst", id: "morning-report", name: "Morning report" }], total: 1, scheduler: { enabled: true, running: true } });
        return ok({});
      },
      stream() {
        throw new Error("no stream");
      },
    };
    setTransport(chatTransport);
    const { unmount } = renderIn("en", <Chat />, "/chat?session=s_1", true);
    await screen.findByText("Equity is up.");
    const seen: string[] = [...textsOf(document.body)];
    fireEvent.click(document.querySelector("button[aria-expanded=false]") as HTMLElement);
    fireEvent.click(screen.getByRole("button", { name: "Chat actions" }));
    seen.push(...textsOf(document.body));
    fireEvent.keyDown(document.body, { key: "Escape" });
    unmount();
    expect(wordsMissing(seen.filter((text) => !/Morning check|Morning report|workstation|analyst|Analyst|^\d|bytes to claude|^claude · m1$/i.test(text)))).toEqual([]);
  });

  it("every text of the Bot Dock has a Vietnamese entry", async () => {
    const session = { id: "s_1", harness: "claude", model: "m1", reasoning: null, conversation_id: null, title: "Home", created_at: "2026-11-30T09:00:00Z", updated_at: "2026-11-30T09:30:00Z", message_count: 2, bot_id: "father", schedule_id: null, home: true, home_until: "2026-12-01T09:00:00Z" };
    const stored = [
      { id: "m_1", session_id: "s_1", role: "user", content: "How did paper do overnight?", created_at: "2026-11-30T09:29:40Z", harness: "claude", context: { url: "/paper", kind: "page", summary: ["page /paper"], bytes: 420, truncated: false, redacted: 0, sent_to: "claude", text: "x" } },
      { id: "m_2", session_id: "s_1", role: "assistant", content: "Equity is up.", created_at: "2026-11-30T09:30:00Z" },
    ];
    const harness = { name: "claude", display_name: "Claude", status: "ready", detected: true, path: "/bin/claude", version: "1", enabled: true, default_model: "m1", extra_args: [], login_hint: null };
    setTransport({
      async run(argv) {
        const [a, b, c] = argv;
        if (a === "bots" && b === "list") return ok(FIXTURE_BOTS_LIST);
        if (a === "chat" && b === "harnesses") return ok({ items: [harness] });
        if (a === "chat" && b === "models") return ok({ harness: c, items: [{ id: "m1", name: "M1", is_default: true }], source: "static" });
        if (a === "chat" && b === "sessions" && c === "home") return ok({ session, created: false });
        if (a === "chat" && b === "sessions" && c === "list") return ok({ items: [session] });
        if (a === "chat" && b === "sessions" && c === "show") return ok({ session, messages: stored });
        if (a === "remote" && b === "status") return ok({ running: true, server: { name: "workstation" }, devices: { active: 0 }, pending_codes: 0 });
        return ok({});
      },
      stream() {
        throw new Error("no stream");
      },
    });
    const state = { open: true, width: 380, bot: "father", sessionByBot: {}, sendContext: true };
    const { unmount } = renderIn("en", <BotDock state={state} patch={() => {}} page={{ url: "/paper", contextUrl: "/paper" }} onBusyChange={() => {}} />, "/paper", true);
    await screen.findByText("Equity is up.");
    const seen: string[] = [...textsOf(document.body)];
    const closed = document.querySelector("button[aria-expanded=false]");
    if (closed) fireEvent.click(closed);
    seen.push(...textsOf(document.body));
    unmount();
    expect(wordsMissing(seen.filter((text) => !/Home|workstation|Father|^F$|^Resize the dock$|^\d|bytes to claude|^claude · m1$/i.test(text)))).toEqual([]);
  });

  it("JobsTray in English and Vietnamese", async () => {
    let live = "";
    let download = "";
    act(() => {
      live = startJob("live", "live btc_1d", ["data", "live"]);
      download = startJob("download", "download btc_1d", ["data", "download"]);
    });
    try {
      const first = renderIn("en", <JobsTray />);
      expect(screen.getByText("Jobs")).toBeTruthy();
      expect(screen.getByText("● realtime feed")).toBeTruthy();
      expect(screen.getAllByTitle("Stop").length).toBe(2);
      first.unmount();

      renderIn("vi", <JobsTray />);
      await waitFor(() => expect(screen.getAllByTitle("Dừng").length).toBe(2));
      expect(screen.getByText("Jobs")).toBeTruthy();
      expect(screen.getByText("● realtime feed")).toBeTruthy();
      expect(screen.queryByTitle("Stop")).toBeNull();
    } finally {
      act(() => {
        for (const id of [live, download]) {
          cancelJob(id);
          dismissJob(id);
        }
      });
    }
  });
});
