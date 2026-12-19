import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Button, Checkbox, Dialog, RowSwitch, Segmented, Switch, TextField, UpdatingMark } from "../src/design/primitives";
import { ARM_MS, SLOW_PRESS_MS, resetBusy } from "../src/design/primitives/busy";
import { useResource } from "../src/screens/shared/resource";

// UX11-11: every control routes its press through the one busy store, the one live region speaks for it, and the dialog
// keeps the focus, closes on a press outside unless it holds a change, commits on Ctrl+Enter and says why it stays open.

vi.setConfig({ testTimeout: 30_000 });

function later() {
  let finish = (): void => undefined;
  const promise = new Promise<void>((resolve) => {
    finish = () => resolve();
  });
  return { promise, finish };
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  resetBusy();
});

describe("the one live region", () => {
  it("says Saving... once for a switch that writes, and nothing after", async () => {
    const wait = later();
    render(
      <>
        <UpdatingMark />
        <Switch label="Run every morning" checked onChange={() => wait.promise} />
      </>,
    );
    fireEvent.click(screen.getByRole("switch"));
    expect(within(screen.getByRole("status")).getByText("Saving...")).toBeInTheDocument();
    await act(async () => wait.finish());
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });

  it("is spoken by one mark only when two are drawn (a page and the dock)", () => {
    const wait = later();
    render(
      <>
        <UpdatingMark />
        <UpdatingMark />
        <Button label="Run" onPress={() => wait.promise} />
      </>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(screen.getAllByText("Working…")).toHaveLength(1);
  });

  it("says Still working... on the control and in the region at 2 s, and drops both with the answer", async () => {
    vi.useFakeTimers();
    const wait = later();
    render(
      <>
        <UpdatingMark />
        <Button label="Run" onPress={() => wait.promise} />
      </>,
    );
    const button = screen.getByRole("button", { name: "Run" });
    fireEvent.click(button);
    expect(button).not.toHaveAttribute("title");
    await act(async () => vi.advanceTimersByTimeAsync(SLOW_PRESS_MS - 1));
    expect(button).not.toHaveAttribute("title");
    await act(async () => vi.advanceTimersByTimeAsync(1));
    expect(button).toHaveAttribute("title", "Still working...");
    expect(within(screen.getByRole("status")).getByText("Still working...")).toBeInTheDocument();
    await act(async () => wait.finish());
    expect(button).not.toHaveAttribute("title");
    expect(button).not.toHaveAttribute("aria-busy");
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });
});

describe("controls that wait", () => {
  it("a segmented choice rings the choice made, takes it once, and takes another choice at once", async () => {
    const answers = { paper: later(), live: later() };
    const change = vi.fn((value: string) => answers[value as keyof typeof answers].promise);
    const options = [
      { value: "all", label: "All" },
      { value: "paper", label: "Paper" },
      { value: "live", label: "Live" },
    ];
    render(<Segmented label="Kind" value="all" options={options} onChange={change} />);
    const paper = screen.getByRole("radio", { name: "Paper" });
    const live = screen.getByRole("radio", { name: "Live" });
    fireEvent.click(paper);
    fireEvent.click(paper);
    expect(change).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("radiogroup")).toHaveAttribute("aria-busy", "true");
    expect(paper).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(live);
    expect(change.mock.calls).toEqual([["paper"], ["live"]]);
    expect(paper).not.toHaveAttribute("aria-disabled");
    expect(live).toHaveAttribute("aria-disabled", "true");
    await act(async () => answers.paper.finish());
    expect(screen.getByRole("radiogroup")).toHaveAttribute("aria-busy", "true");
    await act(async () => answers.live.finish());
    expect(screen.getByRole("radiogroup")).not.toHaveAttribute("aria-busy");
  });

  it("a switch, a checkbox and a row switch take one press while they wait", async () => {
    const wait = later();
    const change = vi.fn(() => wait.promise);
    render(
      <>
        <Switch label="Morning brief" checked={false} onChange={change} />
        <Checkbox label="Keep data" checked={false} onChange={change} />
        <RowSwitch label="Auto-run" checked={false} onChange={change} />
      </>,
    );
    const controls = [
      screen.getByRole("switch", { name: "Morning brief" }),
      screen.getByRole("checkbox", { name: "Keep data" }),
      screen.getByRole("switch", { name: "Auto-run" }),
    ];
    for (const control of controls) {
      fireEvent.click(control);
      fireEvent.click(control);
      expect(control).toHaveAttribute("aria-busy", "true");
    }
    expect(change).toHaveBeenCalledTimes(3);
    await act(async () => wait.finish());
    for (const control of controls) {
      expect(control).not.toHaveAttribute("aria-busy");
    }
  });

  it("a press that returns nothing and starts no read is never busy: every press goes through", () => {
    const press = vi.fn();
    const change = vi.fn();
    render(
      <>
        <Button label="Next" onPress={press} />
        <Switch label="Dark" checked={false} onChange={change} />
        <Checkbox label="All" checked={false} onChange={change} />
      </>,
    );
    const next = screen.getByRole("button", { name: "Next" });
    fireEvent.click(next);
    fireEvent.click(next);
    fireEvent.click(screen.getByRole("switch", { name: "Dark" }));
    fireEvent.click(screen.getByRole("switch", { name: "Dark" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "All" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "All" }));
    expect(press).toHaveBeenCalledTimes(2);
    expect(change).toHaveBeenCalledTimes(4);
    expect(next).not.toHaveAttribute("aria-busy");
  });
});

describe("useResource counts its reads", () => {
  function Area({ load }: { load: () => Promise<string> }) {
    const resource = useResource(load, { now: () => "2026-12-19T00:00:00Z" });
    return (
      <>
        <Button label="Refresh" variant="secondary" onPress={resource.refresh} />
        <p>{resource.state.data ?? "nothing"}</p>
      </>
    );
  }

  it("keeps a button whose press reads the area again busy until the read is answered", async () => {
    const answers = [later(), later()];
    let call = 0;
    const load = vi.fn(async () => {
      const answer = answers[call] as ReturnType<typeof later>;
      call += 1;
      await answer.promise;
      return `read ${call}`;
    });
    render(<Area load={load} />);
    await act(async () => answers[0]?.finish());
    expect(screen.getByText("read 1")).toBeInTheDocument();
    const refresh = screen.getByRole("button", { name: "Refresh" });
    fireEvent.click(refresh);
    await act(async () => undefined);
    expect(refresh).toHaveAttribute("aria-busy", "true");
    fireEvent.click(refresh);
    expect(load).toHaveBeenCalledTimes(2);
    await act(async () => answers[1]?.finish());
    await act(async () => new Promise((resolve) => setTimeout(resolve, 0)));
    expect(refresh).not.toHaveAttribute("aria-busy");
    expect(screen.getByText("read 2")).toBeInTheDocument();
  });

  it("a press long after the last read is not taken for it", async () => {
    vi.useFakeTimers();
    const press = vi.fn();
    render(<Button label="Open" onPress={press} />);
    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    await act(async () => vi.advanceTimersByTimeAsync(ARM_MS + 1));
    expect(screen.getByRole("button", { name: "Open" })).not.toHaveAttribute("aria-busy");
  });
});

describe("the dialog", () => {
  function Form({ onClose, onCommit }: { onClose: () => void; onCommit?: () => void }) {
    const [name, setName] = useState("");
    return (
      <Dialog title="New agent" onClose={onClose} onCommit={onCommit} actions={<Button label="Create" onPress={() => undefined} />}>
        <TextField label="Name" value={name} onChange={setName} />
      </Dialog>
    );
  }

  const scrimOf = () => screen.getByRole("dialog").parentElement as HTMLElement;
  const pressScrim = () => {
    fireEvent.pointerDown(scrimOf());
    fireEvent.click(scrimOf());
  };

  it("moves Tab from its last control to its first, Shift+Tab back, and takes the focus back from outside", () => {
    render(
      <>
        <Button label="Outside" onPress={() => undefined} />
        <Form onClose={() => undefined} />
      </>,
    );
    const first = screen.getByRole("button", { name: "Close" });
    const last = screen.getByRole("button", { name: "Create" });
    last.focus();
    fireEvent.keyDown(last, { key: "Tab" });
    expect(first).toHaveFocus();
    fireEvent.keyDown(first, { key: "Tab", shiftKey: true });
    expect(last).toHaveFocus();
    screen.getByRole("button", { name: "Outside" }).focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(first).toHaveFocus();
  });

  it("with a dialog over another, only the top one takes Tab and Ctrl+Enter", () => {
    const under = vi.fn();
    const over = vi.fn();
    render(
      <>
        <Dialog title="Under" onClose={() => undefined} onCommit={under} actions={<Button label="Under action" onPress={() => undefined} />}>
          <p>Below</p>
        </Dialog>
        <Dialog title="Over" onClose={() => undefined} onCommit={over} actions={<Button label="Over action" onPress={() => undefined} />}>
          <p>Above</p>
        </Dialog>
      </>,
    );
    const top = screen.getByRole("dialog", { name: "Over" });
    const first = within(top).getByRole("button", { name: "Close" });
    const last = within(top).getByRole("button", { name: "Over action" });
    last.focus();
    fireEvent.keyDown(last, { key: "Tab" });
    expect(first).toHaveFocus();
    fireEvent.keyDown(first, { key: "Enter", ctrlKey: true });
    expect(over).toHaveBeenCalledTimes(1);
    expect(under).not.toHaveBeenCalled();
  });

  it("closes on a press outside while nothing was typed", () => {
    const onClose = vi.fn();
    render(<Form onClose={onClose} />);
    pressScrim();
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("keeps a form with a change on a press outside, says why, and still closes on Escape", () => {
    const onClose = vi.fn();
    render(<Form onClose={onClose} />);
    fireEvent.change(screen.getByRole("textbox", { name: "Name" }), { target: { value: "risk" } });
    pressScrim();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("Your changes are not saved. Use Close or press Escape to discard them.");
    fireEvent.keyDown(document.activeElement as Element, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("does not close when a press starts in the box and ends on the dimmed page (a text selection)", () => {
    const onClose = vi.fn();
    render(<Form onClose={onClose} />);
    fireEvent.pointerDown(screen.getByRole("dialog"));
    fireEvent.click(scrimOf());
    expect(onClose).not.toHaveBeenCalled();
  });

  it("stays open until the action is done, on Escape and on a press outside, and says so", () => {
    const onClose = vi.fn();
    render(
      <Dialog title="Halt binance:main?" dismissible={false} actions={null} onClose={onClose}>
        <p>Halting</p>
      </Dialog>,
    );
    fireEvent.keyDown(document.activeElement as Element, { key: "Escape" });
    pressScrim();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("It stays open until the action is done.");
  });

  it("commits on Ctrl+Enter or Cmd+Enter from a field inside it, never on a plain Enter", () => {
    const commit = vi.fn();
    render(<Form onClose={() => undefined} onCommit={commit} />);
    const field = screen.getByRole("textbox", { name: "Name" });
    fireEvent.keyDown(field, { key: "Enter" });
    expect(commit).not.toHaveBeenCalled();
    fireEvent.keyDown(field, { key: "Enter", ctrlKey: true });
    fireEvent.keyDown(field, { key: "Enter", metaKey: true });
    expect(commit).toHaveBeenCalledTimes(2);
  });
});
