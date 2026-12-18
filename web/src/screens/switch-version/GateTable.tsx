import type { SlotGate } from "../../api/liveSlot";
import { Badge, Stack, Table, Text } from "../../design/primitives";
import { dayText } from "../strategy-shared/words";
import { GATE_NAME, gateProgress, gateState } from "./run";

// The gates of an alpha or a strategy on an account, as a checklist: what each has done of what it needs, the day it
// passed and, while it has not, what is missing. Every state is a word as well as a mark.

function State({ gate }: { gate: SlotGate }) {
  const state = gateState(gate);
  return state === "passed" ? (
    <Badge label="Passed" tone="success" icon="check" />
  ) : state === "partial" ? (
    <Badge label="In progress" tone="info" icon="clock" />
  ) : (
    <Badge label="Not started" tone="warning" icon="alert" />
  );
}

export function GateTable({ gates, label }: { gates: readonly SlotGate[]; label: string }) {
  return (
    <Table
      label={label}
      dense
      rows={gates}
      rowKey={(gate: SlotGate) => gate.gate}
      columns={[
        { key: "gate", header: "Gate", primary: true, keep: true, cell: (gate: SlotGate) => <Text weight="medium">{GATE_NAME[gate.gate]}</Text> },
        { key: "progress", header: "Done", cell: (gate) => <Text variant="number">{gateProgress(gate)}</Text> },
        {
          key: "state",
          header: "Result",
          cell: (gate) => (
            <Stack direction="row">
              <State gate={gate} />
            </Stack>
          ),
        },
        {
          key: "detail",
          header: "Passed on, or what is missing",
          wide: true,
          cell: (gate) => <Text size="sm" tone="muted">{gate.ok ? (gate.passed_on ? dayText(gate.passed_on) : "") : (gate.missing ?? "")}</Text>,
        },
      ]}
    />
  );
}
