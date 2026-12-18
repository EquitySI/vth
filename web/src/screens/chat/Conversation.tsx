import type { ReactNode } from "react";
import type { ChatSession, ChatTurn, ChatView as ChatData, HarnessChoice, PageContextChoice } from "../../design/contract/chat";
import {
  Button,
  Code,
  ContextChip,
  HarnessBadge,
  Menu,
  Notice,
  ReplyBar,
  ReplyMessage,
  RichText,
  Select,
  Stack,
  Text,
  useDevice,
  type MenuGroup,
} from "../../design/primitives";
import { utcText } from "../schedules/format";
import { useNow } from "../shared/clock";
import { FailedReplyNotice } from "./FailedReplyNotice";
import { Transcript } from "./Transcript";
import { SEND_LIMIT, counterShown, sendProblem, type ChatUi } from "./chat";
import { authorName, elapsedText, failedReply, footnoteText, isRunning, limitText } from "./format";
import { engineOf, engineOptions, engineValue } from "./pickers";
import { harnessSwitched } from "../../components/chat/harness";
import { HarnessNotice } from "../../components/chat/HarnessNotice";
import { ReasoningSelect } from "../../components/chat/ReasoningSelect";
import { SlashComposer } from "./SlashComposer";
import type { SlashName } from "./slash";
import { useSlashContext } from "./useSlash";

// One conversation (Spec 16 section 18.24, Spec 39 section 9): the messages and the reply that is being written,
// and under them the composer with the page context, the harness and model (PC) and Send. A turn that failed or was
// stopped keeps what was written, greyed.

export interface ConversationHandlers {
  onDraft: (value: string) => void;
  onSend: () => void;
  onStop: () => void;
  onSendAgain: () => void;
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
  /** Drawn open: the Attach menu, what was sent with a message. */
  open?: { add?: boolean | undefined; sent?: string | undefined } | undefined;
  /** What the PC adds under a message of the open chat. */
  after?: ((sessionId: string, message: { id: string; role: "user" | "assistant" }) => ReactNode) | undefined;
}

/** What Attach offers: this page (in the Bot Dock), then the newest runs and datasets. One page goes with a message. */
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

/** The reply that is being written, or the part of it that was written before a stop or a failure. */
function Reply({ turn, author, onNavigate }: { turn: ChatTurn; author: string; onNavigate: (address: string) => void }) {
  if (turn.state === "sending") {
    return (
      <ReplyMessage label={`${author}, now`}>
        <Text tone="muted">Working…</Text>
      </ReplyMessage>
    );
  }
  if (turn.state === "streaming") {
    return (
      <ReplyMessage label={`${author}, now`}>
        <RichText text={turn.text} onOpen={onNavigate} />
      </ReplyMessage>
    );
  }
  if (turn.state === "failed" || turn.state === "cancelled") {
    return (
      <ReplyMessage label={`${author}, stopped`}>
        {turn.text === "" ? null : <RichText text={turn.text} muted />}
        <Text tone="muted" size="sm">
          Stopped before the reply was finished.
        </Text>
      </ReplyMessage>
    );
  }
  return null;
}

export function Messages(props: ConversationProps) {
  const { data, active, ui, turn, open } = props;
  const now = useNow();
  const author = authorName(data.bots, active.session);
  const mine = ui.local?.session === active.session.id && ui.local.turn.state !== "idle";
  // After a reload the turn that failed is only its stored marker: it is shown as the failure it was, with Send again.
  const failed = !mine && !isRunning(turn) ? failedReply(active.messages) : null;
  // `/clear` hides the rows that were there; the history is kept and a reload shows it again.
  const hidden = Math.min(ui.cleared[active.session.id] ?? 0, active.messages.length);
  const kept = hidden > 0 ? active.messages.slice(hidden) : active.messages;
  return (
    <>
      {active.messages.length === 0 && !isRunning(turn) && !mine ? (
        <Text tone="muted" align="center">{`No messages yet. Ask ${author} anything.`}</Text>
      ) : null}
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
      <Transcript messages={failed ? kept.slice(0, -1) : kept} author={author} now={now} onNavigate={props.onNavigate} receipts={ui.receipts} openSent={open?.sent} after={props.after ? (message) => props.after?.(active.session.id, message) : undefined} />
      <Reply turn={turn} author={author} onNavigate={props.onNavigate} />
      {failed ? (
        <FailedReplyNotice reason={failed.reason} onSendAgain={failed.asked === null ? undefined : props.onSendAgain} />
      ) : null}
      {turn.state === "failed" && mine ? (
        <FailedReplyNotice reason={turn.error ?? "The harness stopped."} onSendAgain={props.onSendAgain} />
      ) : null}
    </>
  );
}

function Readiness({ data, active, ui, pc }: { data: ChatData; active: NonNullable<ChatData["active"]>; ui: ChatUi; pc: boolean }) {
  const bot = data.bots.find((entry) => entry.id === active.session.bot_id);
  if (bot && !bot.enabled) {
    return (
      <Notice tone="warning" title={`${bot.name} is off`}>
        A bot that is off cannot be chatted with. Turn it on in its settings on the PC; its earlier messages stay here.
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
  // No "This page" here: the page is the chat itself. The Bot Dock offers it.
  const groups = attachGroups(null, data.page_contexts, context);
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
    ui.ran[session.id] ? (
      <Text key="ran" size="sm" tone="muted" announce>
        {ui.ran[session.id]}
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
      <SlashComposer
        value={draft}
        onChange={props.onDraft}
        onSend={props.onSend}
        running={running}
        onStop={mine ? props.onStop : undefined}
        slash={slash}
        onCommand={(name, arg) => props.onCommand?.(name, arg)}
        placeholder={off ? `${author} is off` : `Ask ${author}`}
        disabled={off || !ready || elsewhere !== null}
        sendDisabled={problem === "too-long"}
        chips={pc && context ? <ContextChip address={context} prefix="Sends the page" onOpen={props.onNavigate} onRemove={() => props.onContext(null)} /> : null}
        note={notes.length > 0 ? <Stack gap={1}>{notes}</Stack> : null}
        tools={
          // The harness and model pickers and Attach are the PC's; the phone and the tablet have neither.
          pc ? (
            <>
              <Menu
                label="Attach"
                icon="plus"
                iconOnly
                look="ghost"
                side="top"
                header="One page goes with each message"
                groups={groups}
                onPick={props.onContext}
                disabled={off}
                defaultOpen={open?.add}
              />
              {engine.harness ? <HarnessBadge harness={engine.harness} size={20} /> : null}
              <EngineSelect harnesses={data.harnesses} engine={engine} onChange={props.onEngine} disabled={off || running} />
              <ReasoningSelect harness={engine.harness} model={engine.model} value={level} onChange={props.onReasoning} disabled={off || running} />
            </>
          ) : null
        }
        footnote={footnoteText(data.server_name, engine)}
      />
      {pc && harnessSwitched(active.messages, engine.harness, session.harness) ? <HarnessNotice harness={engine.harness} /> : null}
    </>
  );
}
