import type { ReactNode } from "react";
import type { ProfileFields, ProfileRow } from "../../design/contract/profiles";
import {
  Badge,
  CellLine,
  CellLink,
  CellText,
  DataTable,
  StatusChip,
  type ColumnChoice,
  type DataColumn,
  type DataFooter,
} from "../../design/primitives";
import { EMPTY } from "../shared/format";
import { formatPlain } from "./format";
import { COMPARE_LIMIT, KIND_WORDS, sourceOf, type ProfilesAddress } from "./model";
import { settlementText } from "./rules";

// Every profile as one line of the rules that change a backtest's result. A row opens its rules; up to three can
// be ticked to compare. Its menu compares it or starts a backtest with it.

/** A cell of the rules: "-" for a file that does not load. */
const rule = (value: (p: ProfileFields) => string) => (row: ProfileRow) => (row.profile && row.valid ? value(row.profile) : EMPTY);
const text = (
  value: (row: ProfileRow) => string,
  options: { align?: "end"; muted?: boolean } = {},
): Pick<DataColumn<ProfileRow>, "render" | "title"> => ({
  title: value,
  render: (row) => (
    <CellText number={options.align === "end"} tone={options.muted ? "muted" : undefined}>
      {value(row)}
    </CellText>
  ),
});

/** The columns the Columns menu lists, in the order of the table. */
export const PROFILE_COLUMNS: { id: string; label: string; locked?: boolean }[] = [
  { id: "id", label: "Profile", locked: true },
  { id: "source", label: "Source" },
  { id: "kind", label: "Kind" },
  { id: "currency", label: "Cur." },
  { id: "fee", label: "Fee bps" },
  { id: "short", label: "Short" },
  { id: "leverage", label: "Lev." },
  { id: "lot", label: "Lot / min" },
  { id: "settlement", label: "Settl." },
  { id: "file", label: "File" },
  { id: "valid", label: "Valid" },
];

/** Official, or Community with the owner of the plugin that installed the file. */
function Source({ row, tab }: { row: ProfileRow; tab: 0 | -1 }) {
  const source = sourceOf(row);
  if (source.tier === "official") {
    return <Badge label="Official" tone="info" quiet />;
  }
  return (
    <CellLine>
      <Badge label="Community" tone="default" icon="user" />
      {source.owner ? (
        <StatusChip
          label={source.owner}
          tone="muted"
          icon="info"
          reason={source.plugin ? `Installed from the plugin ${source.plugin}.` : "Installed from a plugin."}
          reasonTitle="Where this profile comes from"
          tab={tab}
        />
      ) : null}
    </CellLine>
  );
}

function columnsFor(onOpen: (id: string) => void): DataColumn<ProfileRow>[] {
  return [
    {
      id: "id",
      label: "Profile",
      priority: 1,
      minWidth: 200,
      sortable: true,
      primary: true,
      title: (row) => row.id,
      render: (row, cell) => (
        <CellLink mono tab={cell.tab} label={`Open the rules of ${row.id}`} onPress={() => onOpen(row.id)}>
          {row.id}
        </CellLink>
      ),
    },
    {
      id: "source",
      label: "Source",
      priority: 2,
      width: 212,
      title: (row) => (sourceOf(row).tier === "official" ? "Official" : "Community"),
      render: (row, cell) => <Source row={row} tab={cell.tab} />,
    },
    { id: "kind", label: "Kind", priority: 2, width: 80, sortable: true, ...text((row) => (row.profile && row.valid ? KIND_WORDS[row.kind] : EMPTY)) },
    { id: "currency", label: "Cur.", hint: "account currency", priority: 1, width: 64, sortable: true, ...text(rule((p) => p.currency)) },
    {
      id: "fee",
      label: "Fee bps",
      hint: "taker fee, then the maker fee when it differs",
      align: "end",
      priority: 1,
      width: 96,
      sortable: true,
      ...text(
        rule((p) =>
          p.maker_fee_bps === p.taker_fee_bps ? formatPlain(p.taker_fee_bps) : `${formatPlain(p.taker_fee_bps)} / ${formatPlain(p.maker_fee_bps)}`,
        ),
        { align: "end" },
      ),
    },
    { id: "short", label: "Short", priority: 2, width: 64, sortable: true, ...text(rule((p) => (p.allow_short ? "Yes" : "No"))) },
    {
      id: "leverage",
      label: "Lev.",
      hint: "highest leverage",
      align: "end",
      priority: 2,
      width: 64,
      sortable: true,
      ...text(rule((p) => `${formatPlain(p.max_leverage)}×`), { align: "end" }),
    },
    {
      id: "lot",
      label: "Lot / min",
      hint: "quantity step, then the smallest order value",
      align: "end",
      priority: 3,
      width: 120,
      sortable: true,
      ...text(rule((p) => `${formatPlain(p.lot_size)} / ${p.min_notional > 0 ? formatPlain(p.min_notional) : EMPTY}`), { align: "end" }),
    },
    {
      id: "settlement",
      label: "Settl.",
      hint: "settlement of a stock profile",
      priority: 3,
      width: 90,
      sortable: true,
      ...text((row) => (row.valid ? settlementText(row.settlement_days) : EMPTY)),
    },
    { id: "file", label: "File", priority: 2, width: 84, sortable: true, ...text((row) => (row.builtin ? "Built-in" : "Custom"), { muted: true }) },
    {
      id: "valid",
      label: "Valid",
      priority: 1,
      width: 140,
      sortable: true,
      title: (row) => (row.valid ? "Yes" : "Does not load"),
      render: (row, cell) =>
        row.valid ? (
          <CellText>Yes</CellText>
        ) : (
          <CellLine>
            <StatusChip
              label="Does not load"
              tone="danger"
              {...(row.problems.length > 0
                ? { reason: row.problems.map((problem) => `${problem.field}: ${problem.message}`).join(". "), reasonTitle: "Why the file does not load" }
                : {})}
              tab={cell.tab}
            />
          </CellLine>
        ),
    },
  ];
}

export type ProfileAction = "compare" | "backtest";

export interface ProfileTableProps {
  rows: readonly ProfileRow[];
  address: ProfilesAddress;
  /** The profile whose rules are beside the table. */
  current: string | null;
  /** The columns asked for, shared with the toolbar's Columns menu. */
  choice: ColumnChoice;
  onOpen: (id: string) => void;
  onPick: (id: string) => void;
  onSort: (key: string) => void;
  onClearPicks: () => void;
  onRowAction: (row: ProfileRow, action: ProfileAction) => void;
  loading?: boolean | undefined;
  slow?: boolean | undefined;
  empty?: ReactNode;
  footer?: DataFooter | undefined;
}

export function ProfileTable({ rows, address, current, choice, onOpen, onPick, onSort, onClearPicks, onRowAction, loading, slow, empty, footer }: ProfileTableProps) {
  return (
    <DataTable
      label="Profiles"
      columns={columnsFor(onOpen)}
      rows={rows}
      rowKey={(row) => row.id}
      choice={choice}
      loading={loading}
      slow={slow}
      empty={empty}
      onOpen={(row) => onOpen(row.id)}
      openLabel={(row) => `Open the rules of ${row.id}`}
      current={current}
      selection={{
        selected: address.compare,
        onToggle: onPick,
        rowLabel: (id) => `Compare ${id}`,
        // A file that does not load has no rules to compare; past the limit a profile that is not picked cannot be.
        disabled: (id) => {
          const row = rows.find((item) => item.id === id);
          return (row !== undefined && !row.valid) || (!address.compare.includes(id) && address.compare.length >= COMPARE_LIMIT);
        },
        onClear: onClearPicks,
      }}
      sort={{ key: address.sort, asc: address.asc, onSort }}
      rowMenu={(row) => [
        {
          id: "verbs",
          items: [
            {
              id: "compare",
              label: address.compare.includes(row.id) ? "Remove from the comparison" : "Compare with others",
              icon: "merge",
              disabled: !row.valid || (!address.compare.includes(row.id) && address.compare.length >= COMPARE_LIMIT),
            },
            { id: "backtest", label: "Start a backtest with it", icon: "play", disabled: !row.valid },
          ],
        },
      ]}
      onRowAction={(row, action) => {
        if (action === "compare" || action === "backtest") {
          onRowAction(row, action);
        }
      }}
      copyId={(row) => row.id}
      footer={footer}
    />
  );
}
