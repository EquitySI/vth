const PCT = new Set([
  "total_return",
  "cagr",
  "annual_volatility",
  "max_drawdown",
  "win_rate",
  "var_95",
  "avg_gross_exposure",
  "avg_net_exposure",
  "fee_rate",
]);

const LABEL: Record<string, string> = {
  total_return: "Total return",
  cagr: "CAGR",
  annual_volatility: "Volatility",
  sharpe_ratio: "Sharpe",
  sortino_ratio: "Sortino",
  max_drawdown: "Max drawdown",
  max_drawdown_days: "Max DD days",
  calmar_ratio: "Calmar",
  var_95: "VaR 95",
  trades: "Trades",
  round_trips: "Round trips",
  win_rate: "Win rate",
  profit_factor: "Profit factor",
  avg_win_loss_ratio: "Win/loss",
  turnover: "Turnover",
  avg_gross_exposure: "Gross exposure",
  avg_net_exposure: "Net exposure",
  fees_paid: "Fees paid",
  fee_rate: "Fee rate",
};

function format(key: string, value: number | null | undefined): string {
  if (value == null) return "n/a";
  if (PCT.has(key)) return `${(value * 100).toFixed(2)}%`;
  return Math.abs(value) >= 1000 ? value.toFixed(0) : value.toFixed(3).replace(/\.?0+$/, "");
}

export function MetricsGrid({ metrics }: { metrics: Record<string, unknown> | null | undefined }) {
  if (!metrics) return null;
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
      {Object.entries(LABEL).map(([key, label]) => {
        const value = metrics[key] as number | null | undefined;
        const tone =
          key === "total_return" || key === "sharpe_ratio"
            ? value == null
              ? ""
              : value >= 0
                ? "text-good"
                : "text-bad"
            : "";
        return (
          <div key={key} className="card px-3 py-2">
            <div className="text-xs text-muted">{label}</div>
            <div className={`text-lg font-semibold ${tone}`}>{format(key, value)}</div>
          </div>
        );
      })}
    </div>
  );
}
