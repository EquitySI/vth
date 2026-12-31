import { useEffect, useEffectEvent, useMemo, useRef, useState } from "react";
import type { ChatMessageRow, ChatSession, ChatTurn, ChatView as ChatData, HarnessChoice, PageContextChoice } from "../../design/contract/chat";
import { Button, Code, Notice, ReplyBar, Stack, Text, useDevice, type ReplyPicture } from "../../design/primitives";
import { utcText } from "../schedules/format";
import { useNow } from "../shared/clock";
import { ChatTranscript } from "./Transcript";
import { SEND_LIMIT, counterShown, sendProblem, type ChatUi, type LocalTurn } from "./chat";
import { missingIn, modelDetailsOf, type AddedFile } from "./client";
import { Composer } from "./Composer";
import type { OutgoingMessage } from "./composerModel";
import { authorName, elapsedText, footnoteText, isRunning, limitText, tokensOf } from "./format";
import { pictureIds, transcriptOf, type TurnOverlay } from "./items";
import { engineOf } from "./pickers";
import { PluginNeeded } from "./PluginNeeded";
import { harnessNameIn } from "./providers";
import type { SlashName } from "./slash";
import { useSlashContext } from "./useSlash";

// One conversation (Spec 16 section 18.24, Spec 39 section 9, UX11-22): the transcript of every row the chat has
// (the questions, the reasoning, the tool calls, the messages to other agents, the notices and the answers), and under
// it the composer (Composer.tsx): files, the follow-ups that wait, the `@` and `/` menus, the harness, the model and its
// effort, the page context and the usage ring (PC), and Send. A turn that failed ends with the reason,
// Retry and Switch harness; one that was stopped keeps what was written, greyed, and says "Stopped by you". A command that
// ran and a harness that was switched are rows of the transcript. The open page is a switch in the composer: it is never
// printed as a message.

export interface ConversationHandlers {
  onDraft: (value: string) => void;
  /** Send the draft; a queued follow-up brings its own text. `files` are what `chat files add` stored. */
  onSend: (message?: OutgoingMessage) => void;
  /** Store a file the person attached in the open chat; left out, the composer offers no upload. */
  onUpload?: ((name: string, base64: string) => Promise<AddedFile>) | undefined;
  /** Read the pictures of a session that its answers name. Left out, each one says "Picture not available". */
  onPictures?: ((session: string, ids: readonly string[]) => Promise<ReplyPicture[]>) | undefined;
  onStop: () => void;
  onSendAgain: () => void;
  /** The failure row's "Switch harness": the next harness that can answer. Left out, the row does not offer it. */
  onSwitchHarness?: (() => void) | undefined;
  onEngine: (value: string) => void;
  /** The reasoning level picked for the next message; "" is the harness's own. */
  onReasoning: (value: string) => void;
  /** Page context switched on or off. */
  onPageOn: (on: boolean) => void;
  /** The run or dataset that goes with the next message; null takes it away. */
  onPicked: (ref: PageContextChoice | null) => void;
  /** "Use as the agent's default" on the row of a switched harness. Left out, the row does not offer it. */
  onDefaultHarness?: ((harness: string, model: string) => void) | undefined;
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
  /** The page in the address: what the Page context switch is about. */
  context: string | null;
  /** Drawn open: the Attach menu; the transcript away from its end. */
  open?: { add?: boolean | undefined; away?: boolean | undefined } | undefined;
}

/** Whether the harness this chat would send with can answer, and what to run when it cannot. */
export function readinessOf(data: ChatData, session: ChatSession, ui: Pick<ChatUi, "engines">) {
  const engine = engineOf(session, ui.engines);
  const choice = data.harnesses.find((entry) => entry.name === engine.harness);
  const own = engine.harness === data.harness.name;
  const ready = own ? data.harness_ready : (choice?.ready ?? true);
  return { engine, ready, loginHint: ready ? null : own ? data.harness.login_hint : (choice?.login_hint ?? null), missing: missingIn(data.harnesses, engine.harness) };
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

/** The name of a model as `chat models` says it. */
export const modelNameIn =
  (harnesses: readonly HarnessChoice[]) =>
  (harness: string, model: string): string =>
    modelDetailsOf(harnesses.find((entry) => entry.name === harness)).find((entry) => entry.id === model)?.name ?? model;

const waiting = (id: string): ReplyPicture => ({ id, src: "", width: 16, height: 9, preview: "loading" });

/** The pictures the answers of a chat name, each read once; `writing` is the answer that still streams, whose pictures are
 * read when it is complete. After a lost connection they are read again with the next read of the chat. */
function usePictures(session: string, answers: readonly string[], writing: string, read: ConversationHandlers["onPictures"]): readonly ReplyPicture[] | undefined {
  const [found, setFound] = useState<ReadonlyMap<string, ReplyPicture>>(new Map());
  const asked = useRef(new Set<string>());
  const named = useMemo(() => pictureIds(answers), [answers]);
  const key = (id: string) => `${session}/${id}`;
  const load = useEffectEvent(() => {
    const ids = named.filter((id) => !asked.current.has(key(id)));
    if (!read || ids.length === 0) {
      return;
    }
    ids.forEach((id) => asked.current.add(key(id)));
    const keep = (pictures: readonly ReplyPicture[]) => setFound((old) => new Map([...old, ...pictures.map((picture) => [key(picture.id), picture] as const)]));
    read(session, ids).then(keep, () => {
      ids.forEach((id) => asked.current.delete(key(id)));
      keep(ids.map((id) => ({ ...waiting(id), preview: "failed" })));
    });
  });
  useEffect(() => load(), [session, named]);
  return useMemo(
    () => (read ? [...new Set([...named, ...pictureIds([writing])])].map((id) => found.get(`${session}/${id}`) ?? waiting(id)) : undefined),
    [read, session, named, writing, found],
  );
}

export function Messages(props: ConversationProps) {
  const { data, active, ui, turn, open } = props;
  const now = useNow();
  const harnessName = harnessNameIn(data.harnesses);
  const author = authorName(data.bots, active.session, harnessName);
  const local = ui.local?.session === active.session.id ? ui.local : null;
  // `/clear` hides the rows that were there; the history is kept and a reload shows it again.
  const hidden = Math.min(ui.cleared[active.session.id] ?? 0, active.messages.length);
  const kept = hidden > 0 ? active.messages.slice(hidden) : active.messages;
  // A turn another window sent: its rows come as they are stored, its answer when it ends.
  const elsewhere: TurnOverlay | null = !local && isRunning(turn) ? { items: [], text: turn.text, state: "streaming", error: null, at: active.session.updated_at } : null;
  const items = transcriptOf({
    messages: kept,
    stored: active.items ?? [],
    kept: ui.kept,
    overlay: overlayOf(local, active.session.id, now.toISOString()) ?? elsewhere,
    author: { id: active.session.bot_id ?? "", name: author },
    bots: data.bots,
    receipt: (id) => ui.receipts[id],
    modelName: modelNameIn(data.harnesses),
    harnessName,
    notices: (ui.notices[active.session.id] ?? []).map((notice) => ({ ...notice, count: notice.count - hidden })),
    sent: (ui.sent[active.session.id] ?? []).map((entry) => ({ ...entry, at: entry.at - hidden })),
  });
  const running = isRunning(turn);
  const partial = local && !running ? local.turn.text : "";
  const answers = useMemo(() => [...active.messages.filter((message) => message.role === "assistant").map((message) => message.content), partial], [active.messages, partial]);
  const pictures = usePictures(active.session.id, answers, running ? turn.text : "", props.onPictures);
  const opened = active.session.schedule_run;
  const head = opened ? (
    <Text size="sm" tone="muted" align="center">
      {`Opened by the schedule "${opened.schedule_name}", ${opened.trigger === "manual" ? "run by hand" : "run"} on ${utcText(opened.started_at)}.`}
    </Text>
  ) : null;
  const slow = local !== null && running && local.seconds >= SLOW_TURN_SECONDS && local.turn.text === "" && local.items.length === 0;
  const empty = (
    <Stack gap={4} align="center">
      <Text tone="muted" align="center">{`Ask ${author}`}</Text>
      <Stack direction="row" gap={2} justify="center" wrap>
        {data.suggestions.map((text) => (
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
      onDefaultHarness={props.onDefaultHarness}
      bots={data.bots}
      pictures={pictures}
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
    />
  );
}

function Readiness({ data, active, ui, pc, onNavigate }: Pick<ConversationProps, "data" | "active" | "ui" | "onNavigate"> & { pc: boolean }) {
  const bot = data.bots.find((entry) => entry.id === active.session.bot_id);
  if (bot && !bot.enabled) {
    return (
      <Notice tone="warning" title={`${bot.name} is off`}>
        An agent that is off cannot be chatted with. Turn it on in its settings on the PC; its earlier messages stay here.
      </Notice>
    );
  }
  const { engine, ready, loginHint, missing } = readinessOf(data, active.session, ui);
  if (ready) {
    return null;
  }
  if (missing) {
    return <PluginNeeded needs="This chat" missing={missing} onNavigate={onNavigate} note={pc ? "The messages above stay here. You can also pick another harness below." : "The messages above stay here."} />;
  }
  const name = harnessNameIn(data.harnesses)(engine.harness);
  const where = pc ? "this computer" : "the PC";
  const other = pc ? ", or pick another harness below" : "";
  return (
    <Notice tone="warning" title={pc ? `Sign in to ${name} to send messages` : "Set up on your PC"}>
      {loginHint ? (
        <Stack gap={2}>
          <Text>{`The harness ${name} is not signed in on ${where}. Run this in a terminal there${other}.`}</Text>
          <Code label="Sign-in command">{loginHint}</Code>
        </Stack>
      ) : (
        <Text>{`The harness ${name} is not set up on ${where}. Install it or turn it on in Settings${other}.`}</Text>
      )}
    </Notice>
  );
}

/** The tokens the chat's last answered turn used (what it read and wrote), as the PC stored them or this window saw them;
 * null when the harness did not say. */
export function usedTokensOf(messages: readonly Pick<ChatMessageRow, "id" | "role" | "usage">[], receipts: ChatUi["receipts"]): number | null {
  for (const message of [...messages].reverse()) {
    const used = message.role === "assistant" ? (tokensOf(message.usage) ?? tokensOf(receipts[message.id]?.usage)) : null;
    if (used !== null) {
      return used;
    }
  }
  return null;
}

export function Footer(props: ConversationProps) {
  const { data, active, ui, turn, elsewhere, context, open } = props;
  const { platform } = useDevice();
  const pc = platform === "pc";
  const { session } = active;
  const harnessName = harnessNameIn(data.harnesses);
  const author = authorName(data.bots, session, harnessName);
  const bot = data.bots.find((entry) => entry.id === session.bot_id);
  const off = bot !== undefined && !bot.enabled;
  const { engine, ready, missing } = readinessOf(data, session, ui);
  const draft = ui.drafts[session.id] ?? "";
  const running = isRunning(turn);
  const mine = ui.local?.session === session.id && running;
  const problem = sendProblem(draft);
  const notes = counterShown(draft)
    ? [
        <Text key="counter" size="sm" tone={problem === "too-long" ? "danger" : "muted"} announce>
          {problem === "too-long" ? `${limitText(draft.length, SEND_LIMIT)}. Shorten the message to send it.` : limitText(draft.length, SEND_LIMIT)}
        </Text>,
      ]
    : [];
  const reason = off ? `${author} is off` : missing ? "Its plugin is not installed" : !ready ? "Sign in to send" : elsewhere ? `A reply is being written in "${elsewhere.title}"` : null;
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
      <Readiness data={data} active={active} ui={ui} pc={pc} onNavigate={props.onNavigate} />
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
        page={context}
        pageOn={ui.pageOn[session.id] ?? false}
        onPageOn={props.onPageOn}
        picked={ui.refs[session.id] ?? null}
        onPicked={props.onPicked}
        usedTokens={usedTokensOf(active.messages, ui.receipts)}
        slash={slash}
        onCommand={(name, arg) => props.onCommand?.(name, arg)}
        session={session.id}
        placeholder={pc ? `Ask ${author}, @ to mention agents or files` : `Ask ${author}`}
        reason={reason}
        disabled={reason !== null}
        sendDisabled={problem === "too-long"}
        notes={notes}
        footnote={footnoteText(data.server_name, engine, harnessName)}
        openAttach={open?.add}
      />
    </>
  );
}
