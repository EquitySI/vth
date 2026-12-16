import { Text } from "../../../design/primitives";
import { ViewGauge, ViewMetric, ViewProgress } from "../parts/viewmetric";
import { ViewTable } from "../parts/viewtable";
import type { GaugeProps, MetricProps, ProgressProps, TableProps } from "../types";
import type { Registry } from "../registry";
import { DataFrame } from "./frame";

// Metric, Table, Progress and Gauge (PLG-49). The plugin sends numbers and text; the host formats them, writes the sign and the arrow of a
// change, sorts a table on a header press and draws every state. `status`, `message` and `asOf` are the same on all four: loading is a
// placeholder of the same size, error keeps the last numbers in grey under a strip, stale writes the age, no rows is the empty box.

function MetricView(props: MetricProps) {
  // No value, and the plugin said why: its words go where the note would.
  const note = props.value === null && props.message && props.status === undefined ? props.message : props.note;
  return (
    <DataFrame name={props.label} status={props.status} message={props.message} asOf={props.asOf} height={64} shape="lines">
      <ViewMetric label={props.label} value={props.value} format={props.format} delta={props.delta} deltaFormat={props.deltaFormat} tone={props.tone} note={note} />
    </DataFrame>
  );
}

function ProgressView(props: ProgressProps) {
  return (
    <DataFrame name={props.label} status={props.status} message={props.message} asOf={props.asOf} height={44} shape="lines">
      <ViewProgress label={props.label} value={props.value} max={props.max} format={props.format} tone={props.tone} note={props.note} />
    </DataFrame>
  );
}

function GaugeView(props: GaugeProps) {
  return (
    <DataFrame name={props.label} status={props.status} message={props.message} asOf={props.asOf} height={120}>
      <ViewGauge label={props.label} value={props.value} min={props.min} max={props.max} zones={props.zones} format={props.format} />
      {props.value === null && props.message && props.status === undefined ? <Text size="sm" tone="muted">
          {props.message}
        </Text> : null}
    </DataFrame>
  );
}

function TableView(props: TableProps) {
  return (
    <DataFrame name={props.caption ?? props.columns.map((column) => column.title).join(", ")} status={props.status} message={props.message} asOf={props.asOf} empty={props.rows.length === 0} height={160} shape="lines">
      <ViewTable label={props.caption ?? props.columns.map((column) => column.title).join(", ")} caption={props.caption} columns={props.columns} rows={props.rows} sort={props.sort} />
    </DataFrame>
  );
}

export const DATA_RENDERERS: Pick<Registry, "Metric" | "Table" | "Progress" | "Gauge"> = {
  Metric: (node) => <MetricView {...node.props} />,
  Table: (node) => <TableView {...node.props} />,
  Progress: (node) => <ProgressView {...node.props} />,
  Gauge: (node) => <GaugeView {...node.props} />,
};
