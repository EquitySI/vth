import { useI18n } from "../lib/i18n";

export interface Cell {
  x: string | number;
  y: string | number;
  value: number | null;
  test: number | null;
}

/** Objective over two swept parameters; the colour is the training value, the tooltip also
 *  shows the test value. Scaled between the 5th and 95th percentile so one outlier does not
 *  wash out the rest. */
export function Heatmap({ cells, xLabel, yLabel }: { cells: Cell[]; xLabel: string; yLabel: string }) {
  const { t } = useI18n();
  const xs = [...new Set(cells.map((c) => c.x))].sort((a, b) => Number(a) - Number(b));
  const ys = [...new Set(cells.map((c) => c.y))].sort((a, b) => Number(a) - Number(b));
  const values = cells.map((c) => c.value).filter((v): v is number => v != null).sort((a, b) => a - b);
  if (!xs.length || !ys.length || !values.length) return null;
  const lo = values[Math.floor(values.length * 0.05)]!;
  const hi = values[Math.min(values.length - 1, Math.floor(values.length * 0.95))]!;
  const size = Math.max(18, Math.min(44, Math.floor(520 / xs.length)));
  const colour = (v: number | null) => {
    if (v == null) return "var(--panel-2)";
    const t = hi === lo ? 0.5 : Math.max(0, Math.min(1, (v - lo) / (hi - lo)));
    return `hsl(${Math.round(t * 130)} 60% 38%)`; // red to green
  };
  const at = (x: string | number, y: string | number) => cells.find((c) => c.x === x && c.y === y);
  const left = 54;
  const top = 24;
  return (
    <svg width={left + xs.length * size + 8} height={top + ys.length * size + 40} role="img" aria-label={t("heatmap.aria")}>
      {ys.map((y, j) => (
        <g key={String(y)}>
          <text x={left - 6} y={top + j * size + size / 2 + 4} textAnchor="end" fontSize="11" fill="var(--muted)">{String(y)}</text>
          {xs.map((x, i) => {
            const cell = at(x, y);
            return (
              <rect key={String(x)} x={left + i * size} y={top + j * size} width={size - 2} height={size - 2} rx={3} fill={colour(cell?.value ?? null)}>
                <title>{`${xLabel}=${x}, ${yLabel}=${y}\n${t("heatmap.train")} ${cell?.value?.toFixed(3) ?? t("shared.na")}\n${t("heatmap.test")} ${cell?.test?.toFixed(3) ?? t("shared.na")}`}</title>
              </rect>
            );
          })}
        </g>
      ))}
      {xs.map((x, i) => (
        <text key={String(x)} x={left + i * size + size / 2} y={top + ys.length * size + 14} textAnchor="middle" fontSize="11" fill="var(--muted)">{String(x)}</text>
      ))}
      <text x={left + (xs.length * size) / 2} y={top + ys.length * size + 32} textAnchor="middle" fontSize="11" fill="var(--muted)">{xLabel}</text>
      <text x={8} y={12} fontSize="11" fill="var(--muted)">{yLabel}</text>
    </svg>
  );
}
