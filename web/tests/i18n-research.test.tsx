import { describe, expect, it } from "vitest";
import { en } from "../src/locales/en";
import { vi as viMessages } from "../src/locales/vi";

// The dictionary cases. The page cases are in i18n-alphas, i18n-runs, i18n-datasets and i18n-profiles.

const RESEARCH_PREFIXES = ["shared.", "state.", "jobProgress.", "metric.", "risk.", "paramForm.", "heatmap.", "alphas.", "library.", "pool.", "dossier.", "runs.", "runDetail.", "datasets.", "profiles.", "optimize.", "newAlpha.", "studio.", "download.", "datasetView.", "ohlcv."];
const researchKeys = () => Object.keys(en).filter((k) => RESEARCH_PREFIXES.some((p) => k.startsWith(p)));

describe("research and data dictionaries", () => {
  it("cover a real set of keys", () => {
    expect(researchKeys().length).toBeGreaterThan(400);
  });

  it("en and vi have the same keys and no empty value", () => {
    expect(Object.keys(viMessages).sort()).toEqual(Object.keys(en).sort());
    for (const key of researchKeys() as (keyof typeof en)[]) {
      expect(en[key].trim(), `en ${key}`).not.toBe("");
      expect(viMessages[key].trim(), `vi ${key}`).not.toBe("");
    }
  });

  it("vi keeps the {placeholders}, `code` spans and **bold** spans of en", () => {
    const names = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    for (const key of researchKeys() as (keyof typeof en)[]) {
      expect(names(viMessages[key]), key).toEqual(names(en[key]));
      expect(viMessages[key].split("`").length, key).toBe(en[key].split("`").length);
      expect(viMessages[key].split("**").length, key).toBe(en[key].split("**").length);
    }
  });

  it("translates the chrome but keeps quant terms in English", () => {
    for (const key of ["alphas.sub", "runs.sub", "optimize.addRange", "ohlcv.intro", "newAlpha.pickIntro", "download.keepLiveAbout"] as const) {
      expect(viMessages[key], key).not.toBe(en[key]);
    }
    const KEEP: [keyof typeof en, string][] = [
      ["alphas.sub", "alpha"],
      ["alphas.sub", "backtest"],
      ["runs.sub", "backtest"],
      ["runs.sub", "equity"],
      ["library.aboutSharpe", "volatility"],
      ["library.aboutSortino", "Sharpe"],
      ["library.aboutCalmar", "max drawdown"],
      ["optimize.introTraining", "training"],
      ["optimize.run", "optimization"],
      ["optimize.inSampleOnly", "in-sample"],
      ["dossier.inSample", "out-of-sample"],
      ["ohlcv.intro", "market"],
      ["newAlpha.transformIntro", "resample"],
      ["download.keepLiveAbout", "realtime feed"],
      ["risk.stop_loss_pct.label", "Stop-loss"],
      ["risk.take_profit_pct.label", "Take-profit"],
      ["risk.max_gross_leverage.label", "leverage"],
      ["risk.stop_execution.hint", "INTRABAR"],
      ["metric.sharpe_ratio", "Sharpe"],
      ["metric.profit_factor", "Profit factor"],
      ["metric.win_rate", "Win rate"],
      ["metric.max_drawdown", "Max drawdown"],
      ["metric.turnover", "Turnover"],
      ["shared.sharpe", "Sharpe"],
      ["shared.maxDd", "Max DD"],
    ];
    for (const [key, term] of KEEP) expect(viMessages[key], `${key} keeps ${term}`).toContain(term);
  });

  it("never translates a quant term into Vietnamese", () => {
    const TRANSLATED = [
      "tỷ lệ sharpe", "tỉ số sharpe", "hệ số sharpe", "rút vốn tối đa", "sụt giảm tối đa", "lệnh thị trường", "lệnh giới hạn",
      "kiểm thử ngược", "kiểm tra ngược", "độ biến động", "trượt giá", "hoa hồng", "thanh nến", "tỷ lệ thắng", "khớp lệnh",
      "cắt lỗ", "chốt lời", "đòn bẩy", "vị thế", "lưới tham số", "bản đồ nhiệt", "trong mẫu", "ngoài mẫu", "hệ số lợi nhuận",
    ];
    for (const key of researchKeys() as (keyof typeof en)[]) {
      for (const bad of TRANSLATED) expect(viMessages[key].toLowerCase(), key).not.toContain(bad);
    }
  });
});
