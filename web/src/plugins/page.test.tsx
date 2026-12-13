import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DeviceProvider, type Device } from "../design/primitives";
import { JsPluginPage } from "./JsPluginPage";
import { JsPluginsPanel } from "./JsPluginsPanel";

const ITEM = {
  name: "demo",
  title: "Demo",
  version: "1.0.0",
  commit: null,
  entry: "index.html",
  icon: "plugin",
  host_api: 1,
  permissions: ["market.read"],
  connect: [],
  sends: "Nothing leaves.",
  status: "ok",
  error: null,
};

vi.mock("./JsPluginFrame", async () => {
  const { useEffect } = await import("react");
  return {
    JsPluginFrame: ({ onRun }: { onRun: (run: { state: string; detail: string | null }) => void }) => {
      useEffect(() => onRun({ state: "crashed", detail: "boom" }), []);
      return <div>frame</div>;
    },
  };
});

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ items: [ITEM] }), { status: 200 })));
});
afterEach(() => vi.unstubAllGlobals());

const PC: Device = { platform: "pc", widthClass: "tabletWide" };
const PHONE: Device = { platform: "app", widthClass: "phone" };

function view(device: Device, ui: React.ReactElement, at = "/plugins/js/demo") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DeviceProvider value={device}>
        <MemoryRouter initialEntries={[at]}>
          <Routes>
            <Route path="/plugins/js/:name" element={ui} />
            <Route path="*" element={ui} />
          </Routes>
        </MemoryRouter>
      </DeviceProvider>
    </QueryClientProvider>,
  );
}

describe("a JS plugin tab on a phone or tablet", () => {
  it("shows the state without Retry now, and says plugins change on the PC", async () => {
    view(PHONE, <JsPluginPage />);
    expect(await screen.findByText(/boom/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry now" })).toBeNull();
    expect(screen.getByText(/Plugins are changed on the PC/)).toBeInTheDocument();
  });
  it("has Retry now on the PC", async () => {
    view(PC, <JsPluginPage />);
    expect(await screen.findByRole("button", { name: "Retry now" })).toBeInTheDocument();
  });
  it("lists the plugins without the install command", async () => {
    view(PHONE, <JsPluginsPanel />, "/plugins");
    await screen.findByText("Demo");
    expect(screen.queryByText("Install a JS plugin")).toBeNull();
    view(PC, <JsPluginsPanel />, "/plugins");
    await waitFor(() => expect(screen.getAllByText("Install a JS plugin").length).toBe(1));
  });
});
