import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createElement } from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider, type RouteObject } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setTransport, type Envelope, type Transport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { areaRoutes } from "../src/routes";

// Every text of the design's screens (the workspace shell and the Command palette) has a Vietnamese entry, unless it is a
// quant, trading or platform term (src/i18n/terms.ts) or data. Read from the page in English: each text is looked up in
// the catalog as the Vietnamese page would look it up.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const transport: Transport = {
  async run(argv) {
    if (argv[0] === "version") return ok({ version: "0.3.0", engine: "x", python: "3" });
    if (argv[0] === "bots" && argv[1] === "list") return ok({ items: [] });
    if (argv[0] === "chat" && argv[1] === "sessions" && argv[2] === "list") return ok({ items: [] });
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream() {
    return { cancel() {}, done: Promise.resolve(ok({})) };
  },
};

const NAMES = ["aria-label", "title", "placeholder", "alt", "data-label"];

/** Every text a person can read or hear in `root`: text nodes and the attributes that name things. */
function textsOf(root: ParentNode): string[] {
  const found = new Set<string>();
  const walker = document.createTreeWalker(root as Node, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
    if (text !== "" && !node.parentElement?.closest("[translate=no], script, style")) found.add(text);
  }
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no]")) continue;
    for (const name of NAMES) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  return [...found];
}

const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));

/** Nothing to translate: no letters, a name made of terms, or a key in a code font. */
function exempt(text: string): boolean {
  const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
  if (!/\p{L}/u.test(rest)) return true;
  if (text === "Tiếng Việt") return true; // a language is named in its own words in every language
  return /^(Ctrl|Cmd|Alt|Shift|Esc|Enter|Tab|[A-Z])( [A-Z0-9]+)*$/.test(text);
}

/** The texts with no Vietnamese entry that are not exempt. */
export function missing(texts: readonly string[]): string[] {
  return texts.filter((text) => !exempt(text) && translate(text, "vi") === text).sort();
}

/** The shell's own screens: the Bot Dock is a panel of the app's pages and reads the app's `t()` catalog, not the design's. */
function shellOf(): HTMLElement {
  const copy = document.body.cloneNode(true) as HTMLElement;
  copy.querySelectorAll('[data-testid="bot-dock"]').forEach((dock) => dock.remove());
  return copy;
}

const pages: RouteObject[] = [
  ...areaRoutes.filter((route) => route.path !== undefined).map((route) => ({ path: route.path, handle: route.handle, element: createElement("p", null, "page") })),
  ...["/settings", "/devices", "/connections", "/plugins", "/tutorial"].map((path) => ({ path, element: createElement("p", null, "page") })),
];

function renderShell() {
  const router = createMemoryRouter([{ element: createElement(Layout), children: pages }], { initialEntries: ["/"] });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(createElement(QueryClientProvider, { client }, createElement(RouterProvider, { router })));
}

beforeEach(() => {
  localStorage.clear();
  setTransport(transport);
});
afterEach(() => setTransport(null));

describe("the checker", () => {
  it("finds a text with no entry, and passes a term, a number and a text the catalog has", () => {
    expect(missing(["Totally new words here", "Sharpe", "12", "Settings", "Ctrl K", "Vector Trading"])).toEqual(["Totally new words here"]);
  });
});

describe("the design screens have a Vietnamese entry for every text", () => {
  it("the shell: sidebar, top bar and System menu", async () => {
    renderShell();
    await waitFor(() => expect(screen.getByRole("button", { name: /^System/ })).toBeInTheDocument());
    for (const section of ["Research", "Live trading"]) fireEvent.click(screen.getByRole("button", { name: section }));
    fireEvent.click(screen.getByRole("button", { name: /^System/ }));
    await screen.findByRole("menu");
    expect(missing(textsOf(shellOf()))).toEqual([]);
  });

  it("the jobs list", async () => {
    renderShell();
    fireEvent.keyDown(document.body, { code: "KeyJ", ctrlKey: true });
    await screen.findByRole("dialog");
    expect(missing(textsOf(shellOf()))).toEqual([]);
  });

  it("the Command palette, empty and with no result", async () => {
    renderShell();
    fireEvent.keyDown(document.body, { code: "KeyK", ctrlKey: true });
    const dialog = await screen.findByRole("dialog", { name: "Command palette" });
    expect(missing(textsOf(dialog))).toEqual([]);
    fireEvent.change(within(dialog).getByRole("combobox"), { target: { value: "zzzz-nothing" } });
    await screen.findByText(/No result for/);
    expect(missing(textsOf(dialog)).filter((text) => !text.startsWith("No result for"))).toEqual([]);
  });
});
