import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createElement } from "react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { appSetConfig, appStatus, pickFile, pickFolder } from "../src/api/desktop";
import { type Envelope, setTransport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as CATALOG } from "../src/i18n/vi";
import { I18nProvider, LOCALE_KEY } from "../src/lib/i18n";
import { en } from "../src/locales/en";
import { Setup } from "../src/pages/Setup";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

const invoke = vi.hoisted(() => vi.fn());
const open = vi.hoisted(() => vi.fn());
vi.mock("@tauri-apps/api/core", () => ({ invoke }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open }));

const found = { cli: "/opt/vth", home: "/data", version: { version: "0.2.0", engine: "x", python: "3" } };
const none = { cli: null, home: "/data", version: null };
const silent = { cli: "/opt/vth", home: "/data", version: null };

/** The state of the fake desktop app: what `app_status` answers now, and every `app_set_config` it took. */
let status: unknown = none;
let saved: unknown[] = [];
let setConfig: (args: unknown) => Promise<void> = async () => undefined;
let hold: Promise<void> = Promise.resolve();

beforeEach(() => {
  invoke.mockReset();
  open.mockReset();
  status = none;
  saved = [];
  hold = Promise.resolve();
  setConfig = async () => undefined;
  (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
  localStorage.clear();
  invoke.mockImplementation(async (command: string, args?: unknown) => {
    if (command === "app_status") {
      await hold;
      return status;
    }
    if (command === "app_set_config") {
      saved.push(args);
      await setConfig(args);
      status = found;
      return undefined;
    }
    throw new Error(`unexpected command ${command}`);
  });
  setTransport({
    async run(): Promise<Envelope> {
      return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
    },
    stream: () => ({ cancel() {}, done: Promise.resolve({ ok: false, schema: "vt.error.v1" }) }),
  });
});

afterEach(() => {
  delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
  setTransport(null);
  vi.restoreAllMocks();
});

describe("the desktop bridge", () => {
  it("sends the program path as cli", async () => {
    invoke.mockResolvedValue(undefined);
    await appSetConfig("/x", null);
    expect(invoke).toHaveBeenCalledWith("app_set_config", { cli: "/x", home: null });
  });

  it("reads where the program is from the cli field", async () => {
    invoke.mockResolvedValue(found);
    const status = await appStatus();
    expect(invoke).toHaveBeenCalledWith("app_status");
    expect(status.cli).toBe("/opt/vth");
  });

  it("asks for a file and for a folder through the system dialog, and reads a cancel as null", async () => {
    open.mockResolvedValueOnce("/opt/vth").mockResolvedValueOnce("/data").mockResolvedValueOnce(null);
    expect(await pickFile()).toBe("/opt/vth");
    expect(open).toHaveBeenLastCalledWith({ directory: false, multiple: false });
    expect(await pickFolder()).toBe("/data");
    expect(open).toHaveBeenLastCalledWith({ directory: true, multiple: false });
    expect(await pickFile()).toBeNull();
  });
});

function page(locale: "en" | "vi" = "en") {
  localStorage.setItem(LOCALE_KEY, locale);
  const router = createMemoryRouter([{ path: "/setup", element: createElement(Setup) }, { path: "/", element: createElement("p", null, "home") }], { initialEntries: ["/setup"] });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    createElement(
      I18nProvider,
      null,
      createElement(I18nBridge, null, createElement(QueryClientProvider, { client }, createElement(RouterProvider, { router }))),
    ),
  );
  return { router, client, view };
}

/** The commands of the choice itself: the update check beside it asks the app's updater too. */
const setupCalls = () => invoke.mock.calls.map(([command]) => command as string).filter((command) => command !== "app_check_update");
const flush = () => act(async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); });
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const field = (label: string) => screen.getByLabelText(label) as HTMLInputElement;
const type = (label: string, value: string) => fireEvent.change(field(label), { target: { value } });

describe("the Setup page", () => {
  it("draws the loading parts with their names while the first read runs", async () => {
    let release: () => void = () => undefined;
    hold = new Promise<void>((done) => { release = done; });
    page();
    expect(await screen.findByRole("status", { name: "Looking for the vth program" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the home folder" })).toBeInTheDocument();
    status = found;
    release();
    await flush();
    expect(screen.queryByRole("status", { name: "Looking for the vth program" })).toBeNull();
    expect(field("vth program").value).toBe("/opt/vth");
  });

  it("asks only app_status on load", async () => {
    status = found;
    page();
    await screen.findByText("This program answers");
    expect(setupCalls()).toEqual(["app_status"]);
  });

  it("shows the program it found, with its version, engine and Python", async () => {
    status = found;
    page();
    await screen.findByText("This program answers");
    expect(field("vth program").value).toBe("/opt/vth");
    expect(field("Home folder").value).toBe("/data");
    for (const [label, value] of [["Version", "0.2.0"], ["Engine", "x"], ["Python", "3"]] as const) {
      const row = screen.getByText(label).parentElement as HTMLElement;
      expect(row).toHaveTextContent(value);
    }
    expect(screen.getByText("Ready")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open Vector Trading" })).toBeInTheDocument();
  });

  it("says to choose a program when none was found", async () => {
    page();
    expect(await screen.findByText("Choose the vth program")).toBeInTheDocument();
    expect(field("vth program").value).toBe("");
    expect(screen.queryByRole("button", { name: "Open Vector Trading" })).toBeNull();
  });

  it("says a program that did not answer did not answer", async () => {
    status = silent;
    page();
    expect(await screen.findByText("This program did not answer")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("/opt/vth did not answer to the version command");
    expect(screen.queryByRole("button", { name: "Open Vector Trading" })).toBeNull();
  });

  it("saves the typed path as cli, trimmed, then shows the program the app found", async () => {
    page();
    await screen.findByText("Choose the vth program");
    type("vth program", " /opt/vth ");
    press("Save and check");
    await waitFor(() => expect(saved).toEqual([{ cli: "/opt/vth", home: "/data" }]));
    expect(await screen.findByText("This program answers")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open Vector Trading" })).toBeInTheDocument();
    // The calls of a save: write, then read the status again.
    expect(setupCalls()).toEqual(["app_status", "app_set_config", "app_status"]);
  });

  it("an empty home goes as null, so the app keeps its own folder", async () => {
    page();
    await screen.findByText("Choose the vth program");
    type("vth program", "/opt/vth");
    type("Home folder", "");
    press("Save and check");
    expect(await screen.findByText("Type the home folder, or keep the one the app suggests.")).toBeInTheDocument();
    expect(saved).toEqual([]);
  });

  it("sends nothing and says what to fix when the path is empty", async () => {
    page();
    await screen.findByText("Choose the vth program");
    press("Save and check");
    expect(await screen.findByText("Type the path of the vth program. Run which vth in a terminal to find it.")).toBeInTheDocument();
    expect(saved).toEqual([]);
  });

  it("a double press on Save and check saves once", async () => {
    let release: () => void = () => undefined;
    setConfig = () => new Promise<void>((done) => { release = done; });
    page();
    await screen.findByText("Choose the vth program");
    type("vth program", "/opt/vth");
    const button = screen.getByRole("button", { name: "Save and check" });
    fireEvent.click(button);
    fireEvent.click(button);
    await waitFor(() => expect(saved).toHaveLength(1));
    expect(await screen.findByText("Checking the program")).toBeInTheDocument();
    await act(async () => release());
    await screen.findByText("This program answers");
    expect(saved).toHaveLength(1);
  });

  it("a save the app refuses shows its message and keeps what was typed", async () => {
    setConfig = async () => { throw new Error("cannot create /data: permission denied"); };
    page();
    await screen.findByText("Choose the vth program");
    type("vth program", "/opt/vth");
    press("Save and check");
    expect(await screen.findByText("The choice was not saved")).toBeInTheDocument();
    expect(screen.getByText(/cannot create \/data: permission denied/)).toBeInTheDocument();
    expect(field("vth program").value).toBe("/opt/vth");
    expect(screen.queryByText("This program answers")).toBeNull();
  });

  it("the file picker fills the program, the folder picker fills the home, and a cancel changes nothing", async () => {
    status = found;
    page();
    await screen.findByText("This program answers");
    open.mockResolvedValueOnce("/usr/local/bin/vth");
    press("Browse vth program");
    await waitFor(() => expect(field("vth program").value).toBe("/usr/local/bin/vth"));
    expect(open).toHaveBeenLastCalledWith({ directory: false, multiple: false });
    open.mockResolvedValueOnce("/srv/vt");
    press("Browse home folder");
    await waitFor(() => expect(field("Home folder").value).toBe("/srv/vt"));
    expect(open).toHaveBeenLastCalledWith({ directory: true, multiple: false });
    open.mockResolvedValueOnce(null);
    press("Browse home folder");
    await flush();
    expect(field("Home folder").value).toBe("/srv/vt");
    // Picking saves nothing: only Save and check does.
    expect(saved).toEqual([]);
  });

  it("a picker that fails says so", async () => {
    status = found;
    page();
    await screen.findByText("This program answers");
    open.mockRejectedValueOnce(new Error("no dialog on this system"));
    press("Browse vth program");
    expect(await screen.findByText(/no dialog on this system/)).toBeInTheDocument();
    expect(field("vth program").value).toBe("/opt/vth");
  });

  it("Open Vector Trading leaves for the workspace", async () => {
    status = found;
    const { router } = page();
    await screen.findByText("This program answers");
    press("Open Vector Trading");
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
  });

  it("a save reads every other page again", async () => {
    const { client } = page();
    await screen.findByText("Choose the vth program");
    const spy = vi.spyOn(client, "invalidateQueries");
    type("vth program", "/opt/vth");
    press("Save and check");
    await screen.findByText("This program answers");
    expect(spy).toHaveBeenCalled();
  });

  it("shows the error and Try again when app_status fails, and recovers", async () => {
    invoke.mockImplementationOnce(async () => { throw new Error("the app could not run vth"); });
    page();
    expect(await screen.findByText("The app could not report its setup")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("the app could not run vth");
    status = found;
    press("Try again");
    expect(await screen.findByText("This program answers")).toBeInTheDocument();
  });

  it("holds the choice only: the update check is in Settings", async () => {
    status = found;
    page();
    await screen.findByText("This program answers");
    expect(screen.queryByRole("button", { name: "Check for updates" })).toBeNull();
  });

  it("in a browser says where Setup is, and calls the desktop app for nothing", async () => {
    delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
    const { router } = page();
    expect(await screen.findByText("Setup is in the desktop app")).toBeInTheDocument();
    expect(invoke).not.toHaveBeenCalled();
    expect(screen.queryByLabelText("vth program")).toBeNull();
    press("Back to Overview");
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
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

const DATA = /^(x|Browse (vth program|home folder)|\/[\w/.-]*|0\.2\.0|[a-z]+ (\/opt\/vth).*|\/opt\/vth did not answer.*)$/;
const OLD = new Set<string>(Object.values(en));
function missing(texts: readonly string[]): string[] {
  const exempt = (text: string) => {
    const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
    // The update card keeps the old page's texts, which the other catalog (locales) holds in both languages.
    return !/\p{L}/u.test(rest) || text === "Tiếng Việt" || text in CATALOG || DATA.test(text) || OLD.has(text);
  };
  return texts.filter((text) => !exempt(text) && translate(text, "vi") === text).sort();
}

describe("words", () => {
  it("every text of Setup has a Vietnamese entry, in each state", async () => {
    const seen = new Set<string>();
    const add = () => { for (const text of textsOf(document.body)) seen.add(text); };
    for (const state of [none, silent, found]) {
      status = state;
      const { view } = page();
      await flush();
      await screen.findByLabelText("vth program");
      add();
      if (state === none) {
        press("Save and check");
        await flush();
        add();
        type("vth program", "/opt/vth");
        setConfig = () => new Promise<void>(() => undefined);
        press("Save and check");
        await flush();
        add();
        setConfig = async () => undefined;
      }
      view.unmount();
    }
    // A save the app refuses.
    status = none;
    setConfig = async () => { throw new Error("denied"); };
    const { view } = page();
    await screen.findByText("Choose the vth program");
    type("vth program", "/opt/vth");
    press("Save and check");
    await screen.findByText("The choice was not saved");
    add();
    view.unmount();
    // The page in a browser.
    delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
    page();
    await screen.findByText("Setup is in the desktop app");
    add();
    expect(missing([...seen]).filter((text) => text !== "denied" && !text.includes("denied"))).toEqual([]);
  });

  it("the page is in Vietnamese", async () => {
    status = found;
    page("vi");
    expect(await screen.findByRole("heading", { level: 1, name: translate("Setup", "vi") })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: translate("Save and check", "vi") })).toBeInTheDocument();
  });
});
