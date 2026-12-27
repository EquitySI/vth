import type { ScheduleInfo } from "../../api/types";
import type { ScreenState } from "../../design/contract/common";
import { own } from "../../design/i18n";
import {
  Avatar,
  BottomSheet,
  Button,
  Dialog,
  DockCard,
  Dot,
  FloatingBar,
  GroupCard,
  GroupList,
  IdentityCard,
  Menu,
  Notice,
  Parts,
  Screen,
  Section,
  Skeleton,
  Spinner,
  Stack,
  Tabs,
  Text,
  TextArea,
  TextField,
  WideButton,
  WorkMark,
  useT,
} from "../../design/primitives";
import { ChatDialogs } from "../chat/ChatDialogs";
import { ModelSheet, type ModelStep } from "../chat/ModelSheet";
import type { RenewForm } from "../chat/chat";
import { titleText } from "../chat/format";
import type { EngineChoice } from "../chat/modelSheet";
import { engineToStart } from "../chat/newChat";
import type { Engines } from "../chat/useEngines";
import { useNow } from "../shared/clock";
import { formatAgo, plural } from "../shared/format";
import { SET_ON_COMPUTER } from "../shared/tap";
import { AgentMemoryView, type AgentMemoryViewProps } from "./AgentMemoryView";
import { AgentSettings, engineOf } from "./AgentSettings";
import { AgentSkillsView, skillsOn, type AgentSkillsViewProps } from "./AgentSkillsView";
import { AgentSoulView, isEdited, isTooLong, type AgentSoulViewProps } from "./AgentSoulView";
import { NAME_LIMIT, STATUS_TONE, STATUS_WORD, deleteText, descriptionProblem, homeOf, isLocked, nameProblem, subtitleOf, untilText, type AgentPageData, type AgentPlace } from "./page";

// The page of one agent (Spec 16 section 18.21): who it is, New chat, and two tabs. Chats has what waits for the person and
// every chat; Settings has rows that are saved when they are changed, and opens its schedules, skills, memory and soul as
// pages that lead back to it.

export interface EditForm {
  name: string;
  description: string;
  saving: boolean;
  failure: string | null;
}

export interface AgentUi {
  edit: EditForm | null;
  model: ModelStep | null;
  /** The question before Delete. */
  remove: { sending: boolean; failure: string | null } | null;
  renew: RenewForm | null;
  /** What a change that was not made says; `open`: nobody knows whether it was made. */
  failure: { open: boolean; text: string } | null;
  /** What was done, in a line. */
  done: string | null;
}

export const initialAgentUi: AgentUi = { edit: null, model: null, remove: null, renew: null, failure: null, done: null };

export interface AgentHandlers {
  onBack: () => void;
  onRetry: () => void;
  onPlace: (place: AgentPlace) => void;
  onNewChat: () => void;
  onOpenChat: (session: string) => void;
  onComputers: () => void;
  onActive: (on: boolean) => unknown;
  onUi: (part: Partial<AgentUi>) => void;
  onEngine: (next: EngineChoice) => unknown;
  onSaveEdit: () => unknown;
  onDelete: () => unknown;
  onAskRenew: () => void;
  onRenew: () => unknown;
  onRunNow: (schedule: string) => unknown;
  onOpenSchedule: (schedule: string) => void;
  onAllSchedules: () => void;
  onNewSchedule: () => void;
}

export interface AgentPageViewProps {
  state: ScreenState<AgentPageData>;
  place: AgentPlace;
  ui: AgentUi;
  engines: Engines;
  computer: string;
  /** Which side the switch Active stands on; null: as the page says. */
  active: boolean | null;
  /** The agent was made a moment ago. */
  created: boolean;
  /** The schedules that Run now is on its way for. */
  running: readonly string[];
  /** The list of the agents stands beside the page. */
  beside: boolean;
  handlers: AgentHandlers;
  skills: AgentSkillsViewProps & { onQuery: (query: string) => void };
  memory: AgentMemoryViewProps;
  soul: AgentSoulViewProps & { onSave: () => unknown; /** Drops what was typed; the page shows what it read. */ onDiscard: () => void };
}

const INNER_TITLE = { schedules: "Schedules", skills: "Skills", memory: "Memory", soul: "Soul" } as const;

const NEED = { approval: { tone: "warning", word: "Waits for you" }, failed: { tone: "danger", word: "Failed" } } as const;

function Chats({ page, onOpenChat }: { page: AgentPageData; onOpenChat: AgentHandlers["onOpenChat"] }) {
  const now = useNow();
  return (
    <Stack gap={4}>
      {page.needs.length > 0 ? (
        <Section label="Needs you" count={page.needs.length}>
          <GroupList
            label="Needs you"
            rows={page.needs.map(({ id, kind, title, at, session }) => ({
              id,
              title,
              second: <Dot tone={NEED[kind].tone} label={NEED[kind].word} />,
              time: formatAgo(at, now),
              wrap: true,
              onPress: session === null ? undefined : () => onOpenChat(session),
            }))}
          />
        </Section>
      ) : null}
      {page.chats.length === 0 ? (
        <GroupCard>
          <Text tone="muted">No chats yet. Start one with New chat.</Text>
        </GroupCard>
      ) : (
        <Section label="Chats" count={page.chats.length}>
          <GroupList
            label="Chats"
            rows={page.chats.map((chat) => ({
              id: chat.id,
              title: titleText(chat.title),
              second: plural(chat.message_count, "message"),
              mark: chat.working ? <WorkMark state="working" label="Working" /> : undefined,
              meta: chat.home && chat.title !== "Home" ? "Home" : chat.schedule_id ? "Scheduled" : undefined,
              time: formatAgo(chat.updated_at, now),
              onPress: () => onOpenChat(chat.id),
            }))}
          />
        </Section>
      )}
    </Stack>
  );
}

/** "Next in 3 h", "Paused": when a schedule of the agent runs. */
function whenOf(item: ScheduleInfo, now: Date): string {
  if (item.status === "done") {
    return "Finished, it ran once";
  }
  return item.enabled ? (item.next_run_at ? `Next ${untilText(item.next_run_at, now)}` : "Not scheduled") : "Paused";
}

function Schedules({ page, running, handlers }: { page: AgentPageData; running: readonly string[]; handlers: AgentHandlers }) {
  const now = useNow();
  const { agent, schedules } = page;
  const add = isLocked(agent) ? <Text tone="muted">{SET_ON_COMPUTER}</Text> : <Button variant="secondary" icon="plus" label="New schedule" popup="dialog" onPress={handlers.onNewSchedule} />;
  if (schedules.length === 0) {
    return (
      <Stack gap={4}>
        <GroupCard>
          <Text tone="muted">{`${own(agent.name)} runs nothing on its own yet.`}</Text>
        </GroupCard>
        {add}
      </Stack>
    );
  }
  return (
    <Stack gap={4}>
      <Section label="Schedules" count={schedules.length} link={{ label: "All schedules", onPress: handlers.onAllSchedules }}>
        <GroupList
          label="Schedules"
          rows={schedules.map((item) => {
            const runs = running.includes(item.id) || item.last_run?.status === "running";
            return {
              id: item.id,
              lead: <Dot tone={item.enabled ? "success" : "muted"} label={item.enabled ? "On" : "Paused"} bare />,
              title: own(item.name),
              second: item.trigger_text,
              meta: <Parts items={[item.kind === "command" ? "Command" : null, whenOf(item, now)]} />,
              wrap: true,
              openLabel: "Open the schedule",
              onPress: () => handlers.onOpenSchedule(item.id),
              action: runs ? (
                <Spinner label={`${own(item.name)} is running`} />
              ) : item.kind === "command" ? undefined : (
                <Button variant="secondary" size="sm" label="Run now" context={own(item.name)} disabled={!agent.enabled} onPress={() => handlers.onRunNow(item.id)} />
              ),
            };
          })}
        />
      </Section>
      {add}
    </Stack>
  );
}

function EditSheet({ form, name, onUi, onSave }: { form: EditForm; name: string; onUi: AgentHandlers["onUi"]; onSave: () => unknown }) {
  const t = useT();
  const problems = { name: nameProblem(form.name, []), description: descriptionProblem(form.description) };
  const put = (part: Partial<EditForm>) => onUi({ edit: { ...form, ...part } });
  return (
    <BottomSheet
      title="Edit agent"
      subtitle={own(name)}
      onClose={() => onUi({ edit: null })}
      dismissible={!form.saving}
      footer={<Button variant="primary" fill label="Save" busy={form.saving} disabled={problems.name !== null || problems.description !== null} onPress={onSave} />}
    >
      <Stack gap={4}>
        {form.failure ? (
          <Notice tone="danger" title="The changes were not saved">
            {form.failure}
          </Notice>
        ) : null}
        <TextField label={t("Name")} value={form.name} onChange={(value) => put({ name: value })} error={problems.name ?? undefined} disabled={form.saving} maxLength={NAME_LIMIT} />
        <TextArea label={t("What it does")} value={form.description} onChange={(value) => put({ description: value })} rows={4} error={problems.description ?? undefined} disabled={form.saving} />
      </Stack>
    </BottomSheet>
  );
}

function DeleteDialog({ page, computer, sending, failure, onClose, onDelete }: { page: AgentPageData; computer: string; sending: boolean; failure: string | null; onClose: () => void; onDelete: () => unknown }) {
  return (
    <Dialog
      title={`Delete ${own(page.agent.name)}?`}
      icon="trash"
      tone="danger"
      onClose={onClose}
      dismissible={!sending}
      actions={
        <>
          <Button variant="secondary" label="Cancel" disabled={sending} onPress={onClose} />
          <Button variant="danger" icon="trash" label="Delete" busy={sending} onPress={onDelete} />
        </>
      }
    >
      <Stack gap={3}>
        {failure ? (
          <Notice tone="danger" title="The agent was not deleted">
            {failure}
          </Notice>
        ) : null}
        <Text>{deleteText(own(page.agent.name), computer, page.schedules.length)}</Text>
      </Stack>
    </Dialog>
  );
}

export function AgentPageView(props: AgentPageViewProps) {
  const { state, place, ui, engines, computer, active, created, running, beside, handlers, skills, memory, soul } = props;
  const page = state.data;
  // A page the settings opened leads back to them; the agent's own page to the list, which a tablet has beside it.
  const inner = place === "chats" || place === "settings" ? null : place;
  const back = inner ? { label: "Settings", onPress: () => handlers.onPlace("settings") } : beside ? undefined : { label: "Agents", onPress: handlers.onBack };
  if (page === null) {
    const gone = state.error?.code === "BOT_NOT_FOUND";
    return (
      <Screen title={inner ? INNER_TITLE[inner] : "Agent"} back={back} large>
        {state.status === "loading" ? (
          <GroupCard>
            <Skeleton label="Loading the agent" rows={5} slow={state.slow} />
          </GroupCard>
        ) : (
          <Notice tone="danger" title="The agent did not load" action={{ label: "Try again", onPress: handlers.onRetry }}>
            {gone ? "It is not on the computer any more." : (state.error?.message ?? "The computer did not answer.")}
          </Notice>
        )}
      </Screen>
    );
  }
  const { agent } = page;
  const on = active ?? agent.enabled;
  const notices = (
    <>
      {ui.failure ? (
        <Notice
          tone={ui.failure.open ? "warning" : "danger"}
          title={ui.failure.open ? "Not confirmed" : "That did not work"}
          action={{ label: "Dismiss", onPress: () => handlers.onUi({ failure: null }), variant: "secondary" }}
        >
          {ui.failure.text}
        </Notice>
      ) : null}
      {state.stale && state.error ? (
        <Notice tone="warning" title="The agent could not be refreshed" action={{ label: "Try again", onPress: handlers.onRetry }}>
          {state.error.message}
        </Notice>
      ) : null}
    </>
  );
  if (inner) {
    const edited = inner === "soul" && !soul.locked && isEdited(soul.ui, soul.state.data);
    const dock =
      edited && !soul.ui.changed ? (
        <DockCard label="Unsaved changes">
          <Stack direction="row" gap={3} align="center" justify="end">
            <Button variant="ghost" label="Discard" disabled={soul.ui.saving} onPress={soul.onDiscard} />
            <Button variant="primary" label="Save" busy={soul.ui.saving} disabled={isTooLong(soul.ui)} onPress={soul.onSave} />
          </Stack>
        </DockCard>
      ) : inner === "skills" && skills.state.data !== null ? (
        <FloatingBar search={{ label: "Search skills", value: skills.query, onChange: skills.onQuery }} />
      ) : undefined;
    return (
      <Screen title={INNER_TITLE[inner]} subtitle={own(agent.name)} back={back} large dock={dock}>
        <Stack gap={4}>
          {notices}
          {inner === "schedules" ? (
            <Schedules page={page} running={running} handlers={handlers} />
          ) : inner === "skills" ? (
            <AgentSkillsView {...skills} />
          ) : inner === "memory" ? (
            <AgentMemoryView {...memory} />
          ) : (
            <AgentSoulView {...soul} />
          )}
        </Stack>
      </Screen>
    );
  }
  const harnesses = engines.harnesses ?? [];
  return (
    <>
      <Screen
        title={own(agent.name)}
        subtitle={subtitleOf(page)}
        back={back}
        large
        aside={
          homeOf(page) === null ? undefined : (
            <Menu
              label="Agent actions"
              icon="more"
              iconOnly
              look="ghost"
              align="end"
              groups={[{ id: "home", items: [{ id: "renew", label: "Renew Home", icon: "refresh", detail: "Starts Home again. It is never renamed or deleted." }] }]}
              onPick={handlers.onAskRenew}
            />
          )
        }
      >
        <Stack gap={4}>
          {created ? (
            <Notice tone="success" title={`${own(agent.name)} is ready`}>
              Say hello in a new chat, or give it a schedule.
            </Notice>
          ) : null}
          {ui.done ? (
            <Notice tone="success" title={ui.done} action={{ label: "Dismiss", onPress: () => handlers.onUi({ done: null }), variant: "secondary" }} />
          ) : null}
          {notices}
          <IdentityCard
            picture={<Avatar name={agent.name} art={agent.avatar} size={72} />}
            state={<Dot tone={STATUS_TONE[agent.status]} label={STATUS_WORD[agent.status]} />}
            text={agent.description}
            action={<Button variant="ghost" icon="edit" iconOnly label="Edit agent" onPress={() => handlers.onUi({ edit: { name: agent.name, description: agent.description, saving: false, failure: null } })} />}
          />
          {on ? (
            <WideButton label="New chat" context={own(agent.name)} icon="plus" onPress={handlers.onNewChat} />
          ) : (
            <Notice tone="warning" title={`${own(agent.name)} is off`} action={{ label: "Turn on", onPress: () => void handlers.onActive(true), variant: "secondary" }}>
              An agent that is off cannot be chatted with, and its schedules do not run.
            </Notice>
          )}
          <Tabs
            label="Agent"
            tabs={[
              { id: "chats", label: "Chats" },
              { id: "settings", label: "Settings" },
            ]}
            active={place}
            onSelect={(id) => handlers.onPlace(id as AgentPlace)}
          >
            {place === "settings" ? (
              <AgentSettings
                page={page}
                skills={skills.state.data && skillsOn(skills.state.data, skills.flips)}
                harnesses={harnesses}
                computer={computer}
                active={on}
                onModel={(model) => handlers.onUi({ model })}
                onComputers={handlers.onComputers}
                onActive={handlers.onActive}
                onPlace={handlers.onPlace}
                onDelete={() => handlers.onUi({ remove: { sending: false, failure: null } })}
              />
            ) : (
              <Chats page={page} onOpenChat={handlers.onOpenChat} />
            )}
          </Tabs>
        </Stack>
      </Screen>
      {ui.edit ? <EditSheet form={ui.edit} name={agent.name} onUi={handlers.onUi} onSave={handlers.onSaveEdit} /> : null}
      {ui.model ? (
        <ModelSheet
          key={ui.model}
          harnesses={harnesses}
          value={engineOf(harnesses, page) ?? engineToStart(harnesses, agent, { harness: null, model: null })}
          loading={engines.loading}
          start={ui.model}
          onEngine={handlers.onEngine}
          onClose={() => handlers.onUi({ model: null })}
        />
      ) : null}
      {ui.remove ? <DeleteDialog page={page} computer={computer} {...ui.remove} onClose={() => handlers.onUi({ remove: null })} onDelete={handlers.onDelete} /> : null}
      <ChatDialogs dialog={ui.renew} handlers={{ onTitle: () => undefined, onConfirm: () => void handlers.onRenew(), onClose: () => handlers.onUi({ renew: null }) }} />
    </>
  );
}
