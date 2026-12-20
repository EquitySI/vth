import { useState } from "react";
import type { HarnessChoice } from "../../design/contract/chat";
import type { ScreenState } from "../../design/contract/common";
import {
  Avatar,
  Button,
  ContextChip,
  HarnessBadge,
  DockFrame,
  Menu,
  Notice,
  ReplyBar,
  Select,
  Skeleton,
  Spacer,
  Stack,
  Text,
  useDevice,
} from "../../design/primitives";
import { harnessSwitched } from "../../components/chat/harness";
import { HarnessNotice } from "../../components/chat/HarnessNotice";
import { ReasoningSelect } from "../../components/chat/ReasoningSelect";
import { attachGroups, EngineSelect } from "../chat/Conversation";
import { TranscriptRows } from "../chat/Transcript";
import { chatAddress } from "../chat/context";
import { elapsedText, footnoteText, receiptText, type TurnReceipt } from "../chat/format";
import { SUGGESTIONS, transcriptOf, type TurnOverlay } from "../chat/items";
import { followOf } from "../chat/rows";
import { useNow } from "../shared/clock";
import { SlashComposer } from "../chat/SlashComposer";
import { ranText, type SlashName } from "../chat/slash";
import { useSlashContext } from "../chat/useSlash";
import type { DockData } from "./useDock";

// The Agent Dock (Spec 39 section 9, S-25): an agent's chat beside the page, with the same transcript (UX11-22: the
// reasoning, tool calls, messages to other agents and notices of each turn as rows), composer and context chips as
// the Chat page. On the PC the page's address, with its query string, goes along with each message
// until its chip is removed; the app's chat panel sends no page and has no harness picker (Spec 39 section 9.3).

export interface DockViewProps {
  state: ScreenState<DockData>;
  draft: string;
  onDraft: (text: string) => void;
  onSend: () => void;
  onClose: () => void;
  onSendContext: (on: boolean) => void;
  onSession: (id: string) => void;
  /** Go to a page through the app's router. With it the header offers the chat as a page and the agent's settings. */
  onNavigate?: ((address: string) => void) | undefined;
  /** Stop the reply that is being written; without it the button waits. */
  onStop?: (() => void) | undefined;
  onNewSession?: (() => void) | undefined;
  /** The choices of the harness and model dropdown; without them it names the agent's own harness. */
  harnesses?: readonly HarnessChoice[] | undefined;
  /** `server_name`, for the line under the composer; not named while null. */
  serverName?: string | null | undefined;
  /** The harness and model picked for the next message, as "harness:model"; null is the session's own. Without `onEngine` the
   * dock keeps the pick itself. */
  engine?: string | null | undefined;
  onEngine?: ((value: string) => void) | undefined;
  /** The reasoning level picked for the next message ("" is the harness's own); without `onReasoning` the dock keeps it itself. */
  reasoning?: string | undefined;
  onReasoning?: ((value: string) => void) | undefined;
  /** The gear: the agent's settings popup. Without it the gear goes to the agent's page. */
  onSettings?: (() => void) | undefined;
  /** A command of the dock was refused (New session, Renew Home): the CLI's words. */
  notice?: string | null | undefined;
  /** Send the message of a reply that failed again: the turn this window streamed, or after a reload the message before the stored marker. */
  onSendAgain?: (() => void) | undefined;
  /** Renew Home (Spec 39 section 8.1): ends the Home session and starts a new one; the person confirms first. */
  onRenew?: (() => void) | undefined;
  /** The seconds of the turn that streams, and of the turns this window streamed, by the reply's id. */
  seconds?: number | undefined;
  receipts?: Readonly<Record<string, TurnReceipt>> | undefined;
  /** The dock fills the body beside the sidebar; Restore gives the page back. Without `onMaximize` there is no button (a sheet). */
  maximized?: boolean | undefined;
  onMaximize?: (() => void) | undefined;
}

export function DockView(props: DockViewProps) {
  const { state, draft, onNavigate } = props;
  const { platform } = useDevice();
  const pc = platform === "pc";
  const now = useNow();
  const [kept, setKept] = useState<string | null>(null);
  const picked = props.onEngine ? (props.engine ?? null) : kept;
  const setPicked = props.onEngine ?? setKept;
  const [keptReasoning, setKeptReasoning] = useState("");
  const level = props.onReasoning ? (props.reasoning ?? "") : keptReasoning;
  const setLevel = props.onReasoning ?? setKeptReasoning;
  const data = state.data;
  const busy = data?.turn?.state === "streaming";
  const harness = data?.bot.harness ?? "claude";
  const at = picked?.indexOf(":") ?? -1;
  const engine = picked ? { harness: picked.slice(0, at), model: picked.slice(at + 1) } : { harness, model: "default" };
  const choices = props.harnesses ?? [
    { name: harness, display_name: harness, ready: data?.harness_ready ?? true, reason: null, login_hint: null, models: ["default"] },
  ];
  const line = data?.context_line;
  const page = line?.url ?? null;
  const attached = pc && line?.on ? page : null;
  const off = data !== null && !data.bot.enabled;
  // The `/` menu: what the last command said, and how many rows `/clear` hid in this session (the history is kept).
  const [ran, setRan] = useState<string | null>(null);
  const [cleared, setCleared] = useState<{ session: string | null; count: number } | null>(null);
  const hidden = data && cleared && cleared.session === data.active_session ? Math.min(cleared.count, data.messages.length) : 0;
  const messages = data ? data.messages.slice(hidden) : [];
  const slash = useSlashContext({
    harness: engine.harness,
    model: engine.model,
    effort: level,
    models: choices.find((entry) => entry.name === engine.harness)?.models ?? ["default"],
    hasAgent: data !== null,
    enabled: pc && data !== null,
  });
  const command = (name: SlashName, arg: string) => {
    if (!data) {
      return;
    }
    setRan(ranText(name, arg, data.bot.name));
    if (name === "harness") {
      setPicked(`${arg}:default`);
    } else if (name === "model") {
      setPicked(`${engine.harness}:${arg}`);
    } else if (name === "effort") {
      setLevel(arg);
    } else if (name === "clear") {
      setCleared({ session: data.active_session, count: data.messages.length });
    } else if (name === "skills") {
      onNavigate?.(`/agents/${encodeURIComponent(data.bot.id)}?tab=skills`);
    } else if (name === "new") {
      props.onNewSession?.();
    }
  };
  const header = (
    <>
      <Avatar name={data?.bot.name ?? "Agent"} size={24} status={busy ? "replying" : off ? "off" : undefined} />
      <Text weight="bold" lines={1}>
        {data?.bot.name ?? "Agent Dock"}
      </Text>
      {data ? (
        <Select
          bare
          look="ghost"
          label="Session"
          value={data.active_session ?? ""}
          disabled={busy}
          options={data.sessions.map((session) => ({
            value: session.id,
            label: session.home ? "Home" : session.title,
            ...(session.home_until === null ? {} : { group: "History" }),
          }))}
          onChange={props.onSession}
        />
      ) : null}
      <Spacer />
      {props.onNewSession ? <Button size="sm" variant="ghost" icon="plus" iconOnly label="New session" disabled={busy} onPress={props.onNewSession} /> : null}
      {props.onRenew && data ? <Button size="sm" variant="ghost" icon="refresh" iconOnly label="Renew Home" disabled={busy} onPress={props.onRenew} /> : null}
      {data && onNavigate ? (
        <>
          <Button
            size="sm"
            variant="ghost"
            icon="external"
            iconOnly
            label="Open in Chat"
            onPress={() => onNavigate(chatAddress(data.active_session, attached))}
          />
          <Button
            size="sm"
            variant="ghost"
            icon="settings"
            iconOnly
            label="Agent settings"
            onPress={props.onSettings ?? (() => onNavigate(`/agents/${encodeURIComponent(data.bot.id)}`))}
          />
        </>
      ) : null}
      {props.onMaximize ? (
        <Button size="sm" variant="ghost" icon={props.maximized ? "minimize" : "maximize"} iconOnly label={props.maximized ? "Restore" : "Maximize"} onPress={props.onMaximize} />
      ) : null}
      <Button size="sm" variant="ghost" icon="close" iconOnly label="Close the dock" onPress={props.onClose} />
    </>
  );
  const footer = (
    <>
      {busy && data ? (
        <ReplyBar elapsed={props.seconds === undefined ? undefined : elapsedText(props.seconds)}>{`${data.bot.name} is replying…`}</ReplyBar>
      ) : null}
      <SlashComposer
        value={draft}
        onChange={props.onDraft}
        onSend={props.onSend}
        running={busy}
        onStop={props.onStop}
        slash={slash}
        onCommand={command}
        note={
          ran ? (
            <Text size="sm" tone="muted" announce>
              {ran}
            </Text>
          ) : null
        }
        placeholder={data ? `Ask ${data.bot.name}` : "Ask"}
        disabled={!data || off || !data.harness_ready}
        chips={attached ? <ContextChip address={attached} prefix="Sends the page" onOpen={onNavigate} onRemove={() => props.onSendContext(false)} /> : null}
        tools={
          pc ? (
            <>
              <Menu
                label="Attach"
                icon="plus"
                iconOnly
                look="ghost"
                side="top"
                header="One page goes with each message"
                groups={attachGroups(page, [], attached)}
                onPick={() => props.onSendContext(true)}
                disabled={!data || off || page === null}
              />
              {data && engine.harness ? <HarnessBadge harness={engine.harness} size={20} /> : null}
              {data ? <EngineSelect harnesses={choices} engine={engine} onChange={setPicked} disabled={off || busy} /> : null}
              {data ? <ReasoningSelect harness={engine.harness} model={engine.model} value={level} onChange={setLevel} disabled={off || busy} /> : null}
            </>
          ) : null
        }
        footnote={data ? footnoteText(props.serverName, engine) : undefined}
      />
      {pc && data && harnessSwitched(data.messages, engine.harness, harness) ? <HarnessNotice harness={engine.harness} /> : null}
    </>
  );
  // The rows of the turns: the PC's, the turn this window runs laid over them, and after a stop or a failure what it left.
  const turn = data?.turn ?? null;
  const overlay: TurnOverlay | null =
    data && turn ? { items: data.turn_items ?? [], text: turn.text, state: turn.state === "done" ? "streaming" : turn.state, error: turn.error, at: data.turn_at ?? now.toISOString() } : null;
  const lastReply = messages.at(-1);
  const items = data
    ? transcriptOf({
        messages,
        stored: data.items ?? [],
        kept: !turn && lastReply?.role === "assistant" && (data.turn_items?.length ?? 0) > 0 ? { [lastReply.id]: data.turn_items ?? [] } : {},
        overlay,
        author: { id: data.bot.id, name: data.bot.name },
        bots: [{ id: data.bot.id, name: data.bot.name, enabled: data.bot.enabled }],
        receipt: (id) => {
          const receipt = props.receipts?.[id];
          return receipt ? receiptText(receipt) : undefined;
        },
      })
    : [];
  const switchHarness = () => {
    const next = choices.find((entry) => entry.ready && entry.name !== engine.harness);
    if (next) {
      setPicked(`${next.name}:default`);
      setRan(`Harness switched to ${next.display_name}. Send the message again with it.`);
    } else {
      setRan("No other harness is ready on this computer.");
    }
  };
  return (
    <DockFrame label="Agent Dock" header={header} footer={footer} follow={data ? followOf(items) : undefined}>
      {state.status === "loading" ? <Skeleton label="Loading messages" slow={state.slow} shape="chat" rows={2} /> : null}
      {state.status === "error" ? (
        <Notice tone="danger" title="The dock did not load">
          {state.error?.message}
        </Notice>
      ) : null}
      {props.notice ? <Notice tone="danger" title="The dock could not do that">{props.notice}</Notice> : null}
      {off ? <Notice tone="warning" title="This agent is off on the PC." /> : null}
      {data && data.bot.enabled && !data.harness_ready ? (
        <Notice tone="warning" title={`The harness ${harness} is not ready.`}>
          {pc ? "Pick another one below." : "Set it up on the PC."}
        </Notice>
      ) : null}
      {hidden > 0 ? (
        <Text size="sm" tone="muted" align="center">
          {`${hidden} earlier ${hidden === 1 ? "message is" : "messages are"} hidden in this view. The history is kept.`}
        </Text>
      ) : null}
      {data ? (
        <TranscriptRows
          items={items}
          author={data.bot.name}
          now={now}
          onNavigate={onNavigate}
          onRetry={props.onSendAgain}
          onSwitchHarness={pc ? switchHarness : undefined}
          busy={busy}
          empty={
            busy ? null : (
              <Stack gap={3} align="center">
                <Text tone="muted" align="center">{`Ask ${data.bot.name}`}</Text>
                {off || !data.harness_ready ? null : (
                  <Stack direction="row" gap={2} justify="center" wrap>
                    {SUGGESTIONS.map((text) => (
                      <Button key={text} size="sm" variant="secondary" label={text} onPress={() => props.onDraft(text)} />
                    ))}
                  </Stack>
                )}
              </Stack>
            )
          }
        />
      ) : null}
    </DockFrame>
  );
}
