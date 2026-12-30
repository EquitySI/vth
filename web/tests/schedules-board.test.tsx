import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SchedulesBoard } from "../src/api/schedules-types";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { DeviceProvider } from "../src/design/primitives";
import { translate } from "../src/i18n/translate";
import { ScheduleRuns } from "../src/pages/ScheduleRuns";
import { STATUS_LABEL, harnessText } from "../src/screens/schedules/format";
import { FIXTURE_BOTS_LIST } from "./fixtures/bots";
import { FIXTURE_SCHEDULES_BOARD } from "./fixtures/schedules";

// The runs board (Spec 16 section 18.23, `/schedules/runs`): the runs of every schedule over 24 hours or 7 days,
// the fire times to come, filtered by bot and run status in the address.

const ok = <T,>(data: T): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const starts = (argv: string[], ...prefix: string[]) => prefix.every((part, index) => argv[index] === part);

const seen: string[][] = [];

function transport(board: (argv: string[]) => SchedulesBoard | Promise<SchedulesBoard> = () => FIXTURE_SCHEDULES_BOARD): Transport {
  return {
    async run(argv) {
      seen.push(argv);
      if (starts(argv, "bots", "schedules", "board")) return ok(await board(argv));
      if (starts(argv, "bots", "list")) return ok(FIXTURE_BOTS_LIST);
      return ok({});
    },
    stream() {
      throw new Error("the board streams nothing");
    },
  };
}

function Probe() {
  const location = useLocation();
  return <span data-testid="location">{`${location.pathname}${location.search}`}</span>;
}

function renderBoard(initial = "/schedules/runs", answer?: Parameters<typeof transport>[0]) {
  setTransport(transport(answer));
  return render(
    <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
      <MemoryRouter initialEntries={[initial]}>
        <ScheduleRuns />
        <Probe />
      </MemoryRouter>
    </DeviceProvider>,
  );
}

const boardCalls = () => seen.filter((argv) => starts(argv, "bots", "schedules", "board"));

afterEach(() => {
  cleanup();
  seen.length = 0;
  setTransport(null);
  vi.restoreAllMocks();
});

describe("the runs board", () => {
  it("draws its loading part with its name on the first read", async () => {
    renderBoard("/schedules/runs", async () => {
      await new Promise((resolve) => setTimeout(resolve, 40));
      return FIXTURE_SCHEDULES_BOARD;
    });
    const part = screen.getByLabelText("Loading the runs");
    expect(part).toHaveAttribute("role", "status");
    expect(await screen.findByRole("table", { name: "Runs" })).toBeInTheDocument();
  });

  it("asks for 24 hours with no filter, and draws the runs and the fire times to come", async () => {
    renderBoard();
    const table = await screen.findByRole("table", { name: "Runs" });
    expect(boardCalls()).toEqual([["bots", "schedules", "board", "--range", "24h"]]);

    // A row for each run: the schedule, the bot, its state, the chat it opened.
    expect(within(table).getByText("Weekly digest")).toBeInTheDocument();
    expect(within(table).getByText("Hourly scan")).toBeInTheDocument();
    expect(within(table).getAllByText("OK").length).toBeGreaterThan(0);
    expect(within(table).getAllByText("Failed").length).toBeGreaterThan(0);

    // The timeline: one row for each schedule, with its run marks and its upcoming fire time.
    const timeline = screen.getByLabelText("Runs on a timeline, 24 hours");
    expect(timeline).toBeInTheDocument();
    expect(within(timeline).getAllByText(/Weekly digest/).length).toBeGreaterThan(0);
    const ahead = timeline.querySelectorAll('[data-state="upcoming"]');
    expect(ahead).toHaveLength(1);
    expect(ahead[0]!.getAttribute("title")).toMatch(/^Upcoming, 2026-11-25 02:00/);
    expect(timeline.querySelectorAll('[data-state="ok"]')).toHaveLength(1);
    expect(timeline.querySelectorAll('[data-state="failed"]')).toHaveLength(1);
    expect(screen.getByText("Times are UTC.")).toBeInTheDocument();
    expect(screen.getByText(/2 runs · 1 failed or timed out/)).toBeInTheDocument();
  });

  it("keeps the range, agent and state in the address and sends them to the command", async () => {
    renderBoard();
    await screen.findByRole("table", { name: "Runs" });

    fireEvent.click(screen.getByRole("radio", { name: "7 days" }));
    await waitFor(() => expect(boardCalls().at(-1)).toEqual(["bots", "schedules", "board", "--range", "7d"]));
    expect(screen.getByTestId("location").textContent).toBe("/schedules/runs?range=7d");
    expect(await screen.findByLabelText("Runs on a timeline, 7 days")).toBeInTheDocument();

    // One Filter menu with removable chips, as on every list of the PC.
    fireEvent.click(screen.getByRole("button", { name: /^Filter/ }));
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Scout" }));
    await waitFor(() => expect(boardCalls().at(-1)).toEqual(["bots", "schedules", "board", "--range", "7d", "--bot", "scout"]));

    fireEvent.click(screen.getByRole("button", { name: /^Filter/ }));
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Failed" }));
    await waitFor(() => expect(boardCalls().at(-1)).toEqual(["bots", "schedules", "board", "--range", "7d", "--bot", "scout", "--status", "failed"]));
    expect(screen.getByTestId("location").textContent).toBe("/schedules/runs?range=7d&bot=scout&state=failed");
    expect(screen.getByRole("button", { name: "State: Failed, remove filter" })).toBeInTheDocument();
  });

  it("reads range, agent and state from the address, and the status key of an older link", async () => {
    renderBoard("/schedules/runs?range=7d&bot=analyst&state=ok");
    await screen.findByRole("table", { name: "Runs" });
    expect(boardCalls()[0]).toEqual(["bots", "schedules", "board", "--range", "7d", "--bot", "analyst", "--status", "ok"]);
    cleanup();
    renderBoard("/schedules/runs?status=failed");
    await screen.findByRole("table", { name: "Runs" });
    await waitFor(() => expect(boardCalls().at(-1)).toEqual(["bots", "schedules", "board", "--range", "24h", "--status", "failed"]));
  });

  it("opens the chat a run opened at /chat?session=<id>, and a schedule from its row", async () => {
    renderBoard();
    const table = await screen.findByRole("table", { name: "Runs" });
    const open = within(table).getAllByRole("button", { name: /Open chat of Weekly digest/ })[0]!;
    fireEvent.click(open);
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/chat?session=s_5d6e7f80"));
  });

  it("says when 1,000 runs are shown and more exist", async () => {
    renderBoard("/schedules/runs", () => ({ ...FIXTURE_SCHEDULES_BOARD, more: true }));
    expect(await screen.findByText("1,000 runs shown")).toBeInTheDocument();
  });

  it("shows the empty text when no schedule exists", async () => {
    renderBoard("/schedules/runs", () => ({ ...FIXTURE_SCHEDULES_BOARD, schedules: [], runs: [], upcoming: [] }));
    expect(await screen.findByText("No schedules")).toBeInTheDocument();
  });

  it("goes to the list from the Schedules tab", async () => {
    renderBoard();
    await screen.findByRole("table", { name: "Runs" });
    fireEvent.click(screen.getByRole("tab", { name: "Schedules" }));
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/schedules"));
  });
});

describe("the words for the agent of a schedule", () => {
  it("says agent, not bot", () => {
    expect(STATUS_LABEL["bot-disabled"]).toBe("Agent disabled");
    expect(harnessText({ harness: null, model: null })).toBe("The agent's own");
    expect(harnessText({ harness: "claude", model: "sonnet" })).toBe("claude · sonnet");
  });
});

describe("the words of the schedules screens in Vietnamese", () => {
  it("has the words the design's catalog lacks", () => {
    expect(translate("1,000 runs shown", "vi")).toBe("Hiển thị 1.000 lượt chạy");
    expect(translate("No scheduled runs in the last 7 days.", "vi")).toBe("Không có lượt chạy theo lịch nào trong 7 ngày qua.");
    expect(translate("Run of Morning report, 2026-11-23 02:00 UTC", "vi")).toBe("Lượt chạy của Morning report, 2026-11-23 02:00 UTC");
    expect(translate("Set at the terminal. It stays as it is unless you pick another kind.", "vi")).not.toMatch(/terminal\. It stays/);
  });
});
