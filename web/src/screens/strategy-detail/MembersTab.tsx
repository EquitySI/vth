import type { StrategyFit, StrategyVersion } from "../../design/contract/strategies";
import { Badge, Stack, Table, Text, type Column } from "../../design/primitives";
import { formatCount, formatPercent, plural } from "../shared/format";
import { dayText, outcomeTone } from "../strategy-shared/words";
import { candidateRows, type CandidateRow } from "./model";

/** The `members` view: every candidate of the version, the members first, each with its outcome and the hash of
 * the source the version pins (Spec 40 section 8.1). */
export function MembersTab({ version, fit }: { version: StrategyVersion; fit: StrategyFit }) {
  const rows = candidateRows(version, fit);
  const folds = fit.folds.length;
  const columns: Column<CandidateRow>[] = [
    {
      // The hash stands under the name: a column of its own was cut off in a narrow main view.
      key: "alpha",
      header: "Alpha and source hash",
      primary: true,
      keep: true,
      cell: (row) => (
        <Stack gap={0} align="start">
          <Text weight="medium">{row.alpha}</Text>
          <Text variant="mono" size="xs" tone="muted">{row.source_hash}</Text>
        </Stack>
      ),
    },
    { key: "outcome", header: "Outcome", cell: (row) => <Badge label={row.outcomeText} tone={outcomeTone(row.outcome)} /> },
    { key: "weight", header: "Weight", align: "end", cell: (row) => <Text variant="number">{formatPercent(row.weight, { decimals: 0 })}</Text> },
    {
      key: "folds",
      header: "Folds selected",
      align: "end",
      cell: (row) => <Text variant="number" nowrap>{folds > 0 ? `${formatCount(row.folds)} of ${formatCount(folds)}` : formatCount(row.folds)}</Text>,
    },
    { key: "params", header: "Parameters", cell: (row) => <Text size="sm">{row.params}</Text> },
    { key: "saved", header: "First saved", hideBelow: "wide", cell: (row) => <Text size="sm" nowrap>{row.first_saved ? dayText(row.first_saved) : "-"}</Text> },
  ];
  return (
    <Stack gap={2}>
      <Text size="sm" tone="muted">
        {`${plural(version.members.length, "member")} of ${plural(rows.length, "candidate")}. Weights are the next weights; each source is kept by its hash, so editing an alpha's file does not change @${version.version}.`}
      </Text>
      <Table label={`Members and candidates of ${version.strategy}@${version.version}`} columns={columns} rows={rows} rowKey={(row) => row.alpha} dense />
    </Stack>
  );
}
