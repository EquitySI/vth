import type { ReactNode } from "react";
import type { AgentStatus } from "../../design/contract/agents";
import type { ScreenState } from "../../design/contract/common";
import {
  Avatar,
  Button,
  CellLine,
  CellLink,
  CellText,
  DataTable,
  Dialog,
  EmptyState,
  HarnessBadge,
  Heading,
  ListToolbar,
  Notice,
  Screen,
  SessionChoices,
  Spinner,
  Stack,
  StatusChip,
  Text,
  useColumnChoice,
  type DataColumn,
  type SessionHarness,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { EMPTY, formatAgo, plural } from "../shared/format";
import { AgentTemplates, type AgentTemplatesProps } from "./AgentTemplates";
import { HireDialog, type HireDialogProps } from "./HireDialog";
import { NewAgentDialog, type NewAgentDialogProps } from "./NewAgentDialog";
import { RenewDialog } from "./RenewDialog";
import type { AgentItem, AgentsData } from "./agentsData";
import { STATUS_ICON, STATUS_TONE, STATUS_WORD, groupsOf, isFiltered, pageOf, teamSize, type AgentSortKey, type AgentsUi } from "./agents";
import { modelText } from "./format";
import type { BotsManage } from "./manage";

// The Agents list (UX11-34, design agents, PC): one dense table on the list pattern. Agent (avatar, name, one line of what
// it does), Status (Idle, Replying, Paused, Off), Harness (its mark and the model), Last session, Sessions. The toolbar
// searches, filters by status and harness, sorts, hides the off and paused agents and groups by department; picked rows
// get a selection bar that turns them off or on. The row menu starts a session, edits, turns off or on and deletes (never
// the chief of staff). With only the chief of staff, the page is "Build your team": template agents to hire.

export interface AgentsHandlers {
  onRetry: () => void;
  onQuery: (value: string) => void;
  onSort: (key: AgentSortKey | null) => void;
  onStatus: (values: AgentStatus[]) => void;
  onHarness: (values: string[]) => void;
  onHideOff: (on: boolean) => void;
  onHidePaused: (on: boolean) => void;
  onGroup: (on: boolean) => void;
  onToggle: (id: string) => void;
  onToggleAll: (ids: string[], on: boolean) => void;
  onClearSelection: () => void;
  onMore: () => void;
  onClearFilters: () => void;
  onOpen: (id: string) => void;
  onNew: () => void;
  /** "Hire from templates": the template page above the table, once there is a team. */
  onTeam: () => void;
  onNewSession: (id: string) => void;
  onEdit: (id: string) => void;
  onTurn: (ids: string[], on: boolean) => void;
  onCloseSession: () => void;
  onConfirmRenew: () => void;
  onCloseRenew: () => void;
}

export interface RowSessionProps {
  harnesses: readonly SessionHarness[];
  onRenew: (id: string) => void;
  onNew: (id: string, harness: string) => void;
}

export interface AgentsViewProps {
  /** What the PC calls a harness; left out, its own name. */
  harnessName?: ((harness: string) => string) | undefined;
  state: ScreenState<AgentsData>;
  ui: AgentsUi;
  handlers: AgentsHandlers;
  /** The first run (only the chief of staff) and "Hire from templates" show the template page. */
  team?: (Omit<AgentTemplatesProps, "first"> & { hire: HireDialogProps | null }) | undefined;
  create?: NewAgentDialogProps | null | undefined;
  session?: RowSessionProps | undefined;
  /** The date the old Home is kept under when it is renewed. */
  until?: string | undefined;
  /** Delete and the departments' menus: the page's dialogs (`components/bots/`). */
  manage?: BotsManage | undefined;
  /** Rows being turned off or on. */
  turning?: readonly string[] | undefined;
  /** What just happened or was refused, above the list. */
  note?: ReactNode;
}

const SORT_OPTIONS = [
  { value: "", label: "Manual" },
  { value: "last", label: "Recent" },
  { value: "name", label: "Name" },
];

const STATUSES = (["idle", "replying", "paused", "off"] as const).map((value) => ({ value, label: STATUS_WORD[value] }));

const COLUMNS = [
  { id: "agent", label: "Agent", locked: true },
  { id: "status", label: "Status" },
  { id: "harness", label: "Harness" },
  { id: "last", label: "Last session" },
  { id: "sessions", label: "Sessions" },
];

const AVATAR_STATUS = { replying: "replying", off: "off" } as const;

function columnsOf(handlers: AgentsHandlers, now: Date, harnessName: (harness: string) => string): DataColumn<AgentItem>[] {
  return [
    {
      id: "agent",
      label: "Agent",
      priority: 1,
      minWidth: 260,
      sortable: true,
      primary: true,
      title: (agent) => agent.description,
      render: (agent, cell) => (
        <CellLine>
          <Avatar name={agent.name} size={24} art={agent.avatar} src={agent.picture ?? undefined} status={agent.status === "replying" || agent.status === "off" ? AVATAR_STATUS[agent.status] : undefined} />
          <CellLink keep onPress={() => handlers.onOpen(agent.id)} tab={cell.tab} label={`Open ${agent.name}`}>
            {agent.name}
          </CellLink>
          <CellText tone="muted">{agent.description}</CellText>
        </CellLine>
      ),
    },
    {
      id: "status",
      label: "Status",
      priority: 1,
      width: 120,
      sortable: true,
      render: (agent, cell) => <StatusChip label={STATUS_WORD[agent.status]} tone={STATUS_TONE[agent.status]} icon={STATUS_ICON[agent.status]} tab={cell.tab} />,
    },
    {
      id: "harness",
      label: "Harness",
      priority: 2,
      width: 190,
      sortable: true,
      title: (agent) => (agent.harness.name === null ? modelText(agent) : [...new Set([harnessName(agent.harness.name), modelText(agent, harnessName)])].join(" · ")),
      render: (agent) =>
        agent.harness.name === null ? (
          <CellText tone="muted">Chat default</CellText>
        ) : (
          <CellLine>
            <HarnessBadge harness={agent.harness.name} size={16} />
            <CellText>{modelText(agent, harnessName)}</CellText>
          </CellLine>
        ),
    },
    {
      id: "last",
      label: "Last session",
      priority: 3,
      width: 280,
      sortable: true,
      title: (agent) => (agent.latest_session ? `${agent.latest_session.title}, ${formatAgo(agent.latest_session.updated_at, now)}` : "No session yet"),
      render: (agent) =>
        agent.latest_session ? (
          <CellLine>
            <CellText>{agent.latest_session.title}</CellText>
            <CellText tone="muted">{formatAgo(agent.latest_session.updated_at, now)}</CellText>
          </CellLine>
        ) : (
          <CellText tone="muted">{EMPTY}</CellText>
        ),
    },
    { id: "sessions", label: "Sessions", align: "end", priority: 3, width: 84, sortable: true, render: (agent) => <CellText number>{agent.sessions}</CellText> },
  ];
}

const sortKeyOf = (id: string): AgentSortKey | null => (id === "agent" ? "name" : id === "status" || id === "harness" || id === "last" || id === "sessions" ? id : null);
const columnOf = (key: AgentSortKey | null): string | null => (key === "name" ? "agent" : key);

export function AgentsView(props: AgentsViewProps) {
  const { state, ui, handlers, team, manage, harnessName = (name: string) => name } = props;
  const now = useNow();
  const data = state.data;
  const loading = state.status === "loading";
  const choice = useColumnChoice("agents");
  const failed = !loading && data === null;
  const first = data !== null && teamSize(data) === 0 && team !== undefined;
  const asking = team !== undefined && (first || ui.team);
  const replying = data?.items.filter((agent) => agent.status === "replying").length ?? 0;
  const departments = new Set(data?.items.filter((agent) => agent.kind === "bot").map((agent) => agent.department).filter((id) => id !== null)).size;
  const subtitle = loading ? "Loading the agents" : data ? `${plural(data.items.length, "agent")} in ${plural(departments, "department")}${replying > 0 ? `, ${replying} replying` : ""}` : undefined;
  const harnessOptions = [...new Set((data?.items ?? []).map((agent) => agent.harness.name).filter((name): name is string => name !== null))].map((value) => ({ value, label: harnessName(value) })).sort((a, b) => a.label.localeCompare(b.label, "en"));

  const aside = (
    <>
      {state.stale && !state.error ? <Spinner label="Updating the agents" /> : null}
      {manage?.newDepartment()}
      {data && teamSize(data) > 0 ? <Button icon="bot" variant="secondary" label="Hire from templates" pressed={ui.team} onPress={handlers.onTeam} /> : null}
      <Button icon="plus" variant="primary" label="New agent" popup="dialog" onPress={handlers.onNew} />
    </>
  );

  const picked = ui.selected;
  const page = data ? pageOf(data, ui) : null;
  const rows = page?.rows ?? [];
  const toolbar = (
    <ListToolbar
      label="Search and filter the agents"
      search={{ label: "Search agents", placeholder: "Search name or what it does", value: ui.query, onChange: handlers.onQuery }}
      filters={{
        fields: [
          { id: "status", label: "Status", multi: true, options: STATUSES, values: ui.status },
          { id: "harness", label: "Harness", multi: true, options: harnessOptions, values: ui.harness },
        ],
        onChange: (field, values) => (field === "status" ? handlers.onStatus(values as AgentStatus[]) : handlers.onHarness(values)),
        onClear: handlers.onClearFilters,
      }}
      sort={{ value: ui.sort.key === null ? "" : ui.sort.key, options: SORT_OPTIONS, onChange: (value) => handlers.onSort(value === "" ? null : (value as AgentSortKey)) }}
      count={page ? (isFiltered(ui) ? `${page.matched} of ${page.total}` : plural(page.total, "agent")) : undefined}
      columns={{ items: COLUMNS, visible: choice.wanted ?? COLUMNS.map((column) => column.id), noRoom: choice.noRoom, onToggle: (id) => choice.toggle(id, COLUMNS.map((column) => column.id)), onReset: choice.reset }}
      view={[
        { id: "off", label: "Hide off agents", hint: "Leaves out the agents that are turned off.", checked: ui.hideOff, onChange: handlers.onHideOff },
        { id: "paused", label: "Hide paused agents", hint: "Leaves out the agents whose schedules are all paused.", checked: ui.hidePaused, onChange: handlers.onHidePaused },
        { id: "group", label: "Group by department", hint: "One table for each department.", checked: ui.group, onChange: handlers.onGroup },
      ]}
      selection={
        picked.length > 0
          ? {
              count: picked.length,
              actions: [
                { id: "off", label: "Turn off", icon: "stop", onPress: () => handlers.onTurn(picked, false) },
                { id: "on", label: "Turn on", icon: "play", onPress: () => handlers.onTurn(picked, true) },
              ],
              onClear: handlers.onClearSelection,
            }
          : undefined
      }
    />
  );

  const nothing = failed ? (
    <Text tone="muted">Nothing was read yet.</Text>
  ) : (
    <EmptyState icon="search" title="No agent matches" action={{ label: "Clear filters", onPress: handlers.onClearFilters, variant: "secondary" }}>
      <Text tone="muted">Change the search or a filter, or clear them to see every agent.</Text>
    </EmptyState>
  );

  const banner = failed ? (
    <Notice tone="danger" title="The agents did not load" action={{ label: "Try again", onPress: handlers.onRetry }}>
      {state.error?.message ?? "The PC did not answer."}
    </Notice>
  ) : state.stale && state.error ? (
    <Notice tone="warning" title="The agents could not be refreshed" action={{ label: "Try again", onPress: handlers.onRetry }}>
      {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at ?? new Date().toISOString(), now)}.`}
    </Notice>
  ) : null;

  const table = (list: readonly AgentItem[], label: string, last: boolean) => (
    <DataTable
      label={label}
      columns={columnsOf(handlers, now, harnessName)}
      rows={list}
      rowKey={(agent) => agent.id}
      choice={choice}
      loading={loading}
      slow={state.slow}
      banner={last ? banner : null}
      empty={nothing}
      onOpen={(agent) => handlers.onOpen(agent.id)}
      openLabel={(agent) => `Open ${agent.name}`}
      copyId={(agent) => agent.id}
      fresh={(agent) => agent.status === "replying"}
      busyRow={(agent) => (props.turning ?? []).includes(agent.id)}
      sort={{ key: columnOf(ui.sort.key), asc: ui.sort.asc, onSort: (key) => handlers.onSort(sortKeyOf(key)) }}
      selection={{
        selected: picked,
        onToggle: handlers.onToggle,
        onToggleAll: (keys, on) => handlers.onToggleAll(keys, on),
        rowLabel: (id) => `Select ${data?.items.find((agent) => agent.id === id)?.name ?? id}`,
        onClear: handlers.onClearSelection,
      }}
      rowMenu={(agent) => [
        {
          id: "agent",
          items: [
            { id: "session", label: "New session", icon: "plus", disabled: !agent.enabled },
            { id: "edit", label: "Edit", icon: "edit" },
            { id: agent.enabled ? "off" : "on", label: agent.enabled ? "Turn off" : "Turn on", icon: agent.enabled ? "stop" : "play" },
          ],
        },
        ...(agent.kind === "father" || manage === undefined ? [] : [{ id: "danger", items: [{ id: "delete", label: "Delete", icon: "trash" as const, danger: true }] }]),
      ]}
      onRowAction={(agent, action) => {
        if (action === "session") {
          handlers.onNewSession(agent.id);
        } else if (action === "edit") {
          handlers.onEdit(agent.id);
        } else if (action === "off" || action === "on") {
          handlers.onTurn([agent.id], action === "on");
        } else if (action === "delete") {
          manage?.askDelete(agent);
        }
      }}
      footer={last && page ? { total: page.matched, noun: "agents" } : undefined}
    />
  );

  const drawn = data && ui.group ? groupsOf(rows, data.departments) : [];
  // A department with no agents has no row to draw, but it is still there to rename or delete: it is listed before the
  // agents with none.
  const empty = data && ui.group && manage && !isFiltered(ui) ? data.departments.filter((department) => !drawn.some((group) => group.id === department.id)).map((department) => ({ id: department.id, title: department.name, head: null, rows: [] })) : [];
  const loose = drawn.findIndex((group) => group.id === "none");
  const groups = loose < 0 ? [...drawn, ...empty] : [...drawn.slice(0, loose), ...empty, ...drawn.slice(loose)];
  const lastTable = groups.map((group) => group.rows.length > 0).lastIndexOf(true);
  const sessionAgent = ui.sessionFor ? data?.items.find((agent) => agent.id === ui.sessionFor) : undefined;
  const list = (
    <Stack gap={2}>
      {toolbar}
      {ui.group && groups.length > 0 ? (
        <Stack gap={4}>
          {groups.map((group, at) => (
            <Stack key={group.id} gap={2}>
              <Stack direction="row" gap={3} align="center" wrap>
                <Heading level={2}>{group.title}</Heading>
                <Text size="sm" tone="muted">
                  {group.head ? `${plural(group.rows.length, "agent")} · head: ${group.head}` : plural(group.rows.length, "agent")}
                </Text>
                {manage && group.id !== "chief" && group.id !== "none" ? manage.groupMenu({ id: group.id, title: group.title, head: group.head, items: group.rows }) : null}
              </Stack>
              {group.rows.length > 0 ? table(group.rows, `Agents of ${group.title}`, at === lastTable) : <Text tone="muted">No agents in this department yet.</Text>}
            </Stack>
          ))}
        </Stack>
      ) : (
        table(rows, "Agents", true)
      )}
      {page && page.matched > rows.length ? (
        <Stack direction="row" gap={3} align="center" wrap>
          <Text tone="muted" announce>{`Showing ${rows.length} of ${page.matched} agents`}</Text>
          <Button variant="secondary" label={`Show ${Math.min(50, page.matched - rows.length)} more`} onPress={handlers.onMore} />
        </Stack>
      ) : null}
    </Stack>
  );

  return (
    <Screen title="Agents" {...(subtitle ? { subtitle } : {})} aside={aside}>
      {props.note}
      {asking && team ? (
        <Stack gap={5}>
          <AgentTemplates {...team} first={first} />
          {data ? (
            <Stack gap={2}>
              <Heading level={2}>Your team</Heading>
              {list}
            </Stack>
          ) : null}
        </Stack>
      ) : (
        list
      )}
      {team?.hire ? <HireDialog {...team.hire} /> : null}
      {props.create ? <NewAgentDialog {...props.create} /> : null}
      {sessionAgent && props.session ? (
        <Dialog title={`New session with ${sessionAgent.name}`} icon="plus" onClose={handlers.onCloseSession} actions={<Button variant="ghost" label="Cancel" onPress={handlers.onCloseSession} />}>
          <SessionChoices
            harnesses={props.session.harnesses}
            focusFirst
            onRenew={() => props.session?.onRenew(sessionAgent.id)}
            onNew={(harness) => props.session?.onNew(sessionAgent.id, harness)}
            onDone={handlers.onCloseSession}
          />
        </Dialog>
      ) : null}
      {ui.renew ? (
        <RenewDialog
          agent={data?.items.find((agent) => agent.id === ui.renew?.id)?.name ?? ""}
          until={props.until ?? ""}
          phase={ui.renew.phase}
          message={ui.renew.message}
          onConfirm={handlers.onConfirmRenew}
          onClose={handlers.onCloseRenew}
        />
      ) : null}
    </Screen>
  );
}
