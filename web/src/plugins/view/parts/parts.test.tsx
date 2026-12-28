import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { bucketCandles, ViewCandles } from "./viewcandles";
import { ViewBars } from "./viewbars";
import { decimate, formatAxis, formatSigned, formatValue, summarize } from "../../../design/primitives/viewformat";
import { ViewLines } from "./viewlines";
import { ViewGauge, ViewMetric, ViewProgress } from "./viewmetric";
import { ViewSpark } from "./viewspark";
import { ViewFrame } from "./viewstate";
import { ViewTable } from "./viewtable";

afterEach(cleanup);

describe("formatValue", () => {
  it("writes each format the same way every time", () => {
    expect(formatValue(1234.5)).toBe("1,234.5");
    expect(formatValue(null)).toBe("-");
    expect(formatValue(Number.NaN)).toBe("-");
    expect(formatValue(63.456, { as: "percent", decimals: 1 })).toBe("63.5 %");
    expect(formatValue(1536, { as: "bytes" })).toBe("1.5 KB");
    expect(formatValue(12, { as: "bytes" })).toBe("12 B");
    expect(formatValue(3725, { as: "duration" })).toBe("1h 02m");
    expect(formatValue(0.25, { as: "duration" })).toBe("250 ms");
    expect(formatValue(1234.5, { as: "money", currency: "USD" })).toBe("$1,234.50");
    expect(formatValue(1234.5, { as: "money" })).toBe("1,234.50");
    expect(formatValue(7, { as: "number", unit: "req" })).toBe("7 req");
  });

  it("keeps a huge figure to one short word", () => {
    expect(formatValue(1e15)).toBe("1.00e15");
    expect(formatValue(-1e15, { as: "number", decimals: 1 })).toBe("-1.0e15");
  });

  it("writes the sign of a change", () => {
    expect(formatSigned(1.2)).toBe("+1.2");
    expect(formatSigned(-0.4)).toBe("-0.4");
    expect(formatSigned(0)).toBe("0");
    expect(formatAxis(1500)).toBe("1.5K");
  });
});

describe("decimate", () => {
  it("keeps every point of a short series", () => {
    expect(decimate([1, 2, 3], 10)).toHaveLength(3);
  });

  it("keeps the lowest, the highest, the first and the last of 5000 points", () => {
    const values = Array.from({ length: 5000 }, (_, i) => Math.sin(i / 40) * 10);
    values[1234] = 99;
    values[4321] = -99;
    const kept = decimate(values, 300);
    expect(kept.length).toBeLessThanOrEqual(2 * 300 + 4);
    expect(kept.some((p) => p.index === 1234 && p.value === 99)).toBe(true);
    expect(kept.some((p) => p.index === 4321 && p.value === -99)).toBe(true);
    expect(kept[0]?.index).toBe(0);
    expect(kept[kept.length - 1]?.index).toBe(4999);
    expect(kept.map((p) => p.index)).toEqual([...kept.map((p) => p.index)].sort((a, b) => a - b));
  });

  it("breaks the line where values are missing", () => {
    const values: (number | null)[] = Array.from({ length: 2000 }, (_, i) => i);
    for (let i = 500; i < 900; i += 1) {
      values[i] = null;
    }
    expect(decimate(values, 100).some((p) => p.value === null)).toBe(true);
  });

  it("summarizes a series", () => {
    expect(summarize([3, null, 9, 1])).toEqual({ last: 1, min: 1, max: 9, count: 3 });
    expect(summarize([null])).toEqual({ last: null, min: null, max: null, count: 0 });
  });
});

describe("Metric, Progress and Gauge", () => {
  it("draws a number, its change with a sign and an arrow, and says no value as -", () => {
    const { rerender } = render(<ViewMetric label="Equity" value={1234.5} format={{ as: "money", currency: "USD" }} delta={-12.5} tone="down" note="Since open" />);
    expect(screen.getByText("$1,234.50")).toBeInTheDocument();
    expect(screen.getByText(/-\$12\.50/)).toBeInTheDocument();
    expect(screen.getByText("Since open")).toBeInTheDocument();
    rerender(<ViewMetric label="Equity" value={null} />);
    expect(screen.getByText("-")).toBeInTheDocument();
    expect(screen.getByLabelText("Equity: no value")).toBeInTheDocument();
  });

  it("clamps a progress that is over its maximum and says so", () => {
    render(<ViewProgress label="Quota" value={120} max={100} />);
    const bar = screen.getByRole("progressbar", { name: "Quota" });
    expect(bar).toHaveAttribute("aria-valuenow", "100");
    expect(bar).toHaveAttribute("aria-valuetext", expect.stringContaining("over the maximum"));
    expect(screen.getByText("Over")).toBeInTheDocument();
  });

  it("names the zone of a gauge and says when the value is out of range", () => {
    const zones = [
      { to: 60, tone: "up" as const },
      { to: 85, tone: "warn" as const },
      { to: 100, tone: "down" as const },
    ];
    const { rerender } = render(<ViewGauge label="CPU" value={72} max={100} zones={zones} format={{ as: "percent", decimals: 0 }} />);
    expect(screen.getByRole("meter", { name: "CPU" })).toHaveAttribute("aria-valuetext", expect.stringContaining("Warning zone"));
    rerender(<ViewGauge label="CPU" value={140} max={100} zones={zones} />);
    const meter = screen.getByRole("meter", { name: "CPU" });
    expect(meter).toHaveAttribute("aria-valuenow", "100");
    expect(meter).toHaveAttribute("aria-valuetext", expect.stringContaining("Above the maximum"));
    rerender(<ViewGauge label="CPU" value={null} max={100} />);
    expect(screen.queryByRole("meter")).toBeNull();
    expect(screen.getByRole("img", { name: "CPU: No value" })).toBeInTheDocument();
  });
});

describe("Table", () => {
  const columns = [
    { key: "name", title: "Name" },
    { key: "qty", title: "Qty", align: "end" as const },
    { key: "pnl", title: "PnL", align: "end" as const, tone: "sign" as const },
  ];
  const rows = [
    { name: "b", qty: 2, pnl: -3 },
    { name: "a", qty: 2, pnl: 5 },
    { name: "c", qty: 1, pnl: null },
  ];
  const names = () => within(screen.getByRole("table")).getAllByRole("rowheader").map((cell) => cell.textContent);

  it("sorts on a header press, keeps equal rows in their order, and says which way", () => {
    render(<ViewTable label="Positions" columns={columns} rows={rows} />);
    expect(names()).toEqual(["b", "a", "c"]);
    fireEvent.click(screen.getByRole("button", { name: "Qty" }));
    expect(names()).toEqual(["c", "b", "a"]);
    expect(screen.getByRole("columnheader", { name: "Qty" })).toHaveAttribute("aria-sort", "ascending");
    fireEvent.click(screen.getByRole("button", { name: "Qty" }));
    expect(names()).toEqual(["b", "a", "c"]);
    expect(screen.getByRole("columnheader", { name: "Qty" })).toHaveAttribute("aria-sort", "descending");
    fireEvent.click(screen.getByRole("button", { name: "PnL" }));
    expect(names()).toEqual(["b", "a", "c"]);
    fireEvent.click(screen.getByRole("button", { name: "PnL" }));
    expect(names()).toEqual(["a", "b", "c"]);
  });

  it("writes the sign and an arrow for a sign column, a dash for no value, and a row count", () => {
    render(<ViewTable label="Positions" columns={columns} rows={rows} />);
    expect(screen.getByText("+5")).toBeInTheDocument();
    expect(screen.getByText("-3")).toBeInTheDocument();
    expect(screen.getByText("3 rows")).toBeInTheDocument();
  });

  it("holds 1000 rows and a cell of 2000 characters as text, whole", () => {
    const long = "x".repeat(2000);
    const many = Array.from({ length: 1000 }, (_, i) => ({ name: i === 0 ? long : `row ${i}`, qty: i, pnl: i - 500 }));
    render(<ViewTable label="Many" columns={columns} rows={many} />);
    expect(screen.getByText("1,000 rows")).toBeInTheDocument();
    expect(screen.getByText(long)).toBeInTheDocument();
  });

  it("draws a link-looking cell as text, never as a link", () => {
    const { container } = render(<ViewTable label="Links" columns={[{ key: "u", title: "U" }]} rows={[{ u: "https://x.invalid/a" }, { u: "javascript:alert(1)" }]} />);
    expect(container.querySelector("a, img, [href], [src]")).toBeNull();
    expect(screen.getByText("javascript:alert(1)")).toBeInTheDocument();
  });
});

describe("the charts", () => {
  const times = Array.from({ length: 60 }, (_, i) => Date.UTC(2026, 11, 6, 9, i));
  const series = [
    { name: "CPU", values: times.map((_, i) => 20 + (i % 7)) },
    { name: "Memory", values: times.map((_, i) => 50 + (i % 5)) },
  ];

  it("reads a point by keyboard: arrows, Home, End and Escape", () => {
    render(<ViewLines label="Load" times={times} series={series} format={{ as: "percent", decimals: 0 }} />);
    const slider = screen.getByRole("slider", { name: "Values of Load" });
    slider.focus();
    fireEvent.keyDown(slider, { key: "Home" });
    expect(slider).toHaveAttribute("aria-valuenow", "1");
    fireEvent.keyDown(slider, { key: "ArrowRight" });
    expect(slider).toHaveAttribute("aria-valuenow", "2");
    fireEvent.keyDown(slider, { key: "End" });
    expect(slider).toHaveAttribute("aria-valuenow", "60");
    expect(screen.getAllByText(/CPU/).length).toBeGreaterThan(0);
    fireEvent.keyDown(slider, { key: "Escape" });
    expect(slider).toHaveAttribute("aria-valuetext", expect.stringContaining("No point picked"));
  });

  it("says its name, last, lowest and highest value", () => {
    render(<ViewLines label="Load" times={times} series={[series[0] ?? { name: "", values: [] }]} />);
    expect(screen.getByRole("img", { name: /Load\. 60 points\. CPU: last .*min 20.*max 26/ })).toBeInTheDocument();
  });

  it("hides a series from the key and shows it again", () => {
    render(<ViewLines label="Load" times={times} series={series} />);
    const button = screen.getByRole("button", { name: "CPU" });
    expect(button).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(button);
    expect(button).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("img", { name: /Memory/ })).not.toHaveAccessibleName(/CPU/);
    fireEvent.click(button);
    expect(button).toHaveAttribute("aria-pressed", "true");
  });

  it("draws 16 series of 100 points and 1 series of 5000 points with a legend that names each", () => {
    const many = Array.from({ length: 16 }, (_, k) => ({ name: `S${k}`, values: Array.from({ length: 100 }, (_, i) => k + (i % 9)) }));
    const { container, unmount } = render(<ViewLines label="Many" series={many} />);
    expect(screen.getAllByRole("button", { pressed: true })).toHaveLength(16);
    expect(container.querySelectorAll("path[class*='line']")).toHaveLength(16);
    unmount();
    const big = render(<ViewLines label="Big" series={[{ name: "x", values: Array.from({ length: 5000 }, (_, i) => Math.sin(i / 50)) }]} />);
    const d = big.container.querySelector("path[class*='line']")?.getAttribute("d") ?? "";
    expect(d.split("L").length).toBeLessThan(700);
  });

  it("piles stacked bars, reads a category, and draws 200 bars", () => {
    const categories = Array.from({ length: 200 }, (_, i) => `d${i}`);
    const { container } = render(<ViewBars label="Cost" categories={categories} series={[{ name: "A", values: categories.map((_, i) => i % 5) }, { name: "B", values: categories.map(() => 2) }]} stacked />);
    expect(container.querySelectorAll("span[class*='rect']")).toHaveLength(400);
    const slider = screen.getByRole("slider", { name: "Values of Cost" });
    fireEvent.keyDown(slider, { key: "Home" });
    expect(slider).toHaveAttribute("aria-valuetext", "d0");
    expect(screen.getAllByText("Total").length).toBeGreaterThan(0);
  });

  it("draws horizontal bars with a name for each", () => {
    render(<ViewBars label="By model" horizontal categories={["m1", "m2"]} series={[{ name: "Cost", values: [3, 5] }]} />);
    expect(screen.getByRole("img", { name: /By model\. 2 categories/ })).toBeInTheDocument();
  });

  it("buckets 5000 candles into at most 240 without losing the high and the low", () => {
    const n = 5000;
    const t = Array.from({ length: n }, (_, i) => 1_700_000_000_000 + i * 60_000);
    const open = Array.from({ length: n }, (_, i) => 100 + (i % 10));
    const high = open.map((v) => v + 1);
    const low = open.map((v) => v - 1);
    high[2222] = 500;
    low[3333] = -50;
    const bars = bucketCandles({ times: t, open, high, low, close: open, volume: open });
    expect(bars.length).toBeLessThanOrEqual(240);
    expect(Math.max(...bars.map((b) => b.high ?? 0))).toBe(500);
    expect(Math.min(...bars.map((b) => b.low ?? 0))).toBe(-50);
    expect(bars.reduce((sum, b) => sum + (b.bars ?? 1), 0)).toBe(n);
  });

  it("draws candles with and without the volume pane", () => {
    const t = Array.from({ length: 20 }, (_, i) => 1_700_000_000_000 + i * 60_000);
    const v = t.map((_, i) => 10 + i);
    const base = { label: "Price", times: t, open: v, high: v.map((x) => x + 1), low: v.map((x) => x - 1), close: v.map((x) => x + 0.5) };
    const { rerender } = render(<ViewCandles {...base} volume={v} />);
    expect(screen.getAllByText(/Volume/).length).toBeGreaterThan(0);
    rerender(<ViewCandles {...base} />);
    expect(screen.queryAllByText(/Volume/)).toHaveLength(0);
    const slider = screen.getByRole("slider", { name: "Values of Price" });
    fireEvent.keyDown(slider, { key: "End" });
    expect(slider).toHaveAttribute("aria-valuenow", "20");
  });

  it("reads a sparkline value and breaks it at a gap", () => {
    const { container } = render(<ViewSpark label="CPU" values={[1, 2, null, 4, 5]} />);
    expect(container.querySelector("path")?.getAttribute("d")).toMatch(/M.*M/);
    const slider = screen.getByRole("slider", { name: "Values. CPU" });
    fireEvent.keyDown(slider, { key: "End" });
    expect(slider).toHaveAttribute("aria-valuenow", "5");
  });
});

describe("ViewFrame", () => {
  it("draws loading with its name, empty with the plugin's words, error with the last numbers kept, and stale with its age", () => {
    const { rerender } = render(<ViewFrame name="CPU" status="loading" height={80}>x</ViewFrame>);
    expect(screen.getByRole("status", { name: "Loading CPU" })).toHaveAttribute("aria-busy", "true");
    rerender(<ViewFrame name="CPU" empty message="No samples yet" height={80}>x</ViewFrame>);
    expect(screen.getByText("No data")).toBeInTheDocument();
    expect(screen.getByText("No samples yet")).toBeInTheDocument();
    rerender(<ViewFrame name="CPU" status="error" message="Sensor offline" height={80}>kept numbers</ViewFrame>);
    expect(screen.getByRole("alert")).toHaveTextContent("Sensor offline");
    expect(screen.getByText("kept numbers")).toBeInTheDocument();
    rerender(<ViewFrame name="CPU" status="stale" asOf="14:31:07" age="3 min" height={80}>old numbers</ViewFrame>);
    expect(screen.getByRole("status")).toHaveTextContent("As of 14:31:07");
    expect(screen.getByRole("status")).toHaveTextContent("3 min old");
    expect(screen.getByText("old numbers")).toBeInTheDocument();
  });
});
