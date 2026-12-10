import type { StrategyFit, StrategySeries } from "../../design/contract/strategies";
import { Card, Grid, LineChart, LineSwatch, Stack, Text, useDevice, type ChartSeries } from "../../design/primitives";
import { formatCompact } from "../run-detail/format";
import { formatMoney, formatMonth, formatPercent, plural } from "../shared/format";
import { contributionSeries, drawdownSeries, equitySeries, foldStarts, pointLabels, weightSeries } from "./series";
import { dayText } from "./words";

/** The names of the lines beside their pattern, so a line is never told apart by colour alone. */
function Key({ series }: { series: readonly ChartSeries[] }) {
  return (
    <Stack direction="row" gap={3} wrap>
      {series.map((line) => (
        <Stack key={line.id} direction="row" gap={1} align="center">
          <LineSwatch color={line.color} dash={line.dash} />
          <Text size="sm">{line.label}</Text>
        </Stack>
      ))}
    </Stack>
  );
}

const range = (series: readonly ChartSeries[], format: (v: number) => string) =>
  series
    .map((line) => {
      const last = line.points.at(-1)?.v;
      return `${line.label} ends at ${last === null || last === undefined ? "no value" : format(last)}`;
    })
    .join("; ");

const percent = (value: number) => formatPercent(value, { decimals: 1 });
const signed = (value: number) => formatPercent(value, { decimals: 1, sign: true });
const axis = (value: number) => formatPercent(value, { decimals: 0 });

export interface ChartsProps {
  fit: StrategyFit;
  series: StrategySeries;
  /** The point shown on every chart before anyone points at it, as a share along it. */
  point?: number | undefined;
}

export function Charts({ fit, series, point }: ChartsProps) {
  const { widthClass } = useDevice();
  const narrow = widthClass === "phone";
  const equity = equitySeries(series);
  const drawdown = drawdownSeries(series);
  const weights = weightSeries(series, fit);
  const contributions = contributionSeries(series, fit);
  const marks = foldStarts(fit.folds);
  const when = pointLabels(series.equity, fit.folds);
  const day = (t: number) => dayText(new Date(t).toISOString());
  const money = (value: number) => formatMoney(value);
  const folds = `${plural(fit.folds.length, "fold")} of ${plural(fit.request.walk_forward.step_days, "day")}`;
  const bars = series.equity[0]?.bars;
  return (
    <Stack gap={3}>
      <Card
        title="Out-of-sample equity and drawdown"
        actions={bars ? <Text size="sm" tone="muted">{`${bars} bars a point`}</Text> : undefined}
        padding={3}
      >
        <Stack gap={2}>
          <Key series={equity} />
          <LineChart
            label={`Out-of-sample equity against equal weight over ${folds}: ${range(equity, money)}`}
            name="Equity"
            series={equity}
            marks={marks}
            baseline={Number(fit.request.backtest.initial_cash ?? 10_000)}
            yFormat={formatCompact}
            xFormat={formatMonth}
            valueFormat={money}
            pointFormat={when}
            defaultPoint={point}
            height={narrow ? 170 : 220}
          />
          <Text size="sm" tone="muted">{`Thin vertical lines: the first day of each of the ${folds}.`}</Text>
          <Text size="sm" tone="muted" weight="medium">Drawdown</Text>
          <LineChart
            label={`Drawdown of the two: ${range(drawdown, percent)}`}
            name="Drawdown"
            series={drawdown}
            marks={marks}
            domain={{ max: 0 }}
            yFormat={axis}
            xFormat={formatMonth}
            valueFormat={percent}
            pointFormat={when}
            defaultPoint={point}
            height={narrow ? 90 : 110}
          />
        </Stack>
      </Card>
      <Grid min={440}>
        <Card title="Weights over time" padding={3} fill>
          <Stack gap={2}>
            <Key series={weights} />
            <LineChart
              label={`Each member's weight over the folds: ${range(weights, axis)}`}
              name="Weights"
              series={weights}
              domain={{ min: 0 }}
              yFormat={axis}
              xFormat={formatMonth}
              valueFormat={axis}
              pointFormat={day}
              defaultPoint={point}
              height={narrow ? 150 : 200}
            />
          </Stack>
        </Card>
        <Card title="Cumulative contribution" padding={3} fill>
          <Stack gap={2}>
            <Key series={contributions} />
            <LineChart
              label={`Each member's cumulative contribution: ${range(contributions, signed)}`}
              name="Contribution"
              series={contributions}
              baseline={0}
              yFormat={axis}
              xFormat={formatMonth}
              valueFormat={signed}
              pointFormat={day}
              defaultPoint={point}
              height={narrow ? 150 : 200}
            />
          </Stack>
        </Card>
      </Grid>
    </Stack>
  );
}
