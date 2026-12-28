import type { HarnessId } from "../../design/contract/chatStream";
import {
  AgentListCard,
  Button,
  EmptyState,
  FloatingBar,
  GroupCard,
  GroupList,
  Notice,
  Screen,
  Section,
  Skeleton,
  Stack,
  StatusChip,
  Text,
  type GroupRow,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, plural } from "../shared/format";
import { AgentTemplates } from "./AgentTemplates";
import type { AgentsViewProps } from "./AgentsView";
import { HireDialog } from "./HireDialog";
import { NewAgentDialog } from "./NewAgentDialog";
import type { AgentItem } from "./agentsData";
import { PAGE, STATUS_ICON, STATUS_TONE, STATUS_WORD, groupsOf, pageOf, teamSize } from "./agents";
import { modelText } from "./format";

// The Agents list below 1024 px (UX-05 A2, design agents): a search and the New agent button at the bottom, "Hire a
// template" on top, then a card for each agent by department: its mark, name, one line of what it does, the harness it
// answers with and its state in a word. A card opens the agent. A tablet shows it as the list pane beside the agent's page
// (`active`). The first run (only the chief of staff) is "Build your team", the template cards. New agent and Hire are the
// sheets the PC's dialogs become. A new session and Renew Home are on the agent's page; deleting and the departments are
// the PC's.

export interface AppAgentsViewProps extends AgentsViewProps {
  /** The agent that is open beside the list. */
  active?: string | undefined;
}

export function AppAgentsView(props: AppAgentsViewProps) {
  const { state, ui, handlers, team, active } = props;
  const now = useNow();
  const data = state.data;
  const first = data !== null && teamSize(data) === 0 && team !== undefined;
  const asking = team !== undefined && (first || ui.team);
  const page = data ? pageOf(data, ui) : null;
  const groups = data && page ? groupsOf(page.rows, data.departments) : [];

  const card = (agent: AgentItem) => (
    <AgentListCard
      key={agent.id}
      name={agent.name}
      job={agent.description}
      art={agent.avatar}
      src={agent.picture ?? undefined}
      mark={agent.status === "replying" ? "replying" : agent.status === "off" ? "off" : undefined}
      harness={agent.harness.name as HarnessId | null}
      engine={modelText(agent)}
      role={agent.kind === "father" ? "Chief of staff" : undefined}
      status={<StatusChip label={STATUS_WORD[agent.status]} tone={STATUS_TONE[agent.status]} icon={STATUS_ICON[agent.status]} />}
      current={agent.id === active}
      muted={agent.status === "off"}
      onPress={() => handlers.onOpen(agent.id)}
    />
  );
  const hire: GroupRow = {
    id: "hire",
    title: "Hire a template",
    second: "Ready-made agents with a job and their own skills.",
    onPress: handlers.onTeam,
    openLabel: "Hire a template",
  };
  const dock = <FloatingBar search={{ label: "Find an agent", value: ui.query, onChange: handlers.onQuery }} add={{ label: "New agent", onPress: handlers.onNew }} />;
  const subtitle = data ? (page && page.matched !== page.total ? `${page.matched} of ${page.total}` : plural(data.items.length, "agent")) : undefined;

  const body = () => {
    if (state.status === "loading") {
      return (
        <GroupCard>
          <Skeleton label="Loading the agents" rows={6} slow={state.slow} />
        </GroupCard>
      );
    }
    if (data === null) {
      return (
        <Notice tone="danger" title="The agents did not load" action={{ label: "Try again", onPress: handlers.onRetry }}>
          {state.error?.message ?? "The PC did not answer."}
        </Notice>
      );
    }
    if (asking && team) {
      return <AgentTemplates {...team} first={first} />;
    }
    return (
      <Stack gap={4}>
        {state.stale && state.error ? (
          <Notice tone="warning" title="The agents could not be refreshed" action={{ label: "Try again", onPress: handlers.onRetry }}>
            {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at ?? now.toISOString(), now)}.`}
          </Notice>
        ) : null}
        {props.note}
        <GroupList label="Hire" rows={[hire]} />
        {page && page.matched === 0 ? (
          <EmptyState icon="search" title="No agent matches" action={{ label: "Clear filters", onPress: handlers.onClearFilters, variant: "secondary" }}>
            <Text tone="muted">Change the search to see every agent.</Text>
          </EmptyState>
        ) : (
          groups.map((group) => (
            <Section key={group.id} label={group.title} count={group.rows.length}>
              <Stack gap={2}>{group.rows.map(card)}</Stack>
            </Section>
          ))
        )}
        {page && page.matched > page.rows.length ? (
          <>
            <Text tone="muted" announce>{`Showing ${formatCount(page.rows.length)} of ${formatCount(page.matched)} agents`}</Text>
            <Button variant="secondary" label={`Show ${Math.min(PAGE, page.matched - page.rows.length)} more`} onPress={handlers.onMore} />
          </>
        ) : null}
      </Stack>
    );
  };

  return (
    <Screen title={asking && first ? "Build your team" : "Agents"} large {...(subtitle && !asking ? { subtitle } : {})} dock={asking ? undefined : dock}>
      {body()}
      {team?.hire ? <HireDialog {...team.hire} /> : null}
      {props.create ? <NewAgentDialog {...props.create} /> : null}
    </Screen>
  );
}
