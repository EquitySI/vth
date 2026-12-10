import type { ScreenState } from "../../design/contract/common";
import type { LogEntry, LogRowKind } from "../../design/contract/trading";
import { Badge, Button, DenseTable, KeyValue, Notice, Select, Stack, Text, Toolbar, type DenseColumn, type Tone } from "../../design/primitives";
import { LOG_MAX, LOG_PAGE } from "../../api/trading";
import { formatDateTime, plural } from "../shared/format";
import { withCurrency } from "../trading-shared/words";
import { LogsPage } from "./Page";
import type { LogAccount, LogBook } from "./useLogs";
import { KIND_WORD, LOG_KINDS, PRICE_WORD, lineOf, whoOf } from "./words";

// The trail of every account, newest first (Spec 16 section 18.43). A row opens under itself. The view only reads: it has
// no order, cancel, halt, resume, enable or disable, and no file name or line number.

export interface LogFilters {
  account: string;
  kind: LogRowKind | "";
}

export const NO_LOG_FILTERS: LogFilters = { account: "", kind: "" };

export { LOG_PAGE };

export const filterLogs = (rows: readonly LogEntry[], { account, kind }: LogFilters): LogEntry[] =>
  rows.filter((row) => (account === "" || row.account === account) && (kind === "" || row.kind === kind));

const TONE: Partial<Record<LogRowKind, Tone>> = { sent: "info", refused: "warning", halt: "danger", resume: "success" };

/** The account whose trail has more rows than the limit reads, when the filter leaves it in. */
const deeper = (accounts: readonly LogAccount[], { account }: LogFilters, limit: number): LogAccount[] =>
  accounts.filter((item) => (account === "" || item.head.key === account) && item.total !== null && item.total > limit);

export interface TradingLogsViewProps {
  state: ScreenState<LogBook>;
  filters: LogFilters;
  open: string | null;
  onFilters: (filters: LogFilters) => void;
  onToggle: (id: string) => void;
  /** Read 100 more rows of each account: the button is busy until its promise ends. */
  onMore: () => unknown;
  onRetry: () => void;
  onRetryAccount: (key: string) => void;
  onAccounts: () => void;
  onOpenAccount: (key: string) => void;
}

/** The accounts whose trail is not on the list: failed (each with its own error and Retry), still being read, or needing a sign-in. */
function Unread({ accounts, onRetryAccount }: { accounts: readonly LogAccount[]; onRetryAccount: (key: string) => void }) {
  const failed = accounts.filter((item) => item.read === "failed");
  const reading = accounts.filter((item) => item.read === "reading");
  const signIn = accounts.filter((item) => item.read === "not_read");
  return (
    <>
      {failed.map((item) => (
        <Notice key={item.head.key} tone="warning" title={`${item.head.key} could not be read`} action={{ label: "Retry", onPress: () => onRetryAccount(item.head.key) }}>
          {item.error?.message ?? "The read failed."}
        </Notice>
      ))}
      {reading.length > 0 ? <Text size="sm" tone="muted">{`Reading ${reading.map((item) => item.head.key).join(", ")}...`}</Text> : null}
      {signIn.length > 0 ? <Text size="sm" tone="muted">{`Not read, needs sign-in: ${signIn.map((item) => item.head.key).join(", ")}`}</Text> : null}
    </>
  );
}

function Detail({ row, book, onOpenAccount }: { row: LogEntry; book: LogBook; onOpenAccount: (key: string) => void }) {
  const change = row.change;
  const items = [
    { label: "Time", value: `${formatDateTime(row.at)} UTC` },
    { label: "Account", value: row.account, mono: true },
    { label: "Kind", value: KIND_WORD[row.kind] },
    { label: "Who", value: whoOf(row.actor, book.names) },
    { label: "What", value: lineOf(row) },
    ...(row.client_order_id ? [{ label: "Client order id", value: row.client_order_id, mono: true }] : []),
    ...(row.order_value ? [{ label: "Order value", value: withCurrency(row.order_value, row.currency) }] : []),
    ...(row.price_source ? [{ label: "Price source", value: PRICE_WORD[row.price_source] }] : []),
    ...(row.error ? [{ label: "Error", value: row.error, mono: true }] : []),
    ...(row.reason ? [{ label: "Reason", value: row.reason }] : []),
    ...(change?.strategy ? [{ label: "Strategy", value: change.version === null ? change.strategy : `${change.strategy}@${change.version}`, mono: true }] : []),
    ...(change ? [{ label: "Effective from", value: `${formatDateTime(change.effective_from)} UTC` }] : []),
  ];
  return (
    <Stack gap={2}>
      <KeyValue columns="auto" items={items} />
      <Stack direction="row">
        <Button variant="link" label="Open account" onPress={() => onOpenAccount(row.account)} />
      </Stack>
    </Stack>
  );
}

export function TradingLogsView(props: TradingLogsViewProps) {
  const { state, filters, onFilters } = props;
  return (
    <LogsPage state={state} onRetry={props.onRetry} onAccounts={props.onAccounts}>
      {(book) => {
        const matching = filterLogs(book.entries, filters);
        const shown = matching.slice(0, book.limit);
        const columns: DenseColumn<LogEntry>[] = [
          { key: "at", header: "Time (UTC)", primary: true, cell: (l) => formatDateTime(l.at) },
          { key: "account", header: "Account", clip: true, full: (l) => l.account, cell: (l) => l.account },
          { key: "kind", header: "Kind", cell: (l) => <Badge label={KIND_WORD[l.kind]} tone={TONE[l.kind] ?? "muted"} /> },
          { key: "who", header: "Who", drop: 2, clip: true, full: (l) => whoOf(l.actor, book.names), cell: (l) => <Text size="sm">{whoOf(l.actor, book.names)}</Text> },
          {
            key: "text",
            header: "What",
            clip: true,
            full: lineOf,
            cell: (l) => (
              <>
                {lineOf(l)}
                {l.error ? <span translate="no">{` (${l.error})`}</span> : null}
              </>
            ),
          },
        ];
        const unsettled = book.accounts.some((item) => item.read === "failed" || item.read === "reading");
        const more = deeper(book.accounts, filters, book.limit);
        const hasMore = matching.length > book.limit || more.length > 0;
        const first = more[0];
        return (
          <Stack gap={3}>
            <Unread accounts={book.accounts} onRetryAccount={props.onRetryAccount} />
            <Toolbar
              label="Filters"
              start={
                <>
                  <Select
                    inline
                    label="Account"
                    value={filters.account}
                    options={[
                      { value: "", label: "All accounts" },
                      ...book.accounts.map((item) => ({ value: item.head.key, label: item.head.key, hint: item.head.environment === "LIVE" ? "Live" : "Sandbox" })),
                    ]}
                    onChange={(account) => onFilters({ ...filters, account })}
                  />
                  <Select
                    inline
                    label="Kind"
                    value={filters.kind}
                    options={[{ value: "", label: "All kinds" }, ...LOG_KINDS.map((value) => ({ value, label: KIND_WORD[value] }))]}
                    onChange={(kind) => onFilters({ ...filters, kind: kind as LogFilters["kind"] })}
                  />
                </>
              }
              end={<Text size="sm" tone="muted">{plural(matching.length, "line")}</Text>}
            />
            {matching.length === 0 ? (
              unsettled && book.entries.length === 0 ? null : (
                <Stack direction="row" gap={2} align="center" wrap>
                  <Text tone="muted">{book.entries.length === 0 ? "Nothing has happened yet." : "No line matches."}</Text>
                  {book.entries.length > 0 ? <Button variant="link" label="Clear filters" onPress={() => onFilters(NO_LOG_FILTERS)} /> : null}
                </Stack>
              )
            ) : (
              <DenseTable
                label="Audit trail"
                columns={columns}
                rows={shown}
                rowKey={(l) => l.id}
                onOpen={(l) => props.onToggle(l.id)}
                expanded={{ key: props.open, detail: (l) => <Detail row={l} book={book} onOpenAccount={props.onOpenAccount} /> }}
              />
            )}
            {hasMore && book.limit < LOG_MAX ? (
              <Stack direction="row">
                <Button variant="secondary" label={`Show ${LOG_PAGE} more`} onPress={props.onMore} />
              </Stack>
            ) : null}
            {hasMore && book.limit >= LOG_MAX ? (
              <Stack gap={1}>
                <Text size="sm" tone="muted">{`These are the newest ${LOG_MAX} lines of each account. At a terminal, run:`}</Text>
                <span translate="no">
                  <Text variant="mono">{`vth connectors log ${first?.head.key ?? "KEY"} --limit ${LOG_MAX}`}</Text>
                </span>
              </Stack>
            ) : null}
          </Stack>
        );
      }}
    </LogsPage>
  );
}
