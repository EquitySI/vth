import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearDataCache, dataCacheSetArgv, dataSettingsView, setDataSettings } from "../src/api/settings";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import type { DataCacheStatus, DataSettingKey, SettingFrom } from "../src/design/contract/settings";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { I18nProvider } from "../src/lib/i18n";
import { Storage } from "../src/screens/datasets/storage/Storage";
import { aboveHalf, changeOf, fieldOf, headline, initialDataUi, localTime, parseWhole, processLine, wholeMb } from "../src/screens/settings/data";

// The data cache settings (S-38, Spec 16 section 18.35), once the Data section of Settings and now the Storage panel of the
// datasets page, on a fake PC and a fake clock: the budget with Save and Clear, the SQL limits, a value the environment
// sets, the refresh every 10 s and the loading parts. The panel's own drawing is tested with the datasets page.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });

const SERVER = {
  pid: 41822, kind: "server", answering: true, started: "2026-12-07T07:58:02Z", updated: "2026-12-07T09:41:10Z", budget_bytes: 500_000_000,
  used_bytes: 242_760_000, hits: 37, misses: 3, evictions: 1, too_large: 0, load_ms: 910,
  entries: [
    { dataset: "majors_1m", fingerprint: "vt1:4f0e", symbols: 50, rows: 2_160_000, bytes: 241_920_000, first: "2026-01-01T00:01:00Z", last: "2026-01-31T00:00:00Z", hits: 31, last_used: "2026-12-07T09:41:09Z" },
    { dataset: "sample_panel", fingerprint: "vt1:5d2f", symbols: 5, rows: 7500, bytes: 840_000, first: "2024-01-01T01:00:00Z", last: "2024-03-03T12:00:00Z", hits: 6, last_used: "2026-12-07T09:12:44Z" },
  ],
};
const TERMINAL = {
  pid: 43170, kind: "cli", answering: false, started: "2026-12-07T09:40:51Z", updated: "2026-12-07T09:41:02Z", budget_bytes: 500_000_000,
  used_bytes: 145_958_400, hits: 19, misses: 1, evictions: 0, too_large: 0, load_ms: 420, entries: [],
};
const STATUS: DataCacheStatus = {
  budget_bytes: 500_000_000, budget_from: "default", machine_bytes: 17_179_869_184, total_bytes: 388_718_400, processes: [SERVER, TERMINAL],
} as DataCacheStatus;
const EMPTY_STATUS: DataCacheStatus = { ...STATUS, total_bytes: 0, processes: [{ ...SERVER, used_bytes: 0, entries: [] } as never] };

interface Pc {
  calls: string[][];
  status: DataCacheStatus;
  config: Record<DataSettingKey, number>;
  from: Record<DataSettingKey, SettingFrom>;
  /** Held before `data cache status` answers. */
  hold: (() => Promise<void>) | null;
  /** `data cache set` answers with this instead of saving. */
  refuse: Envelope | null;
  delay: number;
}

let pc: Pc;
const key = (argv: string[]) => argv.join(" ");

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    if (pc.delay > 0 && argv[1] === "cache" && argv[2] !== "status") await new Promise((done) => setTimeout(done, pc.delay));
    if (argv[0] === "version") return ok({ version: "0.3.0", engine: "0.3.0", python: "3.12.3" });
    if (key(argv) === "data cache status") {
      if (pc.hold) await pc.hold();
      return ok(pc.status);
    }
    if (key(argv) === "config show") return ok({ ...pc.config, from: pc.from });
    if (argv.slice(0, 3).join(" ") === "data cache set") {
      if (pc.refuse) return pc.refuse;
      for (const [at, word] of argv.entries()) {
        if (word === "--budget-mb") pc.config.cache_budget_mb = Number(argv[at + 1]);
        if (word === "--sql-timeout-s") pc.config.sql_timeout_s = Number(argv[at + 1]);
        if (word === "--sql-memory-mb") pc.config.sql_memory_mb = Number(argv[at + 1]);
      }
      pc.status = { ...pc.status, budget_bytes: pc.config.cache_budget_mb * 1_000_000 };
      return ok({ schema: "vt.data.settings.v1", ...pc.config });
    }
    if (key(argv) === "data cache clear") {
      pc.status = EMPTY_STATUS;
      return ok(EMPTY_STATUS);
    }
    return { ok: false, schema: "vt.error.v1", error: { code: "UNEXPECTED", message: key(argv) } };
  },
  stream() {
    throw new Error("not used");
  },
};

function Where() {
  const here = useLocation();
  return <output data-testid="address">{here.pathname + here.search}</output>;
}

async function open(partial: Partial<Pc> = {}, address = "/settings?tab=data") {
  pc = {
    calls: [], status: STATUS, hold: null, refuse: null, delay: 0,
    config: { cache_budget_mb: 500, sql_memory_mb: 256, sql_timeout_s: 10 },
    from: { cache_budget_mb: "default", sql_memory_mb: "default", sql_timeout_s: "default" }, ...partial,
  };
  setTransport(transport);
  render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <MemoryRouter initialEntries={[address]}>
            <Where />
            <Storage api={{ dataSettings: dataSettingsView, setDataSettings, clearDataCache }} now={() => new Date().toISOString()} onClose={() => undefined} />
          </MemoryRouter>
        </QueryClientProvider>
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

const press = (name: string | RegExp, scope: HTMLElement = document.body) => fireEvent.click(within(scope).getByRole("button", { name }));
const sent = (...words: string[]) => pc.calls.filter((argv) => argv.slice(0, words.length).join(" ") === words.join(" "));
const type = (label: string, value: string) => fireEvent.change(screen.getByRole("textbox", { name: label }), { target: { value } });

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-07T10:00:00Z"));
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
});

describe("the memory", () => {
  it("says the cache is off for a budget of 0", async () => {
    await open({ status: { ...STATUS, budget_bytes: 0 } });
    expect(screen.getByText("The budget is 0, so the cache is off: every run reads from disk.")).toBeInTheDocument();
  });

});

describe("the budget", () => {
  it("saves a budget with `data cache set`, then reads the section again", async () => {
    await open();
    type("Budget per process in MB", "2,000");
    expect(screen.getByText("Not saved yet")).toBeInTheDocument();
    press("Save budget");
    await pass(50);
    expect(sent("data", "cache", "set")).toEqual([["data", "cache", "set", "--budget-mb", "2000"]]);
    expect(screen.getByText("Saved")).toBeInTheDocument();
    expect(sent("config", "show").length).toBeGreaterThan(1);
    expect(screen.getByDisplayValue("2000")).toBeInTheDocument();
  });

  it("turns the cache off with a budget of 0", async () => {
    await open();
    type("Budget per process in MB", "0");
    press("Save budget");
    await pass(50);
    expect(sent("data", "cache", "set")).toEqual([["data", "cache", "set", "--budget-mb", "0"]]);
    expect(screen.getByText("The budget is 0, so the cache is off: every run reads from disk.")).toBeInTheDocument();
  });

  it("shows the PC's memory, and warns above half of it without refusing the value", async () => {
    await open();
    expect(screen.getByText("This PC has 17,180 MB of memory.")).toBeInTheDocument();
    type("Budget per process in MB", "9000");
    expect(screen.getByText("More than half of this PC's memory")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save budget" })).toBeEnabled();
  });

  it("takes no value that is not a whole number, and sends nothing", async () => {
    await open();
    type("Budget per process in MB", "lots");
    expect(screen.getByText("Enter a whole number.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save budget" })).toBeDisabled();
    expect(sent("data", "cache", "set")).toHaveLength(0);
  });

  it("says a refused value under its field, in the server's words", async () => {
    const refusal: Envelope = {
      ok: false, schema: "vt.error.v1",
      error: { code: "CONFIG_ERROR", message: "--budget-mb must be from 0 to 65536, got 100000.", details: { option: "--budget-mb", min: 0, max: 65536 } },
    };
    await open({ refuse: refusal });
    type("Budget per process in MB", "100000");
    press("Save budget");
    await pass(50);
    expect(screen.getByText("--budget-mb must be from 0 to 65536, got 100000.")).toBeInTheDocument();
    expect(screen.queryByText("Saved")).toBeNull();
  });

  it("shows Saving on the button, keeps it and takes no second press", async () => {
    await open({ delay: 500 });
    type("Budget per process in MB", "800");
    const save = screen.getByRole("button", { name: "Save budget" });
    fireEvent.click(save);
    fireEvent.click(save);
    await pass(100);
    expect(screen.getByText("Saving...")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save budget" })).toBeDisabled();
    await pass(1000);
    expect(sent("data", "cache", "set")).toHaveLength(1);
    expect(screen.getByText("Saved")).toBeInTheDocument();
  });
});

describe("Clear", () => {
  it("asks first, with what goes, and clears nothing when the question is closed", async () => {
    await open();
    press("Clear");
    const dialog = screen.getByRole("dialog", { name: "Clear the cache?" });
    expect(within(dialog).getByText("Server drops 2 datasets, 243 MB. Other processes keep theirs.")).toBeInTheDocument();
    press("Cancel", dialog);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(sent("data", "cache", "clear")).toHaveLength(0);
  });

  it("is off when the answering process holds nothing", async () => {
    await open({ status: EMPTY_STATUS });
    expect(screen.getByRole("button", { name: "Clear" })).toBeDisabled();
  });
});

describe("a value set by the environment", () => {
  it("is read only, with the variable that set it, and has no Save", async () => {
    await open({
      status: { ...STATUS, budget_from: "env" },
      from: { cache_budget_mb: "env", sql_memory_mb: "default", sql_timeout_s: "default" },
    });
    expect(screen.getByRole("textbox", { name: "Budget per process in MB" })).toHaveAttribute("readonly");
    expect(screen.getByText("Set by VT_DATA_CACHE_MB")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save budget" })).toBeNull();
    expect(screen.getByRole("button", { name: "Save limits" })).toBeInTheDocument();
  });

  it("takes no Save of the SQL limits when both are set by the environment", async () => {
    await open({ from: { cache_budget_mb: "default", sql_memory_mb: "env", sql_timeout_s: "env" } });
    expect(screen.getByText("Set by VT_SQL_TIMEOUT_S")).toBeInTheDocument();
    expect(screen.getByText("Set by VT_SQL_MEMORY_MB")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save limits" })).toBeNull();
  });
});

describe("the SQL box", () => {
  it("saves the time and memory limits of a query together", async () => {
    await open();
    type("Time limit of a query in seconds", "30");
    type("Memory limit of a query in MB", "512");
    press("Save limits");
    await pass(50);
    expect(sent("data", "cache", "set")).toEqual([["data", "cache", "set", "--sql-memory-mb", "512", "--sql-timeout-s", "30"]]);
    expect(screen.getByText("The limits of the SQL box are saved.")).toBeInTheDocument();
  });
});

describe("loading and reading again", () => {
  it("draws the section as rows with its name, then the section", async () => {
    let release = (): void => undefined;
    await open({ hold: () => new Promise<void>((resolve) => (release = resolve)) });
    expect(screen.getByRole("status", { name: "Loading the data in memory" })).toBeInTheDocument();
    await act(async () => release());
    await pass(50);
    expect(screen.queryByRole("status", { name: "Loading the data in memory" })).toBeNull();
    expect(screen.getByText("Data in memory: 389 MB of 500 MB per process")).toBeInTheDocument();
  });

  it("says Still working after 10 s", async () => {
    await open({ hold: () => new Promise<void>(() => undefined) });
    await pass(10_100);
    expect(screen.getByText("Still working...")).toBeInTheDocument();
  });

  it("reads `data cache status` again every 10 s, keeps the data on the page and shows no mark", async () => {
    await open();
    expect(sent("data", "cache", "status")).toHaveLength(1);
    pc.status = { ...STATUS, total_bytes: 400_000_000 };
    pc.hold = () => new Promise<void>((done) => setTimeout(done, 3000));
    await pass(10_100);
    expect(sent("data", "cache", "status")).toHaveLength(2);
    // The re-read is on its way: the old figures stay, and a timed re-read says nothing.
    expect(screen.getByText("Data in memory: 389 MB of 500 MB per process")).toBeInTheDocument();
    expect(screen.queryByText("Updating")).toBeNull();
    expect(screen.queryByRole("status", { name: "Loading the data in memory" })).toBeNull();
    await pass(3100);
    expect(screen.getByText("Data in memory: 400 MB of 500 MB per process")).toBeInTheDocument();
    await pass(10_100);
    expect(sent("data", "cache", "status")).toHaveLength(3);
  });

});

describe("the pure parts", () => {
  it("writes the figures as the section does", () => {
    expect(wholeMb(388_718_400)).toBe("389 MB");
    expect(headline({ status: STATUS, settings: { cache_budget_mb: 500, sql_memory_mb: 256, sql_timeout_s: 10 }, from: { cache_budget_mb: "default", sql_memory_mb: "default", sql_timeout_s: "default" }, saving: false })).toBe(
      "Data in memory: 389 MB of 500 MB per process",
    );
    expect(processLine(SERVER as never)).toBe("Server 243 MB");
    expect(parseWhole("2 000")).toBe(2000);
    expect(parseWhole("1.5")).toBeNull();
    expect(aboveHalf(9000, 17_179_869_184)).toBe(true);
    expect(aboveHalf(100_000, 17_179_869_184)).toBe(false);
    expect(aboveHalf(9000, null)).toBe(false);
  });

  it("reads the viewer's own time with its zone", () => {
    expect(localTime("2026-12-07T09:41:09Z")).toMatch(/^2026-12-07 \d\d:\d\d \S+$/);
    expect(localTime("not a time")).toBe("not a time");
  });

  it("sends only what changed, and nothing for a value set by the environment", () => {
    const view = {
      status: STATUS, settings: { cache_budget_mb: 500, sql_memory_mb: 256, sql_timeout_s: 10 }, saving: false,
      from: { cache_budget_mb: "env", sql_memory_mb: "default", sql_timeout_s: "default" } as Record<DataSettingKey, SettingFrom>,
    };
    const ui = { ...initialDataUi, typed: { cache_budget_mb: "900", sql_timeout_s: "10" } };
    expect(fieldOf(ui, view, "cache_budget_mb")).toMatchObject({ text: "500", readOnly: true, change: null });
    expect(changeOf(ui, view, "budget")).toBeNull();
    expect(changeOf({ ...initialDataUi, typed: { sql_timeout_s: "20" } }, view, "sql")).toEqual({ sql_timeout_s: 20 });
    expect(dataCacheSetArgv({ cache_budget_mb: 0, sql_timeout_s: 5 })).toEqual(["data", "cache", "set", "--budget-mb", "0", "--sql-timeout-s", "5"]);
  });
});

describe("Vietnamese", () => {
  const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));

  /** The texts of the section with no Vietnamese entry; terms, numbers and the dataset names of the fake PC are exempt. */
  function untranslated(root: ParentNode): string[] {
    const found = new Set<string>();
    const walker = document.createTreeWalker(root as Node, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
      if (text !== "" && !node.parentElement?.closest("[translate=no], script, style")) found.add(text);
    }
    for (const element of root.querySelectorAll<HTMLElement>("*")) {
      for (const name of ["aria-label", "title", "placeholder", "alt", "data-label"]) {
        const value = element.getAttribute(name)?.trim();
        if (value) found.add(value);
      }
    }
    const exempt = (text: string) => !/\p{L}/u.test(PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text));
    const data = /^(\d{4}-\d\d-\d\d |\/settings|majors_1m|sample_panel|vt1:|Server\b|Terminal, pid|Open the dataset (majors_1m|sample_panel))/;
    return [...found].filter((text) => !exempt(text) && !data.test(text) && translate(text, "vi") === text).sort();
  }

  it.each([
    ["the section", {}],
    ["a budget of 0", { status: { ...STATUS, budget_bytes: 0 } }],
    ["no data in memory", { status: EMPTY_STATUS }],
    ["a value set by the environment", { from: { cache_budget_mb: "env", sql_memory_mb: "env", sql_timeout_s: "env" } as Pc["from"] }],
  ])("has an entry for every text of %s", async (_name, partial) => {
    await open(partial as Partial<Pc>);
    expect(untranslated(document.body)).toEqual([]);
  });

  it("has an entry for every text of the question before Clear, and of a refused value", async () => {
    await open({
      refuse: { ok: false, schema: "vt.error.v1", error: { code: "CONFIG_ERROR", message: "A message.", details: { option: "--budget-mb" } } },
    });
    type("Budget per process in MB", "100000");
    press("Save budget");
    await pass(50);
    press("Clear");
    expect(untranslated(document.body).filter((text) => text !== "A message.")).toEqual([]);
  });
});
