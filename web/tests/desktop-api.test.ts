import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { appSetConfig, appStatus } from "../src/api/desktop";
import { I18nProvider } from "../src/lib/i18n";
import { Setup } from "../src/pages/Setup";

const invoke = vi.hoisted(() => vi.fn());
vi.mock("@tauri-apps/api/core", () => ({ invoke }));

const found = { cli: "/opt/vth", home: "/data", version: { version: "0.2.0", engine: "x", python: "3" } };

beforeEach(() => {
  invoke.mockReset();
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
});

describe("the Setup page", () => {
  it("saves the typed path as cli and shows the program it found", async () => {
    invoke.mockImplementation(async (command: string) => {
      if (command === "app_status") return invoke.mock.calls.some(([c]) => c === "app_set_config") ? found : { ...found, cli: null, version: null };
      return undefined;
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      createElement(
        QueryClientProvider,
        { client },
        createElement(I18nProvider, null, createElement(MemoryRouter, null, createElement(Setup))),
      ),
    );
    await waitFor(() => expect(screen.getByDisplayValue("/data")).toBeInTheDocument());
    fireEvent.change(screen.getByPlaceholderText("search PATH"), { target: { value: " /opt/vth " } });
    fireEvent.click(screen.getByRole("button", { name: "Save and check" }));
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("app_set_config", { cli: "/opt/vth", home: "/data" }));
    expect(await screen.findByText("Using /opt/vth (version 0.2.0).")).toBeInTheDocument();
  });
});
