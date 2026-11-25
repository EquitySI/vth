import { useI18n, type MessageKey } from "../lib/i18n";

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

const LABEL: Record<string, MessageKey> = {
  total_return: "metric.total_return",
  cagr: "metric.cagr",
  annual_volatility: "metric.annual_volatility",
  sharpe_ratio: "metric.sharpe_ratio",
  sortino_ratio: "metric.sortino_ratio",
  max_drawdown: "metric.max_drawdown",
  max_drawdown_days: "metric.max_drawdown_days",
  calmar_ratio: "metric.calmar_ratio",
  var_95: "metric.var_95",
  trades: "metric.trades",
  round_trips: "metric.round_trips",
  win_rate: "metric.win_rate",
  profit_factor: "metric.profit_factor",
  avg_win_loss_ratio: "metric.avg_win_loss_ratio",
  turnover: "metric.turnover",
  avg_gross_exposure: "metric.avg_gross_exposure",
  avg_net_exposure: "metric.avg_net_exposure",
  fees_paid: "metric.fees_paid",
  fee_rate: "metric.fee_rate",
};

function format(key: string, value: number | null | undefined, na: string): string {
  if (value == null) return na;
  if (PCT.has(key)) return `${(value * 100).toFixed(2)}%`;
  return Math.abs(value) >= 1000 ? value.toFixed(0) : value.toFixed(3).replace(/\.?0+$/, "");
}

export function MetricsGrid({ metrics }: { metrics: Record<string, unknown> | null | undefined }) {
  const { t } = useI18n();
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
            <div className="text-xs text-muted">{t(label)}</div>
            <div className={`text-lg font-semibold ${tone}`}>{format(key, value, t("shared.na"))}</div>
          </div>
        );
      })}
    </div>
  );
}
