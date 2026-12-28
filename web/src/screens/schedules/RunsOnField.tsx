import { useState } from "react";
import type { BotCommand, ScheduleKind } from "../../design/contract/schedules";
import { Badge, CopyCode, Notice, Stack, Text } from "../../design/primitives";
import { copyText } from "../../design/primitives/clipboard";
import { PlacementField, PlacementReason, WORKER_STATE_LOOK, type PlaceChoice } from "../workers/parts";
import { ON_MAIN, lockedToMain, notConnectedWarning, runsOnLine, runsOnOptions, type RunsOnOption, type ScheduleNodes } from "./node";

// Runs on: the row of the schedule form that names the node a command runs on, in the look of the jobs' Run on with no
// Auto: the main first, then each worker with its state; a worker that does not take the command is off and says why. A
// line under it always says where the runs go. A command with secrets or a working folder locks it to the main. An agent
// task has a fixed line.

export interface NodesState {
  status: "idle" | "loading" | "ok" | "error";
  nodes: ScheduleNodes | null;
  message: string;
}

export const NO_NODES: NodesState = { status: "idle", nodes: null, message: "" };

export interface RunsOnFieldProps {
  scheduleKind: ScheduleKind;
  /** `main` or a worker's node id. */
  on: string;
  /** The command picked; null while none is. */
  command: BotCommand | null;
  nodes: NodesState;
  onChange: (on: string) => void;
}

/** The second line of a choice in the menu. */
function detailOf(option: RunsOnOption): string {
  if (option.on === ON_MAIN) {
    return "This machine: the scheduler runs here";
  }
  return option.reason ?? "Ready: accepts commands";
}

export function RunsOnField({ scheduleKind, on, command, nodes, onChange }: RunsOnFieldProps) {
  const [copied, setCopied] = useState(false);
  if (scheduleKind === "agent") {
    return (
      <Stack gap={1}>
        <Text weight="medium">Runs on</Text>
        <Stack direction="row" gap={2} align="center" wrap>
          <Text tone="muted">Runs on: this main. Agent tasks on a worker:</Text>
          <Badge label="Not available yet" tone="muted" icon="info" quiet />
        </Stack>
      </Stack>
    );
  }
  const locked = lockedToMain(command);
  const read = nodes.nodes ?? { main: { id: ON_MAIN, name: "" }, workers: [] };
  const options = runsOnOptions(command, read, on);
  // A schedule on a worker the list does not have (not read yet, or not paired any more) keeps naming it.
  if (!options.some((option) => option.on === on)) {
    options.push({ on, name: on, state: "checking", ok: true, selectable: true, reason: null, console: null });
  }
  const current = options.find((option) => option.on === (locked === null ? on : ON_MAIN));
  const choices: PlaceChoice[] = options.map((option) => {
    const look = option.state === "main" ? null : WORKER_STATE_LOOK[option.state];
    return {
      value: option.on,
      label: option.on !== ON_MAIN ? option.name : option.name === "" ? "This main" : `${option.name} (main)`,
      detail: detailOf(option),
      disabled: !option.selectable,
      chip: look,
    };
  });
  return (
    <Stack gap={2}>
      <PlacementField label="Runs on" value={current?.on ?? ON_MAIN} choices={choices} onChange={onChange} disabled={locked !== null} busy={nodes.status === "loading"} />
      {locked !== null || !current ? (
        <PlacementReason tone="info" text={locked ?? ""} />
      ) : (
        <PlacementReason
          tone={current.ok ? "success" : "warning"}
          text={runsOnLine(current)}
          aside={nodes.status === "error" ? `The workers could not be read: ${nodes.message.replace(/\.$/, "")}. Only this main is offered.` : null}
        />
      )}
      {current && !current.ok && current.selectable && current.state !== "main" ? <Notice tone="warning" title={notConnectedWarning(current.name, current.state)} /> : null}
      {current && !current.selectable ? (
        <Notice tone="warning" title={current.reason ?? `${current.name} cannot run this command`}>
          <Stack gap={2}>
            {current.console ? (
              <>
                <Text size="sm">{`At ${current.name}'s own console, start it with:`}</Text>
                <CopyCode label={`Command for ${current.name}'s console`} value={current.console} copied={copied} onCopy={() => void copyText(current.console ?? "").then(setCopied)} />
              </>
            ) : null}
            <Text size="sm" tone="muted">Until then every run is skipped: worker not ready. Pick this main or a ready worker to run it now.</Text>
          </Stack>
        </Notice>
      ) : null}
    </Stack>
  );
}
