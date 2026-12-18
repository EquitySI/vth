import type { ProfileFields, ProfileRow } from "../../design/contract/profiles";
import { Badge, DenseTable, Stack, StatusChip, Text, type DenseColumn } from "../../design/primitives";
import { EMPTY } from "../shared/format";
import { formatPlain } from "./format";
import { COMPARE_LIMIT, KIND_WORDS, sourceOf, type ProfilesAddress } from "./model";
import { settlementText } from "./rules";

// Every profile as one line of the rules that change a backtest's result. A row opens its rules; up to three can
// be ticked to compare.

/** A cell of the rules: "-" for a file that does not load. */
const rule = (value: (p: ProfileFields) => string) => (row: ProfileRow) => (row.profile && row.valid ? value(row.profile) : EMPTY);

/** Official, or Community with the owner of the plugin that installed the file. */
function Source({ row }: { row: ProfileRow }) {
  const source = sourceOf(row);
  if (source.tier === "official") {
    return <Badge label="Official" tone="info" quiet />;
  }
  return (
    <Stack direction="row" gap={1} align="center" wrap>
      <Badge label="Community" tone="default" icon="user" />
      {source.owner ? (
        <StatusChip
          label={source.owner}
          tone="muted"
          icon="info"
          reason={source.plugin ? `Installed from the plugin ${source.plugin}.` : "Installed from a plugin."}
          reasonTitle="Where this profile comes from"
        />
      ) : null}
    </Stack>
  );
}

const COLUMNS: DenseColumn<ProfileRow>[] = [
  {
    key: "id",
    header: "Profile",
    primary: true,
    clip: true,
    full: (row) => row.id,
    sortable: true,
    cell: (row) => <Text variant="mono">{row.id}</Text>,
  },
  { key: "kind", header: "Kind", sortable: true, drop: 2, cell: (row) => (row.profile && row.valid ? KIND_WORDS[row.kind] : EMPTY) },
  { key: "currency", header: "Cur.", means: "account currency", sortable: true, cell: rule((p) => p.currency) },
  {
    key: "fee",
    header: "Fee bps",
    means: "taker fee, then the maker fee when it differs",
    align: "end",
    sortable: true,
    cell: rule((p) =>
      p.maker_fee_bps === p.taker_fee_bps ? formatPlain(p.taker_fee_bps) : `${formatPlain(p.taker_fee_bps)} / ${formatPlain(p.maker_fee_bps)}`,
    ),
  },
  { key: "short", header: "Short", sortable: true, cell: rule((p) => (p.allow_short ? "Yes" : "No")) },
  { key: "leverage", header: "Lev.", means: "highest leverage", align: "end", sortable: true, cell: rule((p) => `${formatPlain(p.max_leverage)}×`) },
  {
    key: "lot",
    header: "Lot / min",
    means: "quantity step, then the smallest order value",
    align: "end",
    sortable: true,
    drop: 1,
    cell: rule((p) => `${formatPlain(p.lot_size)} / ${p.min_notional > 0 ? formatPlain(p.min_notional) : EMPTY}`),
  },
  {
    key: "settlement",
    header: "Settl.",
    means: "settlement of a stock profile",
    sortable: true,
    drop: 1,
    cell: (row) => (row.valid ? settlementText(row.settlement_days) : EMPTY),
  },
  {
    key: "file",
    header: "File",
    sortable: true,
    cell: (row) => (row.builtin ? "Built-in" : "Custom"),
  },
  { key: "source", header: "Source", drop: 2, cell: (row) => <Source row={row} /> },
  {
    key: "valid",
    header: "Valid",
    sortable: true,
    cell: (row) => (row.valid ? "Yes" : <Badge label="No" tone="danger" icon="alert" />),
  },
];

export interface ProfileTableProps {
  rows: readonly ProfileRow[];
  address: ProfilesAddress;
  /** The profile whose rules are beside the table. */
  current: string | null;
  onOpen: (id: string) => void;
  onPick: (id: string) => void;
  onSort: (key: string) => void;
}

export function ProfileTable({ rows, address, current, onOpen, onPick, onSort }: ProfileTableProps) {
  return (
    <DenseTable
      label="Profiles"
      columns={COLUMNS}
      rows={rows}
      rowKey={(row) => row.id}
      onOpen={(row) => onOpen(row.id)}
      openLabel={(row) => `Open the rules of ${row.id}`}
      current={current}
      picks={{
        picked: address.compare,
        limit: COMPARE_LIMIT,
        onToggle: onPick,
        label: (row) => `Compare ${row.id}`,
        // A file that does not load has no rules to compare.
        disabled: (row) => !row.valid,
      }}
      sort={{ key: address.sort, asc: address.asc, onSort }}
    />
  );
}
