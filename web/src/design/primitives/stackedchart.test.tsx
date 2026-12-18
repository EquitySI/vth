import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { StackedChart, domainOf, niceTicks, type StackedPanel, type StackedPoint } from "./stackedchart";

// The three panels of a run on one axis: one x scale, one crosshair, one card with every value.

afterEach(cleanup);

const DAY = 86_400_000;
const START = Date.parse("2024-01-01T00:00:00Z");
const percent = (value: number) => `${(value * 100).toFixed(1)} %`;
const axis = (value: number) => `${Math.round(value * 100)} %`;

function points(count: number): StackedPoint[] {
  return Array.from({ length: count }, (_, i) => ({ t: START + i * DAY }));
}

function panels(count: number): StackedPanel[] {
  const wave = (i: number) => Math.sin(i / 7);
  return [
    { id: "a", title: "Cumulative return", kind: "line", color: "s1", size: "tall", values: Array.from({ length: count }, (_, i) => i / 100), format: percent, axisFormat: axis, summary: "cumulative" },
    { id: "b", title: "Drawdown", kind: "area", color: "bad", values: Array.from({ length: count }, (_, i) => -Math.abs(wave(i)) / 5), format: percent, axisFormat: axis, summary: "drawdown" },
    {
      id: "c",
      title: "Daily return",
      kind: "bars",
      values: Array.from({ length: count }, (_, i) => wave(i) / 50),
      format: percent,
      axisFormat: axis,
      summary: "daily",
      chip: { label: "Example", hint: "An example series" },
    },
  ];
}

function chart(count = 30, extra: Partial<Parameters<typeof StackedChart>[0]> = {}) {
  return render(<StackedChart name="Run r_1" points={points(count)} panels={panels(count)} xFormat={(t) => new Date(t).toISOString().slice(5, 10)} {...extra} />);
}

const slider = () => screen.getByRole("slider", { name: "Values of Run r_1" });

describe("StackedChart", () => {
  it("draws every panel with the same x scale: the same viewBox, one plot column", () => {
    const { container } = chart();
    const svgs = [...container.querySelectorAll("svg")];
    expect(svgs).toHaveLength(3);
    expect(new Set(svgs.map((svg) => svg.getAttribute("viewBox"))).size).toBe(1);
    expect(new Set(svgs.map((svg) => svg.getAttribute("preserveAspectRatio")))).toEqual(new Set(["none"]));
    // The first and the last point sit on the same edges of every panel: no panel has its own padding in x.
    const firstX = svgs.map((svg) => /^M([\d.-]+)/.exec(svg.querySelector("path[class]")?.getAttribute("d") ?? "")?.[1]);
    expect(firstX[0]).toBe("0.00");
    expect(firstX[1]).toBe("0.00");
  });

  it("draws the time axis once, with five ticks and no tick under the other panels", () => {
    const { container } = chart();
    const ticks = container.querySelectorAll("[style*='inset-inline-start']:not([data-panel])");
    // five labels of the one axis; the crosshair and the card are not drawn while nothing is picked
    expect(ticks).toHaveLength(5);
    expect(ticks[0]).toHaveTextContent("01-01");
    expect(ticks[4]).toHaveTextContent("01-30");
  });

  it("puts a short value axis on each panel, round numbers inside the panel", () => {
    expect(niceTicks({ lo: -0.31, hi: 0 }, 3).values).toEqual([-0.2, 0]);
    expect(niceTicks({ lo: -0.06, hi: 0.34 }, 5).values).toEqual([0, 0.1, 0.2, 0.3]);
    expect(domainOf({ kind: "area", values: [0, -0.2, -0.1] }).hi).toBe(0);
    expect(domainOf({ kind: "bars", values: [0.01, -0.02] })).toMatchObject({ lo: expect.any(Number), hi: expect.any(Number) });
    expect(domainOf({ kind: "line", values: [0.1, 0.3] }).lo).toBeLessThan(0);
  });

  it("shows no crosshair until a point is picked, then one line and one dot on each panel", () => {
    const { container } = chart();
    expect(screen.queryByTestId("stacked-card")).not.toBeInTheDocument();
    expect(container.querySelectorAll("[data-panel]")).toHaveLength(0);
    fireEvent.keyDown(slider(), { key: "Home" });
    expect(screen.getByTestId("stacked-card")).toBeInTheDocument();
    expect([...container.querySelectorAll("[data-panel]")].map((dot) => dot.getAttribute("data-panel"))).toEqual(["a", "b", "c"]);
  });

  it("moves the crosshair on every panel with the arrow keys, Home, End and the Page keys", () => {
    chart(100);
    const readout = () => screen.getByRole("group", { name: "Picked point" }).textContent ?? "";
    fireEvent.keyDown(slider(), { key: "Home" });
    expect(slider()).toHaveAttribute("aria-valuenow", "1");
    expect(readout()).toContain("Cumulative return 0.0 %");
    fireEvent.keyDown(slider(), { key: "ArrowRight" });
    expect(slider()).toHaveAttribute("aria-valuenow", "2");
    expect(readout()).toContain("Cumulative return 1.0 %");
    fireEvent.keyDown(slider(), { key: "PageUp" });
    expect(slider()).toHaveAttribute("aria-valuenow", "12");
    fireEvent.keyDown(slider(), { key: "PageDown" });
    expect(slider()).toHaveAttribute("aria-valuenow", "2");
    fireEvent.keyDown(slider(), { key: "End" });
    expect(slider()).toHaveAttribute("aria-valuenow", "100");
    expect(readout()).toContain("Cumulative return 99.0 %");
    fireEvent.keyDown(slider(), { key: "ArrowLeft" });
    expect(readout()).toContain("Cumulative return 98.0 %");
  });

  it("gives the date and every panel's value on the card, the line under the chart and the slider", () => {
    chart(30, { defaultPoint: 0.5 });
    const card = screen.getByTestId("stacked-card");
    expect(within(card).getByText(/^\d{1,2}\s\w{3}\s\d{4}\s\d\d:\d\d.*ICT$/)).toBeInTheDocument();
    for (const name of ["Cumulative return", "Drawdown", "Daily return"]) {
      expect(within(card).getByText(name).parentElement?.textContent).toMatch(/[\d.]+ %$/);
    }
    const spoken = slider().getAttribute("aria-valuetext") ?? "";
    expect(spoken).toMatch(/Cumulative return [\d.]+ %; Drawdown -[\d.]+ %; Daily return -?[\d.]+ %$/);
    expect(slider()).not.toHaveAttribute("aria-live");
    expect(document.querySelector("[aria-live]")).toBeNull();
  });

  it("names the group by its visible text and never uses a meter role", () => {
    const { container } = chart();
    const group = screen.getByRole("group", { name: "Picked point" });
    expect(group).toHaveTextContent(/^Picked point/);
    expect(container.querySelector("[role='meter']")).toBeNull();
  });

  it("marks the example panel with a chip that explains itself, on that panel only", () => {
    chart();
    expect(screen.getAllByText("Example")).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Example" })).toHaveAccessibleDescription("An example series");
  });

  it("splits the bars into up and down, so a sign is never only a colour", () => {
    const { container } = chart();
    const bars = [...container.querySelectorAll("svg")[2]?.querySelectorAll("path") ?? []];
    expect(bars).toHaveLength(2);
    expect(bars.every((path) => (path.getAttribute("d") ?? "").length > 0)).toBe(true);
    fireEvent.keyDown(slider(), { key: "End" });
    expect(screen.getByRole("group", { name: "Picked point" })).toHaveTextContent(/Daily return -?[\d.]+ %/);
  });

  it("keeps the crosshair on the same date while the run grows", () => {
    const { rerender } = render(<StackedChart name="Run r_1" points={points(20)} panels={panels(20)} xFormat={() => "x"} />);
    fireEvent.keyDown(slider(), { key: "Home" });
    fireEvent.keyDown(slider(), { key: "ArrowRight" });
    fireEvent.keyDown(slider(), { key: "ArrowRight" });
    expect(slider()).toHaveAttribute("aria-valuenow", "3");
    rerender(<StackedChart name="Run r_1" points={points(60)} panels={panels(60)} xFormat={() => "x"} />);
    expect(slider()).toHaveAttribute("aria-valuenow", "3");
    expect(slider()).toHaveAttribute("aria-valuemax", "60");
    expect(screen.getByRole("group", { name: "Picked point" })).toHaveTextContent("Cumulative return 2.0 %");
  });

  it("puts the crosshair away on Escape and keeps the readout line saying how to pick", () => {
    chart(30, { defaultPoint: 0.5 });
    fireEvent.keyDown(slider(), { key: "Escape" });
    expect(screen.queryByTestId("stacked-card")).not.toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Picked point" })).toHaveTextContent(/None\./);
  });

  it("draws 1,000 points a panel without a node for each point", () => {
    const { container } = chart(1000);
    expect(container.querySelectorAll("svg")).toHaveLength(3);
    // a line is one path; bars are two paths: the drawing does not grow with the points
    expect(container.querySelectorAll("path").length).toBeLessThanOrEqual(6);
    fireEvent.keyDown(slider(), { key: "End" });
    expect(slider()).toHaveAttribute("aria-valuenow", "1000");
  });

  it("keeps every label short enough to stay in its column: no label is wider than the axis", () => {
    const { container } = chart();
    const labels = [...container.querySelectorAll("span")].filter((node) => node.className.includes("yTick") || node.getAttribute("class")?.includes("yTick"));
    expect(labels.length).toBeGreaterThan(0);
    for (const label of labels) {
      expect((label.textContent ?? "").length).toBeLessThanOrEqual(8);
    }
  });

  it("says so when there is nothing to draw", () => {
    render(<StackedChart name="Run r_1" points={[]} panels={[]} xFormat={() => ""} />);
    expect(screen.getByText("No values to draw")).toBeInTheDocument();
  });

  it("follows the mouse and puts the crosshair away when the mouse leaves", () => {
    chart(100);
    const box = slider();
    box.getBoundingClientRect = () => ({ left: 0, right: 200, top: 0, bottom: 100, width: 200, height: 100, x: 0, y: 0, toJSON: () => ({}) });
    fireEvent.pointerMove(box, { pointerType: "mouse", clientX: 0, clientY: 20 });
    expect(box).toHaveAttribute("aria-valuenow", "1");
    fireEvent.pointerMove(box, { pointerType: "mouse", clientX: 200, clientY: 20 });
    expect(box).toHaveAttribute("aria-valuenow", "100");
    fireEvent.pointerLeave(box, { pointerType: "mouse" });
    expect(screen.queryByTestId("stacked-card")).not.toBeInTheDocument();
  });

  it("puts a tap on a point of the plot and leaves it there until a press elsewhere", () => {
    chart(100);
    const box = slider();
    box.getBoundingClientRect = () => ({ left: 0, right: 200, top: 0, bottom: 100, width: 200, height: 100, x: 0, y: 0, toJSON: () => ({}) });
    fireEvent.pointerDown(box, { pointerType: "touch", clientX: 100, clientY: 20 });
    fireEvent.pointerUp(box, { pointerType: "touch", clientX: 100, clientY: 20 });
    expect(screen.getByTestId("stacked-card")).toBeInTheDocument();
    expect(Number(box.getAttribute("aria-valuenow"))).toBeGreaterThan(45);
    expect(Number(box.getAttribute("aria-valuenow"))).toBeLessThan(55);
    fireEvent.pointerDown(document.body);
    expect(screen.queryByTestId("stacked-card")).not.toBeInTheDocument();
  });
});
