import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { createMemoryRouter, matchRoutes, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setTransport, type Envelope, type Transport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { GLOSSARY_TERMS, LEVEL_LABELS, TOPIC_LABELS, TUTORIAL_LESSONS } from "../src/content/tutorial";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as CATALOG } from "../src/i18n/vi";
import { I18nProvider, LOCALE_KEY } from "../src/lib/i18n";
import { readProgress, Tutorial, TUTORIAL_KEY } from "../src/pages/Tutorial";
import { areaRoutes } from "../src/routes";
import { systemRoutes } from "../src/routes/system";
import { STEPS } from "../src/screens/tutorial/steps";

const LESSONS = [...TUTORIAL_LESSONS].sort((a, b) => a.order - b.order);
const byId = (id: string) => LESSONS.find((l) => l.id === id)!;

let runs: string[][] = [];
const transport: Transport = {
  async run(argv): Promise<Envelope> {
    runs.push(argv);
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream(argv) {
    runs.push(argv);
    return { cancel() {}, done: Promise.resolve({ ok: false, schema: "vt.error.v1" }) };
  },
};

beforeEach(() => {
  runs = [];
  localStorage.clear();
  setTransport(transport);
});

afterEach(() => {
  setTransport(null);
  vi.restoreAllMocks();
});

function page(locale: "en" | "vi" = "en", at = "/tutorial") {
  localStorage.setItem(LOCALE_KEY, locale);
  const router = createMemoryRouter(
    [{ path: "/tutorial", element: <Tutorial /> }, { path: "*", element: <p>another page</p> }],
    { initialEntries: [at] },
  );
  const view = render(
    <I18nProvider>
      <I18nBridge>
        <RouterProvider router={router} />
      </I18nBridge>
    </I18nProvider>,
  );
  return { router, view };
}

/** The card of a step: the heading's ancestors, outward, until one holds that step's own checkbox. */
const card = (title: string) => {
  const own = `I did step ${parseInt(title, 10)}`;
  for (let up = screen.getByRole("heading", { name: title }).parentElement; up; up = up.parentElement) {
    if (up.querySelector(`input[type=checkbox]`) && within(up).queryByRole("checkbox", { name: own })) return within(up);
  }
  throw new Error(`no card ${title}`);
};
const ticked = () => JSON.parse(localStorage.getItem(TUTORIAL_KEY) ?? "null") as { done: string[] } | null;
const tick = (n: number) => fireEvent.click(screen.getByRole("checkbox", { name: `I did step ${n}` }));
const STEP_TITLES = ["1. Download data", "2. Write an alpha", "3. Run a backtest", "4. Compare runs", "5. Try paper trading"];

describe("the Tutorial page", () => {
  it("serves /tutorial", () => {
    expect(systemRoutes.map((route) => route.path)).toContain("/tutorial");
  });

  it("is in the System menu and opens /tutorial", async () => {
    const router = createMemoryRouter(
      [{ element: <Layout />, children: [{ path: "/", element: <div>home page</div> }, { path: "/tutorial", element: <Tutorial /> }] }],
      { initialEntries: ["/"] },
    );
    render(
      <I18nProvider>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </I18nProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /^System/ }));
    fireEvent.click(screen.getByRole("menuitem", { name: /Tutorial/ }));
    expect(await screen.findByRole("heading", { level: 1, name: "Tutorial" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/tutorial");
  });

  it("shows the five steps at once, with no loading part and no command sent", () => {
    page();
    expect(screen.getByRole("heading", { level: 1, name: "Tutorial" })).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: /Loading/ })).toBeNull();
    for (const title of STEP_TITLES) expect(screen.getByRole("heading", { name: title })).toBeInTheDocument();
    expect(screen.getByText("0 of 5 steps done")).toBeInTheDocument();
    expect(runs).toEqual([]);
  });

  it("marks the first step Next and the others To do, and walks the first step", () => {
    const { router } = page();
    expect(card("1. Download data").getByText("Next")).toBeInTheDocument();
    for (const title of STEP_TITLES.slice(1)) expect(card(title).getByText("To do")).toBeInTheDocument();
    const first = card("1. Download data");
    expect(first.getByText("Open Download data")).toBeInTheDocument();
    expect(first.getByText("vth data download -s binance -m spot --interval 1d")).toBeInTheDocument();
    expect(first.getByText(/^You will see: The dataset shows in Datasets/)).toBeInTheDocument();
    expect(first.getByText("1. Open Download data.")).toBeInTheDocument();
    fireEvent.click(first.getByRole("button", { name: "Open Download data" }));
    expect(router.state.location.pathname).toBe("/datasets/download");
  });

  it("opens the second way in of a step", () => {
    const { router } = page();
    fireEvent.click(screen.getByRole("button", { name: "Or generate the examples" }));
    expect(router.state.location.pathname).toBe("/examples");
  });

  it("ticks a step: it is Done, the next one is Next, and the tick is kept under vt-tutorial", () => {
    page();
    tick(1);
    expect(screen.getByText("1 of 5 steps done")).toBeInTheDocument();
    expect(card("1. Download data").getByText("Done")).toBeInTheDocument();
    expect(card("2. Write an alpha").getByText("Next")).toBeInTheDocument();
    expect(ticked()).toEqual({ done: ["download"] });
    // A step that is done keeps its summary and its button; the details come back on request.
    expect(screen.queryByText("vth data download -s binance -m spot --interval 1d")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show details of step 1" }));
    expect(screen.getByText("vth data download -s binance -m spot --interval 1d")).toBeInTheDocument();
  });

  it("keeps the steps in order whatever order they were ticked in, and an untick removes one", () => {
    page();
    tick(3);
    tick(1);
    expect(ticked()).toEqual({ done: ["download", "backtest"] });
    expect(card("2. Write an alpha").getByText("Next")).toBeInTheDocument();
    tick(3);
    expect(ticked()).toEqual({ done: ["download"] });
  });

  it("remembers the ticks when the page is opened again", () => {
    const first = page();
    tick(1);
    tick(2);
    first.view.unmount();
    page();
    expect(screen.getByText("2 of 5 steps done")).toBeInTheDocument();
    expect(card("3. Run a backtest").getByText("Next")).toBeInTheDocument();
  });

  it("Start over clears the ticks, and is off when nothing is ticked", () => {
    page();
    const reset = screen.getByRole("button", { name: "Start over" });
    expect(reset).toBeDisabled();
    tick(1);
    fireEvent.click(screen.getByRole("button", { name: "Start over" }));
    expect(screen.getByText("0 of 5 steps done")).toBeInTheDocument();
    expect(ticked()).toEqual({ done: [] });
  });

  it("says all five are done and offers Paper", () => {
    const { router } = page();
    for (const n of [1, 2, 3, 4, 5]) tick(n);
    expect(screen.getByText("All five steps are done")).toBeInTheDocument();
    // The notice and the fifth step both open Paper.
    const [notice, step] = screen.getAllByRole("button", { name: "Open Paper" });
    expect(step).toBeDefined();
    fireEvent.click(notice!);
    expect(router.state.location.pathname).toBe("/paper");
  });

  it.each([
    ["text that is not JSON", "{{{"],
    ["a list", "[\"download\"]"],
    ["steps that do not exist", JSON.stringify({ done: ["x", "download", 3, null] })],
    ["a done that is not a list", JSON.stringify({ done: "download" })],
    ["null", "null"],
  ])("reads %s as the ticks it holds, and never fails", (_name, stored) => {
    localStorage.setItem(TUTORIAL_KEY, stored);
    const expected = stored.includes("\"download\"") && stored.includes("\"x\"") ? ["download"] : [];
    expect(readProgress().done).toEqual(expected);
    page();
    expect(screen.getByText(`${expected.length} of 5 steps done`)).toBeInTheDocument();
  });

  it("works when the browser refuses its storage", () => {
    const get = Storage.prototype.getItem;
    const set = Storage.prototype.setItem;
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(function (this: Storage, key: string) {
      if (key === TUTORIAL_KEY) throw new Error("blocked");
      return get.call(this, key);
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage, key: string, value: string) {
      if (key === TUTORIAL_KEY) throw new Error("blocked");
      set.call(this, key, value);
    });
    page();
    expect(screen.getByText("0 of 5 steps done")).toBeInTheDocument();
    tick(1);
    expect(screen.getByText("1 of 5 steps done")).toBeInTheDocument();
  });

  it("every step opens a screen the app has", () => {
    const routes = [...areaRoutes];
    for (const step of STEPS) {
      expect(matchRoutes(routes, step.address), step.address).not.toBeNull();
      if (step.help) expect(matchRoutes(routes, step.help.address), step.help.address).not.toBeNull();
    }
    expect(matchRoutes(routes, "/paper")).not.toBeNull();
  });

  it("an old ?lesson= address still opens the page", () => {
    page("en", "/tutorial?lesson=03-first-alpha-backtest");
    expect(screen.getByRole("heading", { level: 1, name: "Tutorial" })).toBeInTheDocument();
  });

  it("keeps the ticks when the language changes", () => {
    page();
    tick(1);
    act(() => { localStorage.setItem(LOCALE_KEY, "vi"); });
    expect(screen.getByText("1 of 5 steps done")).toBeInTheDocument();
  });
});

describe("Tutorial names", () => {
  const codeOf = (id: string) => byId(id).blocks.flatMap((b) => (b.kind === "code" ? [b.code] : [])).join("\n");

  it("never names the old product, command or repositories", () => {
    const text = JSON.stringify([TUTORIAL_LESSONS, GLOSSARY_TERMS, LEVEL_LABELS, TOPIC_LABELS]);
    expect(text).not.toMatch(/\bpbt\b|\bVectorTrading\b|Polars Trading|(?<![\w-])(exec|connector)-contrib\b|EquitySI\/vector-trading(?![\w-])/);
  });

  it("teaches vth commands and the renamed repositories", () => {
    expect(codeOf("01-platform-architecture")).toContain("vth version");
    expect(codeOf("03-first-alpha-backtest")).toContain("vth backtest --alpha sample_momentum --dataset sample_panel --profile binance_spot");
    expect(codeOf("05-paper-connectors-execution")).toContain("vth paper start --alpha sample_momentum");
    expect(codeOf("06-advanced-cli-bots-automation")).toContain("vth bots schedules runs momentum-specialist");
    expect(byId("01-platform-architecture").keyTerms).toContain("vth");
    expect(byId("06-advanced-cli-bots-automation").keyTerms).toEqual(expect.arrayContaining(["vth", "vth-exec-contrib"]));
    expect(LESSONS.map((l) => l.title)).toContainEqual(expect.stringContaining("Vector Trading Harness"));
  });
});


// Every text of the screen has a Vietnamese entry unless it is a quant, trading or platform term or data.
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

const COMMANDS = new Set(STEPS.map((step) => step.command));
function missing(texts: readonly string[]): string[] {
  const exempt = (text: string) => {
    const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
    return !/\p{L}/u.test(rest) || text === "Tiếng Việt" || text in CATALOG || COMMANDS.has(text);
  };
  return texts.filter((text) => !exempt(text) && translate(text, "vi") === text).sort();
}

describe("words", () => {
  it("every text of the Tutorial has a Vietnamese entry, with a step done and with all done", () => {
    const seen = new Set<string>();
    const { view } = page();
    for (const text of textsOf(document.body)) seen.add(text);
    tick(1);
    fireEvent.click(screen.getByRole("button", { name: "Show details of step 1" }));
    for (const text of textsOf(document.body)) seen.add(text);
    for (const n of [2, 3, 4, 5]) tick(n);
    for (const text of textsOf(document.body)) seen.add(text);
    view.unmount();
    expect(missing([...seen])).toEqual([]);
  });

  it("the page is in Vietnamese", () => {
    page("vi");
    expect(screen.getByRole("heading", { level: 1, name: translate("Tutorial", "vi") })).toBeInTheDocument();
    expect(screen.getByText(translate("Five steps from data to paper trading. Each button opens the real screen.", "vi"))).toBeInTheDocument();
  });
});
