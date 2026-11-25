import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cancelJob, dismissJob, startJob } from "../src/api/jobs";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { idError } from "../src/components/bots/idError";
import { orderProblem } from "../src/components/connectors/orderProblem";
import { JobsTray } from "../src/components/JobsTray";
import { I18nProvider, LOCALE_KEY, translate, type Locale, type MessageKey, type Translate } from "../src/lib/i18n";
import { en } from "../src/locales/en";
import { vi as viMessages } from "../src/locales/vi";
import { Bots } from "../src/pages/Bots";
import { BotWorkspace } from "../src/pages/BotWorkspace";
import { Chat } from "../src/pages/Chat";
import { Connectors } from "../src/pages/Connectors";
import { Paper } from "../src/pages/Paper";
import { Schedules } from "../src/pages/Schedules";
import { FIXTURE_BOTS_LIST, FIXTURE_DEPARTMENTS_LIST } from "./fixtures/bots";
import { FIXTURE_SCHEDULE_HOURLY, FIXTURE_SCHEDULE_MORNING } from "./fixtures/schedules";

vi.mock("../src/components/Chart", () => ({ Chart: () => null }));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });

const PAPER_STATUS = {
  session: { id: "s1", alpha: "ema_cross", profile: "binance_spot", feed: "dataset:btc_1d" },
  control_state: "running",
  stop_file: false,
  last_bar: "2026-01-01T00:00:00Z",
  equity: 100000,
  cash: 90000,
  drawdown: -0.01,
  counts: { fills: 0 },
  positions: [],
  events: [],
};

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
    if (a === "paper" && b === "status") return ok(PAPER_STATUS);
    if (a === "paper" && b === "table") return ok({ name: c, columns: {} });
    if (a === "connectors" && b === "list") return ok({ connectors: [CONNECTOR] });
    if (a === "connectors" && b === "accounts") return ok({ accounts: [ACCOUNT] });
    if (a === "connectors" && b === "account") return ok(SNAPSHOT);
    if (a === "connectors" && b === "orders") return ok({ open_orders: [], history: [] });
    if (a === "connectors" && b === "fills") return ok({ fills: [] });
    if (a === "connectors" && b === "instruments") return ok({ instruments: [] });
    if (a === "connectors" && b === "doctor") return ok({ key: "demo:main", ok: true, checks: [] });
    if (a === "bots" && b === "list") return ok(FIXTURE_BOTS_LIST);
    if (a === "bots" && b === "show") return ok(FIXTURE_BOTS_LIST.items[0]);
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

function renderIn(locale: Locale, ui: ReactElement, initial = "/") {
  localStorage.setItem(LOCALE_KEY, locale);
  return render(
    <I18nProvider>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={[initial]}>{ui}</MemoryRouter>
      </QueryClientProvider>
    </I18nProvider>,
  );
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
      ["paper.follow", "pbt data live"],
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
      ["schedules.noScheduler", "pbt serve"],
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

describe("operations pages", () => {
  it("Paper stays English by default", async () => {
    renderIn("en", <Paper />);
    expect(h1()).toBe("Paper trading");
    expect(await screen.findByText("Recent events")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Stop and flatten" })).toBeTruthy();
    expect(body()).toContain("last bar 2026-01-01T00:00:00Z");
    noRawKeys();
  });

  it("Paper switches to Vietnamese and keeps trading terms", async () => {
    renderIn("vi", <Paper />);
    expect(h1()).toBe("Paper trading");
    expect(await screen.findByText("Sự kiện gần đây")).toBeTruthy();
    expect(screen.getByText("Bắt đầu một session")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Dừng và flatten" })).toBeTruthy();
    for (const term of ["Equity", "Drawdown", "Fills", "Cash"]) expect(screen.getByText(term), term).toBeTruthy();
    expect(body()).not.toContain("Recent events");
    noRawKeys();
  });

  it("Connectors in English: list and account detail", async () => {
    renderIn("en", <Connectors />);
    expect(h1()).toBe("Connectors");
    fireEvent.click(await screen.findByRole("button", { name: /main/ }));
    expect(await screen.findByText("Buying power")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Halt" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Add account" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Dry run" })).toBeTruthy();
    expect(body()).toContain("cap none");
    noRawKeys();
  });

  it("Connectors in Vietnamese keeps Halt, dry run, order and SANDBOX terms", async () => {
    renderIn("vi", <Connectors />);
    expect(h1()).toBe("Connectors");
    expect(body()).toContain("Các venue LIVE và SANDBOX");
    fireEvent.click(await screen.findByRole("button", { name: /main/ }));
    expect(await screen.findByText("Buying power")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Thêm account" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Halt" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Dry run" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Order ticket" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Open orders" })).toBeTruthy();
    expect(body()).toContain("sẵn sàng");
    expect(body()).not.toContain("Add account");
    noRawKeys();
  });

  it("Bots in Vietnamese", async () => {
    renderIn("vi", <Bots />);
    expect(await screen.findByTestId("father-card")).toBeTruthy();
    expect(h1()).toBe("Bots");
    expect(screen.getByRole("button", { name: "Bot mới" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Department mới" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Schedules" })).toBeTruthy();
    expect(screen.getByRole("heading", { level: 2, name: "Chief of staff" })).toBeTruthy();
    expect(body()).toContain("Quản lý mọi bot, department và schedule");
    fireEvent.click(screen.getByRole("button", { name: "Bot mới" }));
    expect(screen.getByRole("button", { name: "Tạo bot" })).toBeTruthy();
    expect(screen.getByText("Tên hiển thị")).toBeTruthy();
    expect(body()).not.toContain("New department");
    noRawKeys();
  });

  it("BotWorkspace translates its tabs", async () => {
    renderIn(
      "vi",
      <Routes><Route path="/bots/:id" element={<BotWorkspace />} /></Routes>,
      "/bots/father",
    );
    expect(await screen.findByRole("tab", { name: "Cài đặt" })).toBeTruthy();
    for (const name of ["Chat", "Skills", "Memory", "Schedules", "Hoạt động"]) expect(screen.getByRole("tab", { name }), name).toBeTruthy();
    expect(screen.getByRole("button", { name: /Chat mới/ })).toBeTruthy();
    noRawKeys();
  });

  it("Schedules in Vietnamese", async () => {
    renderIn("vi", <Schedules />);
    expect(await screen.findByTestId("schedule-list")).toBeTruthy();
    expect(h1()).toBe("Schedules");
    expect(screen.getByTestId("pause-all").textContent).toBe("Tạm dừng tất cả");
    expect(screen.getByRole("option", { name: "Mọi department" })).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Lần chạy tới" })).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Trigger" })).toBeTruthy();
    expect(screen.getByTestId("scheduler-banner").textContent).toContain("pbt serve");
    expect(screen.getByTestId("scheduler-banner").textContent).toContain("Không có scheduler nào đang chạy");
    expect(body()).not.toContain("Pause all");
    noRawKeys();
  });

  it("Chat in English and Vietnamese", async () => {
    const first = renderIn("en", <Chat />);
    expect(h1()).toBe("Agent Chat");
    expect(screen.getByRole("button", { name: /New Session/ })).toBeTruthy();
    expect(screen.getByPlaceholderText("Search messages...")).toBeTruthy();
    expect(screen.getByRole("combobox", { name: "Bot" })).toBeTruthy();
    expect(body()).toContain("Ready to chat with agent");
    noRawKeys();
    first.unmount();

    renderIn("vi", <Chat />);
    expect(h1()).toBe("Agent Chat");
    expect(screen.getByRole("button", { name: /Session mới/ })).toBeTruthy();
    expect(screen.getByPlaceholderText("Tìm tin nhắn...")).toBeTruthy();
    expect(screen.getByRole("option", { name: "Chief of staff" })).toBeTruthy();
    expect(screen.getByRole("option", { name: "Không dùng bot (chat thường)" })).toBeTruthy();
    expect(body()).toContain("Sẵn sàng chat với agent");
    expect(await screen.findByText(/Chưa có session nào/)).toBeTruthy();
    expect(body()).not.toContain("New Session");
    noRawKeys();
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
