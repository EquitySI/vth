import { act, fireEvent, screen } from "@testing-library/react-native";
import { AccessibilityInfo } from "react-native";
import { Button } from "../controls";
import { Skeleton, Spinner, type LoadingShape } from "../loading";
import { RowSwitch } from "../rowswitch";
import { startUpdating } from "../updating";
import { UPDATING_WAIT_MS, UpdatingMark } from "../updatingmark";
import { MODES, noop, pending, renderIn, wrap } from "./harness";

const SHAPES: LoadingShape[] = ["rows", "table", "grouped", "figures", "cards", "detail", "chart", "text", "code", "chat"];

describe("the loading parts", () => {
  it("say Loading once, however many are on the page", async () => {
    await renderIn(
      <>
        <Skeleton label="Loading the metrics" shape="figures" />
        <Skeleton label="Loading the chart" shape="chart" />
        <Skeleton label="Loading the trades" shape="table" />
      </>,
    );
    expect(screen.getAllByText("Loading")).toHaveLength(1);
    const live = screen.getAllByLabelText(/^Loading the/).map((part) => part.props["aria-live"]);
    expect(live).toEqual(["polite", "off", "off"]);
  });

  it("speak again for the next load", async () => {
    const first = await renderIn(<Skeleton label="Loading the runs" />);
    await first.unmount();
    await renderIn(<Skeleton label="Loading the alphas" />);
    expect(screen.getByText("Loading")).toBeTruthy();
  });

  it.each(MODES)("draw every shape in the %s theme", async (mode) => {
    for (const shape of SHAPES) {
      const view = await renderIn(<Skeleton label={`Loading ${shape}`} shape={shape} />, mode);
      expect(screen.getByLabelText(`Loading ${shape}`)).toBeTruthy();
      await view.unmount();
    }
    const spinner = await renderIn(<Spinner label="Working" />, mode);
    expect(screen.getByLabelText("Working")).toBeTruthy();
    await spinner.unmount();
  });

  it("draw a table or rows as the grouped list, the app's list", async () => {
    const draw = async (shape: LoadingShape) => {
      const view = await renderIn(<Skeleton label="Loading" shape={shape} />);
      const tree = JSON.stringify(view.toJSON());
      await view.unmount();
      return tree;
    };
    const grouped = await draw("grouped");
    expect(await draw("table")).toBe(grouped);
    expect(await draw("rows")).toBe(grouped);
    expect(await draw("chart")).not.toBe(grouped);
  });

  it("move a light across them, and stop it when the person asked for less motion", async () => {
    const layout = { nativeEvent: { layout: { width: 200, height: 12, x: 0, y: 0 } } };
    const light = () => screen.queryAllByTestId("skeleton-light", { includeHiddenElements: true });
    const measure = async () => {
      for (const bar of screen.getAllByTestId("skeleton-bar", { includeHiddenElements: true })) {
        await fireEvent(bar, "layout", layout);
      }
    };
    await renderIn(<Skeleton label="Loading the runs" shape="grouped" />);
    await measure();
    expect(light().length).toBeGreaterThan(0);
    await screen.unmount();
    jest.spyOn(AccessibilityInfo, "isReduceMotionEnabled").mockResolvedValueOnce(true);
    await renderIn(<Skeleton label="Loading the runs" shape="grouped" />);
    await act(async () => undefined);
    await measure();
    expect(light()).toHaveLength(0);
  });

  it("add a line when the load is slow", async () => {
    await renderIn(<Skeleton label="Loading the runs" slow />);
    expect(screen.getByText("Still working...")).toBeTruthy();
  });
});

describe("a button whose action takes time", () => {
  it("shows it is working and takes no second press until the answer", async () => {
    const { promise, finish } = pending();
    const press = jest.fn(() => promise);
    await renderIn(<Button label="Update" onPress={press} />);
    const button = screen.getByRole("button", { name: "Update" });
    await fireEvent.press(button);
    await fireEvent.press(button);
    expect(press).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Update" })).toBeBusy();
    await act(async () => finish());
    expect(screen.getByRole("button", { name: "Update" })).not.toBeBusy();
  });

  it("takes no press while busy", async () => {
    const press = jest.fn();
    await renderIn(<Button label="Save" busy onPress={press} />);
    await fireEvent.press(screen.getByRole("button", { name: "Save" }));
    expect(press).not.toHaveBeenCalled();
  });

  it("keeps its width when the new words are shorter, and its words when they are longer", async () => {
    const view = (busy: boolean, label: string) => wrap(<Button label={label} busy={busy} onPress={noop} />);
    const { rerender } = await renderIn(<Button label="Stop everything now" onPress={noop} />);
    const before = screen.getByRole("button", { name: "Stop everything now" });
    await fireEvent(before, "layout", { nativeEvent: { layout: { width: 180, height: 44, x: 0, y: 0 } } });
    await fireEvent.press(before);
    await rerender(view(true, "Stop"));
    const held = screen.getByRole("button", { name: "Stop" });
    expect(JSON.stringify(held.props.style)).toContain("180");
    // Longer words are not cut: the width is a minimum.
    await rerender(view(true, "Stopping everything that runs now..."));
    expect(screen.getByRole("button", { name: "Stopping everything that runs now..." })).toBeTruthy();
    expect(JSON.stringify(screen.getByRole("button", { name: "Stopping everything that runs now..." }).props.style)).not.toContain('"width":180');
  });

  it("holds a switch until the change is answered", async () => {
    const { promise, finish } = pending();
    const change = jest.fn(() => promise);
    await renderIn(<RowSwitch label="Morning brief is on" checked onChange={change} />);
    const control = screen.getByRole("switch");
    await fireEvent.press(control);
    await fireEvent.press(control);
    expect(change).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("switch")).toBeBusy();
    await act(async () => finish());
    expect(screen.getByRole("switch")).not.toBeBusy();
  });
});

describe("the updating mark", () => {
  it("shows while something is read again, after a short wait", async () => {
    jest.useFakeTimers();
    try {
      await renderIn(<UpdatingMark />);
      expect(screen.queryByText("Updating")).toBeNull();
      let end = (): void => undefined;
      await act(async () => {
        end = startUpdating();
      });
      await act(async () => {
        jest.advanceTimersByTime(UPDATING_WAIT_MS - 1);
      });
      expect(screen.queryByText("Updating")).toBeNull();
      await act(async () => {
        jest.advanceTimersByTime(1);
      });
      expect(screen.getByText("Updating")).toBeTruthy();
      await act(async () => end());
      expect(screen.queryByText("Updating")).toBeNull();
    } finally {
      jest.useRealTimers();
    }
  });

  it("never shows for a read that ends within the wait", async () => {
    jest.useFakeTimers();
    try {
      await renderIn(<UpdatingMark />);
      let end = (): void => undefined;
      await act(async () => {
        end = startUpdating();
      });
      await act(async () => {
        jest.advanceTimersByTime(UPDATING_WAIT_MS / 2);
        end();
      });
      await act(async () => {
        jest.advanceTimersByTime(UPDATING_WAIT_MS * 2);
      });
      expect(screen.queryByText("Updating")).toBeNull();
    } finally {
      jest.useRealTimers();
    }
  });
});
