import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Datasets } from "../src/pages/Datasets";
import { Ohlcv } from "../src/pages/Ohlcv";
import { body, renderIn, useResearchTransport } from "./fixtures/research";

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

useResearchTransport();

describe("English stays the default", () => {
  it("Datasets", async () => {
    renderIn("en", <Datasets />);
    expect(screen.getByRole("link", { name: /Download data/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Sample data" })).toBeTruthy();
    expect(await screen.findByText("btc_1d")).toBeTruthy();
  });

  it("Ohlcv", async () => {
    renderIn("en", <Ohlcv />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("OHLCV store");
    expect(await screen.findByText("BTCUSDT.SPOT")).toBeTruthy();
    expect(body()).toContain("bars in");
    expect(screen.getByRole("tab", { name: "Panel for backtests" })).toBeTruthy();
  });
});

describe("Vietnamese", () => {
  it("Datasets", async () => {
    renderIn("vi", <Datasets />);
    expect(screen.getByRole("link", { name: /Tải dữ liệu/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Dữ liệu mẫu" })).toBeTruthy();
    expect(screen.getByText(/Tải lên/)).toBeTruthy();
    expect(await screen.findByText("btc_1d")).toBeTruthy();
    for (const term of ["Dataset", "Source", "Rows", "Symbols", "Interval"]) expect(screen.getByText(term), term).toBeTruthy();
    expect(screen.getByText("Giai đoạn")).toBeTruthy();
  });

  it("Ohlcv", async () => {
    renderIn("vi", <Ohlcv />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("OHLCV store");
    expect(screen.getByRole("link", { name: "Tải dữ liệu" })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Sync datasets/ })).toBeTruthy();
    expect(await screen.findByText("BTCUSDT.SPOT")).toBeTruthy();
    expect(body()).toContain("Mọi bar đã tải của mọi market");
    expect(body()).toContain("bars trong");
    expect(screen.getByRole("tab", { name: "Panel cho backtest" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Biểu đồ" })).toBeTruthy();
    expect(screen.getByPlaceholderText("Tìm symbol…")).toBeTruthy();
    expect(screen.getByText("Last close")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Thêm bộ lọc/ })).toBeTruthy();
  });
});
