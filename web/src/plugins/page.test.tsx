import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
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

function view(ui: React.ReactElement, at = "/plugins/js/demo") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[at]}>
        <Routes>
          <Route path="/plugins/js/:name" element={ui} />
          <Route path="*" element={ui} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("a JS plugin tab on the PC", () => {
  it("shows the state of the plugin with Retry now", async () => {
    view(<JsPluginPage />);
    expect(await screen.findByText(/boom/)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Retry now" })).toBeInTheDocument();
  });
  it("lists the plugins with the install command", async () => {
    view(<JsPluginsPanel />, "/plugins");
    await screen.findByText("Demo");
    await waitFor(() => expect(screen.getAllByText("Install a JS plugin").length).toBe(1));
  });
});
