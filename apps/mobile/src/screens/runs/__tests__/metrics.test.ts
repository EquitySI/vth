import { FIVE_HINTS, FIVE_LABELS, NO_ROUND_TRIPS, NO_TRADES, TOO_SHORT, costText, fiveMetrics } from "../metrics";

// The two examples of Spec 16 section 17.5.
const metrics = {
  total_return: 0.1834,
  sharpe_ratio: 1.42,
  max_drawdown: -0.0912,
  fee_rate: 0.0042,
  turnover: 12.3,
  win_rate: 0.54,
  round_trips: 132,
};
const idle = { total_return: 0, sharpe_ratio: null, max_drawdown: 0, fee_rate: 0, turnover: 0, win_rate: null, round_trips: 0 };

const plain = (value: string | readonly string[]) => [value].flat().join(" / ").replaceAll(" ", " ");

describe("fiveMetrics", () => {
  it("keeps one order and one wording", () => {
    expect(FIVE_LABELS).toEqual(["Return", "Sharpe", "MDD", "Fee rate / Turnover", "Win rate"]);
    expect(fiveMetrics(metrics).map((item) => item.label)).toEqual([...FIVE_LABELS]);
    expect(fiveMetrics(null).map((item) => item.label)).toEqual([...FIVE_LABELS]);
    expect(fiveMetrics(metrics).map((item) => item.hint)).toEqual([...FIVE_HINTS]);
  });

  it("writes each figure as the spec shows it", () => {
    expect(fiveMetrics(metrics).map((item) => plain(item.value))).toEqual(["+18.3 %", "1.42", "-9.1 %", "0.42 % / 12.3x", "54 % of 132"]);
    expect(fiveMetrics(metrics).every((item) => item.reason === undefined)).toBe(true);
  });

  it("shows a dash for what could not be computed, never zero, with the reason", () => {
    const items = fiveMetrics(idle);
    expect(items.map((item) => plain(item.value))).toEqual(["0.0 %", "-", "0.0 %", "0.00 % / 0.0x", "-"]);
    expect(items.map((item) => item.reason)).toEqual([undefined, TOO_SHORT, undefined, undefined, NO_ROUND_TRIPS]);
    expect(fiveMetrics({ ...idle, trades: 0 }).map((item) => item.reason)).toEqual([undefined, NO_TRADES, undefined, undefined, NO_TRADES]);
    expect(fiveMetrics(null).every((item) => item.reason === undefined)).toBe(true);
    expect(costText(undefined)).toEqual(["-", "-"]);
    expect(costText({ turnover: 2013.82 })).toEqual(["-", "2,014x"]);
  });
});
