import type { AgentTemplate } from "../../design/contract/agentTemplates";
import { Avatar, Button, Dialog, HarnessIcon, Notice, ProgressBar, RowList, Stack, Text } from "../../design/primitives";
import { harnessLabel } from "../../design/primitives/harnessicon";
import { plural } from "../shared/format";
import { PluginNeeded } from "../chat/PluginNeeded";
import type { MissingHarness } from "../chat/providers";
import type { HireUi } from "./team";

// The Hire dialog (UX11-34, design agent-hire): it lists who is hired and on which harness, then shows "Hiring 3 of 8", then "Hired 8", or
// "Hired 6, 2 failed - Try again" (only the failed ones are tried again) or, when none could be made, the reason.

export interface HireDialogProps {
  hire: HireUi;
  /** Everything the dialog may name, by id. */
  templates: readonly AgentTemplate[];
  /** Which harnesses are signed in: a role on one that is not says so. */
  notReady?: readonly string[] | undefined;
  /** The harnesses whose plugin is not on this PC: a role on one cannot be hired before it is installed. */
  missing?: readonly MissingHarness[] | undefined;
  /** Go to an address of this app (the review of such a plugin). */
  onNavigate?: ((address: string) => void) | undefined;
  onConfirm: () => void;
  onRetry: () => void;
  onClose: () => void;
  onDone: () => void;
}

const SHOWN = 8;

/** "Claude Code · Opus 5.5": the harness as the PC names it, and the model. */
const engineText = (entry: AgentTemplate): string => [entry.harness_name || harnessLabel(entry.harness), entry.model].filter((part) => part !== "").join(" · ");

export function HireDialog({ hire, templates, notReady = [], missing = [], onNavigate, onConfirm, onRetry, onClose, onDone }: HireDialogProps) {
  const chosen = hire.ids.map((id) => templates.find((entry) => entry.id === id)).filter((entry): entry is AgentTemplate => entry !== undefined);
  const shown = chosen.slice(0, SHOWN);
  const rest = chosen.length - shown.length;
  const busy = hire.phase === "hiring";
  const list = (
    <RowList
      label="Roles to hire"
      items={[
        ...shown.map((entry) => ({
          id: entry.id,
          primary: (
            <Stack direction="row" gap={3} align="center">
              <Avatar name={entry.name} size={24} art={entry.avatar} />
              <Text weight="medium">{entry.name}</Text>
            </Stack>
          ),
          trailing: (
            <Stack direction="row" gap={2} align="center">
              {hire.failed.includes(entry.id) ? <Text size="sm" tone="danger">Failed</Text> : null}
              {entry.harness === "" ? null : <HarnessIcon harness={entry.harness} size={16} decorative />}
              <Text size="sm" tone="muted">{engineText(entry)}</Text>
            </Stack>
          ),
        })),
        ...(rest > 0 ? [{ id: "more", primary: <Text size="sm" tone="muted">{`and ${rest} more`}</Text> }] : []),
      ]}
    />
  );
  const needed = missing.filter((one) => chosen.some((entry) => entry.harness === one.name));
  const warn = chosen.filter((entry) => notReady.includes(entry.harness) && !needed.some((one) => one.name === entry.harness));
  if (hire.phase === "done") {
    return (
      <Dialog title="Team hired" icon="check" onClose={onDone} actions={<Button label="Open the team" onPress={onDone} />}>
        <Stack gap={3}>
          <Text announce>{`Hired ${hire.hired}. They are in the Agents list.`}</Text>
          {list}
        </Stack>
      </Dialog>
    );
  }
  const retry = hire.phase === "partial" || hire.phase === "failed";
  const title = hire.phase === "hiring" ? "Hiring the team" : retry ? "Not everyone was hired" : chosen.length === 1 ? "Hire 1 agent" : `Hire ${chosen.length} agents`;
  return (
    <Dialog
      title={title}
      icon="bot"
      onClose={onClose}
      dismissible={!busy}
      actions={
        busy ? (
          <Button label="Hiring" busy disabled onPress={onConfirm} />
        ) : retry ? (
          <>
            <Button variant="ghost" label={hire.phase === "partial" ? "Keep the hired" : "Close"} onPress={hire.phase === "partial" ? onDone : onClose} />
            <Button label="Try again" icon="refresh" onPress={onRetry} />
          </>
        ) : (
          <>
            <Button variant="ghost" label="Cancel" onPress={onClose} />
            <Button label={chosen.length === 1 ? "Hire 1 agent" : `Hire ${chosen.length} agents`} icon="plus" onPress={onConfirm} />
          </>
        )
      }
    >
      <Stack gap={3}>
        {hire.phase === "hiring" ? (
          <Stack gap={2}>
            <Text announce>{`Hiring ${Math.min(hire.done + 1, chosen.length)} of ${chosen.length}`}</Text>
            <ProgressBar label="Hiring" value={hire.done / Math.max(1, chosen.length)} />
            {hire.slow ? <Text tone="muted">Still working...</Text> : null}
          </Stack>
        ) : null}
        {hire.phase === "partial" ? (
          <Notice tone="warning" title={`Hired ${hire.hired}, ${hire.failed.length} failed`}>
            {`${hire.message ? `${hire.message} ` : ""}Try again hires only the ones marked Failed.`}
          </Notice>
        ) : null}
        {hire.phase === "failed" ? (
          <Notice tone="danger" title="No agent could be hired">
            {hire.message ?? "The PC did not answer. Check that it runs, then try again."}
          </Notice>
        ) : null}
        {hire.phase === "confirm" ? (
          <Text tone="muted">{`${plural(chosen.length, "agent")} will join your team, each on the harness and model shown. You can change them later.`}</Text>
        ) : null}
        {list}
        {hire.phase !== "hiring" && onNavigate
          ? needed.map((one) => <PluginNeeded key={one.name} needs={chosen.filter((entry) => entry.harness === one.name).length === 1 ? "This agent" : "These agents"} missing={one} onNavigate={onNavigate} note={chosen.filter((entry) => entry.harness === one.name).map((entry) => entry.name).join(", ")} />)
          : null}
        {hire.phase === "confirm" && warn.length > 0 ? (
          <Notice tone="warning" title="A harness is not signed in">
            {`${warn.map((entry) => entry.name).join(", ")} start on a harness that is not signed in on the PC. They are hired and cannot answer until you sign in.`}
          </Notice>
        ) : null}
      </Stack>
    </Dialog>
  );
}
