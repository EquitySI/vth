import { useT } from "../i18n";
import { ViewBars } from "../parts/viewbars";
import { ViewCandles } from "../parts/viewcandles";
import { ViewLines } from "../parts/viewlines";
import { ViewSpark } from "../parts/viewspark";
import type { AreaChartProps, BarChartProps, CandleChartProps, LineChartProps, SparklineProps } from "../types";
import type { Registry } from "../registry";
import { DataFrame } from "./frame";

// LineChart, BarChart, AreaChart, CandleChart and Sparkline (PLG-49): numbers and ISO times only. The host picks the axis, the ticks and the
// format, thins a long series to what a screen can show (the extremes stay), and reads a value on hover and by keyboard. The plugin cannot
// send a colour, an image or a style: a series has a tone from the fixed list, and the host adds a dash and a shape.

const HEIGHT_PX = { sm: 120, md: 200, lg: 320 } as const;
/** What a chart adds around its plot (title line, axis, key), so its placeholder has the same size. */
const AROUND = 74;

const timesOf = (times: readonly string[] | undefined): number[] | undefined => (times === undefined ? undefined : times.map((time) => Date.parse(time)));

function LinesView(props: LineChartProps & { area?: boolean; stacked?: boolean | undefined; kind: string }) {
  const t = useT();
  const label = props.title ?? t(props.kind);
  const empty = props.series.every((series) => series.values.length === 0);
  return (
    <DataFrame name={label} status={props.status} message={props.message} asOf={props.asOf} empty={empty} height={HEIGHT_PX[props.height ?? "md"] + AROUND}>
      <ViewLines label={label} title={props.title} times={timesOf(props.times)} series={props.series} format={props.format} yMin={props.yMin} yMax={props.yMax} height={props.height} area={props.area} stacked={props.stacked} />
    </DataFrame>
  );
}

function BarsView(props: BarChartProps) {
  const t = useT();
  const label = props.title ?? t("Bar chart");
  return (
    <DataFrame name={label} status={props.status} message={props.message} asOf={props.asOf} empty={props.categories.length === 0 || props.series.every((series) => series.values.length === 0)} height={HEIGHT_PX[props.height ?? "md"] + AROUND}>
      <ViewBars label={label} title={props.title} categories={props.categories} series={props.series} stacked={props.stacked} horizontal={props.horizontal} format={props.format} height={props.height} />
    </DataFrame>
  );
}

function CandlesView(props: CandleChartProps) {
  const t = useT();
  const label = t("Candle chart");
  return (
    <DataFrame name={label} status={props.status} message={props.message} asOf={props.asOf} empty={props.times.length === 0} height={HEIGHT_PX[props.height ?? "md"] + AROUND + (props.volume ? 70 : 0)}>
      <ViewCandles label={label} times={props.times.map((time) => Date.parse(time))} open={props.open} high={props.high} low={props.low} close={props.close} volume={props.volume} format={props.format} height={props.height} />
    </DataFrame>
  );
}

function SparkView(props: SparklineProps) {
  return (
    <DataFrame name={props.label} status={props.status} message={props.message} asOf={props.asOf} empty={props.values.length === 0} height={56} shape="lines">
      <ViewSpark label={props.label} values={props.values} tone={props.tone} format={props.format} />
    </DataFrame>
  );
}

export const CHART_RENDERERS: Pick<Registry, "LineChart" | "BarChart" | "AreaChart" | "CandleChart" | "Sparkline"> = {
  LineChart: (node) => <LinesView {...node.props} kind="Line chart" />,
  AreaChart: (node) => <LinesView {...(node.props as AreaChartProps)} area kind="Area chart" />,
  BarChart: (node) => <BarsView {...node.props} />,
  CandleChart: (node) => <CandlesView {...node.props} />,
  Sparkline: (node) => <SparkView {...node.props} />,
};
