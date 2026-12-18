import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { CandleChart, type PriceBar } from ".";

afterEach(cleanup);

const DAY = 86_400_000;
const bars = (n: number, close = (i: number) => 100 + i): PriceBar[] =>
  Array.from({ length: n }, (_, i) => ({ t: Date.UTC(2026, 0, 1) + i * DAY, open: close(i) - 1, high: close(i) + 2, low: close(i) - 3, close: close(i), volume: 1000 + i }));

function chart(data: PriceBar[], extra: Partial<React.ComponentProps<typeof CandleChart>> = {}) {
  return render(
    <CandleChart
      label="BTC price and volume"
      name="BTC bars"
      bars={data}
      priceFormat={(v) => v.toFixed(2)}
      volumeFormat={(v) => String(v)}
      axisFormat={(v) => v.toFixed(0)}
      xFormat={(t) => new Date(t).toISOString().slice(0, 10)}
      {...extra}
    />,
  );
}

const candles = (container: HTMLElement) => container.querySelectorAll("g[class*=up], g[class*=down]").length;
const slider = () => screen.getByRole("slider", { name: "Values of BTC bars" });

describe("CandleChart", () => {
  it("opens on the latest 120 bars and Fit shows them all", () => {
    const { container } = chart(bars(400));
    expect(candles(container)).toBe(120);
    fireEvent.click(screen.getByRole("button", { name: "Fit" }));
    expect(candles(container)).toBe(400);
    expect(screen.getByRole("button", { name: "All bars" })).toHaveAttribute("aria-pressed", "true");
  });

  it("zooms with the buttons and the keys, never below 5 bars", () => {
    const { container } = chart(bars(400));
    fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
    expect(candles(container)).toBe(96);
    fireEvent.keyDown(slider(), { key: "+" });
    expect(candles(container)).toBe(77);
    fireEvent.keyDown(slider(), { key: "-" });
    expect(candles(container)).toBe(96);
    for (let i = 0; i < 30; i += 1) {
      fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
    }
    expect(candles(container)).toBe(5);
  });

  it("zooms with the wheel", () => {
    const { container } = chart(bars(400));
    const plot = container.querySelector("[role=slider]")?.parentElement as HTMLElement;
    fireEvent.wheel(plot, { deltaY: -100 });
    expect(candles(container)).toBeLessThan(120);
    fireEvent.wheel(plot, { deltaY: 100 });
    fireEvent.wheel(plot, { deltaY: 100 });
    expect(candles(container)).toBeGreaterThan(110);
  });

  it("reads one candle by the arrow keys with a card and the words in the slider", () => {
    const { container } = chart(bars(30));
    fireEvent.keyDown(slider(), { key: "ArrowLeft" });
    expect(slider()).toHaveAttribute("aria-valuenow", "30");
    expect(slider().getAttribute("aria-valuetext")).toMatch(/Close 129\.00; Volume 1029; Change \+0\.78\s%$/);
    fireEvent.keyDown(slider(), { key: "ArrowLeft" });
    expect(slider()).toHaveAttribute("aria-valuenow", "29");
    expect(container.textContent).toContain("Volume");
    fireEvent.keyDown(slider(), { key: "Escape" });
    expect(slider().getAttribute("aria-valuetext")).toMatch(/^No candle picked/);
  });

  it("keeps the read candle in view when the keys go past the edge", () => {
    chart(bars(400));
    fireEvent.keyDown(slider(), { key: "Home" });
    expect(slider()).toHaveAttribute("aria-valuenow", "1");
    fireEvent.keyDown(slider(), { key: "End" });
    expect(slider()).toHaveAttribute("aria-valuenow", "400");
  });

  it("ranges reach back from the last bar, and the pressed one is marked", () => {
    const { container } = chart(bars(400));
    fireEvent.click(screen.getByRole("button", { name: "1M range" }));
    expect(candles(container)).toBe(31);
    expect(screen.getByRole("button", { name: "1M range" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "1W range" }));
    expect(candles(container)).toBe(8);
  });

  it("switches to a line, and to a log scale only where every price is above zero", () => {
    const { container } = chart(bars(40));
    fireEvent.click(screen.getByRole("radio", { name: "Line" }));
    expect(candles(container)).toBe(0);
    expect(container.querySelector("polyline")).not.toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: "Log" }));
    expect(screen.getByRole("radio", { name: "Log" })).toBeChecked();
    cleanup();
    chart(bars(40, (i) => 5 - i / 10));
    expect(screen.getByRole("radio", { name: "Log" })).toBeDisabled();
  });

  it("draws the last price as a line and a label, and at most 1,000 candles", () => {
    const { container } = chart(bars(2500), { defaultWindow: { start: 0, count: 2500 } });
    expect(candles(container)).toBeLessThanOrEqual(1000);
    expect(container.querySelector("line[class*=last]")).not.toBeNull();
    expect(container.textContent).toContain("2599");
  });

  it("says so when there are no bars", () => {
    chart([]);
    expect(screen.getByRole("img", { name: "BTC price and volume" })).toHaveTextContent("No bars to draw");
  });
});
