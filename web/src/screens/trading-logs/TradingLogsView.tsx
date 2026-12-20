import type { ScreenState } from "../../design/contract/common";
import type { LogEntry, LogRowKind } from "../../design/contract/trading";
import {
  Button,
  CellLink,
  CellText,
  DataTable,
  Dialog,
  EmptyState,
  KeyValue,
  ListToolbar,
  Notice,
  Stack,
  StatusChip,
  Text,
  useColumnChoice,
  type DataColumn,
  type StatusTone,
} from "../../design/primitives";
import { LOG_MAX, LOG_PAGE } from "../../api/trading";
import { formatDateTime, plural } from "../shared/format";
import { withCurrency } from "../trading-shared/words";
import { LogsPage } from "./Page";
import type { LogAccount, LogBook } from "./useLogs";
import { KIND_WORD, LOG_KINDS, PRICE_WORD, lineOf, whoOf } from "./words";

// The trail of every account, newest first (Spec 16 section 18.43), in the list pattern: the toolbar with the Account and
// Kind filters, the count and the columns, then the table. A line opens in the Audit line dialog. The view only reads: it
// has no order, cancel, halt, resume, enable or disable, and no file name or line number.

export interface LogFilters {
  account: string;
  kind: LogRowKind | "";
}

export const NO_LOG_FILTERS: LogFilters = { account: "", kind: "" };

export { LOG_PAGE };

export const filterLogs = (rows: readonly LogEntry[], { account, kind }: LogFilters): LogEntry[] =>
  rows.filter((row) => (account === "" || row.account === account) && (kind === "" || row.kind === kind));

const TONE: Partial<Record<LogRowKind, StatusTone>> = { sent: "info", refused: "warning", halt: "danger", resume: "success" };

/** The account whose trail has more rows than the limit reads, when the filter leaves it in. */
const deeper = (accounts: readonly LogAccount[], { account }: LogFilters, limit: number): LogAccount[] =>
  accounts.filter((item) => (account === "" || item.head.key === account) && item.total !== null && item.total > limit);

export const LOG_COLUMNS = [
  { id: "at", label: "Time (UTC)", locked: true },
  { id: "account", label: "Account" },
  { id: "kind", label: "Kind" },
  { id: "who", label: "Who" },
  { id: "text", label: "What" },
];

const logColumns = (names: LogBook["names"], open: (id: string) => void): DataColumn<LogEntry>[] => [
  {
    id: "at",
    label: "Time (UTC)",
    priority: 1,
    width: 150,
    primary: true,
    render: (l, cell) => (
      <CellLink tab={cell.tab} label={`Open the line of ${formatDateTime(l.at)}`} onPress={() => open(l.id)}>
        {formatDateTime(l.at)}
      </CellLink>
    ),
  },
  { id: "account", label: "Account", priority: 2, width: 170, title: (l) => l.account, render: (l) => <CellText mono>{l.account}</CellText> },
  { id: "kind", label: "Kind", priority: 1, width: 130, render: (l) => <StatusChip label={KIND_WORD[l.kind]} tone={TONE[l.kind] ?? "muted"} /> },
  { id: "who", label: "Who", priority: 3, width: 130, title: (l) => whoOf(l.actor, names), render: (l) => <CellText tone="muted">{whoOf(l.actor, names)}</CellText> },
  {
    id: "text",
    label: "What",
    priority: 1,
    minWidth: 200,
    title: lineOf,
    render: (l) => (
      <CellText>
        {lineOf(l)}
        {l.error ? <span translate="no">{` (${l.error})`}</span> : null}
      </CellText>
    ),
  },
];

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
  const choice = useColumnChoice("trading-logs");
  return (
    <LogsPage state={state} onRetry={props.onRetry} onAccounts={props.onAccounts}>
      {(book) => {
        const matching = filterLogs(book.entries, filters);
        const shown = matching.slice(0, book.limit);
        const opened = book.entries.find((row) => row.id === props.open) ?? null;
        const unsettled = book.accounts.some((item) => item.read === "failed" || item.read === "reading");
        const more = deeper(book.accounts, filters, book.limit);
        const hasMore = matching.length > book.limit || more.length > 0;
        const first = more[0];
        const nothing =
          book.entries.length === 0 ? (
            unsettled ? null : (
              <EmptyState icon="info" title="Nothing has happened yet">
                <Text tone="muted">Orders, halts and sign-ins of every account are written here.</Text>
              </EmptyState>
            )
          ) : (
            <EmptyState icon="search" title="No line matches" action={{ label: "Clear filters", onPress: () => onFilters(NO_LOG_FILTERS), variant: "secondary" }}>
              <Text tone="muted">Change a filter, or clear them to see every line.</Text>
            </EmptyState>
          );
        return (
          <Stack gap={2}>
            <Unread accounts={book.accounts} onRetryAccount={props.onRetryAccount} />
            <ListToolbar
              label="Filter the audit trail"
              filters={{
                fields: [
                  {
                    id: "account",
                    label: "Account",
                    options: book.accounts.map((item) => ({ value: item.head.key, label: item.head.key })),
                    values: filters.account === "" ? [] : [filters.account],
                  },
                  { id: "kind", label: "Kind", options: LOG_KINDS.map((value) => ({ value, label: KIND_WORD[value] })), values: filters.kind === "" ? [] : [filters.kind] },
                ],
                onChange: (field, values) => {
                  const value = values[0] ?? "";
                  onFilters(field === "account" ? { ...filters, account: value } : { ...filters, kind: value as LogFilters["kind"] });
                },
                onClear: () => onFilters(NO_LOG_FILTERS),
              }}
              count={plural(matching.length, "line")}
              columns={{
                items: LOG_COLUMNS,
                visible: choice.wanted ?? LOG_COLUMNS.map((column) => column.id),
                noRoom: choice.noRoom,
                onToggle: (id) => choice.toggle(id, LOG_COLUMNS.map((column) => column.id)),
                onReset: choice.reset,
              }}
            />
            {matching.length === 0 && nothing === null ? null : (
              <DataTable
                label="Audit trail"
                columns={logColumns(book.names, props.onToggle)}
                rows={shown}
                rowKey={(l) => l.id}
                choice={choice}
                empty={nothing}
                current={props.open}
                onOpen={(l) => props.onToggle(l.id)}
                openLabel={(l) => `Open the line of ${formatDateTime(l.at)}`}
                rowMenu={() => [{ id: "verbs", items: [{ id: "account", label: "Open its account", icon: "plug" }] }]}
                onRowAction={(l) => props.onOpenAccount(l.account)}
                footer={{ total: shown.length, noun: "lines" }}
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
            {opened ? (
              <Dialog title="Audit line" onClose={() => props.onToggle(opened.id)} actions={<Button label="Close" variant="secondary" onPress={() => props.onToggle(opened.id)} />}>
                <Detail row={opened} book={book} onOpenAccount={props.onOpenAccount} />
              </Dialog>
            ) : null}
          </Stack>
        );
      }}
    </LogsPage>
  );
}
