import type { ScreenState } from "../../design/contract/common";
import type { StrategyDiff, StrategyShow, VersionSummary } from "../../design/contract/strategies";
import {
  Badge,
  BlockTable,
  Button,
  Card,
  Columns,
  Facts,
  Notice,
  Select,
  Skeleton,
  Stack,
  Table,
  Text,
  type Column,
  type FactGroup,
} from "../../design/primitives";
import { formatPercent, formatRatio, plural } from "../shared/format";
import { dayText, methodName, versionName } from "../strategy-shared/words";
import { changeRows, madeBy, memberDiffRows, memberDiffSummary, runningOn, type MemberDiffRow } from "./model";

// The `versions` view (Spec 16 section 18.38): every version newest first with what made it, what pins the one
// shown, and Compare.

export interface VersionsTabProps {
  show: StrategyShow;
  /** Today, to say which refits are due. */
  today: string;
  compare: number | null;
  diff: ScreenState<StrategyDiff> | null;
  onVersion: (version: number) => void;
  onCompare: (other: number | null) => void;
  onRetryDiff: () => void;
}

export function VersionsTab(props: VersionsTabProps) {
  const { show, compare } = props;
  const shown = show.version.version;
  const comparing = compare !== null && compare !== shown && show.versions.some((entry) => entry.version === compare);
  return (
    <Stack gap={3}>
      {/* While two versions are compared the comparison takes the place of the pins, so it is in view. */}
      {comparing ? (
        <>
          <VersionList {...props} />
          <Compare {...props} compare={compare} />
        </>
      ) : (
        <Columns main={<VersionList {...props} />} side={<Pinned show={show} />} />
      )}
      {compare !== null && !comparing ? (
        <Notice tone="warning" title="Nothing to compare" action={{ label: "Close", onPress: () => props.onCompare(null) }}>
          {compare === shown ? `@${compare} is the version shown. Compare it with another one.` : `${show.version.strategy} has no version ${compare}.`}
        </Notice>
      ) : null}
    </Stack>
  );
}

function VersionList({ show, today, compare, onVersion, onCompare }: VersionsTabProps) {
  const shown = show.version.version;
  const name = show.version.strategy;
  const columns: Column<VersionSummary>[] = [
    {
      key: "version",
      header: "Version",
      primary: true,
      cell: (row) => (
        <Stack direction="row" gap={2} align="center" wrap>
          <Text weight="medium" variant="number">{`@${row.version}`}</Text>
          {row.version === shown ? <Badge label="Shown" tone="info" quiet /> : null}
        </Stack>
      ),
    },
    {
      key: "made",
      header: "What made it",
      wide: true,
      cell: (row) => (
        <Stack gap={0} align="start">
          <Text size="sm">{`${madeBy(row.refit_of)}, ${dayText(row.created)}`}</Text>
          <Text size="sm">{`${plural(row.members, "member")}, ${methodName(row.method)}`}</Text>
          {row.note ? <Text size="sm" tone="muted">{row.note}</Text> : null}
        </Stack>
      ),
    },
    { key: "sharpe", header: "Sharpe, out of sample", align: "end", cell: (row) => <Text variant="number">{formatRatio(row.sharpe_ratio)}</Text> },
    {
      key: "due",
      header: "Refit due",
      cell: (row) => (
        <Stack gap={0} align="start">
          <Text size="sm" nowrap>{dayText(row.refit_due)}</Text>
          {row.refit_due < today ? <Badge label="Past due" tone="warning" /> : null}
        </Stack>
      ),
    },
    {
      key: "runs",
      header: "Runs on",
      keep: true,
      cell: (row) => {
        const places = runningOn(show, row.version);
        return places.length > 0 ? (
          <Stack gap={0} align="start">
            {places.map((place) => (
              <Stack key={place.name} gap={0} align="start">
                <Text size="sm">{place.name}</Text>
                <Text size="xs" tone="muted">{place.kind}</Text>
              </Stack>
            ))}
          </Stack>
        ) : (
          <Text size="sm" tone="muted">Nowhere</Text>
        );
      },
    },
    {
      key: "compare",
      header: "Compare",
      cell: (row) =>
        row.version === shown ? (
          <Text size="sm" tone="muted">-</Text>
        ) : (
          <Button
            label="Compare"
            context={`@${row.version} with @${shown}`}
            variant="secondary"
            size="sm"
            pressed={compare === row.version}
            onPress={() => onCompare(compare === row.version ? null : row.version)}
          />
        ),
    },
  ];
  return (
    <Table
      label={`Versions of ${name}, newest first`}
      columns={columns}
      rows={show.versions}
      rowKey={(row) => String(row.version)}
      onOpen={(row) => onVersion(row.version)}
      openLabel={(row) => `Show version ${row.version}`}
      dense
    />
  );
}

/** What the shown version pins (Spec 40 section 8.1). */
function Pinned({ show }: { show: StrategyShow }) {
  const { version } = show;
  const { weights, walk_forward: walk, correlation } = version.settings;
  const look = version.looks.at(-1);
  const groups: FactGroup[] = [
    {
      title: "Saved",
      rows: [
        { label: "By", value: version.created_by },
        { label: "From fit", value: version.fit_run, mono: true },
        { label: "Lineage", value: madeBy(version.refit_of) },
        { label: "Fits tried", value: String(version.variants) },
        { label: "Holdout", value: look ? `Looked at ${dayText(look.at)}` : version.windows.holdout ? "Not looked at" : "None" },
      ],
    },
    {
      title: "Method and limits",
      rows: [
        { label: "Weights", value: `${methodName(weights.method)}, cap ${formatPercent(weights.cap, { decimals: 0 })}` },
        { label: "Floor, change cap", value: `${formatPercent(weights.floor, { decimals: 0 })}, ${formatPercent(weights.max_change, { decimals: 0 })}` },
        { label: "Walk-forward", value: `${walk.mode}, ${walk.window_days} d train, ${walk.step_days} d test` },
        { label: "Duplicate from", value: `correlation ${correlation.threshold}` },
      ],
    },
    {
      title: "Data and engine",
      rows: [
        { label: "Data up to", value: dayText(version.data.as_of) },
        { label: "Rows", value: version.data.rows_fingerprint, mono: true },
        { label: "Profile", value: `${version.profile.id}, ${version.profile.content_hash}`, mono: true },
        { label: "Engine", value: version.engine_version },
      ],
    },
  ];
  return (
    <Card title={`What @${version.version} pins`} headingLevel={2} padding={3}>
      <Facts groups={groups} />
    </Card>
  );
}

function Compare({ show, compare, diff, onCompare, onRetryDiff }: VersionsTabProps & { compare: number }) {
  const shown = show.version.version;
  const name = show.version.strategy;
  const older = versionName(name, Math.min(shown, compare));
  const newer = versionName(name, Math.max(shown, compare));
  const data = diff?.data ?? null;
  return (
    <Card
      title={`${older} compared with ${newer}`}
      padding={3}
      actions={
        <>
          <Select
            inline
            label="Compare with"
            value={String(compare)}
            options={show.versions.filter((entry) => entry.version !== shown).map((entry) => ({ value: String(entry.version), label: `@${entry.version}` }))}
            onChange={(value) => onCompare(Number(value))}
          />
          <Button label="Close" context="the comparison" variant="ghost" size="sm" icon="close" onPress={() => onCompare(null)} />
        </>
      }
    >
      {data ? (
        <Diff diff={data} />
      ) : diff?.error ? (
        <Notice tone="danger" title="The comparison did not load" action={{ label: "Try again", onPress: onRetryDiff }}>
          {diff.error.message}
        </Notice>
      ) : (
        <Skeleton label="Loading the comparison" rows={4} slow={diff?.slow} />
      )}
    </Card>
  );
}

function Diff({ diff }: { diff: StrategyDiff }) {
  const members = memberDiffRows(diff);
  const changes = changeRows(diff);
  const side = (row: MemberDiffRow, which: "a" | "b") => {
    const value = row[which];
    return value ? (
      <Stack gap={0}>
        <Text variant="number">{formatPercent(value.weight, { decimals: 0 })}</Text>
        <Text variant="mono" size="xs" tone="muted">{value.source_hash}</Text>
      </Stack>
    ) : (
      <Text tone="muted">Not a member</Text>
    );
  };
  const memberColumns: Column<MemberDiffRow>[] = [
    { key: "alpha", header: "Alpha", primary: true, keep: true, cell: (row) => <Text weight="medium">{row.alpha}</Text> },
    {
      key: "change",
      header: "Change",
      cell: (row) => <Badge label={row.change} tone={row.change === "Unchanged" ? "muted" : row.change === "Removed" ? "warning" : "info"} />,
    },
    { key: "a", header: diff.a, align: "end", cell: (row) => side(row, "a") },
    { key: "b", header: diff.b, align: "end", cell: (row) => side(row, "b") },
  ];
  return (
    <Columns
      ratio="3:2"
      main={
        <Stack gap={1}>
          <Text size="sm" tone="muted">{`Members: ${memberDiffSummary(members)}. Weight, then source hash.`}</Text>
          <Table label={`Members of ${diff.a} and ${diff.b}`} columns={memberColumns} rows={members} rowKey={(row) => row.alpha} dense />
        </Stack>
      }
      side={
        <Stack gap={1}>
          <Text size="sm" tone="muted">Settings, data and metrics that changed</Text>
          {changes.length > 0 ? (
            <BlockTable
              label={`Settings and metrics of ${diff.a} and ${diff.b}`}
              columns={[{ title: diff.a }, { title: diff.b }]}
              rows={changes.map((row) => ({ label: row.label, values: [row.a, row.b] }))}
            />
          ) : (
            <Text>No setting, data or metric differs.</Text>
          )}
        </Stack>
      }
    />
  );
}
