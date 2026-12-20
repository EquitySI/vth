import type { ScreenState } from "../../design/contract/common";
import { BAR_SIZES, type MarketSymbols, type SymbolEntry } from "../../design/contract/universe";
import {
  Button,
  DenseTable,
  Dialog,
  EmptyState,
  FloatingBar,
  GroupList,
  Notice,
  Parts,
  Screen,
  SearchField,
  Select,
  Skeleton,
  Stack,
  Text,
  Toolbar,
  useDevice,
  type DenseColumn,
} from "../../design/primitives";
import { TYPE_LABEL } from "../datasets/format";
import { formatCount, formatDate, formatMoney, plural } from "../shared/format";
import { FIND_LIMIT, LIST_LIMIT, gapsOf, headerWords, leftBehind, visibleSymbols, type Gap, type ListEdit, type SymbolListData } from "./model";

// S-48: the symbols of one broker's market, shared by its 1m and 1d datasets (Spec 16 section 18.44). The PC adds, removes and
// resets; the tablet and the phone only read.

export interface SymbolListHandlers {
  onBack: () => void;
  onRetry: () => void;
  onSearch: (text: string) => void;
  onPick: (symbol: string) => void;
  onRemove: () => unknown;
  onFind: (query: string) => void;
  onAdd: (symbol: string) => unknown;
  /** Put a symbol of the default that was taken out back on the list. */
  onAddBack: (symbol: string) => unknown;
  onResetAsk: () => void;
  onResetConfirm: () => void;
  onResetClose: () => void;
  onDownload: (dataset: string) => void;
  onRefresh: (dataset: string) => unknown;
}

export interface SymbolListViewProps extends SymbolListHandlers {
  /** The market of the address: the title while it loads. */
  id: string;
  state: ScreenState<SymbolListData>;
  edit: ListEdit;
  /** The add box starts open (the gallery). */
  addOpen?: boolean | undefined;
}

const NAMED = 8;
const named = (symbols: readonly string[]) =>
  symbols.length > NAMED ? `${symbols.slice(0, NAMED).join(", ")} and ${symbols.length - NAMED} more` : symbols.join(", ");

/** The traded value a day, "-" where the source serves none (Spec 27 section 15.3). */
const valueText = (market: MarketSymbols, entry: SymbolEntry) =>
  entry.value_per_day === null ? "-" : `${formatMoney(entry.value_per_day)} ${market.currency}`;

type Held = "Held" | "Missing" | "-";

function heldText(market: MarketSymbols, bar: "1m" | "1d", symbol: string): Held {
  const held = market.downloaded[bar];
  return held.length === 0 ? "-" : held.includes(symbol) ? "Held" : "Missing";
}

function HeldCell({ text }: { text: Held }) {
  return (
    <Text size="sm" tone={text === "Missing" ? "warning" : "muted"} nowrap>
      {text}
    </Text>
  );
}

const STATE_WORD = { downloaded: "downloaded", not_downloaded: "not downloaded", downloading: "downloading", failed: "failed" } as const;

function gapWords(gap: Gap): string {
  if (gap.state !== "downloaded") {
    return `${gap.id}: ${STATE_WORD[gap.state]}`;
  }
  return gap.missing.length === 0 ? `${gap.id}: downloaded, nothing missing` : `${gap.id}: downloaded, ${gap.missing.length} missing`;
}

function Gaps({ data, props }: { data: SymbolListData; props: SymbolListViewProps }) {
  const { platform } = useDevice();
  const pc = platform === "pc";
  const left = leftBehind(data.market);
  return (
    <Stack gap={1}>
      <Stack direction="row" gap={4} align="center" wrap>
        {gapsOf(data).map((gap) => (
          <Stack key={gap.id} direction="row" gap={2} align="center">
            <Text size="sm" weight="medium" tone={gap.state === "failed" || gap.missing.length > 0 ? "warning" : "default"}>
              {gapWords(gap)}
            </Text>
            {pc && gap.state === "downloaded" && gap.missing.length > 0 ? (
              <Button size="sm" variant="secondary" label="Refresh" context={gap.id} disabled={props.edit.busy} onPress={() => props.onRefresh(gap.id)} />
            ) : null}
            {pc && (gap.state === "not_downloaded" || gap.state === "failed") ? (
              <Button size="sm" variant="secondary" label="Download" context={gap.id} onPress={() => props.onDownload(gap.id)} />
            ) : null}
          </Stack>
        ))}
      </Stack>
      {left.length > 0 ? (
        <Text size="sm" tone="muted">{`Off the list: ${named(left)}. Their bars stay and are no longer updated.`}</Text>
      ) : null}
    </Stack>
  );
}

function Symbols({ market, rows, props }: { market: MarketSymbols; rows: SymbolEntry[]; props: SymbolListViewProps }) {
  const { platform } = useDevice();
  const added = new Set(market.added);
  if (platform === "app") {
    return (
      <GroupList
        label="Symbols"
        rows={rows.map((entry) => ({
          id: entry.symbol,
          title: entry.symbol,
          mono: true,
          wrap: true,
          second: `${entry.name}, ${entry.category ?? "no category"}, ${valueText(market, entry)} a day`,
          meta: (
            <Parts
              items={BAR_SIZES.map((bar) => (
                <Parts key={bar} separator=" " items={[bar, heldText(market, bar, entry.symbol)]} />
              ))}
            />
          ),
        }))}
      />
    );
  }
  const columns: DenseColumn<SymbolEntry>[] = [
    { key: "rank", header: "Rank", align: "end", cell: (entry) => <Text size="sm" variant="number" tone="muted">{entry.rank ?? "-"}</Text> },
    { key: "symbol", header: "Symbol", primary: true, cell: (entry) => <Text size="sm" variant="mono" weight="medium">{entry.symbol}</Text> },
    { key: "name", header: "Name", drop: 2, cell: (entry) => <Text size="sm">{entry.name}</Text> },
    { key: "category", header: "Category", drop: 1, cell: (entry) => <Text size="sm">{entry.category ?? "-"}</Text> },
    {
      key: "value",
      header: "Traded a day",
      align: "end",
      cell: (entry) => <Text size="sm" variant="number" nowrap>{valueText(market, entry)}</Text>,
    },
    { key: "added", header: "List", cell: (entry) => (added.has(entry.symbol) ? <Text size="sm" tone="info">Added</Text> : <Text size="sm" tone="muted">-</Text>) },
    ...BAR_SIZES.map(
      (bar): DenseColumn<SymbolEntry> => ({
        key: bar,
        header: `${bar} data`,
        cell: (entry) => <HeldCell text={heldText(market, bar, entry.symbol)} />,
      }),
    ),
  ];
  return (
    <DenseTable
      label="Symbols"
      columns={columns}
      rows={rows}
      rowKey={(entry) => entry.symbol}
      picks={{
        picked: props.edit.picked,
        limit: market.symbols.length,
        onToggle: props.onPick,
        label: (entry) => `Select ${entry.symbol}`,
        locked: props.edit.busy,
      }}
    />
  );
}

export function SymbolListView(props: SymbolListViewProps) {
  const { id, state, edit } = props;
  const { platform } = useDevice();
  const pc = platform === "pc";
  const back = { label: "Datasets", onPress: props.onBack };

  if (state.status === "loading") {
    return (
      <Screen title={id} large back={back} subtitle="Reading the list. A market with no list is ranked first, which takes a few seconds.">
        <Skeleton label="Loading the symbol list" shape="table" rows={10} slow={state.slow} />
      </Screen>
    );
  }
  const data = state.data;
  if (state.status === "error" && !data) {
    return (
      <Screen title={id} large back={back}>
        <Notice tone="danger" title="The symbol list did not load" action={{ label: "Try again", onPress: props.onRetry }}>
          {state.error?.message ?? "The server did not answer."}
        </Notice>
      </Screen>
    );
  }
  if (!data) {
    return null;
  }
  const { market } = data;
  const rows = visibleSymbols(market, edit.search);
  const listed = new Set(market.symbols.map((entry) => entry.symbol));
  const found = (edit.adding.found ?? []).slice(0, FIND_LIMIT);
  const full = market.symbols.length >= LIST_LIMIT;

  return (
    <Screen
      title={`${market.broker_name} ${TYPE_LABEL[market.type]} symbols`}
      subtitle={`${market.currency}, ${plural(market.symbols.length, "symbol")}. ${headerWords(market, formatDate)}. A download fetches only these.`}
      back={back}
      large
      dock={<FloatingBar search={{ label: "Search the list", value: edit.search, onChange: props.onSearch }} />}
      aside={
        pc ? (
          <Button
            variant="secondary"
            icon="refresh"
            label="Reset to default"
            popup="dialog"
            disabled={edit.busy || market.added.length + market.removed.length === 0}
            onPress={props.onResetAsk}
          />
        ) : undefined
      }
    >
      {edit.error && !edit.resetting ? <Notice tone="danger" title="The list was not changed">{edit.error}</Notice> : null}
      <Gaps data={data} props={props} />
      {pc ? (
        <Toolbar
          label="Symbols of the list"
          start={
            <>
              <SearchField label="Search the list" value={edit.search} onChange={props.onSearch} />
              <Select
                bare
                defaultOpen={props.addOpen}
                label="Add symbol"
                placeholder="Add symbol"
                value=""
                disabled={edit.busy || full}
                options={found.map((entry) => ({
                  value: entry.symbol,
                  label: entry.symbol,
                  detail: entry.name,
                  hint: listed.has(entry.symbol) ? "On the list" : valueText(market, entry),
                  disabled: listed.has(entry.symbol),
                }))}
                search={{
                  query: edit.adding.query,
                  onQuery: props.onFind,
                  note: `Search the symbols of ${market.broker_name}`,
                  empty: edit.adding.query === "" ? "Type a symbol or a name" : edit.adding.found === null ? "Searching..." : "Nothing found",
                }}
                onChange={props.onAdd}
              />
              <Button
                variant="secondary"
                icon="trash"
                label={edit.picked.length > 0 ? `Remove ${formatCount(edit.picked.length)}` : "Remove ticked"}
                busy={edit.busy && edit.picked.length > 0}
                disabled={edit.busy || edit.picked.length === 0}
                onPress={props.onRemove}
              />
            </>
          }
          end={
            <Text size="sm" tone="muted" variant="number" announce>
              {`${formatCount(rows.length)} of ${formatCount(market.symbols.length)}`}
            </Text>
          }
        />
      ) : (
        <Stack direction="row" gap={3} align="center" justify="between" wrap>
          <Text size="sm" tone="muted">
            The list is changed on the PC.
          </Text>
          <Text size="sm" tone="muted" variant="number" announce>
            {`${formatCount(rows.length)} of ${formatCount(market.symbols.length)}`}
          </Text>
        </Stack>
      )}
      {pc && full ? <Text size="sm" tone="warning">{`The list holds ${LIST_LIMIT} symbols, the most a download takes. Remove one to add another.`}</Text> : null}
      {rows.length === 0 ? (
        <EmptyState icon="filter" title="No symbol of the list matches" action={{ label: "Clear search", onPress: () => props.onSearch(""), variant: "secondary" }}>
          <Text tone="muted">{pc ? "Add symbol searches everything the broker lists." : "Change the search."}</Text>
        </EmptyState>
      ) : (
        <Symbols market={market} rows={rows} props={props} />
      )}
      {market.removed.length > 0 ? (
        <Stack gap={2}>
          <Text weight="medium">Taken off the default list</Text>
          {market.removed.map((symbol) => (
            <Stack key={symbol} direction="row" gap={2} align="center">
              <Text variant="mono" size="sm">{symbol}</Text>
              {pc ? <Button size="sm" variant="secondary" label="Add back" context={symbol} disabled={edit.busy || full} onPress={() => props.onAddBack(symbol)} /> : null}
            </Stack>
          ))}
        </Stack>
      ) : null}
      {pc && edit.resetting ? (
        <Dialog
          title="Go back to the top 100?"
          icon="refresh"
          onClose={props.onResetClose}
          dismissible={!edit.busy}
          actions={
            <>
              <Button variant="secondary" label="Keep my list" disabled={edit.busy} onPress={props.onResetClose} />
              <Button variant="primary" label="Reset to default" busy={edit.busy} disabled={edit.busy} onPress={props.onResetConfirm} />
            </>
          }
        >
          <Stack gap={2}>
            <Text>Added symbols leave the list; their bars stay in the datasets.</Text>
            {market.added.length > 0 ? <Text>{`Taken out: ${named(market.added)}.`}</Text> : null}
            {market.removed.length > 0 ? <Text>{`Put back: ${named(market.removed)}.`}</Text> : null}
            <Text tone="muted">The default is ranked again from the broker's public market data.</Text>
            {edit.error ? <Notice tone="danger" title="The list was not reset">{edit.error}</Notice> : null}
          </Stack>
        </Dialog>
      ) : null}
    </Screen>
  );
}
