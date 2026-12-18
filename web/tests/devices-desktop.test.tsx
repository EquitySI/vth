import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DesktopRemote } from "../src/api/devices";
import { DesktopRemoteCard } from "../src/screens/devices/DesktopRemote";
import { formProblems, formReady, requestOf } from "../src/screens/devices/desktopRemote";
import { translate } from "../src/i18n/translate";
import { vi as CATALOG } from "../src/i18n/vi";

// The desktop app as a remote of a main (DIST-07): the form that pairs it, the card of the main it works for, Unpair,
// and the Devices page in the app. The app keeps the main's token; no answer the page gets carries it.

vi.setConfig({ testTimeout: 30_000 });

const invoke = vi.hoisted(() => vi.fn<(command: string, args?: Record<string, unknown>) => Promise<unknown>>());
vi.mock("@tauri-apps/api/core", () => ({ invoke }));

const FP = "4f3a91c07b2ed4189a65f03cb147e28d0c1d2e3f405162738495a6b7c8d9eaf0";
const UNPAIRED: DesktopRemote = { paired: false, url: null, fingerprint: null, device_id: null, scope: null, main_name: null, main_version: null, paired_at: null };
const PAIRED: DesktopRemote = {
  paired: true,
  url: "https://100.101.102.103:8765",
  fingerprint: FP,
  device_id: "d_5e6f7a8b9c",
  scope: "operator",
  main_name: "workstation",
  main_version: "0.9.4",
  paired_at: 1_797_670_000,
};

async function settle() {
  await act(async () => {
    await Promise.resolve();
  });
}

const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label, { exact: false }), { target: { value } });

afterEach(() => {
  cleanup();
  invoke.mockReset();
  delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
});

describe("the pairing form", () => {
  it("asks for an address, a fingerprint, the code and a name", () => {
    const empty = { address: "", fingerprint: "", code: "", name: "", tried: true };
    const problems = formProblems(empty);
    expect(Object.values(problems).every((problem) => problem !== null)).toBe(true);
    expect(formReady({ address: "https://100.101.102.103:8765", fingerprint: FP, code: "ABCD-EFGH", name: "studio-pc", tried: false })).toBe(true);
  });

  it("needs no fingerprint for a main on this computer over http", () => {
    expect(formProblems({ address: "http://127.0.0.1:8765", fingerprint: "", code: "ABCD-EFGH", name: "pc", tried: true }).fingerprint).toBeNull();
    expect(formProblems({ address: "https://127.0.0.1:8765", fingerprint: "", code: "ABCD-EFGH", name: "pc", tried: true }).fingerprint).not.toBeNull();
  });

  it("sends the fingerprint without colons and the code without its dash", () => {
    const grouped = (FP.toUpperCase().match(/../g) ?? []).join(":");
    expect(requestOf({ address: " 100.101.102.103:8765 ", fingerprint: grouped, code: "ABCD-EFGH", name: " studio-pc ", tried: false })).toEqual({
      address: "100.101.102.103:8765",
      fingerprint: FP,
      code: "ABCDEFGH",
      deviceName: "studio-pc",
    });
  });
});

describe("the card", () => {
  const api = () => ({
    pair: vi.fn<(request: unknown) => Promise<DesktopRemote>>().mockResolvedValue(PAIRED),
    unpair: vi.fn<() => Promise<{ unpaired: boolean; main_confirmed: boolean | null }>>().mockResolvedValue({ unpaired: true, main_confirmed: true }),
  });

  it("a press with a field missing says what and sends nothing", () => {
    const calls = api();
    render(<DesktopRemoteCard api={calls} state={UNPAIRED} onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Pair" }));
    expect(screen.getByText("Write the main's address as its console shows it: https://HOST:PORT.")).toBeInTheDocument();
    expect(calls.pair).not.toHaveBeenCalled();
  });

  it("pairs with what was typed and hands the new state to the page", async () => {
    const calls = api();
    const changed = vi.fn();
    render(<DesktopRemoteCard api={calls} state={UNPAIRED} onChanged={changed} />);
    type("Main's address", "https://100.101.102.103:8765");
    type("Pairing code", "abcdefgh");
    type("Fingerprint of the main's certificate", FP);
    type("Name of this computer", "studio-pc");
    fireEvent.click(screen.getByRole("button", { name: "Pair" }));
    await settle();
    expect(calls.pair).toHaveBeenCalledExactlyOnceWith({ address: "https://100.101.102.103:8765", fingerprint: FP, code: "ABCDEFGH", deviceName: "studio-pc" });
    expect(changed).toHaveBeenCalledExactlyOnceWith(PAIRED);
  });

  it("shows the app's refusal in its own words", async () => {
    const calls = api();
    calls.pair.mockRejectedValue("the certificate of 100.101.102.103:8765 is not the one pinned: the fingerprint differs");
    render(<DesktopRemoteCard api={calls} state={UNPAIRED} onChanged={vi.fn()} />);
    type("Main's address", "https://100.101.102.103:8765");
    type("Pairing code", "ABCDEFGH");
    type("Fingerprint of the main's certificate", FP);
    type("Name of this computer", "studio-pc");
    fireEvent.click(screen.getByRole("button", { name: "Pair" }));
    await settle();
    expect(screen.getByText("Not paired")).toBeInTheDocument();
    expect(screen.getByText(/the fingerprint differs/)).toBeInTheDocument();
  });

  it("paired: names the main and its pinned fingerprint, and Unpair forgets it", async () => {
    const calls = api();
    const changed = vi.fn();
    render(<DesktopRemoteCard api={calls} state={PAIRED} onChanged={changed} />);
    expect(screen.getByText("This app as a remote")).toBeInTheDocument();
    expect(screen.getByText("https://100.101.102.103:8765")).toBeInTheDocument();
    expect(screen.getAllByText((FP.toUpperCase().match(/../g) ?? []).join(":")).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "Unpair" }));
    await settle();
    expect(calls.unpair).toHaveBeenCalledOnce();
    expect(changed).toHaveBeenCalledExactlyOnceWith(UNPAIRED);
  });
});

describe("the Devices page in the desktop app", () => {
  beforeEach(() => {
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
  });

  it("paired: draws the main it works for, sends only remote_status, and never shows a token", async () => {
    invoke.mockImplementation(async (command) => (command === "remote_status" ? { ...PAIRED, token: undefined } : null));
    const { Devices } = await import("../src/pages/Devices");
    render(<Devices />);
    await settle();
    await settle();
    expect(screen.getByText("This app is a remote of workstation")).toBeInTheDocument();
    expect(screen.getByText("Devices are managed at the main's own console")).toBeInTheDocument();
    expect(invoke.mock.calls.map(([command]) => command)).toEqual(["remote_status"]);
    expect(document.body.textContent ?? "").not.toMatch(/token/i);
  });
});

describe("Vietnamese", () => {
  /** The texts of the page with no entry: data (addresses, ids, versions, the fingerprint) aside. */
  function untranslated(): string[] {
    const texts = new Set<string>();
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
      if (/\p{L}/u.test(text) && !node.parentElement?.closest("[translate=no]")) texts.add(text);
    }
    return [...texts].filter((text) => !/^(https?:|d_|workstation$|\d|[0-9A-F]{2}:)/.test(text) && !(text in CATALOG) && translate(text, "vi") === text);
  }

  it("has an entry for every text of both cards and of a refusal", () => {
    render(<DesktopRemoteCard api={{ pair: vi.fn(), unpair: vi.fn() }} state={UNPAIRED} onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Pair" }));
    const unpaired = untranslated();
    cleanup();
    render(<DesktopRemoteCard api={{ pair: vi.fn(), unpair: vi.fn() }} state={PAIRED} onChanged={vi.fn()} />);
    expect([...unpaired, ...untranslated()]).toEqual([]);
  });
});
