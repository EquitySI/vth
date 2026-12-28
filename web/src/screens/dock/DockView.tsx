import { useState } from "react";
import type { HarnessChoice } from "../../design/contract/chat";
import type { ScreenState } from "../../design/contract/common";
import { Avatar, Button, DockFrame, DockSize, Notice, ReplyBar, Select, Skeleton, Spacer, Text, useDevice } from "../../design/primitives";
import { harnessSwitched } from "../../components/chat/harness";
import { Composer } from "../chat/Composer";
import type { AddedFile } from "../chat/client";
import type { OutgoingMessage } from "../chat/composerModel";
import { modelNameIn, usedTokensOf } from "../chat/Conversation";
import { TranscriptRows } from "../chat/Transcript";
import { chatAddress } from "../chat/context";
import { elapsedText, footnoteText, type TurnReceipt } from "../chat/format";
import { transcriptOf, withNotice, type LocalNotice, type NewNotice, type SentWith, type TurnOverlay } from "../chat/items";
import { followOf } from "../chat/rows";
import { lineOf, ranText, switchedText, type SlashName } from "../chat/slash";
import { useSlashContext } from "../chat/useSlash";
import { toErrorView } from "../shared/resource";
import { useNow } from "../shared/clock";
import type { DockData } from "./useDock";

// The Agent Dock (Spec 39 section 9, S-25): an agent's chat beside the page, with the same transcript and composer as the
// Chat page. On the PC the page's address, with its query string, goes along with each message while the Page context
// switch of the composer is on; it is never printed as a message.

export interface DockViewProps {
  state: ScreenState<DockData>;
  draft: string;
  onDraft: (text: string) => void;
  onSend: (message?: OutgoingMessage) => void;
  onClose: () => void;
  onSendContext: (on: boolean) => void;
  onSession: (id: string) => void;
  /** Go to a page through the app's router. With it the header offers the chat as a page and the agent's settings. */
  onNavigate?: ((address: string) => void) | undefined;
  /** Stop the reply that is being written; without it the button waits. */
  onStop?: (() => void) | undefined;
  onNewSession?: (() => void) | undefined;
  /** Store a file the person attached in the open session; left out, the composer offers no upload. */
  onUpload?: ((name: string, base64: string) => Promise<AddedFile>) | undefined;
  /** The files that went with the messages of this window. */
  sent?: readonly SentWith[] | undefined;
  /** "Use as the agent's default" on the row of a switched harness. */
  onDefaultHarness?: ((harness: string, model: string) => Promise<void>) | undefined;
  /** The choices of the harness menu and the model popover; without them it names the agent's own harness. */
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
  /** A command of the dock was refused (New session): the CLI's words. */
  notice?: string | null | undefined;
  /** Send the message of a reply that failed again: the turn this window streamed, or after a reload the message before the stored marker. */
  onSendAgain?: (() => void) | undefined;
  /** The seconds of the turn that streams, and of the turns this window streamed, by the reply's id. */
  seconds?: number | undefined;
  receipts?: Readonly<Record<string, TurnReceipt>> | undefined;
  /** The dock fills the body beside the sidebar; Restore gives the page back. Without `onMaximize` there is no button (a sheet). */
  maximized?: boolean | undefined;
  onMaximize?: (() => void) | undefined;
}

const NO_PAGES: readonly never[] = [];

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
  const pageOn = line?.on ?? true;
  const off = data !== null && !data.bot.enabled;
  // While the first read runs the field stays open for typing; Send waits for the session.
  const loading = data === null && state.status === "loading";
  // The rows this window adds to a session, and how many rows `/clear` hid in it (the history is kept).
  const [notices, setNotices] = useState<Record<string, LocalNotice[]>>({});
  const [cleared, setCleared] = useState<Record<string, number>>({});
  const session = data?.active_session ?? "";
  const count = data?.messages.length ?? 0;
  const hidden = Math.min(cleared[session] ?? 0, count);
  const say = (notice: Omit<NewNotice, "at">) => setNotices((all) => ({ ...all, [session]: withNotice(all[session] ?? [], { ...notice, at: now.toISOString() }, count) }));
  const nameOf = (name: string) => choices.find((entry) => entry.name === name)?.display_name || name;
  const asDefault = (name: string) => (props.onDefaultHarness ? { makeDefault: { harness: name, model: "default" } } : {});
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
    if (name === "clear") {
      setCleared((all) => ({ ...all, [session]: count }));
      setNotices((all) => ({ ...all, [session]: [] }));
    }
    say({ text: name === "harness" ? switchedText(nameOf(arg), harnessSwitched(data.messages, arg, harness)) : ranText(name, arg, data.bot.name), command: lineOf(name, arg), ...(name === "harness" ? asDefault(arg) : {}) });
    if (name === "harness") {
      setPicked(`${arg}:default`);
    } else if (name === "model") {
      setPicked(`${engine.harness}:${arg}`);
    } else if (name === "effort") {
      setLevel(arg);
    } else if (name === "skills") {
      onNavigate?.(`/agents/${encodeURIComponent(data.bot.id)}?tab=skills`);
    } else if (name === "new") {
      props.onNewSession?.();
    }
  };
  const face = data?.bots.find((bot) => bot.id === data.bot.id);
  const header = (
    <>
      <Avatar name={data?.bot.name ?? "Agent"} size={24} art={face?.avatar} src={face?.picture ?? undefined} status={busy ? "replying" : off ? "off" : undefined} />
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
      {data && onNavigate ? (
        <>
          <Button
            size="sm"
            variant="ghost"
            icon="external"
            iconOnly
            label="Open in Chat"
            onPress={() => onNavigate(chatAddress(data.active_session, pc && pageOn ? page : null))}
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
      {props.onMaximize ? <DockSize maximized={props.maximized === true} onToggle={props.onMaximize} /> : null}
      <Button size="sm" variant="ghost" icon="close" iconOnly label="Close the dock" onPress={props.onClose} />
    </>
  );
  const reason = !loading && (!data || off || !data.harness_ready) ? "This agent cannot answer now" : null;
  const footer = (
    <>
      {busy && data ? (
        <ReplyBar elapsed={props.seconds === undefined ? undefined : elapsedText(props.seconds)}>{`${data.bot.name} is replying…`}</ReplyBar>
      ) : null}
      <Composer
        author={data?.bot.name ?? "agent"}
        draft={draft}
        onDraft={props.onDraft}
        onSend={props.onSend}
        live={busy}
        running={busy}
        turnState={data?.turn?.state ?? "idle"}
        onStop={props.onStop}
        onUpload={props.onUpload}
        pc={pc}
        off={off}
        harnesses={data ? choices : []}
        engine={engine}
        level={level}
        onEngine={(value) => {
          const next = value.slice(0, value.indexOf(":"));
          setPicked(value);
          if (next !== engine.harness) {
            say({ text: switchedText(nameOf(next), harnessSwitched(data?.messages ?? [], next, harness)), ...asDefault(next) });
          }
        }}
        onReasoning={setLevel}
        bots={data?.bots ?? []}
        pageContexts={NO_PAGES}
        page={page}
        pageOn={pageOn}
        onPageOn={props.onSendContext}
        picked={null}
        onPicked={() => undefined}
        usedTokens={data ? usedTokensOf(data.messages, props.receipts ?? {}) : null}
        slash={slash}
        onCommand={command}
        session={data?.active_session ?? null}
        placeholder={pc ? `Ask ${data?.bot.name ?? "agent"}, @ to mention agents or files` : `Ask ${data?.bot.name ?? "agent"}`}
        reason={reason}
        disabled={reason !== null}
        sendDisabled={data === null}
        footnote={data ? footnoteText(props.serverName, engine) : undefined}
      />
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
        bots: data.bots.length > 0 ? data.bots : [{ id: data.bot.id, name: data.bot.name, enabled: data.bot.enabled }],
        receipt: (id) => props.receipts?.[id],
        modelName: modelNameIn(choices),
        notices: (notices[session] ?? []).map((notice) => ({ ...notice, count: notice.count - hidden })),
        sent: (props.sent ?? []).map((entry) => ({ ...entry, at: entry.at - hidden })),
      })
    : [];
  const switchHarness = () => {
    const next = choices.find((entry) => entry.ready && entry.name !== engine.harness);
    if (next) {
      setPicked(`${next.name}:default`);
      say({ text: `Harness switched to ${next.display_name}. Send the message again with it.`, ...asDefault(next.name) });
    } else {
      say({ text: "No other harness is ready on this computer." });
    }
  };
  const useAsDefault = (name: string, model: string) => {
    void props.onDefaultHarness?.(name, model).then(
      () => say({ text: `${nameOf(name)} is now the default of this agent` }),
      (error: unknown) => say({ text: toErrorView(error).message }),
    );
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
      {data ? (
        <TranscriptRows
          items={items}
          author={data.bot.name}
          now={now}
          onNavigate={onNavigate}
          onRetry={props.onSendAgain}
          onSwitchHarness={pc ? switchHarness : undefined}
          onDefaultHarness={props.onDefaultHarness ? useAsDefault : undefined}
          bots={data.bots}
          busy={busy}
          empty={
            busy ? null : <Text tone="muted" align="center">{`Ready to chat with ${data.bot.name}`}</Text>
          }
        />
      ) : null}
    </DockFrame>
  );
}
