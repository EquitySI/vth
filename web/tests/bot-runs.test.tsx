import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SchedulesBoard } from "../src/api/schedules-types";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { DeviceProvider } from "../src/design/primitives";
import { BotRuns } from "../src/screens/schedules/BotRuns";
import { createSchedulesApi } from "../src/screens/schedules/client";
import { FIXTURE_BOTS_LIST } from "./fixtures/bots";
import { FIXTURE_SCHEDULES_BOARD } from "./fixtures/schedules";

// The bot page's latest runs (Spec 16 section 18.22): `bots schedules board --bot ID --range 7d`, each run with the
// chat it opened.

const ok = <T,>(data: T): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code: "SCHEDULE_INVALID", message } });
const seen: string[][] = [];

function renderRuns(board: () => Promise<Envelope> | Envelope, handlers = { onOpenSession: vi.fn(), onAllRuns: vi.fn() }) {
  const transport: Transport = {
    async run(argv) {
      seen.push(argv);
      if (argv[2] === "board") return board();
      if (argv[1] === "list") return ok(FIXTURE_BOTS_LIST);
      return ok({});
    },
    stream() {
      throw new Error("no stream");
    },
  };
  setTransport(transport);
  render(
    <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
      <BotRuns api={createSchedulesApi()} now={() => "2026-11-23T02:10:00Z"} bot="analyst" {...handlers} />
    </DeviceProvider>,
  );
  return handlers;
}

afterEach(() => {
  cleanup();
  seen.length = 0;
  setTransport(null);
});

describe("the runs on the bot's page", () => {
  it("draws its loading part with its name, then the runs of the last 7 days", async () => {
    renderRuns(async () => {
      await new Promise((resolve) => setTimeout(resolve, 30));
      return ok(FIXTURE_SCHEDULES_BOARD);
    });
    expect(screen.getByLabelText("Loading the schedule runs")).toHaveAttribute("role", "status");
    const table = await screen.findByRole("table", { name: "Schedule runs" });
    expect(seen.find((argv) => argv[2] === "board")).toEqual(["bots", "schedules", "board", "--range", "7d", "--bot", "analyst"]);
    expect(within(table).getByText("Weekly digest")).toBeInTheDocument();
    expect(within(table).getByText("OK")).toBeInTheDocument();
    expect(within(table).getByText("Failed")).toBeInTheDocument();
  });

  it("opens the chat of a run, and all the runs from the link", async () => {
    const handlers = renderRuns(() => ok(FIXTURE_SCHEDULES_BOARD));
    const table = await screen.findByRole("table", { name: "Schedule runs" });
    fireEvent.click(within(table).getAllByRole("button", { name: /Open the chat of the run started/ })[0]!);
    await waitFor(() => expect(handlers.onOpenSession).toHaveBeenCalledWith("s_5d6e7f80"));
    fireEvent.click(screen.getByRole("button", { name: "All runs and schedules" }));
    expect(handlers.onAllRuns).toHaveBeenCalled();
  });

  it("says when no run opened a chat in 7 days", async () => {
    const empty: SchedulesBoard = { ...FIXTURE_SCHEDULES_BOARD, runs: [], upcoming: [] };
    renderRuns(() => ok(empty));
    expect(await screen.findByText("No scheduled runs in the last 7 days.")).toBeInTheDocument();
  });

  it("fails on its own, with Try again", async () => {
    let failing = true;
    renderRuns(() => {
      if (failing) {
        failing = false;
        return fail("the runs cannot be read");
      }
      return ok(FIXTURE_SCHEDULES_BOARD);
    });
    expect(await screen.findByText("the runs cannot be read")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("table", { name: "Schedule runs" })).toBeInTheDocument();
  });
});
