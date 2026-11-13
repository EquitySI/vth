import { describe, it, expect } from "vitest";
import {
  buildBacktestArgs,
  buildOptimizeArgs,
  buildCheckArgs,
  buildDataFetchArgs,
  validateIdentifier,
  validateDatasetName,
  validateSymbol,
  validateInterval,
  ValidationError,
} from "../src/lib/args";

describe("Argument Builders and Security Validation (Spec 16 §5.1)", () => {
  it("validates identifiers against path traversal and malicious characters", () => {
    expect(validateIdentifier("sample_momentum", "alpha")).toBe("sample_momentum");
    expect(validateIdentifier("binance_spot", "profile")).toBe("binance_spot");

    // Invalid identifiers
    expect(() => validateIdentifier("../bad_path", "alpha")).toThrow(ValidationError);
    expect(() => validateIdentifier("alpha; rm -rf /", "alpha")).toThrow(ValidationError);
    expect(() => validateIdentifier("alpha with spaces", "alpha")).toThrow(ValidationError);
  });

  it("validates dataset names strictly", () => {
    expect(validateDatasetName("crypto_hourly")).toBe("crypto_hourly");
    expect(() => validateDatasetName("../data/crypto")).toThrow(ValidationError);
    expect(() => validateDatasetName("INVALID-CAPS")).toThrow(ValidationError);
  });

  it("validates trading symbols", () => {
    expect(validateSymbol("BTCUSDT")).toBe("BTCUSDT");
    expect(validateSymbol("ethusdt")).toBe("ETHUSDT");
    expect(() => validateSymbol("")).toThrow(ValidationError);
    expect(() => validateSymbol("INVALID_SYMBOL_THAT_IS_WAY_TOO_LONG_FOR_CONTRACTS")).toThrow(ValidationError);
  });

  it("validates intervals from allowed list", () => {
    expect(validateInterval("1h")).toBe("1h");
    expect(validateInterval("1d")).toBe("1d");
    expect(() => validateInterval("2m")).toThrow(ValidationError);
    expect(() => validateInterval("10h")).toThrow(ValidationError);
  });

  it("builds correct backtest arguments", () => {
    const args = buildBacktestArgs({
      alpha: "sample_momentum",
      profile: "binance_spot",
      data: "data/sample.parquet",
      cash: 5000000,
      fillAt: "next_open",
      slippageBps: 10,
      params: { lookback: 25 },
      compare: true,
      benchmark: "buy_hold:BTCUSDT",
    });

    expect(args).toEqual([
      "backtest",
      "-a", "sample_momentum",
      "-p", "binance_spot",
      "-d", "data/sample.parquet",
      "--cash", "5000000",
      "--fill-at", "next_open",
      "--slippage-bps", "10",
      "--set", "lookback=25",
      "--compare",
      "--benchmark", "buy_hold:BTCUSDT",
    ]);
  });

  it("rejects path traversal in data path", () => {
    expect(() =>
      buildBacktestArgs({
        alpha: "sample_momentum",
        data: "../../etc/passwd",
      })
    ).toThrow(ValidationError);
  });

  it("builds correct optimize arguments with grid and constraints", () => {
    const args = buildOptimizeArgs({
      alpha: "trend_atr",
      profile: "binance_spot",
      grid: { fast_span: "8,12,16", slow_span: "20,26,32" },
      constraint: "fast_span < slow_span",
      objective: "sharpe_ratio",
      minTrades: 15,
      splitFrac: 0.3,
    });

    expect(args).toContain("-a");
    expect(args).toContain("trend_atr");
    expect(args).toContain("-g");
    expect(args).toContain("fast_span=8,12,16");
    expect(args).toContain("--constraint");
    expect(args).toContain("fast_span < slow_span");
    expect(args).toContain("--test-frac");
    expect(args).toContain("0.3");
  });

  it("builds correct data fetch arguments", () => {
    const args = buildDataFetchArgs({
      name: "binance_btc",
      symbols: ["btcusdt", "ethusdt"],
      interval: "1h",
      from: "2025-01-01T00:00:00Z",
      to: "2025-06-30T00:00:00Z",
    });

    expect(args).toEqual([
      "data",
      "fetch",
      "binance",
      "--name", "binance_btc",
      "--symbols", "BTCUSDT,ETHUSDT",
      "--interval", "1h",
      "--start", "2025-01-01T00:00:00.000Z",
      "--end", "2025-06-30T00:00:00.000Z",
    ]);
  });
});
