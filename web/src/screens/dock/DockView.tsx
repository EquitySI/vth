import { useState } from "react";
import type { HarnessChoice } from "../../design/contract/chat";
import type { ScreenState } from "../../design/contract/common";
import type { DockView as DockData } from "../../design/contract/workspace";
import {
  BotAvatar,
  Button,
  Composer,
  ContextChip,
  DockFrame,
  Menu,
  Notice,
  ReplyBar,
  ReplyMessage,
  RichText,
  Select,
  Skeleton,
  Spacer,
  Text,
  useDevice,
} from "../../design/primitives";
import { harnessSwitched } from "../../components/chat/harness";
import { HarnessNotice } from "../../components/chat/HarnessNotice";
import { ReasoningSelect } from "../../components/chat/ReasoningSelect";
import { attachGroups, EngineSelect } from "../chat/Conversation";
import { Transcript } from "../chat/Transcript";
import { chatAddress } from "../chat/context";
import { FailedReplyNotice } from "../chat/FailedReplyNotice";
import { elapsedText, failedReply, footnoteText, type TurnReceipt } from "../chat/format";
import { useNow } from "../shared/clock";

// The Bot Dock (Spec 39 section 9, S-25): a bot's chat beside the page, with the same transcript, composer and
// context chips as the Chat page. On the PC the page's address, with its query string, goes along with each message
// until its chip is removed; the app's chat panel sends no page and has no harness picker (Spec 39 section 9.3).

export interface DockViewProps {
  state: ScreenState<DockData>;
  draft: string;
  onDraft: (text: string) => void;
  onSend: () => void;
  onClose: () => void;
  onSendContext: (on: boolean) => void;
  onSession: (id: string) => void;
  /** Go to a page through the app's router. With it the header offers the chat as a page and the bot's settings. */
  onNavigate?: ((address: string) => void) | undefined;
  /** Stop the reply that is being written; without it the button waits. */
  onStop?: (() => void) | undefined;
  onNewSession?: (() => void) | undefined;
  /** The choices of the harness and model dropdown; without them it names the bot's own harness. */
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
  /** The gear: the bot's settings popup. Without it the gear goes to the bot's page. */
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
  // After a reload a turn that failed is only its stored marker: it is shown as the failure it was, the way the Chat page shows it.
  const ended = data ? failedReply(data.messages) : null;
  const header = (
    <>
      <BotAvatar name={data?.bot.name ?? "Bot"} busy={busy} />
      <Text weight="bold" lines={1}>
        {data?.bot.name ?? "Bot Dock"}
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
            label="Bot settings"
            onPress={props.onSettings ?? (() => onNavigate(`/agents/${encodeURIComponent(data.bot.id)}`))}
          />
        </>
      ) : null}
      <Button size="sm" variant="ghost" icon="close" iconOnly label="Close the dock" onPress={props.onClose} />
    </>
  );
  const footer = (
    <>
      {busy && data ? (
        <ReplyBar elapsed={props.seconds === undefined ? undefined : elapsedText(props.seconds)}>{`${data.bot.name} is replying…`}</ReplyBar>
      ) : null}
      <Composer
        value={draft}
        onChange={props.onDraft}
        onSend={props.onSend}
        running={busy}
        onStop={props.onStop}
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
  return (
    <DockFrame label="Bot Dock" header={header} footer={footer} follow={data ? `${data.messages.length}:${data.turn?.text.length ?? 0}` : undefined}>
      {state.status === "loading" ? <Skeleton label="Loading messages" slow={state.slow} shape="chat" rows={2} /> : null}
      {state.status === "error" ? (
        <Notice tone="danger" title="The dock did not load">
          {state.error?.message}
        </Notice>
      ) : null}
      {props.notice ? <Notice tone="danger" title="The dock could not do that">{props.notice}</Notice> : null}
      {off ? <Notice tone="warning" title="This bot is disabled on the PC." /> : null}
      {data && data.bot.enabled && !data.harness_ready ? (
        <Notice tone="warning" title={`The harness ${harness} is not ready.`}>
          {pc ? "Pick another one below." : "Set it up on the PC."}
        </Notice>
      ) : null}
      {data && data.messages.length === 0 && !busy ? <Text tone="muted" align="center">{`Ready to chat with ${data.bot.name}`}</Text> : null}
      {data ? <Transcript messages={ended ? data.messages.slice(0, -1) : data.messages} author={data.bot.name} now={now} onNavigate={onNavigate} receipts={props.receipts} /> : null}
      {data?.turn && (data.turn.state === "failed" || data.turn.state === "cancelled") ? (
        <>
          {data.turn.text === "" ? null : (
            <ReplyMessage label={`${data.bot.name}, stopped`}>
              <RichText text={data.turn.text} onOpen={onNavigate} muted />
            </ReplyMessage>
          )}
          {data.turn.state === "failed" ? (
            <FailedReplyNotice reason={data.turn.error ?? "The harness stopped."} onSendAgain={props.onSendAgain} />
          ) : (
            <Text tone="muted" size="sm">
              Stopped before the reply was finished.
            </Text>
          )}
        </>
      ) : null}
      {ended && data?.turn?.state !== "failed" ? <FailedReplyNotice reason={ended.reason} onSendAgain={ended.asked === null ? undefined : props.onSendAgain} /> : null}
      {busy && data?.turn ? (
        <ReplyMessage label={`${data.bot.name}, now`}>
          {data.turn.text === "" ? <Text tone="muted">Working…</Text> : <RichText text={data.turn.text} onOpen={onNavigate} />}
        </ReplyMessage>
      ) : null}
    </DockFrame>
  );
}
