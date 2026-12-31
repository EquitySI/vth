import { Avatar, GroupList, HarnessIcon, NewSessionMenu, Notice, Screen, Stack, StatusChip, Tabs, Text, type GroupRow } from "../../design/primitives";
import { STATUS_ICON, STATUS_TONE, STATUS_WORD } from "../bots/agents";
import { modelText } from "../bots/format";
import { RenewDialog } from "../bots/RenewDialog";
import { useNow } from "../shared/clock";
import { formatAgo, plural } from "../shared/format";
import { AgentHome } from "./AgentHome";
import { NeededPlugin, type AgentPageViewProps } from "./AgentPageView";
import { subtitleOf } from "./format";
import { NewChats } from "./NewChats";
import { sessionsOf } from "./botDetail";

// The agent's page below 1024 px (UX-05 A2, design agent-page): its mark and name, what it does and the harness it answers
// with, New session (a sheet that starts a session on a harness or renews Home), and three tabs: Home (what needs the
// person, Automations, the latest sessions), Sessions (every session, each opens in Chat) and Skills. Settings, the avatar
// picker, Advanced and Delete are the PC's.

type AppTab = "home" | "sessions" | "skills";

export function AppAgentPageView(props: AgentPageViewProps) {
  const { view, page, state } = props;
  const { bot } = view;
  const now = useNow();
  const sessions = sessionsOf(view.sessions);
  const tab: AppTab = props.tab === "sessions" || props.tab === "skills" ? props.tab : "home";
  const problems = [...props.problems, ...(page.problem ? [page.problem] : [])];
  const models = props.providers.find((provider) => provider.id === bot.harness.name)?.models ?? [];
  const model = models.find((entry) => entry.id === bot.harness.model)?.name ?? bot.harness.model;
  const rows: GroupRow[] = sessions.map((session) => ({
    id: session.id,
    title: session.title,
    second: `${plural(session.message_count, "message")} · ${formatAgo(session.updated_at, now)}`,
    meta: session.home && session.title !== "Home" ? "Home" : session.schedule_id ? "Scheduled" : undefined,
    onPress: () => props.onOpenSession(session.id),
    openLabel: `Open ${session.title}`,
  }));
  const body = () => {
    switch (tab) {
      case "home":
        return (
          <AgentHome
            name={bot.name}
            enabled={bot.enabled}
            needs={page.needs}
            needsState={page.needsState}
            plans={page.plans}
            sessions={view.sessions}
            running={page.running}
            onRetryNeeds={page.retryNeeds}
            onRetryPlans={page.retryPlans}
            onOpenSession={props.onOpenSession}
            onSkills={() => props.onTab("skills")}
            onRunNow={page.runNow}
            onAllSessions={() => props.onTab("sessions")}
          />
        );
      case "sessions":
        return rows.length > 0 ? <GroupList label="Sessions" rows={rows} /> : <Text tone="muted">No chat yet. Its Home chat starts when you first talk to it.</Text>;
      case "skills":
        return props.skills;
    }
  };
  return (
    <>
      <Screen title={bot.name} large back={props.onBack ? { label: "Agents", onPress: props.onBack } : undefined} subtitle={subtitleOf(bot, page.extras?.team ?? null)}>
        <Stack gap={4}>
          {props.created ? (
            <Notice tone="success" title={`${bot.name} is ready`} action={{ label: "Dismiss", onPress: props.onDismissCreated, variant: "secondary" }}>
              Say hello in its Home session, or give it a schedule from the chat.
            </Notice>
          ) : null}
          {props.avatarProblem ? (
            <Notice tone="warning" title="The picture was not kept">
              The agent was made with its generated mark. Pick the picture again on the PC.
            </Notice>
          ) : null}
          {page.notice ? (
            <Notice tone="success" title={page.notice} action={{ label: "Dismiss", onPress: () => page.setNotice(null), variant: "secondary" }}>
              {`The old Home is kept as "Home until ${props.until}".`}
            </Notice>
          ) : null}
          {problems.map((problem) => (
            <Notice key={problem} tone="danger" title="That did not work" action={{ label: "Dismiss", onPress: () => page.setProblem(null), variant: "secondary" }}>
              {problem}
            </Notice>
          ))}
          {bot.enabled ? null : (
            <Notice tone="warning" title={`${bot.name} is off`} action={{ label: "Turn on", onPress: () => props.onTurn(true), variant: "secondary" }}>
              An agent that is off cannot be chatted with, and its schedules do not fire.
            </Notice>
          )}
          {state.stale && state.error ? (
            <Notice tone="warning" title="The agent could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
              {state.error.message}
            </Notice>
          ) : null}
          <NeededPlugin {...props} />
          <NewChats changes={props.changes} />
          <Stack direction="row" gap={3} align="center">
            <Avatar name={bot.name} size={40} art={props.avatar.art} src={props.avatar.picture ?? undefined} />
            <Stack gap={1} grow>
              <Stack direction="row" gap={2} align="center" wrap>
                {bot.harness.name !== null ? <HarnessIcon harness={bot.harness.name} size={16} decorative /> : null}
                <Text>{modelText({ harness: bot.harness, model_name: model }, (name) => props.harnesses.find((row) => row.id === name)?.name ?? name)}</Text>
                <StatusChip label={STATUS_WORD[props.status]} tone={STATUS_TONE[props.status]} icon={STATUS_ICON[props.status]} />
              </Stack>
              <Text size="sm" tone="muted">
                {bot.description}
              </Text>
            </Stack>
          </Stack>
          <NewSessionMenu
            harnesses={props.harnesses}
            sessions={sessions.map((session) => ({ id: session.id, title: session.title, when: formatAgo(session.updated_at, now), home: session.home }))}
            noRenew={!sessions.some((session) => session.home)}
            onRenew={props.onAskRenew}
            onNew={props.onNewSession}
            onOpen={props.onOpenSession}
            disabled={!bot.enabled}
          />
          <Tabs
            label="Agent"
            tabs={[
              { id: "home", label: "Home" },
              { id: "sessions", label: "Sessions", count: sessions.length },
              { id: "skills", label: "Skills" },
            ]}
            active={tab}
            onSelect={(id) => props.onTab(id as AppTab)}
          >
            {body()}
          </Tabs>
        </Stack>
      </Screen>
      {props.renew ? <RenewDialog agent={bot.name} until={props.until} phase={props.renew.phase} message={props.renew.message} onConfirm={props.onConfirmRenew} onClose={props.onCloseRenew} /> : null}
    </>
  );
}
