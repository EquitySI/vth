import { SHARED_LIMIT, SKILL_LIMITS, type SkillSource } from "../../design/contract/agentSkills";
import type { ScreenState } from "../../design/contract/common";
import {
  Badge,
  Button,
  CopyCode,
  Dialog,
  EmptyState,
  Heading,
  Icon,
  Notice,
  RowList,
  RowMenu,
  RowSwitch,
  SearchField,
  Segmented,
  Skeleton,
  SkillFile,
  Stack,
  Text,
  TextField,
  type IconName,
} from "../../design/primitives";
import {
  FILTER_WORD,
  PRECEDENCE_LINE,
  SKILL_FILTERS,
  SOURCE_WORD,
  countsLine,
  installPrompt,
  nameProblem,
  rowActions,
  skillCounts,
  visibleSkills,
  type ShareRequest,
  type SkillFilter,
  type SkillRow,
  type SkillsAction,
  type SkillsUi,
} from "./skills";

// The Skills tab of an agent (UX-08j, UX11-35, design agent-skills): every skill it can use with where it comes from (Own,
// Shared, Built in), a switch that turns it on or off for this agent ("n of N on"; a blocked one says why and cannot be
// switched on; one the agent just wrote is marked New), the source chips with a count each, a search, the SKILL.md of
// each, and a row menu to delete or share. The Install box writes the prompt that has the agent write a skill (the app has
// no install from an address). Sharing a skill with all agents, or deleting a shared one, waits for the person's yes on
// the confirm card: the one asked from the row menu, or the one the agent asked for.

export interface SkillsHandlers {
  onRetry: () => void;
  onUi: (action: SkillsAction) => void;
  onCopy: (text: string) => void;
  /** The agent's chat opens with the prompt in the composer; the person still sends it. */
  onAskNow: (prompt: string) => void;
  /** The person said yes to the open question. */
  onConfirm: () => void;
  /** The switch of a row: on or off for this agent. */
  onSwitch: (row: SkillRow, on: boolean) => void;
  /** The person's answer to the agent's own request to share or delete a shared skill. */
  onAnswer: (request: ShareRequest, yes: boolean) => void;
}

export interface AgentSkillsTabProps {
  state: ScreenState<SkillRow[]>;
  /** How many shared skills there are in all; null while unknown. */
  sharedTotal: number | null;
  /** The SKILL.md of the open row; null while it loads. */
  fileText: string | null;
  ui: SkillsUi;
  agent: string;
  handlers: SkillsHandlers;
  /** The agent's oldest request to share or delete a shared skill; null when there is none. */
  asked?: ShareRequest | null | undefined;
  /** The skills whose switch is on its way. */
  switching?: readonly string[] | undefined;
}

/** The icon before a skill's name: a skill has none of its own, so it tells the app's from a written one. */
const ROW_ICON: Record<SkillSource, IconName> = { own: "file", shared: "file", builtin: "sparkles" };
const SOURCE_ICON: Record<SkillSource, IconName> = { own: "user", shared: "layers", builtin: "puzzle" };

function Install({ agent, ui, handlers }: Pick<AgentSkillsTabProps, "agent" | "ui" | "handlers">) {
  const problem = ui.name === "" ? null : nameProblem(ui.name);
  const prompt = installPrompt(ui.name);
  return (
    <Stack gap={2}>
      <Heading level={2}>Install a skill</Heading>
      <Text tone="muted">{`There is no install from an address. Ask ${agent} to write the skill: it makes the folder and the SKILL.md itself.`}</Text>
      <TextField label="Skill name" placeholder="weekly-fee-check" value={ui.name} onChange={(value) => handlers.onUi({ type: "name", value })} mono {...(problem ? { error: problem } : {})} />
      <CopyCode
        label="Prompt to send"
        value={prompt}
        copyLabel="Copy prompt"
        wrap
        copied={ui.copied}
        onCopy={() => {
          handlers.onCopy(prompt);
          handlers.onUi({ type: "copied" });
        }}
      />
      <Stack direction="row" gap={2} align="center" wrap>
        <Button label={`Ask ${agent} now`} icon="message" disabled={nameProblem(ui.name) !== null} onPress={() => handlers.onAskNow(prompt)} />
        <Text size="sm" tone="muted">{`The description is at most ${SKILL_LIMITS.description} characters and the file at most 64 KiB.`}</Text>
      </Stack>
      <Text size="sm" tone="muted">Skills are written by the agent itself: the app has no install-from-address. When it has written one, it shows in the list marked New.</Text>
    </Stack>
  );
}

function rowOf(row: SkillRow, props: AgentSkillsTabProps) {
  const { ui, handlers } = props;
  const actions = rowActions(row);
  const open = ui.file === row.id;
  const by = row.overridden;
  const switchName = `${row.name}${row.blocked ? ", not available" : by ? `, overridden by ${SOURCE_WORD[by].toLowerCase()}` : ""}`;
  return {
    id: row.id,
    primary: (
      <Stack direction="row" gap={2} align="center" wrap>
        <Icon name={ROW_ICON[row.source]} size={16} />
        <Text weight="medium">{row.name}</Text>
        <Badge label={SOURCE_WORD[row.source]} icon={SOURCE_ICON[row.source]} quiet />
        {row.isNew ? <Badge label="New" tone="info" icon="sparkles" announce /> : null}
        {by ? <Badge label={`Overridden by ${SOURCE_WORD[by].toLowerCase()}`} tone="warning" icon="merge" quiet /> : null}
        {row.problem ? <Badge label="Invalid" tone="danger" /> : null}
      </Stack>
    ),
    secondary: row.problem ? <Text size="sm" tone="danger">{`Not used: ${row.problem}`}</Text> : (row.blocked ?? row.description),
    actionAt: "end" as const,
    action: (
      <Stack direction="row" gap={1} align="center">
        <RowSwitch
          label={switchName}
          checked={row.enabled && row.blocked === null}
          disabled={row.blocked !== null || by !== null || (props.switching ?? []).includes(row.id)}
          onChange={(next) => handlers.onSwitch(row, next)}
        />
        <SkillFile name={row.name} text={open ? (props.fileText ?? "Loading…") : ""} open={open} onOpenChange={(next) => handlers.onUi({ type: "file", id: next ? row.id : null })} />
        <RowMenu
          label={`Actions of ${row.name}${by ? `, ${SOURCE_WORD[row.source].toLowerCase()}` : ""}`}
          groups={[
            { id: "read", items: [{ id: "file", label: "Show SKILL.md", icon: "file" }, { id: "copy", label: "Copy name", icon: "copy" }] },
            ...(actions.share ? [{ id: "share", items: [{ id: "share", label: "Share with all agents", icon: "layers" as const }] }] : []),
            ...(actions.delete ? [{ id: "danger", items: [{ id: "delete", label: row.source === "shared" ? "Delete for all agents" : "Delete", icon: "trash" as const, danger: true }] }] : []),
          ]}
          onPick={(id) => {
            if (id === "file") {
              handlers.onUi({ type: "file", id: row.id });
            } else if (id === "copy") {
              handlers.onCopy(row.name);
            } else {
              handlers.onUi({ type: "ask", question: { kind: id === "share" ? "share" : "delete", id: row.id } });
            }
          }}
        />
      </Stack>
    ),
  };
}

/** The confirm card for a shared skill: share an own skill with all agents, or delete a shared one from all. */
function ShareCard({ row, props }: { row: SkillRow; props: AgentSkillsTabProps }) {
  const { ui, handlers, agent } = props;
  const close = () => handlers.onUi({ type: "ask", question: null });
  return (
    <Notice
      tone="info"
      icon="layers"
      title="Share this skill with all agents?"
      action={{ label: ui.sending ? "Sharing…" : "Share with all", onPress: handlers.onConfirm }}
      secondaryAction={{ label: "Cancel", onPress: close, variant: "ghost" }}
    >
      <Stack gap={1}>
        <Text weight="bold">
          {row.name}
        </Text>
        <Text>{row.description}</Text>
        <Text>{`The SKILL.md of ${agent} is copied to the shared skills. Every agent reads a shared skill (at most ${SHARED_LIMIT}), so it needs your yes.`}</Text>
        {ui.refusal ? <Text tone="danger">{ui.refusal}</Text> : null}
      </Stack>
    </Notice>
  );
}

/** The agent asked to add a skill to the shared ones, or to delete one from them: it waits for the person's yes. */
function AskedCard({ request, props }: { request: ShareRequest; props: AgentSkillsTabProps }) {
  const { handlers, agent } = props;
  const add = request.action === "add";
  return (
    <Notice
      tone="info"
      icon="layers"
      title={add ? "Share this skill with all agents?" : "Delete this skill from all agents?"}
      action={{ label: add ? "Share with all" : "Delete for all agents", onPress: () => handlers.onAnswer(request, true) }}
      secondaryAction={{ label: "Deny", onPress: () => handlers.onAnswer(request, false), variant: "ghost" }}
    >
      <Stack gap={1}>
        <Text>{`Asked by ${agent}`}</Text>
        <Text weight="bold">{request.skill}</Text>
        {request.description ? <Text>{request.description}</Text> : null}
        <Text>{`A shared skill is read by every agent (at most ${SHARED_LIMIT}), so it needs your yes.`}</Text>
      </Stack>
    </Notice>
  );
}

function DeleteQuestion({ row, props }: { row: SkillRow; props: AgentSkillsTabProps }) {
  const { ui, handlers, agent } = props;
  const shared = row.source === "shared";
  const close = () => handlers.onUi({ type: "ask", question: null });
  return (
    <Dialog
      title={shared ? `Delete the shared skill ${row.name}?` : `Delete ${row.name}?`}
      tone="danger"
      icon="trash"
      focusFirstAction
      onClose={close}
      dismissible={!ui.sending}
      note={ui.refusal ? <Text tone="danger">{ui.refusal}</Text> : undefined}
      actions={
        <>
          <Button variant="ghost" label="Cancel" disabled={ui.sending} onPress={close} />
          <Button variant="danger" label={shared ? "Delete for all agents" : "Delete"} icon="trash" busy={ui.sending} onPress={handlers.onConfirm} />
        </>
      }
    >
      <Text>{shared ? `Every agent loses ${row.name}, not only ${agent}. This cannot be undone.` : `The folder of ${row.name} is deleted from the files of ${agent}. This cannot be undone.`}</Text>
    </Dialog>
  );
}

export function AgentSkillsTab(props: AgentSkillsTabProps) {
  const { state, ui, agent, handlers } = props;
  if (state.status === "loading") {
    return <Skeleton label="Loading the skills" rows={8} slow={state.slow} />;
  }
  if (state.data === null) {
    return (
      <Notice tone="danger" title="The skills did not load" action={{ label: "Try again", onPress: handlers.onRetry }}>
        {state.error?.message ?? "The PC did not answer."}
      </Notice>
    );
  }
  const rows = state.data;
  const counts = skillCounts(rows);
  const found = visibleSkills(rows, ui);
  const shown = found.slice(0, ui.shown);
  const invalid = rows.filter((row) => row.problem !== null).length;
  const onlyBuiltIn = counts.own === 0 && counts.shared === 0;
  const asked = ui.question ? rows.find((row) => row.id === ui.question?.id) : undefined;
  return (
    <Stack gap={4}>
      {state.stale && state.error ? (
        <Notice tone="warning" title="The skills could not be refreshed" action={{ label: "Try again", onPress: handlers.onRetry }}>
          {state.error.message}
        </Notice>
      ) : null}
      {ui.done ? <Notice tone="success" title={ui.done} /> : null}
      {ui.refusal && ui.question === null ? (
        <Notice tone="danger" title="That did not work">
          {ui.refusal}
        </Notice>
      ) : null}
      {asked && ui.question?.kind === "share" ? <ShareCard row={asked} props={props} /> : null}
      {props.asked && ui.question === null ? <AskedCard request={props.asked} props={props} /> : null}
      <Install agent={agent} ui={ui} handlers={handlers} />
      <Stack gap={2}>
        <Heading level={2}>{`Skills of ${agent}`}</Heading>
        <Stack direction="row" gap={3} align="center" wrap>
          <SearchField label="Search skills" value={ui.query} onChange={(value) => handlers.onUi({ type: "query", value })} />
          <Segmented
            label="Source"
            size="sm"
            value={ui.source}
            onChange={(value) => handlers.onUi({ type: "source", value: value as SkillFilter })}
            options={SKILL_FILTERS.map((value) => ({ value, label: `${FILTER_WORD[value]} ${counts[value]}` }))}
          />
        </Stack>
        <Stack gap={1}>
          <Text tone="muted" size="sm" announce>
            {countsLine(counts, props.sharedTotal)}
          </Text>
          <Text tone="muted" size="sm">
            {PRECEDENCE_LINE}
          </Text>
        </Stack>
        {invalid > 0 ? (
          <Notice tone="warning" title={invalid === 1 ? "One skill is not valid" : `${invalid} skills are not valid`}>
            A skill whose SKILL.md does not parse is listed with its problem and is not given to the agent.
          </Notice>
        ) : null}
        {counts.on === 0 && !onlyBuiltIn ? <Text tone="muted">No skill is on. Switch one on to let this agent use it.</Text> : null}
        {onlyBuiltIn ? <Text tone="muted">This agent has only built-in skills. Ask it to write one of its own with the prompt above.</Text> : null}
        {rows.length === 0 ? null : found.length === 0 ? (
          <EmptyState icon="search" title="No skill matches" headingLevel={3}>
            <Text tone="muted">Change the search or the source.</Text>
          </EmptyState>
        ) : (
          <RowList label="Skills" items={shown.map((row) => rowOf(row, props))} />
        )}
        {found.length > shown.length ? (
          <Stack direction="row" gap={3} align="center">
            <Button variant="secondary" label="Show more" onPress={() => handlers.onUi({ type: "more" })} />
            <Text size="sm" tone="muted">{`${shown.length} of ${found.length} shown`}</Text>
          </Stack>
        ) : null}
      </Stack>
      {asked && ui.question?.kind === "delete" ? <DeleteQuestion row={asked} props={props} /> : null}
    </Stack>
  );
}
