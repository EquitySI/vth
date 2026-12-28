import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";
import { type Envelope, setTransport } from "../src/api/transport";
import { DeviceProvider } from "../src/design/primitives";
import { BotWorkspace } from "../src/pages/BotWorkspace";

// QA-04 BUG-13: a bot that does not exist is a not-found screen with a way back to the bots, not a failure to retry.

const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

function Probe() {
  const location = useLocation();
  return <span data-testid="location">{`${location.pathname}${location.search}`}</span>;
}

function renderAt(initial: string, answer: (argv: string[]) => Envelope) {
  setTransport({
    async run(argv) {
      return answer(argv);
    },
    stream() {
      throw new Error("no stream");
    },
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
        <MemoryRouter initialEntries={[initial]}>
          <Routes>
            <Route path="/agents/:id" element={<BotWorkspace />} />
            <Route path="/agents" element={<span>the bots list</span>} />
          </Routes>
          <Probe />
        </MemoryRouter>
      </DeviceProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  setTransport(null);
});

describe("a bot page that does not exist", () => {
  it("says the bot does not exist, offers no retry, and the button goes back to the bots", async () => {
    renderAt("/agents/nope", () => fail("BOT_NOT_FOUND", "bot 'nope' not found"));
    expect(await screen.findByRole("heading", { name: "This agent does not exist" })).toBeInTheDocument();
    expect(screen.getByText("bot 'nope' not found")).toBeInTheDocument();
    expect(screen.queryByText("The agent did not load")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Open Agents" }));
    expect(screen.getByTestId("location")).toHaveTextContent("/agents");
    expect(await screen.findByText("the bots list")).toBeInTheDocument();
  });

  it("still offers Try again for a bot that failed to load for another reason", async () => {
    renderAt("/agents/analyst", () => fail("CONFIG_ERROR", "the config is unreadable"));
    expect(await screen.findByText("The agent did not load")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(screen.queryByText("This agent does not exist")).not.toBeInTheDocument();
  });
});
