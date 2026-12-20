import type { BotSession, BotView } from "../../design/contract/bots";
import type { HarnessId } from "../../design/contract/chatStream";
import { Button, HarnessBadge, HarnessMenu, Menu, NewSessionMenu, Stack, StatusChip, Text, type SessionHarness } from "../../design/primitives";
import { AvatarField, type AvatarValue } from "../../components/bots/AvatarField";
import { STATUS_ICON, STATUS_TONE, STATUS_WORD } from "../bots/agents";
import type { AgentStatus } from "../../design/contract/agents";
import { harnessIdOf } from "../bots/agentsData";
import { useNow } from "../shared/clock";
import { formatAgo } from "../shared/format";

// The header of an agent's page on the PC (UX11-35, design agent-page): the avatar with Change (`bots avatar`), the
// harness menu that sets the agent's own harness, the model, the status; and beside the title Chat (its Home chat), New
// session (with Renew Home), the gear that opens the Settings tab and "..." with Turn off or on and Delete.

export interface AgentIdentityProps {
  bot: BotView["bot"];
  status: AgentStatus;
  avatar: AvatarValue;
  harnesses: readonly SessionHarness[];
  onAvatar: (value: AvatarValue) => Promise<unknown>;
  onHarness: (harness: HarnessId) => void;
}

const modelLine = (bot: BotView["bot"]): string => [bot.harness.model ?? "Harness default", bot.harness.reasoning].filter(Boolean).join(" · ");

export function AgentIdentity({ bot, status, avatar, harnesses, onAvatar, onHarness }: AgentIdentityProps) {
  const harness = bot.harness.name;
  const id = harnessIdOf(harness);
  return (
    <Stack direction="row" gap={4} align="center" wrap>
      <AvatarField name={bot.name} value={avatar} size={72} caption="Change" onSave={onAvatar} />
      <Stack direction="row" gap={2} align="center" wrap>
        {id ? (
          <>
            <HarnessMenu current={id} rows={harnesses} title="Default harness of this agent" onPick={onHarness} disabled={bot.kind === "father"} />
            <Text>{modelLine(bot)}</Text>
          </>
        ) : harness ? (
          <>
            <HarnessBadge harness={harness} size={20} label={`Answers with ${harness}`} />
            <Text weight="medium">{harness}</Text>
            <Text>{modelLine(bot)}</Text>
          </>
        ) : (
          <Text tone="muted">Chat default</Text>
        )}
        <StatusChip label={STATUS_WORD[status]} tone={STATUS_TONE[status]} icon={STATUS_ICON[status]} />
      </Stack>
    </Stack>
  );
}

export interface AgentAsideProps {
  bot: BotView["bot"];
  sessions: readonly BotSession[];
  harnesses: readonly SessionHarness[];
  /** Its Home chat, or a new one when it has none. */
  onChat: () => void;
  onNewSession: (harness: HarnessId) => void;
  onAskRenew: () => void;
  onOpenSession: (id: string) => void;
  onSettings: () => void;
  onTurn: (on: boolean) => void;
  onAskDelete: () => void;
}

export function AgentAside(props: AgentAsideProps) {
  const now = useNow();
  const { bot } = props;
  const home = props.sessions.some((session) => session.home);
  return (
    <>
      <Button icon="message" variant="primary" label="Chat" context={`with ${bot.name}`} disabled={!bot.enabled} onPress={props.onChat} />
      <NewSessionMenu
        harnesses={props.harnesses}
        sessions={props.sessions.map((session) => ({ id: session.id, title: session.title, when: formatAgo(session.updated_at, now), home: session.home }))}
        noRenew={!home}
        onRenew={props.onAskRenew}
        onNew={props.onNewSession}
        onOpen={props.onOpenSession}
        disabled={!bot.enabled}
      />
      <Button label="Settings" icon="settings" iconOnly variant="ghost" onPress={props.onSettings} />
      {bot.kind === "father" ? null : (
        <Menu
          label="More"
          icon="more"
          iconOnly
          look="ghost"
          align="end"
          groups={[
            { id: "state", items: [{ id: bot.enabled ? "off" : "on", label: bot.enabled ? "Turn off" : "Turn on", icon: bot.enabled ? "stop" : "play" }] },
            { id: "danger", items: [{ id: "delete", label: "Delete", icon: "trash", danger: true }] },
          ]}
          onPick={(id) => (id === "delete" ? props.onAskDelete() : props.onTurn(id === "on"))}
        />
      )}
    </>
  );
}
