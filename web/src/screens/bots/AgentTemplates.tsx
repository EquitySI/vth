import type { ScreenState } from "../../design/contract/common";
import type { AgentTemplate, TemplatesView } from "../../design/contract/agentTemplates";
import { AgentCard, Button, EmptyState, Grid, Heading, ListToolbar, Notice, Skeleton, Stack, Text } from "../../design/primitives";
import { plural } from "../shared/format";
import { skillWords } from "./agentsData";
import { hireable, type TeamUi } from "./team";

// The template agents (UX11-34, design agent-templates): "Build your team" on the first run, and the same list when more are hired later. A grid of
// cards, "Hire the whole team", "Pick one" (the cards are picked, then "Hire 2") and "Start with a blank agent". A role the
// app cannot give yet is shown below, greyed, with the reason and no button.

export interface TemplatesHandlers {
  onQuery: (value: string) => void;
  onPick: (on: boolean) => void;
  onToggle: (id: string) => void;
  onHireAll: () => void;
  onHirePicked: () => void;
  onBlank: () => void;
  onRetry: () => void;
}

export interface AgentTemplatesProps {
  state: ScreenState<TemplatesView>;
  ui: TeamUi;
  /** The first run: the heading says "Build your team". */
  first: boolean;
  /** Templates being hired by someone else (the chief of staff in a chat): their cards say so. */
  hiring?: readonly string[] | undefined;
  handlers: TemplatesHandlers;
}

const SKELETON = 6;

function Cards({ items, ui, hiring, handlers }: { items: readonly AgentTemplate[]; ui: TeamUi; hiring: readonly string[]; handlers: TemplatesHandlers }) {
  return (
    <Grid min={280} gap={3}>
      {items.map((entry) => (
        <AgentCard
          key={entry.id}
          name={entry.name}
          job={entry.job}
          department={entry.department}
          art={entry.avatar}
          harness={entry.harness}
          harnessName={entry.harness_name}
          model={entry.model}
          skills={skillWords(entry.skills)}
          head={entry.head}
          available={entry.available}
          reason={entry.reason}
          mode={ui.pick && entry.available ? "toggle" : "none"}
          selected={ui.picked.includes(entry.id)}
          onSelect={() => handlers.onToggle(entry.id)}
          note={hiring.includes(entry.id) ? "Hiring..." : undefined}
        />
      ))}
    </Grid>
  );
}

export function AgentTemplates({ state, ui, first, hiring = [], handlers }: AgentTemplatesProps) {
  const data = state.data;
  const items = data?.items ?? [];
  const can = hireable(items);
  const soon = items.filter((entry) => !entry.available);
  const searching = ui.query.trim() !== "";
  const heading = first ? "Build your team" : "Hire from templates";
  const lead = first ? "Each agent has a job and starts on a harness with its own skills. Hire them all, or pick the ones you want. You can change anything later." : "Pick a role to add to your team. You can change anything later.";
  const toolbar = (
    <ListToolbar
      label="Search the templates"
      search={{ label: "Search templates", placeholder: "Search role, job or department", value: ui.query, onChange: handlers.onQuery }}
      count={data ? (searching ? `${items.length} of ${data.total}` : plural(data.total, "role")) : undefined}
      selection={
        ui.pick && ui.picked.length > 0
          ? { count: ui.picked.length, actions: [{ id: "hire", label: `Hire ${ui.picked.length}`, icon: "plus", onPress: handlers.onHirePicked }], onClear: () => handlers.onPick(false) }
          : undefined
      }
    />
  );
  return (
    <Stack gap={4}>
      <Stack gap={1}>
        <Heading level={2}>{heading}</Heading>
        <Text tone="muted">{lead}</Text>
      </Stack>
      <Stack direction="row" gap={2} align="center" wrap>
        <Button label="Hire the whole team" icon="plus" disabled={can.length === 0} onPress={handlers.onHireAll} />
        <Button label="Pick one" variant="secondary" pressed={ui.pick} disabled={can.length === 0} onPress={() => handlers.onPick(!ui.pick)} />
        <Button label="Start with a blank agent" variant="link" onPress={handlers.onBlank} />
      </Stack>
      {state.status === "loading" ? (
        <Stack gap={3}>
          {toolbar}
          <Skeleton label="Loading the templates" shape="cards" rows={SKELETON} slow={state.slow} />
        </Stack>
      ) : data === null ? (
        <Notice tone="danger" title="The templates did not load" action={{ label: "Try again", onPress: handlers.onRetry }}>
          {state.error?.message ?? "The PC did not answer."}
        </Notice>
      ) : (
        <Stack gap={4}>
          {state.stale && state.error ? (
            <Notice tone="warning" title="The templates could not be refreshed" action={{ label: "Try again", onPress: handlers.onRetry }}>
              {state.error.message}
            </Notice>
          ) : null}
          {toolbar}
          {can.length === 0 && soon.length === 0 ? (
            <EmptyState icon={searching ? "search" : "check"} title={searching ? "No role matches" : "Your team is complete"} headingLevel={3}>
              <Text tone="muted">{searching ? "Change the search to see more roles." : "Every role that can be hired is on your team."}</Text>
            </EmptyState>
          ) : null}
          {can.length > 0 ? <Cards items={can} ui={ui} hiring={hiring} handlers={handlers} /> : null}
          {soon.length > 0 ? (
            <Stack gap={2}>
              <Heading level={3}>Not available yet</Heading>
              <Cards items={soon} ui={ui} hiring={hiring} handlers={handlers} />
            </Stack>
          ) : null}
        </Stack>
      )}
    </Stack>
  );
}
