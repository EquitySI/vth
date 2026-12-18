// The view of a worker plugin (PLG-49, `vth.view.v1`). A plugin of `runtime: "worker"` has no document: it sends the host a
// declarative tree with `vth.view.render(tree)` and the host draws it with its own components. The plugin sends numbers and
// text, never HTML, CSS, URLs or elements; a control sends `view.event {key, value}` back (`vth.view.onEvent`).
//
// What the accepted plan fixes (vth#836, Answer 1): the node `{ t, key?, props?, children? }`, the 16 component names, the
// caps (depth 12, 2000 nodes, string 2000 characters, 5000 points per series, 16 series, 40 options), the 10 updates per
// second and 512 KB per update, and the view rules (text as a text node, no URL-bearing prop, no auto-linking, colours from
// a fixed tone list, numbers formatted by the host). What it leaves open is every prop: each group below that the plan has no
// words for carries a `GAP:` comment, and the real schema (PLG-50, one JSON Schema for Python and TypeScript) takes its
// keys from here, so a name changes only with a stated reason.
//
// Mock times are written as `IsoTime` strings; a plugin sends numbers, text and ISO times and nothing else.

import type { IsoTime } from "./common";

export type { IsoTime };

// ---- the closed set ----

/** The 16 components, in the plan's order: layout, text, data, charts, controls. A plugin cannot add one. */
export const VIEW_COMPONENTS = [
  "Stack",
  "Row",
  "Grid",
  "Tabs",
  "Text",
  "Heading",
  "Badge",
  "Alert",
  "Metric",
  "Table",
  "Progress",
  "Gauge",
  "LineChart",
  "BarChart",
  "AreaChart",
  "CandleChart",
  "Sparkline",
  "Button",
  "Select",
  "Toggle",
] as const;
// The plan counts "16 names" and lists 20: layout 4, text 4, data 4, charts 5 and controls 3 is 20. Both numbers cannot hold.
// GAP: the plan says "one of the 16 names" and then lists twenty (Stack Row Grid Tabs, Text Heading Badge Alert, Metric Table
// Progress Gauge, LineChart BarChart AreaChart CandleChart Sparkline, Button Select Toggle). This design draws the twenty
// listed, because the list is the one that names them; PLG-50 states the count it means.

export type ViewComponent = (typeof VIEW_COMPONENTS)[number];

export const isViewComponent = (name: string): name is ViewComponent => (VIEW_COMPONENTS as readonly string[]).includes(name);

/** The groups, for the gallery and the handoff note. */
export const VIEW_GROUPS = {
  layout: ["Stack", "Row", "Grid", "Tabs"],
  text: ["Text", "Heading", "Badge", "Alert"],
  data: ["Metric", "Table", "Progress", "Gauge"],
  charts: ["LineChart", "BarChart", "AreaChart", "CandleChart", "Sparkline"],
  controls: ["Button", "Select", "Toggle"],
} as const satisfies Record<string, readonly ViewComponent[]>;

/** The caps. Over one of them the tree is `INVALID`: the host keeps the last good view and says which rule. */
export const VIEW_CAPS = {
  /** The root is depth 1. */
  depth: 12,
  nodes: 2000,
  /** Any string of a tree: a prop value, a key, a label, a cell. */
  string: 2000,
  /** Values of one series, times, categories, candles. */
  points: 5000,
  series: 16,
  options: 40,
  // GAP: the plan caps the nodes, not the rows of a Table or its columns, so a Table of 1000 rows and 2000 cells would
  // be one node. 1000 rows and 12 columns are this design's caps (a cell is text, so 12 000 strings at most).
  rows: 1000,
  columns: 12,
  // GAP: tabs of one Tabs node (the plan has no cap); 16 fit a dense tab strip with the two-line overflow menu.
  tabs: 16,
  // GAP: zones of one Gauge, and the categories of a BarChart share `points`.
  zones: 8,
} as const;

/** The view channel's rates, from the plan: at most 10 updates per second, 512 KB each. A tree over 512 KB is `INVALID`. */
export const VIEW_RATE = { updatesPerSecond: 10, bytes: 512 * 1024 } as const;

// ---- tones, status, format ----

/** GAP: the plan says "a fixed tone list (`up`, `down`, `muted`, `accent`, ...)" and stops at the dots. These seven are the
 * list this design draws. `up` and `down` carry a sign and an arrow, never colour alone; `warn` an alert shape; a plugin
 * cannot send a colour. */
export const VIEW_TONES = ["default", "muted", "accent", "up", "down", "warn", "info"] as const;
export type ViewTone = (typeof VIEW_TONES)[number];

/** GAP: no status exists in the plan. Data and chart components only; absent means ready; no rows or points means empty. */
export type ViewStatus = "loading" | "error" | "stale";

/** GAP: the plan says "numbers are formatted by the host" and has no way to say how. `as` picks a family, the rest tune it. */
// GAP (format, drawn in src/primitives/viewformat.ts): `percent` takes a figure already in percent points (24 is "24 %", not 0.24); `money`
// without a `currency` is a plain grouped number with two decimals and no symbol (the host never guesses a currency); `unit` is written by
// `number` only; `bytes` and `duration` pick their own unit; a value that is `null` or not finite is "-". The host writes figures in one
// fixed locale (en-US grouping); a port decides whether to follow the viewer's.
export interface ViewFormat {
  as: "number" | "percent" | "bytes" | "duration" | "money";
  decimals?: number;
  /** At most 12 characters, text. */
  unit?: string;
  /** An ISO 4217 code, for `money`. */
  currency?: string;
}

/** GAP: the three props of every data and chart component. `message` is the plugin's own words for the loading, empty or
 * error state (data, never a host string); `asOf` is the time the numbers are from, which the host shows as "As of 14:31:07"
 * and, for `stale`, as an age. */
export interface ViewDataProps {
  status?: ViewStatus;
  message?: string;
  asOf?: IsoTime;
}

// ---- the props of each component ----

export type Gap = 1 | 2 | 3 | 4 | 5 | 6;

// GAP (layout): all of it. The plan names Stack, Row, Grid and Tabs and gives no prop.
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
  // GAP: the host keeps the active tab and sends no event when it changes (the plan has no tab event).
}

// GAP (text): all of it.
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

// GAP (data): all of it, and the rows and columns caps above.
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

// GAP (charts): all of it. Numeric series and ISO times only.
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
  // GAP: a stacked chart draws a `null` as 0, because a stack cannot break; an unstacked AreaChart breaks like a line.
  stacked?: boolean;
}
export interface BarSeries {
  name: string;
  values: number[];
  tone?: ViewTone;
}
export interface BarChartProps extends ViewDataProps {
  title?: string;
  // GAP: categories are text, one per value of a series.
  categories: string[];
  series: BarSeries[];
  stacked?: boolean;
  horizontal?: boolean;
  format?: ViewFormat;
  height?: ChartHeight;
}
export interface CandleChartProps extends ViewDataProps {
  // GAP: no `title` prop, unlike the other charts; the host names the chart by its first and last time. Add one if a plugin needs its own name.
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

// GAP (controls): all of it. A control needs a `key` on its node (the plan's `view.event {key, value}`). A control is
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

/** The components that are controls: they need a `key` and send `view.event`. */
export const VIEW_CONTROLS = ["Button", "Select", "Toggle"] as const satisfies readonly ViewComponent[];
/** The components that take children. */
export const VIEW_CONTAINERS = ["Stack", "Row", "Grid", "Tabs"] as const satisfies readonly ViewComponent[];

/** What a control sends back: `value` is `true` for a Button, the option's value for a Select, the new boolean for a Toggle. */
export interface ViewEvent {
  key: string;
  value: string | boolean;
}

/** The line a specimen shows for an event, as the host's wire carries it: a caption, never code a plugin writes. */
export const eventLine = (event: ViewEvent): string => `view.event ${JSON.stringify(event)}`;

// ---- the words that are never a prop ----

/** A key that carries, or could carry, a URL, a style or a class. No component has one: such a key is `INVALID` on a node, on
 * a prop and inside a prop's object, and a string that looks like a URL stays text. The test is on the words of the key, so
 * `thumbnailUrl`, `imageSrc` and `background-image` are refused as well. */
export const URL_KEYS = [
  "src",
  "srcset",
  "href",
  "url",
  "uri",
  "style",
  "class",
  "classname",
  "action",
  "formaction",
  "poster",
  "link",
  "image",
  "img",
  "icon",
] as const;

// ---- the plugin-level states (the frame around a view) ----

/** What the host knows about a worker plugin. `ready` has a view. GAP: no state of the frame is in the plan beyond
 * `crashed` and the 10 s watchdog; the rest are this design's words for what the host already knows.
 * - `starting`: the worker is starting. `slow`: it is still starting after 6 s.
 * - `waiting`: it started and has sent no view yet.
 * - `crashed`: an uncaught error, or a message the host dropped; Retry starts it again.
 * - `unresponsive`: the 10 s watchdog ended it ("Stopped answering"); Retry.
 * - `rejected`: the last tree was `INVALID`; the last good view stays with a strip that names the rule and the place.
 * - `stale`: no tree for 40 s; a strip with the age. */
export type FrameState = "ready" | "starting" | "slow" | "waiting" | "crashed" | "unresponsive" | "rejected" | "stale";

/** The seconds that make the frame states. GAP: the plan gives the watchdog (ping every 5 s, 10 s to end it); the others are this design's. */
export const FRAME_TIMES = { slowStartS: 6, staleS: 40, watchdogS: 10, noAnswerS: 3 } as const;
