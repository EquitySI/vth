import type { ReactNode } from "react";
import type { ChatSession, ChatTurn, ChatView as ChatData, HarnessChoice, PageContextChoice } from "../../design/contract/chat";
import { Button, Code, Notice, ReplyBar, Select, Stack, Text, useDevice, type MenuGroup } from "../../design/primitives";
import { utcText } from "../schedules/format";
import { useNow } from "../shared/clock";
import { ChatTranscript } from "./Transcript";
import { SEND_LIMIT, counterShown, sendProblem, type ChatUi, type LocalTurn } from "./chat";
import { itemsOf, type AddedFile } from "./client";
import { Composer } from "./Composer";
import type { OutgoingMessage } from "./composerModel";
import { authorName, elapsedText, footnoteText, isRunning, limitText, receiptText } from "./format";
import { SUGGESTIONS, transcriptOf, type TurnOverlay } from "./items";
import { engineOf, engineOptions, engineValue } from "./pickers";
import { harnessSwitched } from "../../components/chat/harness";
import { HarnessNotice } from "../../components/chat/HarnessNotice";
import type { SlashName } from "./slash";
import { useSlashContext } from "./useSlash";

// One conversation (Spec 16 section 18.24, Spec 39 section 9, UX11-22): the transcript of every row the chat has
// (the questions, the reasoning, the tool calls, the messages to other agents, the notices and the answers), and under
// it the composer (Composer.tsx): files, the follow-ups that wait, the `@` and `/` menus, the harness, the model and its
// effort, the page context and the usage ring (PC), and Send. A turn that failed ends with the reason,
// Retry and Switch harness; one that was stopped keeps what was written, greyed, and says "Stopped by you".

export interface ConversationHandlers {
  onDraft: (value: string) => void;
  /** Send the draft; a queued follow-up brings its own text. `files` are names `chat files add` stored. */
  onSend: (message?: OutgoingMessage) => void;
  /** Store a file the person attached in the open chat; left out, the composer offers no upload. */
  onUpload?: ((name: string, base64: string) => Promise<AddedFile>) | undefined;
  onStop: () => void;
  onSendAgain: () => void;
  /** The failure row's "Switch harness": the next harness that can answer. Left out, the row does not offer it. */
  onSwitchHarness?: (() => void) | undefined;
  onEngine: (value: string) => void;
  /** The reasoning level picked for the next message; "" is the harness's own. */
  onReasoning: (value: string) => void;
  /** Attach a page, or drop it with null: the address of Chat carries it. */
  onContext: (address: string | null) => void;
  /** Open another chat. */
  onOpen: (id: string) => void;
  onNavigate: (address: string) => void;
  /** An app command of the `/` menu ran, with its argument ("" when it takes none). */
  onCommand?: ((name: SlashName, arg: string) => void) | undefined;
}

export interface ConversationProps extends ConversationHandlers {
  data: ChatData;
  /** The chat that is open. */
  active: NonNullable<ChatData["active"]>;
  ui: ChatUi;
  /** The turn the chat shows: this client's, or the PC's. */
  turn: ChatTurn;
  /** The chat that is answering while this one waits. */
  elsewhere: ChatSession | null;
  /** The page attached to the next message. */
  context: string | null;
  /** Drawn open: the Attach menu, what was sent with a message; the transcript away from its end. */
  open?: { add?: boolean | undefined; sent?: string | undefined; away?: boolean | undefined } | undefined;
  /** What the PC adds under a message of the open chat. */
  after?: ((sessionId: string, message: { id: string; role: "user" | "assistant" }) => ReactNode) | undefined;
}

/** What Attach offers: this page (in the Agent Dock), then the newest runs and datasets. One page goes with a message. */
export function attachGroups(page: string | null, choices: readonly PageContextChoice[], attached: string | null): MenuGroup[] {
  const entry = (url: string, label: string, detail: string, icon: "link" | "runs" | "database") => ({
    id: url,
    label,
    detail,
    icon,
    disabled: url === attached,
  });
  const of = (kind: PageContextChoice["kind"], label: string, icon: "runs" | "database"): MenuGroup[] => {
    const items = choices.filter((item) => item.kind === kind).map((item) => entry(item.url, item.label, item.detail, icon));
    return items.length > 0 ? [{ id: kind, label, items }] : [];
  };
  return [
    ...(page ? [{ id: "page", items: [entry(page, "This page", page, "link")] }] : []),
    ...of("run", "A run", "runs"),
    ...of("dataset", "A dataset", "database"),
  ];
}

export function EngineSelect(props: {
  harnesses: readonly HarnessChoice[];
  engine: { harness: string; model: string };
  onChange: (value: string) => void;
  disabled?: boolean | undefined;
}) {
  return (
    <Select
      bare
      look="ghost"
      label="Harness and model"
      value={engineValue(props.engine)}
      options={engineOptions(props.harnesses, props.engine)}
      onChange={props.onChange}
      disabled={props.disabled}
    />
  );
}

/** Whether the harness this chat would send with can answer, and what to run when it cannot. */
export function readinessOf(data: ChatData, session: ChatSession, ui: Pick<ChatUi, "engines">) {
  const engine = engineOf(session, ui.engines);
  const choice = data.harnesses.find((entry) => entry.name === engine.harness);
  const own = engine.harness === data.harness.name;
  const ready = own ? data.harness_ready : (choice?.ready ?? true);
  return { engine, ready, loginHint: ready ? null : own ? data.harness.login_hint : (choice?.login_hint ?? null) };
}

/** The turn this window runs in the open chat, as the transcript lays it over what the PC stored. */
export function overlayOf(local: LocalTurn | null, sessionId: string, fallback: string): TurnOverlay | null {
  if (!local || local.session !== sessionId) {
    return null;
  }
  const { state, text, error } = local.turn;
  if (state === "sending" || state === "streaming" || state === "failed" || state === "cancelled") {
    return { items: local.items, text, state, error, at: local.at || fallback };
  }
  return null;
}

/** A turn that waits this long with nothing written says "Still working...". */
export const SLOW_TURN_SECONDS = 5;

export function Messages(props: ConversationProps) {
  const { data, active, ui, turn, open } = props;
  const now = useNow();
  const author = authorName(data.bots, active.session);
  const local = ui.local?.session === active.session.id ? ui.local : null;
  // `/clear` hides the rows that were there; the history is kept and a reload shows it again.
  const hidden = Math.min(ui.cleared[active.session.id] ?? 0, active.messages.length);
  const kept = hidden > 0 ? active.messages.slice(hidden) : active.messages;
  // A reply another device asked for streams in as text only.
  const elsewhere: TurnOverlay | null = !local && isRunning(turn) ? { items: [], text: turn.text, state: "streaming", error: null, at: active.session.updated_at } : null;
  const items = transcriptOf({
    messages: kept,
    stored: itemsOf(active),
    kept: ui.kept,
    overlay: overlayOf(local, active.session.id, now.toISOString()) ?? elsewhere,
    author: { id: active.session.bot_id ?? "", name: author },
    bots: data.bots,
    receipt: (id) => {
      const receipt = ui.receipts[id];
      return receipt ? receiptText(receipt) : undefined;
    },
  });
  const running = isRunning(turn);
  const head =
    active.session.schedule_run || hidden > 0 ? (
      <Stack gap={1}>
        {active.session.schedule_run ? (
          <Text size="sm" tone="muted" align="center">
            {`Run of ${active.session.schedule_run.schedule_name}, ${utcText(active.session.schedule_run.started_at)}`}
          </Text>
        ) : null}
        {hidden > 0 ? (
          <Text size="sm" tone="muted" align="center">
            {`${hidden} earlier ${hidden === 1 ? "message is" : "messages are"} hidden in this view. The history is kept.`}
          </Text>
        ) : null}
      </Stack>
    ) : null;
  const slow = local !== null && running && local.seconds >= SLOW_TURN_SECONDS && local.turn.text === "" && local.items.length === 0;
  const empty = (
    <Stack gap={4} align="center">
      <Text tone="muted" align="center">{`Ask ${author}`}</Text>
      <Stack direction="row" gap={2} justify="center" wrap>
        {SUGGESTIONS.map((text) => (
          <Button key={text} size="sm" variant="secondary" label={text} onPress={() => props.onDraft(text)} />
        ))}
      </Stack>
    </Stack>
  );
  return (
    <ChatTranscript
      items={items}
      author={author}
      now={now}
      onNavigate={props.onNavigate}
      onRetry={props.onSendAgain}
      onSwitchHarness={props.onSwitchHarness}
      busy={running}
      head={head}
      tail={
        slow ? (
          <Text size="sm" tone="muted" announce>
            Still working...
          </Text>
        ) : null
      }
      empty={empty}
      openAway={open?.away}
      openSent={open?.sent}
      after={props.after ? (message) => props.after?.(active.session.id, message) : undefined}
    />
  );
}

function Readiness({ data, active, ui, pc }: { data: ChatData; active: NonNullable<ChatData["active"]>; ui: ChatUi; pc: boolean }) {
  const bot = data.bots.find((entry) => entry.id === active.session.bot_id);
  if (bot && !bot.enabled) {
    return (
      <Notice tone="warning" title={`${bot.name} is off`}>
        An agent that is off cannot be chatted with. Turn it on in its settings on the PC; its earlier messages stay here.
      </Notice>
    );
  }
  const { engine, ready, loginHint } = readinessOf(data, active.session, ui);
  if (ready) {
    return null;
  }
  const where = pc ? "this computer" : "the PC";
  const other = pc ? ", or pick another harness below" : "";
  return (
    <Notice tone="warning" title={pc ? `Sign in to ${engine.harness} to send messages` : "Set up on your PC"}>
      {loginHint ? (
        <Stack gap={2}>
          <Text>{`The harness ${engine.harness} is not signed in on ${where}. Run this in a terminal there${other}.`}</Text>
          <Code label="Sign-in command">{loginHint}</Code>
        </Stack>
      ) : (
        <Text>{`The harness ${engine.harness} is not set up on ${where}. Install it or turn it on in Settings${other}.`}</Text>
      )}
    </Notice>
  );
}

/** The tokens the chat's last answered turn used (what it read and wrote), from what this window streamed; null when
 * the harness did not say or no turn ran here. */
export function usedTokensOf(messages: readonly { id: string; role: string }[], receipts: ChatUi["receipts"]): number | null {
  const last = [...messages].reverse().find((message) => message.role === "assistant" && receipts[message.id]?.usage);
  const usage = last ? receipts[last.id]?.usage : null;
  if (!usage || (usage.input_tokens === undefined && usage.output_tokens === undefined)) {
    return null;
  }
  return (usage.input_tokens ?? 0) + (usage.output_tokens ?? 0);
}

export function Footer(props: ConversationProps) {
  const { data, active, ui, turn, elsewhere, context, open } = props;
  const { platform } = useDevice();
  const pc = platform === "pc";
  const { session } = active;
  const author = authorName(data.bots, session);
  const bot = data.bots.find((entry) => entry.id === session.bot_id);
  const off = bot !== undefined && !bot.enabled;
  const { engine, ready } = readinessOf(data, session, ui);
  const draft = ui.drafts[session.id] ?? "";
  const running = isRunning(turn);
  const mine = ui.local?.session === session.id && running;
  const problem = sendProblem(draft);
  const notes = [
    counterShown(draft) ? (
      <Text key="counter" size="sm" tone={problem === "too-long" ? "danger" : "muted"} announce>
        {problem === "too-long" ? `${limitText(draft.length, SEND_LIMIT)}. Shorten the message to send it.` : limitText(draft.length, SEND_LIMIT)}
      </Text>
    ) : null,
    !pc && context ? (
      <Text key="app" size="sm" tone="muted">
        A page is attached from the PC only: this message is sent without it.
      </Text>
    ) : null,
  ].filter((note) => note !== null);
  const level = ui.reasonings[session.id] ?? "";
  const slash = useSlashContext({
    harness: engine.harness,
    model: engine.model,
    effort: level,
    models: data.harnesses.find((entry) => entry.name === engine.harness)?.models ?? ["default"],
    hasAgent: session.bot_id !== null,
    enabled: pc && props.onCommand !== undefined,
  });
  return (
    <>
      {elsewhere ? (
        <ReplyBar action={<Button size="sm" variant="ghost" label="Open it" onPress={() => props.onOpen(elsewhere.id)} />}>
          {`A reply is being written in "${elsewhere.title}". Wait for it, or stop it there.`}
        </ReplyBar>
      ) : running ? (
        <ReplyBar elapsed={mine && ui.local ? elapsedText(ui.local.seconds) : undefined}>
          {mine ? `${author} is replying…` : `${author} is replying to a message from another device…`}
        </ReplyBar>
      ) : null}
      <Readiness data={data} active={active} ui={ui} pc={pc} />
      <Composer
        key={session.id}
        author={author}
        draft={draft}
        onDraft={props.onDraft}
        onSend={props.onSend}
        live={mine}
        running={running}
        turnState={turn.state}
        onStop={mine ? props.onStop : undefined}
        onUpload={props.onUpload}
        pc={pc}
        off={off}
        harnesses={data.harnesses}
        engine={engine}
        level={level}
        onEngine={props.onEngine}
        onReasoning={props.onReasoning}
        bots={data.bots}
        pageContexts={data.page_contexts}
        context={context}
        onContext={props.onContext}
        onNavigate={props.onNavigate}
        usedTokens={usedTokensOf(active.messages, ui.receipts)}
        slash={slash}
        onCommand={(name, arg) => props.onCommand?.(name, arg)}
        ran={ui.ran[session.id] ?? null}
        placeholder={off ? `${author} is off` : `Ask ${author}`}
        disabled={off || !ready || elsewhere !== null}
        sendDisabled={problem === "too-long"}
        notes={notes}
        footnote={footnoteText(data.server_name, engine)}
        openAttach={open?.add}
      />
      {pc && harnessSwitched(active.messages, engine.harness, session.harness) ? <HarnessNotice harness={engine.harness} /> : null}
    </>
  );
}
