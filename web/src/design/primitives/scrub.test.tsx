import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CoverageBar } from "./coveragebar";
import { LineChart, Sparkline, readingAt, type ChartSeries } from "./data";
import { HeatGrid } from "./heatgrid";
import { PriceChart } from "./pricechart";
import { pointerTime } from "./pointer";
import { HOLD_MS, LINGER_MS, indexAtShare, nearestIndex, onOrBefore, stepCell, stepPoint } from "./scrub";

describe("stepPoint", () => {
  it("starts at an end and steps inside the range", () => {
    expect(stepPoint("ArrowRight", null, 5)).toBe(0);
    expect(stepPoint("ArrowLeft", null, 5)).toBe(4);
    expect(stepPoint("ArrowRight", 4, 5)).toBe(4);
    expect(stepPoint("ArrowLeft", 3, 5)).toBe(2);
    expect(stepPoint("Home", 3, 5)).toBe(0);
    expect(stepPoint("End", 0, 5)).toBe(4);
    expect(stepPoint("PageUp", 0, 100)).toBe(10);
    expect(stepPoint("PageDown", 5, 100)).toBe(0);
  });

  it("puts a readout away on Escape, and leaves Escape alone when there is none", () => {
    expect(stepPoint("Escape", 2, 5)).toBeNull();
    expect(stepPoint("Escape", null, 5)).toBeUndefined();
    expect(stepPoint("a", 2, 5)).toBeUndefined();
    expect(stepPoint("ArrowRight", null, 0)).toBeUndefined();
  });
});

describe("stepCell", () => {
  it("starts on the first pair and stays inside the grid", () => {
    expect(stepCell("ArrowDown", null, 3)).toEqual({ row: 0, column: 1 });
    expect(stepCell("ArrowDown", { row: 2, column: 1 }, 3)).toEqual({ row: 2, column: 1 });
    expect(stepCell("ArrowRight", { row: 0, column: 1 }, 3)).toEqual({ row: 0, column: 2 });
    expect(stepCell("Home", { row: 1, column: 2 }, 3)).toEqual({ row: 1, column: 0 });
    expect(stepCell("End", { row: 1, column: 0 }, 3)).toEqual({ row: 1, column: 2 });
    expect(stepCell("Escape", { row: 1, column: 0 }, 3)).toBeNull();
    expect(stepCell("Escape", null, 3)).toBeUndefined();
    expect(stepCell("ArrowUp", null, 0)).toBeUndefined();
  });
});

describe("lookups", () => {
  it("finds the nearest time", () => {
    expect(nearestIndex([10, 20, 30], 0)).toBe(0);
    expect(nearestIndex([10, 20, 30], 24)).toBe(1);
    expect(nearestIndex([10, 20, 30], 26)).toBe(2);
    expect(nearestIndex([10, 20, 30], 99)).toBe(2);
    expect(indexAtShare(0.5, 5)).toBe(2);
    expect(indexAtShare(2, 5)).toBe(4);
  });

  it("gives a series' value only inside its own span, and says why there is none", () => {
    const points = [{ t: 10, v: 1 }, { t: 20, v: null, reason: "market closed" }, { t: 30, v: 3, last: 39, bars: 10 }];
    expect(onOrBefore(points, 15)).toBe(0);
    expect(onOrBefore(points, 30)).toBe(2);
    const at = (t: number) => readingAt({ points }, t);
    expect(at(15)).toMatchObject({ point: { v: 1 }, reason: null });
    expect(at(20).reason).toBe("market closed");
    expect(at(39)).toMatchObject({ point: { v: 3 }, reason: null });
    expect(at(5)).toEqual({ point: undefined, reason: "no bar" });
    expect(at(40)).toEqual({ point: undefined, reason: "no bar" });
    expect(readingAt({ points: [], missing: "not traded yet" }, 1).reason).toBe("not traded yet");
  });
});

const plain = (lines: string[]) => lines.map((line) => line.replaceAll("\u00a0", " "));

describe("the time of a point", () => {
  it("is the local time with its zone, then UTC", () => {
    expect(plain(pointerTime(Date.parse("2026-12-10T08:00:00Z")))).toEqual(["10 Dec 2026 15:00 ICT", "08:00 UTC"]);
  });

  it("names the UTC day when it is not the local day", () => {
    expect(plain(pointerTime(Date.parse("2026-12-09T20:30:00Z")))).toEqual(["10 Dec 2026 03:30 ICT", "9 Dec 2026 20:30 UTC"]);
  });

  it("gives a bucket's first and last time and its number of bars", () => {
    const t = Date.parse("2024-02-12T08:00:00Z");
    expect(plain(pointerTime(t, Date.parse("2024-02-12T15:00:00Z"), 8))).toEqual([
      "12 Feb 2024 15:00 to 22:00 ICT",
      "08:00 to 15:00 UTC",
      "8 bars",
    ]);
    expect(plain(pointerTime(t, Date.parse("2024-02-14T08:00:00Z"), 1200))).toEqual([
      "12 Feb 2024 15:00 to 14 Feb 2024 15:00 ICT",
      "08:00 to 14 Feb 2024 08:00 UTC",
      "1,200 bars",
    ]);
    expect(plain(pointerTime(t, t, 1))).toEqual(["12 Feb 2024 15:00 ICT", "08:00 UTC", "1 bar"]);
  });
});

const series: ChartSeries[] = [
  { id: "a", label: "Equity", color: "accent", points: [{ t: 1, v: 100 }, { t: 2, v: 110 }, { t: 3, v: 90 }] },
  { id: "b", label: "Start", color: "s2", points: [{ t: 1, v: 100 }, { t: 2, v: 100 }] },
];

function chart(defaultPoint?: number) {
  return render(
    <LineChart
      name="equity"
      label="Equity from 100 to 90."
      series={series}
      yFormat={(v) => String(v)}
      xFormat={(t) => `day ${t}`}
      valueFormat={(v) => `${v} USDT`}
      defaultPoint={defaultPoint}
    />,
  );
}

const live = (container: HTMLElement) => container.querySelector('[aria-live="polite"]');

describe("a chart's readout", () => {
  it("says every series' value with its unit, for the point the arrows pick", () => {
    const { container } = chart();
    const control = screen.getByRole("slider", { name: "Values of equity" });
    expect(live(container)).toHaveTextContent("");
    fireEvent.keyDown(control, { key: "ArrowLeft" });
    expect(control).toHaveAttribute("aria-valuetext", "day 3");
    expect(live(container)).toHaveTextContent("day 3. Equity 90 USDT; Start - no bar");
    fireEvent.keyDown(control, { key: "ArrowLeft" });
    expect(live(container)).toHaveTextContent("Equity 110 USDT; Start 100 USDT");
    fireEvent.keyDown(control, { key: "Escape" });
    expect(live(container)).toHaveTextContent("");
  });

  it("starts on the point it is given and goes with a press elsewhere", () => {
    const { container } = chart(0);
    expect(live(container)).toHaveTextContent("Equity 100 USDT; Start 100 USDT");
    fireEvent.pointerDown(document.body);
    expect(live(container)).toHaveTextContent("");
  });

  it("keeps Escape for the dialog around it when nothing is picked", () => {
    let reached = 0;
    const listen = () => (reached += 1);
    document.addEventListener("keydown", listen);
    chart();
    const control = screen.getByRole("slider");
    fireEvent.keyDown(control, { key: "Escape" });
    expect(reached).toBe(1);
    fireEvent.keyDown(control, { key: "Home" });
    fireEvent.keyDown(control, { key: "Escape" });
    expect(reached).toBe(1);
    document.removeEventListener("keydown", listen);
  });

  it("writes a sparkline's latest value, then the picked one", () => {
    render(<Sparkline label="Paper equity, 3 bars." values={[1, 2, 3]} format={(v) => `${v} USDT`} pointLabels={["Mon", "Tue", "Wed"]} />);
    expect(screen.getByText("Latest 3 USDT")).toBeInTheDocument();
    fireEvent.keyDown(screen.getByRole("slider"), { key: "Home" });
    expect(screen.getByText("Mon: 1 USDT")).toBeInTheDocument();
  });

  it("reads a pair of the correlation grid", () => {
    render(<HeatGrid label="Correlation" names={["x", "y"]} values={[[1, 0.4], [0.4, null]]} format={(v) => v.toFixed(2)} />);
    const region = screen.getByRole("region", { name: "Correlation" });
    expect(screen.getByText(/to read a pair/)).toBeInTheDocument();
    fireEvent.keyDown(region, { key: "ArrowRight" });
    expect(screen.getByText("x and y: 0.40")).toBeInTheDocument();
    fireEvent.keyDown(region, { key: "ArrowDown" });
    expect(screen.getByText("y with itself: no value, one of them does not vary")).toBeInTheDocument();
    fireEvent.pointerDown(screen.getAllByRole("cell")[0] as HTMLElement);
    expect(screen.getByText("x with itself: 1.00")).toBeInTheDocument();
  });

  it("shows a coverage bar's dates when pressed", () => {
    render(<CoverageBar label="Covers January to March" from={0} to={0.5} />);
    const button = screen.getByRole("button", { name: "Covers January to March" });
    expect(screen.queryByText("Covers January to March")).not.toBeInTheDocument();
    fireEvent.click(button);
    expect(screen.getByText("Covers January to March")).toBeInTheDocument();
    fireEvent.pointerDown(document.body);
    expect(screen.queryByText("Covers January to March")).not.toBeInTheDocument();
  });
});

const AT = Date.parse("2026-12-10T08:00:00Z");
const HOUR = 3_600_000;
const timed: ChartSeries[] = [
  { id: "a", label: "Equity", color: "accent", points: [0, 1, 2, 3, 4].map((i) => ({ t: AT + i * HOUR, v: 100 + i })) },
];

/** jsdom has no layout and no PointerEvent: a box 400 px wide, and events that carry a pointer type. */
function pointer(target: Element, type: string, init: { pointerType: string; clientX?: number; clientY?: number }) {
  const event = new MouseEvent(type, { bubbles: true, cancelable: true, clientX: init.clientX ?? 0, clientY: init.clientY ?? 0 });
  Object.defineProperty(event, "pointerType", { value: init.pointerType });
  act(() => {
    target.dispatchEvent(event);
  });
}

describe("press and hold", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue({ left: 0, top: 0, width: 400, height: 100 } as DOMRect);
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  const draw = () => {
    const { container } = render(<LineChart label="Equity" name="equity" series={timed} yFormat={(v) => `${v} USDT`} xFormat={String} />);
    return { control: screen.getByRole("slider"), said: () => live(container)?.textContent?.replaceAll("\u00a0", " ") ?? "" };
  };
  const wait = (ms: number) => act(() => void vi.advanceTimersByTime(ms));

  it("reads nothing on a tap", () => {
    const { control, said } = draw();
    pointer(control, "pointerdown", { pointerType: "touch", clientX: 200 });
    wait(HOLD_MS - 50);
    pointer(control, "pointerup", { pointerType: "touch", clientX: 200 });
    wait(LINGER_MS);
    expect(said()).toBe("");
  });

  it("reads the point under a held finger, follows it, and stays 2 s after the lift", () => {
    const { control, said } = draw();
    pointer(control, "pointerdown", { pointerType: "touch", clientX: 200 });
    wait(HOLD_MS);
    expect(said()).toBe("10 Dec 2026 17:00 ICT, 10:00 UTC. Equity 102 USDT");
    pointer(control, "pointermove", { pointerType: "touch", clientX: 399 });
    expect(said()).toContain("Equity 104 USDT");
    pointer(control, "pointerup", { pointerType: "touch", clientX: 399 });
    pointer(control, "pointerout", { pointerType: "touch" });
    wait(LINGER_MS - 1);
    expect(said()).toContain("Equity 104 USDT");
    wait(1);
    expect(said()).toBe("");
  });

  it("leaves a swipe to scroll the page", () => {
    const { control, said } = draw();
    pointer(control, "pointerdown", { pointerType: "touch", clientX: 200, clientY: 50 });
    const early = new Event("touchmove", { bubbles: true, cancelable: true });
    control.dispatchEvent(early);
    expect(early.defaultPrevented).toBe(false);
    pointer(control, "pointermove", { pointerType: "touch", clientX: 200, clientY: 20 });
    wait(HOLD_MS * 2);
    expect(said()).toBe("");
  });

  it("holds the page still only while the finger is held", () => {
    const { control } = draw();
    pointer(control, "pointerdown", { pointerType: "touch", clientX: 200 });
    wait(HOLD_MS);
    const held = new Event("touchmove", { bubbles: true, cancelable: true });
    control.dispatchEvent(held);
    expect(held.defaultPrevented).toBe(true);
  });

  it("hovers with a mouse and lets go when it leaves", () => {
    const { control, said } = draw();
    pointer(control, "pointermove", { pointerType: "mouse", clientX: 0 });
    expect(said()).toContain("Equity 100 USDT");
    pointer(control, "pointerout", { pointerType: "mouse" });
    expect(said()).toBe("");
  });

  it("steps with Left, Right, Home and End, and Escape hides the label", () => {
    const { control, said } = draw();
    const press = (key: string) => fireEvent.keyDown(control, { key });
    press("Home");
    expect(said()).toContain("Equity 100 USDT");
    press("ArrowRight");
    expect(said()).toContain("Equity 101 USDT");
    press("End");
    press("ArrowLeft");
    expect(said()).toContain("Equity 103 USDT");
    press("Escape");
    expect(said()).toBe("");
  });
});

describe("a chart with nothing to draw", () => {
  it("has no pointer", () => {
    render(<LineChart label="Equity: no points" series={[]} yFormat={String} xFormat={String} />);
    expect(screen.queryByRole("slider")).not.toBeInTheDocument();
    render(<PriceChart label="No bars" name="bars" bars={[]} priceFormat={String} volumeFormat={String} axisFormat={String} xFormat={String} />);
    expect(screen.queryByRole("slider")).not.toBeInTheDocument();
  });
});

describe("price bars", () => {
  const bars = [
    { t: AT, last: AT + 3 * HOUR, bars: 4, open: 10, high: 14, low: 9, close: 12, volume: 40 },
    { t: AT + 4 * HOUR, open: null, high: null, low: null, close: null, volume: null },
  ];

  it("reads a bucket's open, high, low, close and volume, and a missing bar as a dash", () => {
    const { container } = render(
      <PriceChart label="Bars" name="BTCUSDT bars" bars={bars} priceFormat={(v) => `${v} USDT`} volumeFormat={(v) => `${v} BTC`} axisFormat={String} xFormat={String} />,
    );
    const control = screen.getByRole("slider", { name: "Values of BTCUSDT bars" });
    fireEvent.keyDown(control, { key: "Home" });
    expect(live(container)?.textContent?.replaceAll("\u00a0", " ")).toBe(
      "10 Dec 2026 15:00 to 18:00 ICT, 08:00 to 11:00 UTC, 4 bars. Open 10 USDT; High 14 USDT; Low 9 USDT; Close 12 USDT; Volume 40 BTC",
    );
    fireEvent.keyDown(control, { key: "End" });
    expect(live(container)).toHaveTextContent("Open -; High -; Low -; Close -; Volume -. no bar");
  });
});
