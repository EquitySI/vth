import type { HarnessRow } from "../../design/contract/settings";
import {
  BareField,
  Badge,
  CopyCode,
  DenseTable,
  HarnessBadge,
  KeyValue,
  Notice,
  RowSwitch,
  Select,
  SettingSection,
  Stack,
  Text,
  Verbatim,
  type DenseColumn,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import type { SettingsActions } from "./SettingsActions";
import { argsText, canChooseModel, harnessBadge, harnessKey, modelOptions, setCommand, turnText, type SettingsUi } from "./settings";

// Harness configuration (Spec 16 row 27, Spec 29 section 3), one line per harness. A harness can be turned on
// or off and given a default model in its row. Its program (`path`) and its arguments (`extra_args`) choose
// code that runs on the PC, so an open row shows them read only with the command to copy (rule 5).

export interface HarnessTableProps {
  rows: HarnessRow[];
  ui: SettingsUi;
  actions: SettingsActions;
  /** The harness whose row is open. */
  open: string | null;
}

function columns(ui: SettingsUi, actions: SettingsActions, now: Date): DenseColumn<HarnessRow>[] {
  const busy = (row: HarnessRow) => ui.busy.includes(harnessKey(row.name));
  return [
    {
      key: "name",
      header: "Harness",
      primary: true,
      cell: (row) => (
        <Stack direction="row" gap={2} align="center">
          <HarnessBadge harness={row.name} />
          <Verbatim>{row.name}</Verbatim>
        </Stack>
      ),
    },
    {
      key: "status",
      header: "Status",
      cell: (row) => {
        const badge = harnessBadge(row);
        return <Badge label={badge.label} tone={badge.tone} dot={badge.tone === "success"} />;
      },
    },
    {
      key: "on",
      header: "On",
      control: true,
      cell: (row) => (
        <RowSwitch
          label={`Enable ${row.name}`}
          checked={row.enabled}
          disabled={busy(row)}
          onChange={(checked) => actions.onHarnessEnabled(row.name, checked)}
        />
      ),
    },
    {
      key: "model",
      header: "Default model",
      control: true,
      cell: (row) => (
        <BareField fixed>
          <Select
            label={`Default model for ${row.name}`}
            value={row.default_model ?? ""}
            options={modelOptions(row)}
            disabled={busy(row) || !canChooseModel(row)}
            onChange={(value) => actions.onHarnessModel(row.name, value)}
          />
        </BareField>
      ),
    },
    { key: "version", header: "Version", drop: 1, cell: (row) => (busy(row) ? "Saving..." : (row.version ?? "-")) },
    {
      key: "program",
      header: "Command line",
      clip: true,
      drop: 2,
      full: (row) => [row.path ?? "Not found", ...row.extra_args].join(" "),
      cell: (row) =>
        row.path ? <Text variant="mono">{[row.path, ...row.extra_args].join(" ")}</Text> : <Text tone="muted">Not found</Text>,
    },
    { key: "turn", header: "Last turn", drop: 1, cell: (row) => turnShort(row, now) },
  ];
}

/** The newest turn without its message, which the open row gives whole. */
function turnShort(row: HarnessRow, now: Date): string {
  return turnText(row.last_turn ? { ...row.last_turn, message: null, code: null } : null, now);
}

export function HarnessTable({ rows, ui, actions, open }: HarnessTableProps) {
  const now = useNow();
  const failed = rows.filter((row) => ui.problems[harnessKey(row.name)]);
  return (
    <SettingSection
      id="harnesses"
      title="Harnesses"
      note="The agent programs vth chats with. Program and arguments run code on the PC: open a row and copy the command."
    >
      {failed.map((row) => (
        <Notice
          key={row.name}
          tone="danger"
          title={`${row.name} was not changed`}
          action={{ label: "Dismiss", onPress: () => actions.onDismiss(harnessKey(row.name)), variant: "secondary" }}
        >
          {ui.problems[harnessKey(row.name)]}
        </Notice>
      ))}
      <DenseTable
        label="Harnesses"
        columns={columns(ui, actions, now)}
        rows={rows}
        rowKey={(row) => row.name}
        onOpen={(row) => actions.onHarnessOpen(open === row.name ? null : row.name)}
        openLabel={(row) => `Commands of ${row.name}`}
        expanded={{ key: open, detail: (row) => <Detail row={row} ui={ui} actions={actions} /> }}
      />
    </SettingSection>
  );
}

function Detail({ row, ui, actions }: { row: HarnessRow; ui: SettingsUi; actions: SettingsActions }) {
  const now = useNow();
  const key = harnessKey(row.name);
  const setId = `${key}:set`;
  const loginId = `${key}:login`;
  return (
    <Stack gap={3}>
      <KeyValue
        columns={1}
        items={[
          { label: "Program", value: row.path ?? "Not found", mono: row.path !== null },
          { label: "Arguments", value: argsText(row), mono: row.extra_args.length > 0 },
          { label: "Version", value: row.version ?? "-" },
          { label: "Last turn", value: turnText(row.last_turn, now) },
        ]}
      />
      <Stack gap={1}>
        <Text size="sm" weight="medium">
          Change the program or its arguments
        </Text>
        <CopyCode
          label={`Command to set ${row.name}`}
          value={setCommand(row)}
          copied={ui.copied === setId}
          onCopy={() => actions.onCopy(setId, setCommand(row))}
        />
      </Stack>
      {row.login_hint ? (
        <Stack gap={1}>
          <Text size="sm" weight="medium">
            Sign in
          </Text>
          <CopyCode
            label={`Sign-in command for ${row.name}`}
            value={row.login_hint}
            copied={ui.copied === loginId}
            onCopy={() => actions.onCopy(loginId, row.login_hint ?? "")}
          />
        </Stack>
      ) : null}
    </Stack>
  );
}
