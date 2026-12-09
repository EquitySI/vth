import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Alphas } from "../src/pages/Alphas";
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
  it("Alphas", async () => {
    renderIn("en", <Alphas />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Alphas");
    expect(body()).toContain("Every alpha with its latest backtest.");
    expect(screen.getByRole("link", { name: /New alpha/ })).toBeTruthy();
    expect(await screen.findByText("ema_cross")).toBeTruthy();
    expect(body()).toContain("1 of 1 alphas · 1 with runs");
    expect(screen.getByRole("tab", { name: /Library/ })).toBeTruthy();
    expect(screen.getByRole("tab", { name: /Pool/ })).toBeTruthy();
    expect(screen.getByLabelText("Search")).toBeTruthy();
  });
});

describe("Vietnamese", () => {
  it("Alphas switches the chrome and keeps quant terms", async () => {
    renderIn("vi", <Alphas />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Alphas");
    expect(body()).toContain("Mọi alpha cùng backtest mới nhất của nó.");
    expect(screen.getByRole("link", { name: /Alpha mới/ })).toBeTruthy();
    expect(await screen.findByText("ema_cross")).toBeTruthy();
    expect(body()).toContain("1 / 1 alphas · 1 có runs");
    expect(screen.getByLabelText("Tìm kiếm")).toBeTruthy();
    expect(screen.getByText("Chạy gần nhất trên")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Có runs" })).toBeTruthy();
    for (const term of ["Sharpe", "Sortino", "CAGR", "Calmar", "Turnover", "Max DD", "Return", "Trades"]) {
      expect(screen.getAllByText(term).length, term).toBeGreaterThan(0);
    }
    expect(body()).not.toContain("Every alpha");
  });
});
