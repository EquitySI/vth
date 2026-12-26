import type { ReactNode } from "react";
import type { AgentsView as AgentsData } from "../../design/contract/agents";
import type { ChatEntry } from "../../design/contract/chatList";
import type { ScreenState } from "../../design/contract/common";
import { Button, ChoiceSheet, FloatingBar, GroupList, Notice, PaneHint, Screen, Skeleton, Stack, Text } from "../../design/primitives";
import { agentLineRow } from "../feed/agentLineRow";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount } from "../shared/format";
import { AGENTS_PAGE, AGENT_ORDERS, AGENT_SHOWS, ORDER_WORD, SHOW_WORD, agentsPage, type AgentsAction, type AgentsUi } from "./list";

// The Agents list of the phone and the tablet (Spec 16 section 18.21): one list, what works or waits first. A row has the
// agent's picture with a mark while it works, its name, what it does now or its last chat, and a bell when it waits for the
// person. New agent is at the top; the filter and the search float at the bottom. With nobody but the chief of staff the
// page is Build your team.

export interface AgentsViewProps {
  state: ScreenState<AgentsData>;
  /** The chats of the computer; empty until they were read. */
  chats: readonly ChatEntry[];
  ui: AgentsUi;
  /** The agent that is open beside the list. */
  current?: string | undefined;
  /** What stands in place of the list while there is no team: Build your team. */
  team?: ReactNode | undefined;
  onUi: (action: AgentsAction) => void;
  onRetry: () => void;
  onOpen: (id: string) => void;
  onNew: () => void;
}

export function AgentsView({ state, chats, ui, current, team, onUi, onRetry, onOpen, onNew }: AgentsViewProps) {
  const now = useNow();
  const { data } = state;
  if (team !== undefined && data) {
    return (
      <Screen title="Build your team" large host>
        {team}
      </Screen>
    );
  }
  const page = data ? agentsPage(data, chats, ui) : null;
  const filtered = ui.show !== "all";
  const clear = () => onUi({ type: "clear" });

  const body = () => {
    if (state.status === "loading") {
      return <Skeleton label="Loading the agents" shape="grouped" rows={6} slow={state.slow} />;
    }
    if (!page) {
      return (
        <Notice tone="danger" title="The agents did not load" action={{ label: "Try again", onPress: onRetry }}>
          {state.error?.message ?? "The computer did not answer."}
        </Notice>
      );
    }
    return (
      <Stack gap={4}>
        {state.stale && state.error ? (
          <Notice tone="warning" title="The agents could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
            {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at, now)}.`}
          </Notice>
        ) : null}
        {filtered && page.matched > 0 ? (
          <Stack direction="row" align="center" justify="between" gap={3}>
            <Text tone="muted" announce>{`${formatCount(page.matched)} of ${formatCount(page.total)} agents`}</Text>
            <Button variant="ghost" icon="close" label="Clear filters" onPress={clear} />
          </Stack>
        ) : null}
        {page.matched === 0 ? (
          <PaneHint icon="search" title="No agent matches" action={{ label: "Clear filters", onPress: clear, variant: "secondary" }}>
            Change the search or the filters to see every agent.
          </PaneHint>
        ) : (
          <GroupList label="Agents" rows={page.rows.map((line) => agentLineRow(line, now, onOpen, current))} />
        )}
        {page.matched > page.rows.length ? (
          <>
            <Text tone="muted" announce>{`Showing ${formatCount(page.rows.length)} of ${formatCount(page.matched)} agents`}</Text>
            <Button variant="secondary" label={`Show ${Math.min(AGENTS_PAGE, page.matched - page.rows.length)} more`} onPress={() => onUi({ type: "more" })} />
          </>
        ) : null}
      </Stack>
    );
  };

  return (
    <Screen
      title="Agents"
      large
      host
      aside={<Button variant="primary" icon="plus" label="New agent" popup="dialog" onPress={onNew} />}
      dock={
        <FloatingBar
          filter={{ label: "Filter agents", on: filtered || ui.order !== "recent", onPress: () => onUi({ type: "sheet", open: true }) }}
          search={{ label: "Find an agent", value: ui.query, onChange: (value) => onUi({ type: "query", value }) }}
        />
      }
    >
      {body()}
      {ui.sheet ? (
        <ChoiceSheet
          title="Filter agents"
          fields={[
            { id: "show", label: "Show", value: ui.show, options: AGENT_SHOWS.map((value) => ({ value, label: SHOW_WORD[value] })), onChange: (value) => onUi({ type: "show", value }) },
            { id: "order", label: "Sort", value: ui.order, options: AGENT_ORDERS.map((value) => ({ value, label: ORDER_WORD[value] })), onChange: (value) => onUi({ type: "order", value }) },
          ]}
          clear={filtered ? clear : undefined}
          onClose={() => onUi({ type: "sheet", open: false })}
        />
      ) : null}
    </Screen>
  );
}
