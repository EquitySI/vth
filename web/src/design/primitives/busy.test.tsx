import { act, cleanup, fireEvent, render, renderHook, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ARM_MS, BUSY_LIMIT_MS, SLOW_PRESS_MS, resetBusy, startReading, useBusy } from "./busy";
import { Button } from "./controls";
import { Menu, Select } from "./menu";
import { PeriodPicker } from "./periodpicker";
import { RowMenu } from "./rowmenu";
import { SectionTabs, type SectionTab } from "./sectiontabs";
import spinnerCss from "./spinner.module.css?raw";
import { Spinner } from "./spinner";
import { Tabs } from "./tabs";

// The one busy mechanism: a press that changes something keeps its control busy until the answer arrives.

function later() {
  let finish = (): void => undefined;
  let fail = (): void => undefined;
  const promise = new Promise<void>((resolve, reject) => {
    finish = () => resolve();
    fail = () => reject(new Error("no answer"));
  });
  return { promise, finish, fail };
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  resetBusy();
});

describe("the Spinner", () => {
  it("is a drawing inside a control and a status on its own", () => {
    const { container, rerender } = render(<Spinner />);
    expect(container.firstElementChild).toHaveAttribute("aria-hidden", "true");
    rerender(<Spinner label="Updating the runs" />);
    expect(screen.getByRole("status", { name: "Updating the runs" })).toBeInTheDocument();
  });

  it("shows the word Working beside the ring when asked", () => {
    render(<Spinner words still />);
    expect(screen.getByText("Working")).toBeInTheDocument();
  });

  it("does not turn under reduced motion, and the ring stays open", () => {
    const [, reduced = ""] = spinnerCss.split("@media (prefers-reduced-motion: reduce)");
    expect(reduced).toMatch(/animation:\s*none/);
    // The ring is a border that is open on one side: a static drawing still reads as unfinished.
    expect(spinnerCss).toMatch(/border-block-start-color:\s*transparent/);
  });
});

describe("useBusy", () => {
  it("keeps the control busy until the promise it returns is kept", async () => {
    const wait = later();
    const run = vi.fn(() => wait.promise);
    const { result } = renderHook(() => useBusy({ key: "t1" }));
    act(() => {
      result.current.press(run);
    });
    expect(result.current.busy).toBe(true);
    await act(async () => wait.finish());
    expect(result.current.busy).toBe(false);
  });

  it("is free again when the promise is rejected", async () => {
    const wait = later();
    const { result } = renderHook(() => useBusy({ key: "t2" }));
    act(() => {
      result.current.press(() => wait.promise);
    });
    await act(async () => wait.fail());
    expect(result.current.busy).toBe(false);
  });

  it("makes one call for two presses while one is pending", () => {
    const wait = later();
    const run = vi.fn(() => wait.promise);
    const { result } = renderHook(() => useBusy({ key: "t3" }));
    act(() => {
      expect(result.current.press(run)).toBe(true);
      expect(result.current.press(run)).toBe(false);
    });
    expect(run).toHaveBeenCalledTimes(1);
  });

  it("sets no state of a control that is gone", async () => {
    const wait = later();
    const errors = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const { result, unmount } = renderHook(() => useBusy({ key: "t4" }));
    act(() => {
      result.current.press(() => wait.promise);
    });
    unmount();
    await act(async () => wait.finish());
    expect(errors).not.toHaveBeenCalled();
    errors.mockRestore();
  });

  it("shares the busy state between two drawings of one control", () => {
    const wait = later();
    const first = renderHook(() => useBusy({ key: "t5" }));
    act(() => {
      first.result.current.press(() => wait.promise, "runs");
    });
    first.unmount();
    // The page that replaces the one pressed draws the same control: it is still busy and says which tab was pressed.
    const second = renderHook(() => useBusy({ key: "t5" }));
    expect(second.result.current.busy).toBe(true);
    expect(second.result.current.detail).toBe("runs");
  });

  it("never shows as busy when a press with no promise starts no read, and takes the next press at once", () => {
    const { result } = renderHook(() => useBusy({ key: "t6" }));
    const run = vi.fn();
    act(() => {
      result.current.press(run);
      expect(result.current.press(run)).toBe(true);
    });
    expect(run).toHaveBeenCalledTimes(2);
    expect(result.current.busy).toBe(false);
  });

  it("becomes busy when a read starts after the handler returned (the effect of its change, or a page loaded in pieces)", async () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useBusy({ key: "t6b" }));
    act(() => {
      result.current.press(() => undefined);
    });
    expect(result.current.busy).toBe(false);
    let end = (): void => undefined;
    act(() => {
      end = startReading();
    });
    expect(result.current.busy).toBe(true);
    await act(async () => end());
    expect(result.current.busy).toBe(false);
  });

  it("is not busy for a read that starts long after the press: that read was not the press's", () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useBusy({ key: "t6c" }));
    act(() => {
      result.current.press(() => undefined);
    });
    act(() => {
      vi.advanceTimersByTime(ARM_MS);
    });
    act(() => {
      startReading();
    });
    expect(result.current.busy).toBe(false);
  });

  it("waits for the reads that its press started, and is free when they are all answered", async () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useBusy({ key: "t7" }));
    let end = (): void => undefined;
    act(() => {
      result.current.press(() => {
        end = startReading();
      });
    });
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(result.current.busy).toBe(true);
    await act(async () => end());
    expect(result.current.busy).toBe(false);
  });

  it("lets go of a press whose reads never answer, so the control cannot stay stuck", () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useBusy({ key: "t8" }));
    act(() => {
      result.current.press(() => {
        startReading();
      });
    });
    expect(result.current.busy).toBe(true);
    act(() => {
      vi.advanceTimersByTime(BUSY_LIMIT_MS);
    });
    expect(result.current.busy).toBe(false);
  });
});

describe("a press that lasts over 2 s", () => {
  it("is said for a press that waits for reads too, and not for a press that waited less than 2 s", async () => {
    vi.useFakeTimers();
    render(<Tabs label="Views" tabs={[{ id: "a", label: "A" }, { id: "b", label: "B" }]} active="a" onSelect={() => undefined}>x</Tabs>);
    const tab = screen.getByRole("tab", { name: "B" });
    fireEvent.click(tab);
    let end = (): void => undefined;
    act(() => {
      end = startReading();
    });
    await act(async () => vi.advanceTimersByTimeAsync(SLOW_PRESS_MS));
    expect(tab).toHaveAttribute("title", "Still working...");
    act(() => end());
    await act(async () => vi.advanceTimersByTimeAsync(5));
    expect(tab).not.toHaveAttribute("title");
  });

  it("keeps the same slot in every tab, empty while idle, so a press changes no tab's width", () => {
    const { container, rerender } = render(<Tabs label="Views" tabs={[{ id: "a", label: "A" }, { id: "b", label: "B" }]} active="a" onSelect={() => undefined}>x</Tabs>);
    const slots = () => [...container.querySelectorAll("[role=tab] > span[aria-hidden]")];
    expect(slots()).toHaveLength(2);
    expect(slots().every((slot) => slot.childElementCount === 0)).toBe(true);
    rerender(<Tabs label="Views" tabs={[{ id: "a", label: "A" }, { id: "b", label: "B" }]} active="a" pending="b" onSelect={() => undefined}>x</Tabs>);
    expect(slots()).toHaveLength(2);
    expect(slots().map((slot) => slot.childElementCount)).toEqual([0, 1]);
  });
});

describe("controls that wait", () => {
  it("a tab list marks the pressed tab, takes no second press of it and keeps the focus", async () => {
    const wait = later();
    const select = vi.fn(() => wait.promise);
    render(
      <Tabs
        label="Alpha views"
        tabs={[{ id: "results", label: "Results" }, { id: "setup", label: "Setup" }, { id: "code", label: "Code" }]}
        active="results"
        onSelect={select}
      >
        <p>panel</p>
      </Tabs>,
    );
    const setup = screen.getByRole("tab", { name: "Setup" });
    setup.focus();
    fireEvent.click(setup);
    fireEvent.click(setup);
    expect(select).toHaveBeenCalledTimes(1);
    expect(select).toHaveBeenCalledWith("setup");
    expect(screen.getByRole("tablist")).toHaveAttribute("aria-busy", "true");
    expect(setup).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("tab", { name: "Code" })).not.toHaveAttribute("aria-disabled");
    expect(document.activeElement).toBe(setup);
    expect(within(setup).queryByRole("status")).toBeNull();
    await act(async () => wait.finish());
    expect(screen.getByRole("tablist")).not.toHaveAttribute("aria-busy");
    fireEvent.click(screen.getByRole("tab", { name: "Code" }));
    expect(select).toHaveBeenCalledTimes(2);
  });

  it("pressing tab B while tab A waits goes to B at once: only B is busy, and a late answer of A frees nothing of B", async () => {
    const answers = { setup: later(), code: later() };
    const select = vi.fn((id: string) => answers[id as "setup" | "code"].promise);
    render(
      <Tabs
        label="Alpha views"
        tabs={[{ id: "results", label: "Results" }, { id: "setup", label: "Setup" }, { id: "code", label: "Code" }]}
        active="results"
        onSelect={select}
      >
        <p>panel</p>
      </Tabs>,
    );
    const setup = screen.getByRole("tab", { name: "Setup" });
    const code = screen.getByRole("tab", { name: "Code" });
    fireEvent.click(setup);
    expect(setup.querySelector("[class*=ring]")).not.toBeNull();
    fireEvent.click(code);
    expect(select.mock.calls).toEqual([["setup"], ["code"]]);
    expect(setup.querySelector("[class*=ring]")).toBeNull();
    expect(code.querySelector("[class*=ring]")).not.toBeNull();
    expect(code).toHaveAttribute("aria-disabled", "true");
    expect(setup).not.toHaveAttribute("aria-disabled");
    // B pressed twice is one call.
    fireEvent.click(code);
    expect(select).toHaveBeenCalledTimes(2);
    // The late answer of A frees nothing of B.
    await act(async () => answers.setup.finish());
    expect(screen.getByRole("tablist")).toHaveAttribute("aria-busy", "true");
    expect(code.querySelector("[class*=ring]")).not.toBeNull();
    await act(async () => answers.code.finish());
    expect(screen.getByRole("tablist")).not.toHaveAttribute("aria-busy");
  });

  it("section tabs wait for the reads the press starts", async () => {
    vi.useFakeTimers();
    let end = (): void => undefined;
    const press = vi.fn(() => {
      end = startReading();
    });
    const tabs: SectionTab[] = [
      { id: "summary", label: "Summary", href: "/summary", onPress: () => undefined, current: false },
      { id: "runs", label: "Runs", href: "/runs", onPress: press, current: false },
    ];
    render(<SectionTabs label="Research views" tabs={tabs} />);
    const runs = screen.getByRole("link", { name: "Runs" });
    fireEvent.click(runs);
    fireEvent.click(runs);
    expect(press).toHaveBeenCalledTimes(1);
    expect(runs).toHaveAttribute("aria-busy", "true");
    expect(screen.getByRole("navigation", { name: "Research views" }).querySelector("ul")).toHaveAttribute("aria-busy", "true");
    await act(async () => end());
    expect(runs).not.toHaveAttribute("aria-busy");
  });

  it("section tabs: another tab goes through at once while one waits for its reads, and the same one is ignored", async () => {
    vi.useFakeTimers();
    const ends: Array<() => void> = [];
    const open = (name: string) =>
      vi.fn(() => {
        ends.push(startReading());
        return name;
      });
    const alphas = open("alphas");
    const runs = open("runs");
    const tabs: SectionTab[] = [
      { id: "summary", label: "Summary", href: "/summary", onPress: () => undefined, current: false },
      { id: "alphas", label: "Alphas", href: "/alphas", onPress: alphas, current: false },
      { id: "runs", label: "Runs", href: "/runs", onPress: runs, current: false },
    ];
    render(<SectionTabs label="Research views" tabs={tabs} />);
    const a = screen.getByRole("link", { name: "Alphas" });
    const r = screen.getByRole("link", { name: "Runs" });
    fireEvent.click(a);
    fireEvent.click(a);
    expect(alphas).toHaveBeenCalledTimes(1);
    expect(a).toHaveAttribute("aria-busy", "true");
    fireEvent.click(r);
    expect(runs).toHaveBeenCalledTimes(1);
    expect(a).not.toHaveAttribute("aria-busy");
    expect(r).toHaveAttribute("aria-busy", "true");
    await act(async () => {
      for (const end of ends) {
        end();
      }
    });
    expect(r).not.toHaveAttribute("aria-busy");
  });

  it("a select shows its pick on the way, takes the same pick once, and takes another pick at once", async () => {
    const answers: Record<string, ReturnType<typeof later>> = { b: later(), c: later() };
    const change = vi.fn((value: string) => (answers[value] as ReturnType<typeof later>).promise);
    render(<Select label="Sort" value="a" options={[{ value: "a", label: "A" }, { value: "b", label: "B" }, { value: "c", label: "C" }]} onChange={change} />);
    const trigger = screen.getByRole("combobox");
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("option", { name: "B" }));
    expect(trigger).toHaveAttribute("aria-busy", "true");
    // The select stays usable: it opens, B again is ignored, C goes through and takes B's place.
    fireEvent.click(trigger);
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("option", { name: "B" }));
    expect(change).toHaveBeenCalledTimes(1);
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("option", { name: "C" }));
    expect(change.mock.calls).toEqual([["b"], ["c"]]);
    // The late answer of B does not free C.
    await act(async () => answers.b?.finish());
    expect(trigger).toHaveAttribute("aria-busy", "true");
    await act(async () => answers.c?.finish());
    expect(trigger).not.toHaveAttribute("aria-busy");
  });

  it("a menu and a row menu show a spinner on their trigger until the action is answered, and stay usable for another item", async () => {
    const answers: Record<string, ReturnType<typeof later>> = { stop: later(), rerun: later() };
    const pick = vi.fn((id: string) => (answers[id] as ReturnType<typeof later>).promise);
    render(<RowMenu label="Actions of r_1" groups={[{ id: "g", items: [{ id: "stop", label: "Stop" }, { id: "rerun", label: "Run again" }] }]} onPick={pick} />);
    const trigger = screen.getByRole("button", { name: "Actions of r_1" });
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("menuitem", { name: "Stop" }));
    expect(trigger).toHaveAttribute("aria-busy", "true");
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("menuitem", { name: "Stop" }));
    expect(pick).toHaveBeenCalledTimes(1);
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("menuitem", { name: "Run again" }));
    expect(pick.mock.calls).toEqual([["stop"], ["rerun"]]);
    await act(async () => answers.stop?.finish());
    expect(trigger).toHaveAttribute("aria-busy", "true");
    await act(async () => answers.rerun?.finish());
    expect(trigger).not.toHaveAttribute("aria-busy");
  });

  it("a menu item that was picked shows its own spinner and cannot be picked again", () => {
    const pick = vi.fn();
    render(<Menu label="More" groups={[{ id: "g", items: [{ id: "export", label: "Export", busy: true }] }]} onPick={pick} defaultOpen />);
    const item = screen.getByRole("menuitem", { name: "Export" });
    expect(item).toHaveAttribute("aria-busy", "true");
    fireEvent.click(item);
    expect(pick).not.toHaveBeenCalled();
  });

  it("the period button takes no press while the new period loads", async () => {
    const wait = later();
    const change = vi.fn(() => wait.promise);
    render(<PeriodPicker value={{ kind: "quick", id: "7d" }} onChange={change} today="2026-12-17" earliest="2026-01-01" />);
    const trigger = screen.getByRole("button", { name: /Last 7 days/ });
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("button", { name: "Last 30 days" }));
    expect(trigger).toHaveAttribute("aria-busy", "true");
    fireEvent.click(trigger);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(change).toHaveBeenCalledTimes(1);
    await act(async () => wait.finish());
    expect(trigger).not.toHaveAttribute("aria-busy");
  });

  it("a button keeps its focus and its width while it works", async () => {
    const wait = later();
    const run = vi.fn(() => wait.promise);
    render(<Button label="Run" onPress={run} />);
    const button = screen.getByRole("button", { name: "Run" });
    button.focus();
    fireEvent.click(button);
    fireEvent.click(button);
    expect(run).toHaveBeenCalledTimes(1);
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button).not.toBeDisabled();
    expect(document.activeElement).toBe(button);
    await act(async () => wait.finish());
    expect(button).not.toHaveAttribute("aria-busy");
  });
});
