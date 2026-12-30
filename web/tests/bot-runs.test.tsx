import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { BoardRun, SchedulesBoard } from "../src/api/schedules-types";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { DeviceProvider } from "../src/design/primitives";
import { BotRuns } from "../src/screens/schedules/BotRuns";
import { createSchedulesApi } from "../src/screens/schedules/client";
import { FIXTURE_BOTS_LIST } from "./fixtures/bots";
import { FIXTURE_SCHEDULES_BOARD } from "./fixtures/schedules";

// The bot page's latest runs (Spec 16 section 18.22): `bots schedules board --bot ID --range 7d`, each run with the
// chat it opened, or the exit code and the log of a command run.

const ok = <T,>(data: T): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code: "SCHEDULE_INVALID", message } });
const seen: string[][] = [];

function renderRuns(board: () => Promise<Envelope> | Envelope, handlers = { onOpenSession: vi.fn(), onAllRuns: vi.fn() }) {
  const transport: Transport = {
    async run(argv) {
      seen.push(argv);
      if (argv[2] === "board") return board();
      if (argv[2] === "log") return ok({ bot_id: "scout", run_id: argv.at(-1), schedule_id: "login", status: "failed", exit_code: 3, lines: ["asked the fake broker", "refused"], tail: 200 });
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
    fireEvent.click(within(table).getAllByRole("button", { name: /^Open chat of Weekly digest/ })[0]!);
    await waitFor(() => expect(handlers.onOpenSession).toHaveBeenCalledWith("s_5d6e7f80"));
    fireEvent.click(screen.getByRole("button", { name: "All runs and schedules" }));
    expect(handlers.onAllRuns).toHaveBeenCalled();
  });

  it("lists a run without a session: a command run with its exit code and its log, a skipped one with neither", async () => {
    const base = FIXTURE_SCHEDULES_BOARD.runs[1]!;
    const command: BoardRun = { ...base, run_id: "login.1", schedule_name: "Daily login", kind: "command", session_id: null, exit_code: 3, log: "logs/scout/login.1.log", error: { code: "SCHEDULE_FAILED", message: "command 'login' exited with code 3; see its run log" } };
    const stopped: BoardRun = { ...command, run_id: "login.2", schedule_name: "Changed login", exit_code: null, log: null, error: { code: "COMMAND_CHANGED", message: "the script changed" } };
    const skipped: BoardRun = { ...base, run_id: "scan.3", schedule_name: "Skipped scan", kind: "agent", status: "skipped", reason: "missed", session_id: null, error: null };
    renderRuns(() => ok({ ...FIXTURE_SCHEDULES_BOARD, runs: [command, stopped, skipped] }));
    const table = await screen.findByRole("table", { name: "Schedule runs" });
    const row = (name: string) => within(within(table).getByText(name).closest("tr")!);

    expect(within(table).getByRole("columnheader", { name: "Exit" })).toBeInTheDocument();
    expect(row("Daily login").getByText("3")).toBeInTheDocument();
    expect(row("Changed login").getByText("COMMAND_CHANGED")).toBeInTheDocument();
    expect(row("Changed login").queryByRole("button")).not.toBeInTheDocument();
    expect(row("Skipped scan").getByText("Missed while the PC was off")).toBeInTheDocument();
    expect(row("Skipped scan").queryByRole("button")).not.toBeInTheDocument();
    expect(within(table).queryByRole("button", { name: /Open chat/ })).not.toBeInTheDocument();

    fireEvent.click(row("Daily login").getByRole("button", { name: /^Log of Daily login/ }));
    const viewer = await screen.findByRole("dialog", { name: "Log of Daily login" });
    expect(await within(viewer).findByText("refused")).toBeInTheDocument();
    expect(seen).toContainEqual(["bots", "schedules", "log", "--tail", "200", "--", "scout", "login.1"]);
    expect(seen.filter((argv) => argv[2] === "log")).toHaveLength(1);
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
