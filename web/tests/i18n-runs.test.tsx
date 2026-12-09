import { fireEvent, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { JobProgress } from "../src/components/JobProgress";
import { MetricsGrid } from "../src/components/MetricsGrid";
import { RiskPanel } from "../src/components/RiskPanel";
import { Optimize } from "../src/pages/Optimize";
import { Runs } from "../src/pages/Runs";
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
  it("Runs", async () => {
    renderIn("en", <Runs />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Runs");
    expect(screen.getByRole("button", { name: /Compare \(0\)/ })).toBeTruthy();
    expect(await screen.findByText("succeeded", { selector: ".badge" })).toBeTruthy();
    expect(body()).toContain("Page 1 of 1");
    expect(body()).toContain("1 runs");
    expect(screen.getByRole("option", { name: "Every alpha" })).toBeTruthy();
  });

  it("Optimize", () => {
    renderIn("en", <Optimize />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Optimize");
    expect(body()).toContain("Add a range to a parameter.");
    expect(screen.getByRole("button", { name: /Run optimization/ })).toBeTruthy();
    expect(body()).toContain("in-sample only");
  });

  it("MetricsGrid and RiskPanel", () => {
    const m = renderIn("en", <MetricsGrid metrics={{ sharpe_ratio: 1.5, total_return: 0.1 }} />);
    expect(screen.getByText("Sharpe")).toBeTruthy();
    expect(screen.getByText("Profit factor")).toBeTruthy();
    expect(screen.getAllByText("n/a").length).toBeGreaterThan(0);
    m.unmount();

    renderIn("en", <RiskPanel value={{}} onChange={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /Risk controls/ }));
    expect(screen.getByLabelText("Stop loss %")).toBeTruthy();
    expect(screen.getByLabelText("Max gross leverage")).toBeTruthy();
    expect(screen.getAllByPlaceholderText("off").length).toBeGreaterThan(0);
    expect(screen.getAllByRole("option", { name: "default" }).length).toBe(2);
  });

  it("JobProgress shows the job state", () => {
    renderIn("en", <JobProgress view={{ state: "running", percent: 40, phase: "fetch", label: "", info: {}, log: [], result: null, error: null }} onCancel={() => {}} />);
    expect(body()).toContain("running · fetch");
    expect(screen.getByRole("button", { name: /Stop/ })).toBeTruthy();
  });
});

describe("Vietnamese", () => {
  it("Runs", async () => {
    renderIn("vi", <Runs />);
    expect(body()).toContain("Mọi backtest cùng metrics của nó.");
    expect(screen.getByRole("button", { name: /So sánh \(0\)/ })).toBeTruthy();
    expect(screen.getByRole("option", { name: "Mọi alpha" })).toBeTruthy();
    expect(await screen.findByText("thành công", { selector: ".badge" })).toBeTruthy();
    expect(body()).toContain("Trang 1 / 1");
    expect(body()).toContain("1 runs");
    for (const term of ["Sharpe", "Max DD", "Trades", "Return"]) expect(screen.getAllByText(term).length, term).toBeGreaterThan(0);
    expect(screen.getByText("Trạng thái")).toBeTruthy();
  });

  it("Optimize", () => {
    renderIn("vi", <Optimize />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Optimize");
    expect(screen.getByRole("button", { name: /Chạy optimization/ })).toBeTruthy();
    expect(body()).toContain("Hãy thêm một khoảng giá trị cho một tham số.");
    expect(body()).toContain("Ràng buộc");
    expect(body()).toContain("chỉ in-sample");
    expect(body()).toContain("Min trades");
    expect(body()).toContain("Chọn một grid và chạy nó.");
    expect(body()).not.toContain("Run optimization");
  });

  it("MetricsGrid keeps every metric label in English and translates the empty value", () => {
    renderIn("vi", <MetricsGrid metrics={{ sharpe_ratio: 1.5 }} />);
    for (const label of ["Total return", "CAGR", "Volatility", "Sharpe", "Sortino", "Max drawdown", "Calmar", "VaR 95", "Win rate", "Profit factor", "Turnover", "Gross exposure", "Net exposure"]) {
      expect(screen.getByText(label), label).toBeTruthy();
    }
    expect(screen.getAllByText("chưa có").length).toBeGreaterThan(0);
    expect(screen.queryByText("n/a")).toBeNull();
    expect(body()).not.toMatch(/metric\.\w+/);
  });

  it("RiskPanel translates its prose and keeps its terms", () => {
    renderIn("vi", <RiskPanel value={{}} onChange={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /Risk controls/ }));
    expect(screen.getByLabelText("Stop-loss %")).toBeTruthy();
    expect(screen.getByLabelText("Take-profit %")).toBeTruthy();
    expect(screen.getByLabelText("Trailing stop %")).toBeTruthy();
    expect(screen.getByLabelText("Max gross leverage")).toBeTruthy();
    expect(screen.getByLabelText("Giới hạn lỗ trong ngày %")).toBeTruthy();
    expect(screen.getByText(/Chế độ position/)).toBeTruthy();
    expect(screen.getAllByPlaceholderText("tắt").length).toBeGreaterThan(0);
    expect(screen.getAllByRole("option", { name: "mặc định" }).length).toBe(2);
    expect(screen.getByRole("option", { name: "LONG_SHORT_BALANCED" })).toBeTruthy();
    expect(body()).not.toMatch(/risk\.\w+\.(label|hint)/);
  });

  it("JobProgress shows the job state in Vietnamese", () => {
    renderIn("vi", <JobProgress view={{ state: "running", percent: 40, phase: "fetch", label: "", info: {}, log: [], result: null, error: null }} onCancel={() => {}} />);
    expect(body()).toContain("đang chạy · fetch");
    expect(screen.getByRole("button", { name: /Dừng/ })).toBeTruthy();
  });
});
