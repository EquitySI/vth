import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { InstallList, InstallRow, LogPanel, type InstallItemView, type InstallProgressView, type InstallRowProps, type InstallState } from "../src/design/primitives";

// The install row (UX11-19): the action cell per state, the pairing box, the confirm block, the progress bar's values, the
// log region, Cancel and too late, done with its restart sentence, failed with the last 5 lines, cancelled and refused.

afterEach(cleanup);

const ITEM: InstallItemView = {
  id: "kimnt93/vn30",
  title: "VN30 daily",
  owner: "kimnt93",
  name: "vn30",
  summary: "Daily bars of the VN30 basket",
  icon: "grid",
  tier: "community",
  version: "1.0.0",
  installed: false,
  restart: "",
  unavailable: null,
};

const LOG = ["resolve: reading the catalog", "request: dnse stock 1D from 2020-01-01: VN30"].map((text) => ({ text }));
const PROGRESS: InstallProgressView = { stage: "stage", percent: 40, log: LOG };

function draw(state: InstallState, item: Partial<InstallItemView> = {}, extra: Partial<InstallRowProps> = {}) {
  const handlers = {
    onInstall: vi.fn(),
    onCode: vi.fn(),
    onPair: vi.fn(),
    onAskCode: vi.fn(),
    onConfirm: vi.fn(),
    onCancel: vi.fn(),
    onStop: vi.fn(),
    onClose: vi.fn(),
    onRetry: vi.fn(),
    onCopy: vi.fn(),
  };
  const view = (next: InstallState) => (
    <InstallList title="Dataset plugins" subtitle="A dataset plugin adds a dataset to the list above; download its data from there.">
      <InstallRow item={{ ...ITEM, ...item }} state={next} still {...handlers} {...extra} />
    </InstallList>
  );
  const result = render(view(state));
  return { ...handlers, rerender: (next: InstallState) => result.rerender(view(next)) };
}

describe("InstallRow", () => {
  it("offers Install, named with the plugin, in a section named by its heading", () => {
    const { onInstall } = draw({ step: "idle" });
    fireEvent.click(screen.getByRole("button", { name: "Install VN30 daily" }));
    expect(onInstall).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("region", { name: "Dataset plugins" })).toBeInTheDocument();
    expect(screen.getByText("1.0.0")).toBeInTheDocument();
  });

  it("marks an installed plugin, and says when it waits for a restart", () => {
    draw({ step: "idle" }, { installed: true });
    expect(screen.getByText("Installed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Install/ })).toBeNull();
    cleanup();
    draw({ step: "idle" }, { installed: true, restart: "Restart vth serve to load it." });
    expect(screen.getByText("Installed, restart needed")).toBeInTheDocument();
    expect(screen.getByText("Restart vth serve to load it.")).toBeInTheDocument();
  });

  it("draws a row that cannot install yet as Not available yet, with Install off", () => {
    draw({ step: "idle" }, { unavailable: "There is no optimizer plugin kind yet." });
    expect(screen.getByText("Not available yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Install VN30 daily" })).toBeDisabled();
  });

  it("asks for the code the terminal printed: Pair only with 8 characters, the tries left, a new code once it expired", () => {
    const { onCode, onPair, onAskCode, onCancel, rerender } = draw({ step: "pair", code: "", problem: null, busy: false, asking: true, triesLeft: null });
    expect(screen.getByRole("heading", { name: "Pair this page first" })).toBeInTheDocument();
    expect(screen.getByText("Asking the terminal for a code...")).toBeInTheDocument();
    expect(screen.getByText("Pair below")).toBeInTheDocument();
    const field = screen.getByRole("textbox", { name: "Pairing code" });
    expect(field).toHaveAttribute("autocomplete", "one-time-code");
    expect(field).toBeDisabled();
    rerender({ step: "pair", code: "K7P2QX", problem: null, busy: false, asking: false, triesLeft: null });
    fireEvent.change(screen.getByRole("textbox", { name: "Pairing code" }), { target: { value: "K7P2QX9" } });
    expect(onCode).toHaveBeenCalledWith("K7P2QX9");
    expect(screen.getByRole("button", { name: "Pair" })).toBeDisabled();
    rerender({ step: "pair", code: "K7P2QX9Z", problem: null, busy: false, asking: false, triesLeft: null });
    fireEvent.click(screen.getByRole("button", { name: "Pair" }));
    expect(onPair).toHaveBeenCalledTimes(1);
    rerender({ step: "pair", code: "", problem: "wrong", busy: false, asking: false, triesLeft: 3 });
    expect(screen.getByText("That code is not right. Tries left: 3.")).toBeInTheDocument();
    rerender({ step: "pair", code: "", problem: "expired", busy: false, asking: false, triesLeft: null });
    expect(screen.getByText("The code expired")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Pairing code" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Ask for a new code" }));
    expect(onAskCode).toHaveBeenCalledTimes(1);
    rerender({ step: "pair", code: "", problem: "locked", busy: false, asking: false, triesLeft: null });
    expect(screen.getByText("Too many wrong codes")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it("shows what the install does before the one button that runs it", () => {
    const { onConfirm, onCancel, rerender } = draw({ step: "preparing", paired: true });
    // The focus moves to the panel's heading when it opens, never on the first drawing.
    rerender({
      step: "confirm",
      confirm: { installs: "kimnt93.twap 1.0.0", from: "github.com/test/community", permissions: ["market.read"], hosts: ["https://api.dnse.com.vn"], runsCode: true },
      busy: false,
      paired: true,
    });
    expect(screen.getByRole("heading", { name: "Confirm the install of VN30 daily 1.0.0" })).toHaveFocus();
    expect(screen.getByText("Paired")).toBeInTheDocument();
    expect(screen.getByText("This runs code on this computer with your rights")).toBeInTheDocument();
    expect(screen.getByText("kimnt93.twap 1.0.0")).toBeInTheDocument();
    expect(screen.getByText("market.read")).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "VN30 daily may reach" })).getByText("https://api.dnse.com.vn")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm and install" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it("runs with a bar, the percent, the stages and the log, and Cancel that asks the job to stop", () => {
    const { onStop, rerender } = draw({ step: "running", progress: PROGRESS, cancel: "open" });
    const bar = screen.getByRole("progressbar", { name: "Install progress of VN30 daily" });
    expect(bar).toHaveAttribute("aria-valuenow", "40");
    expect(bar).toHaveAttribute("aria-valuetext", "40%, Step 3 of 6: Stage the files");
    expect(screen.getByText("Installing, 40%")).toBeInTheDocument();
    const stages = within(screen.getByRole("list", { name: "Stages of the install of VN30 daily" })).getAllByRole("listitem");
    expect(stages.map((stage) => stage.getAttribute("data-stage"))).toEqual(["done", "done", "current", "todo", "todo", "todo"]);
    const log = screen.getByRole("log", { name: "Install log of VN30 daily" });
    expect(log).toHaveAttribute("tabindex", "0");
    expect(within(log).getByText("request: dnse stock 1D from 2020-01-01: VN30")).toHaveAttribute("translate", "no");
    fireEvent.click(screen.getByRole("button", { name: "Cancel VN30 daily" }));
    expect(onStop).toHaveBeenCalledTimes(1);
    rerender({ step: "running", progress: PROGRESS, cancel: "requested" });
    expect(screen.getByRole("button", { name: /Cancelling/ })).toBeInTheDocument();
    rerender({ step: "running", progress: { ...PROGRESS, stage: "install", percent: 80 }, cancel: "too_late" });
    expect(screen.getByRole("button", { name: "Cancel VN30 daily" })).toBeDisabled();
    expect(screen.getByText("Too late to cancel: it is installing")).toBeInTheDocument();
  });

  it("says where it is listed once installed, or which restart it waits for", () => {
    const { onClose, rerender } = draw({ step: "done", progress: { ...PROGRESS, percent: 100 }, restart: "" }, {}, { doneNote: "vn30 is listed with the datasets." });
    expect(screen.getByRole("heading", { name: "Installed VN30 daily 1.0.0" })).toBeInTheDocument();
    expect(screen.getByText("vn30 is listed with the datasets.")).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuetext", "100%, Done");
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalledTimes(1);
    rerender({ step: "done", progress: { ...PROGRESS, percent: 100 }, restart: "Restart vth serve to load it." });
    expect(screen.getAllByText("Installed, restart needed").length).toBeGreaterThan(0);
    expect(screen.getByText("Restart vth serve to load it.")).toBeInTheDocument();
  });

  it("fails with the error, the last 5 lines of the log and Retry; a cancel says nothing was installed", () => {
    const lines = Array.from({ length: 8 }, (_, at) => ({ text: `line ${at + 1}` }));
    const { onRetry, rerender } = draw({ step: "failed", progress: { stage: "check", percent: 55, log: lines }, error: "the package did not load" });
    expect(screen.getByText("the package did not load")).toBeInTheDocument();
    const log = screen.getByRole("log");
    expect(within(log).getAllByRole("listitem").map((line) => line.textContent)).toEqual(["line 4", "line 5", "line 6", "line 7", "line 8"]);
    expect(within(screen.getByRole("list", { name: /Stages/ })).getAllByRole("listitem")[3]).toHaveAttribute("data-stage", "failed");
    fireEvent.click(screen.getAllByRole("button", { name: "Retry VN30 daily" })[0]!);
    expect(onRetry).toHaveBeenCalledTimes(1);
    rerender({ step: "cancelled", progress: PROGRESS });
    expect(screen.getByRole("heading", { name: "The install of VN30 daily 1.0.0 was cancelled" })).toBeInTheDocument();
    expect(screen.getByText("Nothing was installed: this PC is as it was.")).toBeInTheDocument();
  });

  it("refuses on a page that cannot install, with the command to copy", () => {
    const command = "vth plugins install kimnt93/vn30 --version 1.0.0";
    const { onCopy } = draw({ step: "refused", reason: "Open Plugins on the PC that runs vth.", command });
    expect(screen.getByRole("heading", { name: "Install at the PC's terminal" })).toBeInTheDocument();
    expect(screen.getByText(command)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Copy/ }));
    expect(onCopy).toHaveBeenCalledWith(command);
  });
});

describe("LogPanel", () => {
  it("says there is no output yet, and draws a time only for a line that has one", () => {
    const { rerender } = render(<LogPanel label="Log of the job" lines={[]} />);
    expect(screen.getByText("No output yet.")).toBeInTheDocument();
    rerender(<LogPanel label="Log of the job" lines={[{ at: "10:00:01", text: "started" }, { text: "no time", error: true }]} />);
    const lines = within(screen.getByRole("log", { name: "Log of the job" })).getAllByRole("listitem");
    expect(lines[0]).toHaveAttribute("data-timed");
    expect(lines[0]).toHaveTextContent("10:00:01started");
    expect(lines[1]).not.toHaveAttribute("data-timed");
    expect(lines[1]).toHaveAttribute("data-error");
  });
});
