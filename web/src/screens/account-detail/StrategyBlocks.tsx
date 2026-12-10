import type { AccountHead } from "../../design/contract/connectors";
import type { AssignmentRow, AssignTarget, VersionMember } from "../../design/contract/strategies";
import { BlockTable, Button, Card, Notice, Select, Skeleton, Stack, Table, Text } from "../../design/primitives";
import { formatDateTime, formatPercent, plural } from "../shared/format";
import { barTimeText, dayText, gateName, versionName } from "../strategy-shared/words";
import { VersionLine } from "../switch-version/VersionLine";
import { changeText, pendingText, rollbackTarget, shortBarTime, versionOptions } from "../switch-version/versions";
import { Block } from "./Block";
import type { BlockName, VersionBlocks } from "./screen";

// The version an account runs (Spec 16 section 18.19), on the PC: the version line with its members and weights,
// Switch version, Roll back and Unassign (each opens the switch dialog), and the account's last changes.

/** Members listed before the rest is counted. */
const MEMBERS_SHOWN = 10;

export interface StrategyBlocksProps {
  account: AccountHead;
  versions: VersionBlocks;
  onRetry: (block: BlockName) => void;
  onSwitch: (target: AssignTarget) => void;
  onOpenStrategy?: ((name: string, version: number) => void) | undefined;
}

function Members({ members }: { members: VersionMember[] }) {
  const shown = members.slice(0, MEMBERS_SHOWN);
  return (
    <Stack gap={2}>
      <BlockTable
        label="Members and weights"
        columns={[{ title: "Weight" }]}
        rows={shown.map((member) => ({ label: member.alpha, values: [formatPercent(member.weight, { decimals: 0 })] }))}
      />
      {members.length === 1 ? <Text size="sm" tone="muted">A single alpha: a strategy of one member.</Text> : null}
      {shown.length < members.length ? <Text size="sm" tone="muted">{`And ${plural(members.length - shown.length, "more member")}, on the strategy's page.`}</Text> : null}
    </Stack>
  );
}

function RunningVersion({ account, versions, onRetry }: Pick<StrategyBlocksProps, "account" | "versions" | "onRetry">) {
  const active = account.strategy?.active;
  if (!active) {
    return <Text tone="muted">The account runs no version. Take one with Switch version; a single alpha is a strategy of one member.</Text>;
  }
  const ref = versionName(active.name, active.version);
  const { data, error, slow } = versions.members;
  if (data?.ref === ref) {
    return <Members members={data.members} />;
  }
  return error ? (
    <Notice tone="danger" title="The members did not load" action={{ label: "Try again", onPress: () => onRetry("members") }}>
      {error.message}
    </Notice>
  ) : (
    <Skeleton label="Loading the members" shape="rows" rows={3} slow={slow} />
  );
}

function Actions({ account, versions, onRetry, onSwitch }: Omit<StrategyBlocksProps, "onOpenStrategy">) {
  const { choices, history } = versions;
  const { strategy } = account;
  // GAP: no spec says a switch needs a session; the design turns it off because the preview reads positions and orders.
  if (!account.session.present) {
    return <Text size="sm" tone="muted">Sign in on the PC before a switch: its preview reads the account's positions and orders.</Text>;
  }
  // GAP: Spec 40 section 10.2 does not say what Roll back means while a change waits for its bar (the version
  // before the running one may be the one that waits); the design turns it off until the bar.
  const waiting = Boolean(strategy?.pending);
  const back = !waiting && strategy?.active ? rollbackTarget(history.data ?? []) : null;
  const backText = waiting
    ? "Roll back is off while a change waits for its bar. "
    : back
      ? `Roll back returns to ${versionName(back.strategy, back.version)}. `
      : history.data
        ? "No earlier version to roll back to. "
        : "";
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={2} align="center" wrap>
        <Select
          inline
          searchable
          label="Switch version"
          value=""
          placeholder="Choose"
          options={versionOptions(choices.data ?? [], strategy)}
          disabled={!choices.data || choices.data.length === 0}
          onChange={(value) => onSwitch(value)}
        />
        <Button variant="secondary" label="Roll back" context={account.key} popup="dialog" disabled={!back} onPress={() => onSwitch("rollback")} />
        <Button variant="secondary" label="Unassign" context={account.key} popup="dialog" disabled={!strategy?.active} onPress={() => onSwitch("none")} />
      </Stack>
      <Text size="sm" tone="muted">
        {backText}
        Each shows its gates and orders first; nothing changes until you confirm.
      </Text>
      {choices.data?.length === 0 ? <Text size="sm" tone="muted">No strategy is saved yet, so there is no version to switch to.</Text> : null}
      {choices.error && !choices.data ? (
        <Notice tone="danger" title="The strategies did not load" action={{ label: "Try again", onPress: () => onRetry("choices") }}>
          {choices.error.message}
        </Notice>
      ) : null}
    </Stack>
  );
}

function History({ rows }: { rows: AssignmentRow[] }) {
  if (rows.length === 0) {
    return <Text tone="muted">No change yet. A confirmed switch, roll back or unassign is listed here.</Text>;
  }
  return (
    <Table
      label="Version history, newest first"
      dense
      rows={rows}
      rowKey={(row: AssignmentRow) => row.preview_id}
      columns={[
        { key: "change", header: "Change", primary: true, cell: (row: AssignmentRow) => <Text weight="medium">{changeText(row)}</Text> },
        { key: "from", header: "From bar (ICT)", cell: (row) => <Text size="sm" nowrap>{`${dayText(row.effective_from)}, ${shortBarTime(row.effective_from).split(" ").pop() ?? ""}`}</Text> },
        { key: "by", header: "Confirmed (UTC)", cell: (row) => <Text size="sm" tone="muted">{`${formatDateTime(row.at)}, ${row.by}`}</Text> },
        {
          key: "gates",
          header: "Gates then",
          cell: (row) => (
            <Text size="sm" tone="muted">
              {row.gates.length === 1 && row.gates[0] ? `${gateName(row.gates[0].gate)} passed` : `${row.gates.filter((gate) => gate.ok).length} of ${row.gates.length} passed`}
            </Text>
          ),
        },
      ]}
    />
  );
}

export function StrategyCard({ account, versions, onRetry, onSwitch, onOpenStrategy }: StrategyBlocksProps) {
  const { strategy } = account;
  const active = strategy?.active;
  const pending = strategy?.pending;
  return (
    <Card title="Strategy">
      <Stack gap={3}>
        <Stack gap={1}>
          <VersionLine strategy={strategy} onOpen={active && onOpenStrategy ? () => onOpenStrategy(active.name, active.version) : undefined} />
          {active ? <Text size="sm" tone="muted">{`Runs since ${dayText(active.since)}.`}</Text> : null}
          {pending ? (
            <Text size="sm">{`Waiting: ${pendingText(strategy)?.split(" from ")[0] ?? ""}, at the bar that closes at ${barTimeText(pending.effective_from)}.`}</Text>
          ) : null}
          {account.halted && active ? <Text size="sm" weight="medium">Halted: the version is stopped with the account.</Text> : null}
        </Stack>
        <RunningVersion account={account} versions={versions} onRetry={onRetry} />
        <Actions account={account} versions={versions} onRetry={onRetry} onSwitch={onSwitch} />
      </Stack>
    </Card>
  );
}

export function HistoryCard({ versions, onRetry }: Pick<StrategyBlocksProps, "versions" | "onRetry">) {
  return (
    <Block
      title="Version history"
      noun="the version history"
      state={versions.history}
      shape="table"
      rows={3}
      onRetry={() => onRetry("history")}
      actions={(rows) => (rows.length === 0 ? null : <Text size="sm" tone="muted">{`Last ${plural(rows.length, "change")}`}</Text>)}
    >
      {(rows) => <History rows={rows} />}
    </Block>
  );
}
