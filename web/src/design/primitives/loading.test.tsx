import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Button } from "./controls";
import { Skeleton } from "./loading";
import { RowSwitch } from "./rowswitch";
import { startUpdating } from "./updating";
import { UpdatingMark } from "./updatingmark";

describe("the loading parts", () => {
  it("say Loading once, however many are on the page", () => {
    render(
      <>
        <Skeleton label="Loading the metrics" shape="figures" />
        <Skeleton label="Loading the chart" shape="chart" />
        <Skeleton label="Loading the trades" shape="table" />
      </>,
    );
    expect(screen.getAllByText("Loading")).toHaveLength(1);
    const live = screen.getAllByRole("status").map((part) => part.getAttribute("aria-live"));
    expect(live).toEqual(["polite", "off", "off"]);
  });

  it("speak again for the next load", () => {
    const first = render(<Skeleton label="Loading the runs" />);
    first.unmount();
    render(<Skeleton label="Loading the alphas" />);
    expect(screen.getByText("Loading")).toBeInTheDocument();
  });
});

describe("a button whose action takes time", () => {
  function pending() {
    let finish = (): void => undefined;
    const promise = new Promise<void>((resolve) => {
      finish = () => resolve();
    });
    return { promise, finish };
  }

  it("shows it is working and takes no second press until the answer", async () => {
    const { promise, finish } = pending();
    const press = vi.fn(() => promise);
    render(<Button label="Update" onPress={press} />);
    const button = screen.getByRole("button", { name: "Update" });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(press).toHaveBeenCalledTimes(1);
    expect(button).toHaveAttribute("aria-busy", "true");
    await act(async () => finish());
    expect(button).not.toHaveAttribute("aria-busy");
  });

  it("takes no press while busy", () => {
    const press = vi.fn();
    render(<Button label="Save" busy onPress={press} />);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(press).not.toHaveBeenCalled();
  });

  it("keeps its words when the new ones are longer, and reads the new ones out", () => {
    const view = (busy: boolean) => <Button label={busy ? "Stopping..." : "Stop"} busy={busy} onPress={() => undefined} />;
    const { rerender } = render(view(false));
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    rerender(view(true));
    expect(screen.getByRole("button", { name: "Stopping..." })).toHaveTextContent(/^Stop$/);
  });

  it("holds a switch until the change is answered", async () => {
    const { promise, finish } = pending();
    const change = vi.fn(() => promise);
    render(<RowSwitch label="Morning brief is on" checked onChange={change} />);
    const control = screen.getByRole("switch");
    fireEvent.click(control);
    fireEvent.click(control);
    expect(change).toHaveBeenCalledTimes(1);
    expect(control).toHaveAttribute("aria-busy", "true");
    await act(async () => finish());
    expect(control).not.toHaveAttribute("aria-busy");
  });
});

describe("the updating mark", () => {
  it("shows while something is read again, after the wait", () => {
    vi.useFakeTimers();
    render(<UpdatingMark />);
    expect(screen.queryByText("Updating")).toBeNull();
    let end = (): void => undefined;
    act(() => {
      end = startUpdating();
    });
    expect(screen.queryByText("Updating")).toBeNull();
    act(() => {
      vi.advanceTimersByTime(250);
    });
    expect(screen.getByText("Updating")).toBeInTheDocument();
    act(() => end());
    expect(screen.queryByText("Updating")).toBeNull();
    vi.useRealTimers();
  });
});
