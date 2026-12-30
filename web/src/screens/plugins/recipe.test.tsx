import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CatalogEntryText, CatalogItem, EntryRecipe, RecipeRequest } from "../../api/plugins";
import { LanguageProvider } from "../../i18n";
import { readPluginsAddress } from "./address";
import { Detail } from "./Detail";
import { entryLines, shellWord } from "./InstallMethod";
import { Plugins } from "./Plugins";
import { EXEC, fakeApi, listing, VN30, YAHOO } from "./testing";

// The page of a dataset recipe (FINAL-6704): the downloads it runs as a table, and the same downloads as commands to copy.

const request = (over: Partial<RecipeRequest> = {}): RecipeRequest => ({ source: "binance", market: "spot-usdt", interval: "1d", symbols: ["AAAUSDT", "BBBUSDT"], group: null, start: "2020-01-01", ...over });
const recipe = (requests: RecipeRequest[], hosts = ["https://vendor.example"]): EntryRecipe => ({ requests, hosts, limits: { requests: 4, symbols: 200 } });
const GROUP = request({ source: "dnse", market: "hose", symbols: [], group: "VN30", start: "2015-01-01" });
const SENTENCE = "The group VN30 is read from dnse when the recipe runs: use the command above.";

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("png", { headers: { "content-type": "image/png" } })));
});
afterEach(() => vi.unstubAllGlobals());

async function open(found: EntryRecipe | null | undefined, { item = VN30, lang = "en" as "en" | "vi" }: { item?: CatalogItem; lang?: "en" | "vi" } = {}) {
  const api = fakeApi({ catalog: listing([item]) });
  api.entry.mockImplementation(
    async () => ({ id: item.id, kind: item.kind, title: item.title, version: item.latest, commit: null, description: "The text.", changelog: null, changes: [], readme: null, recipe: found, cover: null, screenshots: [] }) satisfies CatalogEntryText as never,
  );
  render(
    <LanguageProvider initial={lang}>
      <MemoryRouter>
        <Plugins
          api={api}
          now={() => "2026-12-15T09:00:00Z"}
          copy={() => undefined}
          installed={async () => []}
          address={readPluginsAddress(new URLSearchParams(`item=${item.id}`), "/plugins")}
          navigate={() => undefined}
          detail={(context) => <Detail context={context} api={api} id={item.id} version={null} now={() => "2026-12-15T09:00:00Z"} onBack={() => undefined} onVersion={() => undefined} />}
        />
      </MemoryRouter>
    </LanguageProvider>,
  );
  await screen.findByText("The text.");
}

const rows = (name: string) =>
  within(screen.getByRole("table", { name }))
    .getAllByRole("row")
    .map((row) => [...row.children].map((cell) => cell.textContent));

describe("the recipe on the page of a dataset", () => {
  it("lists each download with its symbols or its group, and says how many hosts", async () => {
    await open(recipe([request(), GROUP], ["https://vendor.example", "https://other.example"]));
    expect(screen.getByRole("heading", { level: 2, name: "Recipe" })).toBeInTheDocument();
    expect(screen.getByText("2 downloads from 2 hosts. Live feeds are never started.")).toBeInTheDocument();
    expect(rows("Recipe of vn30-1d")).toEqual([
      ["Source", "Market", "Interval", "Symbols", "Start"],
      ["binance", "spot-usdt", "1d", "AAAUSDT, BBBUSDT", "2020-01-01"],
      ["dnse", "hose", "1d", "group VN30", "2015-01-01"],
    ]);
  });

  it("names 8 of 20 symbols and says how many more", async () => {
    const symbols = Array.from({ length: 20 }, (_, at) => `S${at + 1}`);
    await open(recipe([request({ symbols })]));
    expect(screen.getByText("1 download from 1 host. Live feeds are never started.")).toBeInTheDocument();
    expect(screen.getByText("S1, S2, S3, S4, S5, S6, S7, S8")).toBeInTheDocument();
    expect(screen.getByText("and 12 more")).toBeInTheDocument();
  });

  it("says no more for exactly 8 symbols", async () => {
    await open(recipe([request({ symbols: Array.from({ length: 8 }, (_, at) => `S${at + 1}`) })]));
    expect(screen.queryByText(/^and \d+ more$/)).toBeNull();
  });

  it("offers each download by hand: the first writes the dataset, the later ones merge", async () => {
    await open(recipe([request(), request({ market: "usdm", start: "2021-01-01" }), GROUP]));
    const method = screen.getByRole("region", { name: "How to install" });
    const steps = within(method).getAllByRole("listitem").map((step) => step.textContent);
    expect(steps).toHaveLength(3);
    expect(steps[0]).toContain("vth data download --id vn30-1d --source binance --market spot-usdt --interval 1d --symbols AAAUSDT,BBBUSDT --start 2020-01-01");
    expect(steps[0]).not.toContain("--mode");
    expect(steps[1]).toContain("--market usdm --interval 1d --symbols AAAUSDT,BBBUSDT --start 2021-01-01 --mode merge");
    expect(steps[2]).toBe(SENTENCE);
    expect(within(method).getAllByRole("button", { name: /^Copy/ })).toHaveLength(3);
  });

  it("has no recipe and the sentence of the file when the recipe is not known here", async () => {
    await open(null);
    expect(screen.queryByRole("heading", { name: "Recipe" })).toBeNull();
    expect(screen.getByText(/^Read datasets\/equitysi\/vn30-1d\/1\.0\.0\/dataset\.json of the community repository: the command above runs one vth data download/)).toBeInTheDocument();
  });

  it("has no recipe on the page of another kind", async () => {
    await open(null, { item: YAHOO });
    expect(screen.queryByRole("heading", { name: "Recipe" })).toBeNull();
  });

  it("speaks Vietnamese", async () => {
    await open(recipe([request({ symbols: Array.from({ length: 9 }, (_, at) => `S${at + 1}`) }), GROUP], ["https://vendor.example", "https://other.example"]), { lang: "vi" });
    expect(await screen.findByRole("heading", { level: 2, name: "Công thức" })).toBeInTheDocument();
    expect(screen.getByText("2 lượt tải từ 2 máy chủ. Luồng dữ liệu trực tiếp không bao giờ được mở.")).toBeInTheDocument();
    expect(screen.getByText("và 1 nữa")).toBeInTheDocument();
    expect(screen.getByText("nhóm VN30")).toBeInTheDocument();
    expect(screen.getByText("Nhóm VN30 được đọc từ dnse khi công thức chạy: hãy dùng lệnh ở trên.")).toBeInTheDocument();
  });
});

describe("the lines by hand", () => {
  const manual = (found: EntryRecipe | null, item = VN30) => entryLines(item, item.latest, { state: "click" }, found).manual;

  it("give a request with a group no line, so the next one still writes the dataset", () => {
    const lines = manual(recipe([GROUP, request()]));
    expect(lines.map((line) => line.command)).toEqual([false, true]);
    expect(lines[1]?.text).not.toContain("--mode");
  });

  it("quote a value for a shell when it holds anything but the plain characters", () => {
    expect(manual(recipe([request({ market: "spot usdt", symbols: ["^GSPC", "ES=F"] })]))[0]?.text).toContain("--market 'spot usdt' --interval 1d --symbols '^GSPC,ES=F' --start");
    expect(["BTC/USDT,a.b_c-1", "", "$(x)", "it's", "a;b", "a\nb"].map(shellWord)).toEqual(["BTC/USDT,a.b_c-1", "''", "'$(x)'", "'it'\\''s'", "'a;b'", "'a\nb'"]);
  });

  it("install a package from its source with pip, and nothing else", () => {
    expect(manual(null, EXEC).map((line) => line.text)).toEqual([
      `python -m pip install --no-deps "equitysi.exec @ git+https://github.com/EquitySI/vth-community@${EXEC.versions[0]?.commit}^0#subdirectory=execution/equitysi.exec"`,
      "vth plugins list",
    ]);
  });
});
