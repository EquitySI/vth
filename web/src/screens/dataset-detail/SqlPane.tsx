import type { ColumnInfo, DataSql, SqlLimits, SqlReason } from "../../design/contract/datasets";
import { Button, DataGrid, Menu, Notice, RowList, Skeleton, SqlEditor, Stack, Text } from "../../design/primitives";
import { formatCount, plural } from "../shared/format";
import { kindOf } from "./filters";
import { formatCell } from "./format";
import { columnList, ERROR_TITLE, SQL_PAGE, sqlNote, type Example } from "./sql";

// The SQL view (PC only): one SELECT over the table `data`, run with Run or Ctrl+Enter, its result paged by
// 100 rows, a running query cancelled. The engine's words are shown as it says them (Spec 27 section 13).

export interface SqlState {
  /** Null until a query ran. */
  result: DataSql | null;
  /** `SQL_ERROR` and its reason; a reason is null when the call itself failed. */
  error: { reason: SqlReason | null; message: string } | null;
  running: boolean;
  /** The person cancelled the last run. */
  cancelled: boolean;
  slow: boolean;
}

export interface SqlPaneProps {
  columns: readonly ColumnInfo[];
  /** Null until the settings answered. */
  limits: SqlLimits | null;
  /** The text of the editor. */
  text: string;
  page: number;
  state: SqlState;
  examples: readonly Example[];
  onType: (text: string) => void;
  onRun: () => void;
  onCancel: () => void;
  onPage: (page: number) => void;
}

export function resultLine(result: DataSql): string {
  const first = result.offset + 1;
  const count =
    result.offset === 0 && !result.more ? plural(result.rows.length, "row") : `Rows ${formatCount(first)} to ${formatCount(result.offset + result.rows.length)}`;
  const cut = result.truncated_cells > 0 ? ` ${plural(result.truncated_cells, "long value")} cut short.` : "";
  return `${count} in ${formatCount(result.elapsed_ms)} ms.${cut}`;
}

/** Queries to start from: before a run, and again when a run gave nothing. */
function Examples({ props, lead }: { props: SqlPaneProps; lead: string }) {
  return (
    <Stack gap={2}>
      <Text size="sm" tone="muted">
        {lead}
      </Text>
      <RowList
        label="Example queries"
        items={props.examples.map((example) => ({
          id: example.id,
          primary: <Text weight="medium">{example.title}</Text>,
          secondary: (
            <Text size="sm" variant="mono" tone="muted">
              {example.sql.replace(/\n/g, " ")}
            </Text>
          ),
          onPress: () => props.onType(example.sql),
          openLabel: "Put it in the editor",
        }))}
      />
    </Stack>
  );
}

function Result({ props }: { props: SqlPaneProps }) {
  const { state } = props;
  if (state.running) {
    return (
      <>
        <Text size="sm" tone="muted" announce>
          Running...
        </Text>
        <Skeleton label="Running the query" shape="table" rows={8} slow={state.slow} slowText="Still running. Cancel it, or wait." />
      </>
    );
  }
  if (state.error) {
    return (
      <>
        <Notice tone="danger" title={state.error.reason ? ERROR_TITLE[state.error.reason] : "The query did not run"}>
          {state.error.message}
        </Notice>
        <Examples props={props} lead="Change the query and run it again, or start from one of these." />
      </>
    );
  }
  if (state.cancelled) {
    return (
      <>
        <Notice tone="info" title="Cancelled. The query was not finished." />
        <Examples props={props} lead="Run it again, or start from one of these." />
      </>
    );
  }
  if (state.result) {
    const { result } = state;
    return (
      <>
        <Text size="sm" tone="muted" announce>
          {result.rows.length === 0 ? "No rows" : resultLine(result)}
        </Text>
        <DataGrid
          label="Result of the query"
          columns={result.columns.map((column) => ({ key: column.name, header: column.name, align: kindOf({ name: column.name, dtype: column.type }) === "number" ? "end" : "start" }))}
          rows={result.rows.map((row) => row.map((value, index) => formatCell(value, result.columns[index]?.type ?? "VARCHAR")))}
          visibleRows={15}
        />
        {props.page > 1 || result.more ? (
          <Stack direction="row" gap={2} align="center" wrap>
            <Button variant="secondary" size="sm" label="Previous" context="page" disabled={props.page <= 1} onPress={() => props.onPage(props.page - 1)} />
            <Text size="sm" tone="muted" variant="number">{`Page ${formatCount(props.page)}, ${SQL_PAGE} rows a page`}</Text>
            <Button variant="secondary" size="sm" label="Next" context="page" disabled={!result.more} onPress={() => props.onPage(props.page + 1)} />
          </Stack>
        ) : null}
      </>
    );
  }
  return <Examples props={props} lead="Run the query to see rows, or start from one of these." />;
}

export function SqlPane(props: SqlPaneProps) {
  const { columns, limits, text, state, examples } = props;
  // A system that is not Linux refuses every query: Run stays off, and Table and Chart are as they were.
  const unsupported = state.error?.reason === "unsupported" && !state.running;
  return (
    <Stack gap={3}>
      {limits ? (
        <Text size="sm" tone="muted">
          {sqlNote(limits)}
        </Text>
      ) : null}
      <SqlEditor
        label="Query"
        value={text}
        onChange={props.onType}
        onRun={props.onRun}
        invalid={state.error !== null && !state.running}
        rows={5}
        hint={`Ctrl+Enter runs it. Columns: ${columnList(columns)}.`}
      />
      <Stack direction="row" gap={2} align="center" wrap>
        <Button variant="primary" icon="play" label="Run" busy={state.running} disabled={state.running || unsupported || text.trim() === ""} onPress={props.onRun} />
        {state.running ? <Button variant="secondary" icon="stop" label="Cancel" context="the query" onPress={props.onCancel} /> : null}
        <Menu
          label="Examples of queries"
          text="Examples"
          groups={[{ id: "examples", items: examples.map((example) => ({ id: example.id, label: example.title })) }]}
          onPick={(picked) => {
            const example = examples.find((item) => item.id === picked);
            if (example) {
              props.onType(example.sql);
            }
          }}
        />
      </Stack>
      <Result props={props} />
    </Stack>
  );
}
