import { useEffect, useMemo, useState } from "react";
import type { ChatEntry } from "../../design/contract/chatList";
import { own } from "../../design/i18n";
import { Avatar, Button, Composer, Notice, ReplyBar, Stack, Text, useT } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { AppModel } from "./AppComposerTools";
import { QueueFollowUps } from "./QueueFollowUps";
import { ChatTranscript } from "./Transcript";
import { WorkLine } from "./WorkLine";
import { SEND_LIMIT, counterShown, sendProblem } from "./chat";
import type { OpenChat } from "./client";
import { insertMention, mentionOptions, mentionQuery } from "./composerModel";
import { authorName, limitText, receiptText, titleText } from "./format";
import { harnessIn, type EngineChoice } from "./modelSheet";
import { goingOut, type LiveChat, type LiveState } from "./openChats";
import { SUGGESTIONS, followOf, transcriptOf, type ChatItem } from "./rows";
import type { Engines } from "./useEngines";

// One conversation (Spec 16 section 18.24): the rows of the chat, and under them the message box with what waits, what the chat
// does on its computer and the model that answers.

export interface ConversationProps {
  data: OpenChat;
  live: LiveState;
  chat: LiveChat;
  /** What the list says of the chat; null while it is not known. */
  entry: ChatEntry | null;
  engines: Engines;
  engine: EngineChoice;
  /** The name of the computer. */
  computer: string | undefined;
  /** Another chat of this device whose answer is being written. */
  elsewhere: { id: string; title: string } | null;
  /** What was just done, or cannot be done here: one line for a moment. */
  said: string | null;
  /** Open what a reply or a card names. */
  onLink: (address: string) => void;
  onOpen: (id: string) => void;
  onRetry: (again: NonNullable<ChatItem["again"]>) => void;
}

/** This device waits for an answer of this chat. */
export const isRunning = (live: LiveState): boolean => live.follow.current !== null || goingOut(live) !== null;

/** Nothing moved for this long: "Still working..." is said. */
export const SLOW_MS = 5_000;

/** True while `on` and `mark` did not change for a while. */
function useStill(on: boolean, mark: string): boolean {
  const [still, setStill] = useState<string | null>(null);
  useEffect(() => {
    if (!on) {
      return undefined;
    }
    const timer = setTimeout(() => setStill(mark), SLOW_MS);
    return () => clearTimeout(timer);
  }, [on, mark]);
  return on && still === mark;
}

/** Whether the chat works on its computer and this device did not ask. */
const worksThere = (live: LiveState, entry: ChatEntry | null): boolean => !isRunning(live) && (entry?.state === "working" || live.blocked === "busy");

export function Messages({ data, live, chat, entry, onLink, onRetry, onSwitch }: ConversationProps & { onSwitch: () => void }) {
  const now = useNow();
  const t = useT();
  const { session, bots } = data;
  const author = authorName(bots, session);
  const running = isRunning(live);
  const working = worksThere(live, entry);
  const words = useMemo(() => ({ path: t("a file on the PC"), command: t("a command on the PC") }), [t]);
  const items = useMemo(
    () =>
      transcriptOf({
        messages: data.messages,
        stored: data.items,
        kept: live.kept,
        turns: live.turns,
        going: goingOut(live),
        working,
        author: { id: session.bot_id ?? "", name: author },
        bots,
        receipt: (id) => {
          const receipt = live.receipts[id];
          return receipt && receiptText(receipt);
        },
        words,
      }),
    [data, live, working, author, bots, session, words],
  );
  const still = useStill(running, followOf(items));
  const unanswered = running && items[items.length - 1]?.kind === "user";
  return (
    <ChatTranscript
      items={items}
      author={author}
      agents={bots}
      now={now}
      onOpen={onLink}
      onRetry={onRetry}
      onSwitch={onSwitch}
      busy={running}
      tail={
        still || unanswered ? (
          <Text size="sm" tone="muted" announce>
            {still ? "Still working..." : "Working…"}
          </Text>
        ) : null
      }
      empty={
        <Stack gap={4} align="center">
          <Text tone="muted" align="center">{`Ask ${own(author)}`}</Text>
          <Stack direction="row" gap={2} justify="center" wrap>
            {SUGGESTIONS.map((text) => (
              <Button key={text} size="sm" variant="secondary" label={text} onPress={() => chat.draft(t(text))} />
            ))}
          </Stack>
        </Stack>
      }
    />
  );
}

/** Why nothing can be sent now: the agent is off, or the harness cannot answer. Null when it can. */
function blockOf({ data, engines, engine }: Pick<ConversationProps, "data" | "engines" | "engine">): { off: boolean; title: string; text: string; short: string } | null {
  const agent = data.bots.find((entry) => entry.id === data.session.bot_id);
  if (agent && !agent.enabled) {
    return { off: true, title: `${own(agent.name)} is off`, text: "An agent that is off cannot be chatted with. Turn it on in its settings; its earlier messages stay here.", short: `${own(agent.name)} is off` };
  }
  const harness = harnessIn(engines.harnesses ?? [], engine.harness);
  if (!harness || harness.state === "ready") {
    return null;
  }
  return harness.state === "sign-in"
    ? { off: false, title: "Set up on your PC", text: `The harness ${harness.name} is not signed in on the PC. Sign in there, or pick another harness.`, short: "Sign in to send" }
    : { off: false, title: "Set up on your PC", text: `The harness ${harness.name} is not set up on the PC. Set it up there, or pick another harness.`, short: "Set up on your PC" };
}

export function Footer(props: ConversationProps & { /** Counts the presses on "Switch harness": each opens the model sheet at the harnesses. */ switching: number }) {
  const { data, live, chat, entry, engines, engine, computer, elsewhere, said, switching } = props;
  const { draft, follow, blocked } = live;
  const author = authorName(data.bots, data.session);
  const running = isRunning(live);
  const working = worksThere(live, entry);
  const block = blockOf(props);
  const long = sendProblem(draft) === "too-long";
  const letters = mentionQuery(draft);
  const waiting = entry !== null && !running && (entry.state === "waiting" || entry.state === "working");
  return (
    <>
      {said ? (
        <Text size="sm" tone="muted" align="center" announce>
          {said}
        </Text>
      ) : null}
      {elsewhere ? <ReplyBar action={<Button size="sm" variant="ghost" label="Open it" onPress={() => props.onOpen(elsewhere.id)} />}>{`A reply is being written in "${titleText(elsewhere.title)}".`}</ReplyBar> : null}
      {waiting ? <WorkLine entry={entry} /> : working ? <WorkLine entry={{ id: "", title: "", agent: null, computer: { id: "", name: "" }, state: "working", line: null, updated_at: "" }} /> : null}
      {blocked === "silent" ? (
        <Text size="sm" tone="muted" announce>
          The computer does not answer. Your message waits here.
        </Text>
      ) : null}
      {block ? (
        <Notice tone="warning" title={block.title}>
          {block.text}
        </Notice>
      ) : null}
      <Composer
        value={draft}
        onChange={chat.draft}
        onSend={chat.send}
        onStop={chat.stop}
        running={running}
        waits={working || (follow.hold === null && follow.queue.length > 0)}
        placeholder={block?.short ?? `Ask ${own(author)}`}
        disabled={block !== null}
        sendDisabled={long}
        queue={<QueueFollowUps state={live} chat={chat} />}
        mentions={letters === null ? undefined : mentionOptions(letters, data.bots).map((agent) => ({ id: agent.id, name: own(agent.name), lead: <Avatar size={24} name={agent.name} art={agent.avatar} /> }))}
        onMention={(id) => chat.draft(insertMention(draft, id))}
        note={
          counterShown(draft) ? (
            <Text size="sm" tone={long ? "danger" : "muted"} announce>
              {long ? `${limitText(draft.length, SEND_LIMIT)}. Shorten the message to send it.` : limitText(draft.length, SEND_LIMIT)}
            </Text>
          ) : null
        }
        tools={
          <AppModel
            key={switching}
            harnesses={engines.harnesses ?? []}
            value={engine}
            loading={engines.loading}
            disabled={block?.off === true || !engines.harnesses?.length}
            onEngine={chat.engine}
            open={switching > 0 ? "harness" : undefined}
          />
        }
        footnote={computer}
      />
    </>
  );
}
