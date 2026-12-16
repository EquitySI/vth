/** The types of a `vth.view.v1` tree as the host draws it (Spec 41 section 8.8), from the design of the view (PLG-49). The
 *  schema (`../vth-view.schema.json`, read by `../viewSchema.ts`) is the rule: a tree reaches the renderer only after
 *  `validateView` accepted it, and these types only name what that tree holds. */

import { VIEW_COMPONENTS as SCHEMA_COMPONENTS } from "../viewSchema";

/** An ISO 8601 UTC time with seconds and Z. */
export type IsoTime = string;

export const VIEW_COMPONENTS = SCHEMA_COMPONENTS as readonly ViewComponent[];
export type ViewComponent =
  | "Stack" | "Row" | "Grid" | "Tabs"
  | "Text" | "Heading" | "Badge" | "Alert"
  | "Metric" | "Table" | "Progress" | "Gauge"
  | "LineChart" | "BarChart" | "AreaChart" | "CandleChart" | "Sparkline"
  | "Button" | "Select" | "Toggle";
export type ViewTone = "default" | "muted" | "accent" | "up" | "down" | "warn" | "info";
export type ViewStatus = "loading" | "error" | "stale";

/** Numbers are formatted by the host, and the plugin says how. `as` picks a family, the rest tune it. */
export interface ViewFormat {
  as: "number" | "percent" | "bytes" | "duration" | "money";
  decimals?: number;
  /** At most 12 characters, text. */
  unit?: string;
  /** An ISO 4217 code, for `money`. */
  currency?: string;
}

/** The three props of every data and chart component. `message` is the plugin's own words for the loading, empty or
 * error state (data, never a host string); `asOf` is the time the numbers are from, which the host shows as "As of 14:31:07"
 * and, for `stale`, as an age. */
export interface ViewDataProps {
  status?: ViewStatus;
  message?: string;
  asOf?: IsoTime;
}

// ---- the props of each component ----

export type Gap = 1 | 2 | 3 | 4 | 5 | 6;

export interface StackProps {
  gap?: Gap;
  align?: "start" | "center" | "end" | "stretch";
}
export interface RowProps {
  gap?: Gap;
  align?: "start" | "center" | "end" | "baseline";
  justify?: "start" | "between" | "end";
  wrap?: boolean;
}
export interface GridProps {
  /** Children flow into this many equal columns. */
  columns: 1 | 2 | 3 | 4 | 5 | 6;
  gap?: Gap;
}
export interface ViewTab {
  key: string;
  title: string;
}
export interface TabsProps {
  /** 1 to 16. `children[i]` is the panel of `tabs[i]`. */
  tabs: ViewTab[];
  /** The tab shown first; the first when absent or unknown. */
  initial?: string;
}

export interface TextProps {
  text: string;
  tone?: ViewTone;
  size?: "sm" | "md";
  weight?: "normal" | "bold";
  mono?: boolean;
}
export interface HeadingProps {
  text: string;
  level?: 1 | 2 | 3;
}
export interface BadgeProps {
  text: string;
  tone?: ViewTone;
}
export interface AlertProps {
  text: string;
  title?: string;
  tone?: "info" | "warn" | "error" | "success";
}

export interface MetricProps extends ViewDataProps {
  label: string;
  /** `null` is no value: the host draws "-". */
  value: number | null;
  format?: ViewFormat;
  /** A change; the host draws its sign and an arrow. */
  delta?: number;
  deltaFormat?: ViewFormat;
  tone?: ViewTone;
  note?: string;
}
export type ViewCell = number | string | boolean | null;
export interface TableColumn {
  key: string;
  title: string;
  align?: "start" | "end";
  format?: ViewFormat;
  /** `sign`: up for a positive number, down for a negative one, with its sign and arrow. */
  tone?: ViewTone | "sign";
}
export interface TableProps extends ViewDataProps {
  /** 1 to 12. */
  columns: TableColumn[];
  /** 0 to 1000. No row is the empty state. */
  rows: Record<string, ViewCell>[];
  caption?: string;
  /** The order the rows are in; the host sorts on a header press (no event). */
  sort?: { key: string; dir: "asc" | "desc" };
}
export interface ProgressProps extends ViewDataProps {
  label: string;
  value: number;
  /** 100 when absent. */
  max?: number;
  format?: ViewFormat;
  tone?: ViewTone;
  note?: string;
}
export interface GaugeZone {
  /** The zone ends at this value. */
  to: number;
  tone: ViewTone;
}
export interface GaugeProps extends ViewDataProps {
  label: string;
  value: number | null;
  /** 0 when absent. */
  min?: number;
  max: number;
  format?: ViewFormat;
  zones?: GaugeZone[];
}

export type ChartHeight = "sm" | "md" | "lg";
export interface LineSeries {
  name: string;
  /** `null` is a gap in the line. At most 5000. */
  values: (number | null)[];
  tone?: ViewTone;
}
export interface LineChartProps extends ViewDataProps {
  title?: string;
  /** One per value; absent means the values are drawn in order. */
  times?: IsoTime[];
  /** 1 to 16. */
  series: LineSeries[];
  format?: ViewFormat;
  yMin?: number;
  yMax?: number;
  height?: ChartHeight;
}
export interface AreaChartProps extends LineChartProps {
  stacked?: boolean;
}
export interface BarSeries {
  name: string;
  values: number[];
  tone?: ViewTone;
}
export interface BarChartProps extends ViewDataProps {
  title?: string;
  categories: string[];
  series: BarSeries[];
  stacked?: boolean;
  horizontal?: boolean;
  format?: ViewFormat;
  height?: ChartHeight;
}
export interface CandleChartProps extends ViewDataProps {
  times: IsoTime[];
  open: number[];
  high: number[];
  low: number[];
  close: number[];
  volume?: number[];
  format?: ViewFormat;
  height?: ChartHeight;
}
export interface SparklineProps extends ViewDataProps {
  label: string;
  values: (number | null)[];
  tone?: ViewTone;
  format?: ViewFormat;
}

// controlled: it shows `value` from the last tree, shows a pending state after a press until the next tree arrives, and
// says "No answer" after 3 s.
export interface ButtonProps {
  label: string;
  tone?: "default" | "accent" | "danger";
  disabled?: boolean;
  busy?: boolean;
}
export interface SelectOption {
  value: string;
  label: string;
}
export interface SelectProps {
  label: string;
  /** 0 to 40. No option is the empty state. */
  options: SelectOption[];
  /** One of the options' values. */
  value: string;
  disabled?: boolean;
}
export interface ToggleProps {
  label: string;
  value: boolean;
  disabled?: boolean;
}

export interface ViewPropsMap {
  Stack: StackProps;
  Row: RowProps;
  Grid: GridProps;
  Tabs: TabsProps;
  Text: TextProps;
  Heading: HeadingProps;
  Badge: BadgeProps;
  Alert: AlertProps;
  Metric: MetricProps;
  Table: TableProps;
  Progress: ProgressProps;
  Gauge: GaugeProps;
  LineChart: LineChartProps;
  BarChart: BarChartProps;
  AreaChart: AreaChartProps;
  CandleChart: CandleChartProps;
  Sparkline: SparklineProps;
  Button: ButtonProps;
  Select: SelectProps;
  Toggle: ToggleProps;
}

// ---- the node ----

/** A node as it arrives: anything the plugin sent. `validateView` says whether it is a tree. */
export interface ViewNode {
  t: string;
  key?: string | undefined;
  props?: Record<string, unknown> | undefined;
  children?: ViewNode[] | undefined;
}

/** A node the validator accepted, with its props typed. `props` is always there for the host to read (`{}` when absent). */
export interface ViewNodeOf<T extends ViewComponent = ViewComponent> {
  t: T;
  key?: string | undefined;
  props: ViewPropsMap[T];
  children: ViewNode[];
}


/** What a control sends back: `value` is `true` for a Button, the option's value for a Select, the new boolean for a Toggle. */
export interface ViewEvent {
  key: string;
  value: string | boolean;
}

/** What the frame of a worker plugin shows (`PluginViewFrame`). */
export type FrameState = "ready" | "starting" | "slow" | "waiting" | "crashed" | "unresponsive" | "rejected" | "stale";
