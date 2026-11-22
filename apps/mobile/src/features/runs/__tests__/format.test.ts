import {
  formatCount,
  formatMetric,
  formatMoney,
  formatPercent,
  formatRatio,
  formatTime,
} from "../format";

describe("Formatting Utilities (Spec 30 Section 6.9)", () => {
  describe("formatPercent", () => {
    it("formats percent with 2 decimals and % sign", () => {
      expect(formatPercent(0.1234)).toBe("12.34%");
      expect(formatPercent(-0.331813)).toBe("-33.18%");
      expect(formatPercent(0)).toBe("0.00%");
    });

    it("formats with sign for total_return and cagr", () => {
      expect(formatPercent(0.1234, true)).toBe("+12.34%");
      expect(formatPercent(-0.0567, true)).toBe("-5.67%");
      expect(formatPercent(0, true)).toBe("0.00%");
    });

    it("handles null, undefined and NaN", () => {
      expect(formatPercent(null)).toBe("-");
      expect(formatPercent(undefined)).toBe("-");
      expect(formatPercent(NaN)).toBe("-");
    });
  });

  describe("formatRatio", () => {
    it("formats ratio with 2 decimals", () => {
      expect(formatRatio(-2.7496)).toBe("-2.75");
      expect(formatRatio(1.5)).toBe("1.50");
      expect(formatRatio(0)).toBe("0.00");
    });

    it("handles null, undefined and NaN", () => {
      expect(formatRatio(null)).toBe("-");
      expect(formatRatio(undefined)).toBe("-");
      expect(formatRatio(NaN)).toBe("-");
    });
  });

  describe("formatCount", () => {
    it("formats count as integer with thousands separators", () => {
      expect(formatCount(2094)).toBe("2,094");
      expect(formatCount(1500000)).toBe("1,500,000");
      expect(formatCount(0)).toBe("0");
    });

    it("handles null, undefined and NaN", () => {
      expect(formatCount(null)).toBe("-");
      expect(formatCount(undefined)).toBe("-");
      expect(formatCount(NaN)).toBe("-");
    });
  });

  describe("formatMoney", () => {
    it("formats money with 2 decimals and thousands separators", () => {
      expect(formatMoney(10000)).toBe("10,000.00");
      expect(formatMoney(6830.6849)).toBe("6,830.68");
      expect(formatMoney(13.5)).toBe("13.50");
      expect(formatMoney(0)).toBe("0.00");
    });

    it("handles null, undefined and NaN", () => {
      expect(formatMoney(null)).toBe("-");
      expect(formatMoney(undefined)).toBe("-");
      expect(formatMoney(NaN)).toBe("-");
    });
  });

  describe("formatTime", () => {
    it("accepts UTC Z and offset ISO strings", () => {
      const t1 = formatTime("2026-11-22T04:59:14Z");
      expect(t1).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/);

      const t2 = formatTime("2026-11-22T04:59:09.381886+00:00");
      expect(t2).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/);
    });

    it("handles null, undefined and invalid strings", () => {
      expect(formatTime(null)).toBe("-");
      expect(formatTime(undefined)).toBe("-");
      expect(formatTime("invalid-date")).toBe("-");
    });
  });

  describe("formatMetric router", () => {
    it("routes percent keys with sign", () => {
      expect(formatMetric("total_return", 0.25)).toBe("+25.00%");
      expect(formatMetric("cagr", -0.1)).toBe("-10.00%");
    });

    it("routes percent keys without sign", () => {
      expect(formatMetric("max_drawdown", -0.1876)).toBe("-18.76%");
      expect(formatMetric("annual_volatility", 0.7091)).toBe("70.91%");
      expect(formatMetric("win_rate", 0.6185)).toBe("61.85%");
    });

    it("routes ratio keys", () => {
      expect(formatMetric("sharpe_ratio", -2.7496)).toBe("-2.75");
      expect(formatMetric("sortino_ratio", -3.3538)).toBe("-3.35");
      expect(formatMetric("profit_factor", 0.8961)).toBe("0.90");
    });

    it("routes count keys", () => {
      expect(formatMetric("trades", 2094)).toBe("2,094");
      expect(formatMetric("combinations", 1500)).toBe("1,500");
    });

    it("routes money keys", () => {
      expect(formatMetric("equity", 10000)).toBe("10,000.00");
      expect(formatMetric("cash", 13.5123)).toBe("13.51");
      expect(formatMetric("fees_paid", 3.335)).toBe("3.34");
    });

    it("routes time keys", () => {
      expect(formatMetric("datetime", "2024-01-01T01:00:00Z")).toMatch(
        /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/
      );
    });

    it("returns - for null/undefined/empty", () => {
      expect(formatMetric("sharpe_ratio", null)).toBe("-");
      expect(formatMetric("trades", undefined)).toBe("-");
      expect(formatMetric("cagr", "")).toBe("-");
    });
  });
});
