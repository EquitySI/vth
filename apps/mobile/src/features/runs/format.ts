// Format utilities (Spec 30 Section 6.9)

export function formatPercent(
  value: number | null | undefined,
  withSign = false
): string {
  if (value === null || value === undefined || isNaN(Number(value))) return "-";
  const num = Number(value);
  const pct = num * 100;
  const fixed = Math.abs(pct) < 0.000001 ? "0.00" : pct.toFixed(2);
  const formatted = fixed + "%";
  if (withSign && pct > 0) return "+" + formatted;
  return formatted;
}

export function formatRatio(value: number | null | undefined): string {
  if (value === null || value === undefined || isNaN(Number(value))) return "-";
  return Number(value).toFixed(2);
}

export function formatCount(value: number | null | undefined): string {
  if (value === null || value === undefined || isNaN(Number(value))) return "-";
  return Math.round(Number(value)).toLocaleString("en-US");
}

export function formatMoney(value: number | null | undefined): string {
  if (value === null || value === undefined || isNaN(Number(value))) return "-";
  return Number(value).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

export function formatTime(isoString: string | null | undefined): string {
  if (!isoString) return "-";
  try {
    const d = new Date(isoString);
    if (isNaN(d.getTime())) return "-";
    const pad = (n: number) => String(n).padStart(2, "0");
    const year = d.getFullYear();
    const month = pad(d.getMonth() + 1);
    const day = pad(d.getDate());
    const hours = pad(d.getHours());
    const minutes = pad(d.getMinutes());
    return `${year}-${month}-${day} ${hours}:${minutes}`;
  } catch {
    return "-";
  }
}

const SIGNED_PERCENT_KEYS = new Set(["total_return", "cagr"]);

const PERCENT_KEYS = new Set([
  "total_return",
  "cagr",
  "max_drawdown",
  "annual_volatility",
  "win_rate",
  "avg_gross_exposure",
  "avg_net_exposure",
  "drawdown",
  "fee_rate",
]);

const RATIO_KEYS = new Set([
  "sharpe_ratio",
  "sortino_ratio",
  "calmar_ratio",
  "profit_factor",
  "avg_win_loss_ratio",
  "rank_correlation",
  "best_train",
  "best_test",
]);

const COUNT_KEYS = new Set([
  "trades",
  "round_trips",
  "bars",
  "combinations",
]);

const MONEY_KEYS = new Set([
  "equity",
  "cash",
  "market_value",
  "fees_paid",
  "value",
  "fee",
  "pnl",
]);

const TIME_KEYS = new Set([
  "datetime",
  "created",
  "modified",
  "started_at",
  "split_time",
  "start",
  "end",
  "last_bar",
]);

export function formatMetric(key: string, value: unknown): string {
  if (value === null || value === undefined || value === "") return "-";

  if (SIGNED_PERCENT_KEYS.has(key)) {
    return formatPercent(Number(value), true);
  }
  if (PERCENT_KEYS.has(key)) {
    return formatPercent(Number(value), false);
  }
  if (RATIO_KEYS.has(key)) {
    return formatRatio(Number(value));
  }
  if (COUNT_KEYS.has(key)) {
    return formatCount(Number(value));
  }
  if (MONEY_KEYS.has(key)) {
    return formatMoney(Number(value));
  }
  if (TIME_KEYS.has(key)) {
    return formatTime(String(value));
  }

  if (typeof value === "number") {
    return String(value);
  }
  if (typeof value === "boolean") {
    return value ? "true" : "false";
  }
  return String(value);
}
