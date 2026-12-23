import type { Stage, StrategyShow } from "../../design/contract/strategies";
import { Badge, Button, Card, Columns, Divider, Menu, Stack, Table, Text, type Column } from "../../design/primitives";
import { ModeBadge } from "../connectors/badges";
import { barTimeText, dayText } from "../strategy-shared/words";
import { STAGE_WORD, meetsText, stageFacts, stageState } from "./model";

// The `runs` view (Spec 16 section 18.38): the accounts and paper sessions on any version, and the stages of the
// one shown with what each still lacks. A switch is asked for here and previewed in the dialog (18.39).

export interface RunsTabProps {
  show: StrategyShow;
  /** `target` is the `assign` of the address: "NAME@V", "rollback" or "none". It opens the dialog; nothing is sent from here. */
  onSwitch: (account: string, target: string) => void;
  /** Ask for a paper session of the version shown. */
  onStartPaper: () => void;
  onNavigate: (address: string) => void;
}

type AccountRun = StrategyShow["accounts"][number];
type PaperRun = StrategyShow["paper"][number];

const PAPER_WORD = { running: "Running", paused: "Paused", stopped: "Stopped" } as const;

export function RunsTab(props: RunsTabProps) {
  return (
    <Columns
      ratio="3:2"
      main={
        <>
          <Accounts {...props} />
          <PaperSessions {...props} />
        </>
      }
      side={<Stages {...props} />}
    />
  );
}

function Accounts({ show, onSwitch, onNavigate }: RunsTabProps) {
  const { strategy, version } = show.version;
  const columns: Column<AccountRun>[] = [
    {
      key: "account",
      header: "Account",
      primary: true,
      keep: true,
      cell: (row) => (
        <Button label={row.account} context="open the account" variant="link" onPress={() => onNavigate(`/live/accounts?account=${row.account}`)} />
      ),
    },
    { key: "mode", header: "Mode", cell: (row) => <ModeBadge environment={row.environment} /> },
    { key: "version", header: "Version", cell: (row) => <Text variant="number" weight="medium">{`@${row.version}`}</Text> },
    {
      key: "state",
      header: "State",
      cell: (row) => (
        <Text size="sm">{row.state === "active" ? `Active since ${dayText(row.since)}` : `Pending, from ${barTimeText(row.since)}`}</Text>
      ),
    },
    {
      key: "actions",
      header: "Change",
      wide: true,
      keep: true,
      cell: (row) =>
        row.state === "pending" ? (
          <Text size="sm" tone="muted">At the next bar</Text>
        ) : (
          <Stack direction="row" gap={2} align="center" wrap>
            {row.version === version ? null : (
              <Button label={`Switch to @${version}`} context={row.account} variant="secondary" size="sm" popup="dialog" onPress={() => onSwitch(row.account, `${strategy}@${version}`)} />
            )}
            <Menu
              label={`More changes of ${row.account}`}
              text="More"
              look="ghost"
              align="end"
              groups={[
                {
                  id: "changes",
                  items: [
                    { id: "rollback", label: "Roll back", detail: "To the version it ran before" },
                    { id: "none", label: "Unassign", detail: "It runs no version; its positions stay" },
                  ],
                },
              ]}
              onPick={(target) => onSwitch(row.account, target)}
            />
          </Stack>
        ),
    },
  ];
  return (
    <Card title="Accounts">
      {show.accounts.length > 0 ? (
        <Table label={`Accounts on a version of ${strategy}`} columns={columns} rows={show.accounts} rowKey={(row) => `${row.account} ${row.state}`} dense />
      ) : (
        <Text tone="muted">{`No account runs a version of ${strategy}. Switch an account puts one on it.`}</Text>
      )}
    </Card>
  );
}

function PaperSessions({ show, onStartPaper, onNavigate }: RunsTabProps) {
  const { strategy } = show.version;
  const columns: Column<PaperRun>[] = [
    {
      key: "session",
      header: "Session",
      primary: true,
      keep: true,
      cell: (row) => <Button label={row.session} context="open paper trading" variant="link" onPress={() => onNavigate("/paper")} />,
    },
    { key: "version", header: "Version", cell: (row) => <Text variant="number" weight="medium">{`@${row.version}`}</Text> },
    {
      key: "state",
      header: "State",
      cell: (row) => <Badge label={PAPER_WORD[row.state]} tone={row.state === "running" ? "success" : "muted"} dot />,
    },
    { key: "since", header: "Started", cell: (row) => <Text size="sm">{dayText(row.since)}</Text> },
  ];
  return (
    <Card title="Paper sessions">
      {show.paper.length > 0 ? (
        <Table label={`Paper sessions of ${strategy}`} columns={columns} rows={show.paper} rowKey={(row) => row.session} dense />
      ) : (
        <Stack gap={2} align="start">
          <Text tone="muted">{`No paper session has run ${strategy}.`}</Text>
          <Button label="Start paper" variant="secondary" size="sm" popup="dialog" onPress={onStartPaper} />
        </Stack>
      )}
    </Card>
  );
}

function StageItem({ stage }: { stage: Stage }) {
  return (
    <Stack gap={1}>
      <Stack direction="row" gap={2} align="center" wrap>
        <Text weight="medium">{`${STAGE_WORD[stage.kind]}, ${stage.ref}`}</Text>
        <Badge label={stageState(stage)} tone={stage.last === null ? "info" : "muted"} />
      </Stack>
      <Text size="sm" tone="muted">{stageFacts(stage)}</Text>
      <Text size="sm">{meetsText(stage.meets)}</Text>
      {stage.missing.map((missing) => (
        <Text key={missing} size="sm" tone="warning">{`Still lacks: ${missing}`}</Text>
      ))}
    </Stack>
  );
}

function Stages({ show }: RunsTabProps) {
  const { version, refit_of } = show.version;
  return (
    <Card title={`Stages of @${version}`}>
      <Stack gap={2}>
        {refit_of === null ? null : (
          <Text size="sm" tone="muted">
            {`A refit inherits the paper stage, the sandbox stage and the holdout look of @${refit_of}, and needs a shadow stage in place of a new paper stage: 5 dry-run decisions on the account, every one matching its backtest (default, not validated).`}
          </Text>
        )}
        {show.stages.length > 0 ? (
          show.stages.map((stage, index) => (
            <Stack key={`${stage.kind} ${stage.ref}`} gap={2}>
              {index > 0 ? <Divider /> : null}
              <StageItem stage={stage} />
            </Stack>
          ))
        ) : (
          <Text tone="muted">{`No stage of @${version} yet. Its paper stage begins with Start paper.`}</Text>
        )}
        <Divider />
        <Text size="sm" tone="muted">
          Before a sandbox account: 14 days of paper. Before a live account: also 100 decided bars, and 7 days with 10 filled orders on a sandbox account of the venue (defaults, not validated).
        </Text>
      </Stack>
    </Card>
  );
}
