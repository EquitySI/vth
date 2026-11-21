export const DASH = "–";

export const num = (v: number | null | undefined, dp = 2): string =>
  v == null || !Number.isFinite(v) ? DASH : v.toLocaleString("en-US", { minimumFractionDigits: dp, maximumFractionDigits: dp });

/** A fraction as a signed percent: 0.1234 -> +12.3%. */
export const pct = (v: number | null | undefined, dp = 1, signed = true): string =>
  v == null || !Number.isFinite(v) ? DASH : `${signed && v > 0 ? "+" : ""}${(v * 100).toFixed(dp)}%`;

export const tone = (v: number | null | undefined): "up" | "down" | "flat" => (v == null || !Number.isFinite(v) || v === 0 ? "flat" : v > 0 ? "up" : "down");

export const ago = (iso: string | null | undefined, now = Date.now()): string => {
  if (!iso) return DASH;
  const s = Math.max(0, (now - Date.parse(iso)) / 1000);
  if (s < 90) return `${Math.floor(s)}s ago`;
  if (s < 5400) return `${Math.round(s / 60)}m ago`;
  if (s < 129600) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
};

export const day = (iso: string | null | undefined): string => (iso ? iso.slice(0, 10) : DASH);

/** Metric keys of a run and how each is shown. */
export const METRIC_LABEL: Record<string, string> = {
  total_return: "Return", cagr: "CAGR", sharpe_ratio: "Sharpe", sortino_ratio: "Sortino", max_drawdown: "Max DD",
  calmar_ratio: "Calmar", turnover: "Turnover", trades: "Trades", win_rate: "Win rate", annual_volatility: "Volatility", profit_factor: "Profit factor",
};
const PCT = new Set(["total_return", "cagr", "max_drawdown", "win_rate", "annual_volatility"]);
export const metric = (key: string, v: number | null | undefined): string =>
  key === "trades" ? (v == null ? DASH : Math.round(v).toLocaleString("en-US")) : PCT.has(key) ? pct(v, 1, key !== "max_drawdown") : num(v, 2);
export const metricTone = (key: string, v: number | null | undefined): string => {
  if (v == null || !Number.isFinite(v)) return "flat";
  if (["total_return", "cagr", "sharpe_ratio", "sortino_ratio", "calmar_ratio"].includes(key)) return tone(v);
  if (key === "max_drawdown") return v < -0.3 ? "down" : "flat";
  return "flat";
};

/** A fixed palette for members of a pool, readable on both themes. */
export const PALETTE = ["#4c8dff", "#f5a524", "#17c964", "#f31260", "#9353d3", "#06b6d4", "#e879f9", "#84cc16", "#fb7185", "#14b8a6", "#f97316", "#a3a3a3"];
export const colorOf = (i: number): string => PALETTE[i % PALETTE.length]!;
