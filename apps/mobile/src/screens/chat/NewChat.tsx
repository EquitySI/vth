import { useEffect, useEffectEvent, useState } from "react";
import type { ChatsApi } from "../../api/chats";
import type { HarnessModel } from "../../design/contract/providers";
import { useActive } from "../shared/active";
import { useAppPrefs } from "../shared/appPrefs";
import { nowIso } from "../shared/refresh";
import { useResource } from "../shared/resource";
import { NewChatView } from "./NewChatView";
import { sendProblem, type Reply } from "./chat";
import { harnessIn, type EngineChoice } from "./modelSheet";
import { agentToStart, engineToStart, startOptions, type NewChatData, type NotStarted, type StartOptions } from "./newChat";

// The container of the new-chat screen: the agents, the harnesses and the models of the paired computer, and the device's own
// defaults. Send makes the chat with its first message in one call; what was written stays until the computer has made it.

/** What outlives the screen: what is written, and the message that is on its way. */
export interface NewChatMemory {
  text: string;
  problem: NotStarted | null;
  starting: Promise<Reply> | null;
}

export const EMPTY_NEW_CHAT: NewChatMemory = { text: "", problem: null, starting: null };

export interface NewChatProps {
  api: Pick<ChatsApi, "agents" | "harnesses" | "models">;
  start: (text: string, options: StartOptions) => Promise<Reply>;
  memory: { read: () => NewChatMemory; write: (part: Partial<NewChatMemory>) => void };
  /** The agent the address names (`?agent=`). */
  agent?: string | undefined;
  /** Words for the message box from the address. */
  draft?: string | undefined;
  /** The way back to the list; left out where the list is beside it. */
  onBack?: (() => void) | undefined;
  onAgents: () => void;
  /** The computer made the chat, and its reply is on its way. */
  onStarted: (session: string) => void;
}

/** The chat opens with Stop where Send was: not before a quick second tap on Send is over. */
const OPEN_AFTER_MS = 800;

export function NewChat({ api, start, memory, agent: asked, draft: words, onBack, onAgents, onStarted }: NewChatProps) {
  const { prefs } = useAppPrefs();
  const active = useActive();
  const { state, retry } = useResource(
    async (signal): Promise<NewChatData> => {
      const [agents, harnesses] = await Promise.all([api.agents(signal), api.harnesses(signal)]);
      return { agents: agents.items, harnesses };
    },
    { now: nowIso },
  );
  // What the person chose here; undefined until they did.
  const [picked, setPicked] = useState<string | null | undefined>(undefined);
  const [chosen, setChosen] = useState<EngineChoice | null>(null);
  const [draft, setDraft] = useState(() => words ?? memory.read().text);
  const [problem, setProblem] = useState(() => memory.read().problem);
  const [starting, setStarting] = useState(() => memory.read().starting);
  const [made, setMade] = useState<Reply | null>(null);
  /** The models of each harness that was asked for them; null: they did not come. */
  const [listed, setListed] = useState<Readonly<Record<string, readonly HarnessModel[] | null>>>({});

  const data = state.data && {
    ...state.data,
    harnesses: state.data.harnesses.map((harness) => ({ ...harness, models: listed[harness.id] ?? harness.models })),
  };
  const agent = data === null || picked === null ? null : agentToStart(data.agents, picked ?? asked, prefs.newChat.agent);
  const own = engineToStart(data?.harnesses ?? [], agent, { harness: null, model: null });
  const engine = chosen ?? engineToStart(data?.harnesses ?? [], agent, prefs.newChat);
  const harness = harnessIn(state.data?.harnesses ?? [], engine.harness);
  const waiting = harness?.state === "ready" && listed[harness.id] === undefined;

  useEffect(() => {
    if (!harness || !waiting) {
      return undefined;
    }
    const controller = new AbortController();
    const keep = (models: readonly HarnessModel[] | null) => {
      if (!controller.signal.aborted) {
        setListed((before) => ({ ...before, [harness.id]: models }));
      }
    };
    api.models(harness, controller.signal).then(keep, () => keep(null));
    return () => controller.abort();
  }, [api, harness, waiting]);

  // Follows the message that is on its way, also one that was sent before the person looked elsewhere.
  useEffect(() => {
    if (!starting) {
      return undefined;
    }
    let here = true;
    starting.then(
      (reply) => here && setMade(reply),
      (error: NotStarted) => {
        if (here) {
          setStarting(null);
          setProblem(error);
        }
      },
    );
    return () => {
      here = false;
    };
  }, [starting]);

  // Another place is in front: the chat opens when the person is back.
  const opened = useEffectEvent((reply: Reply) => onStarted(reply.session));
  useEffect(() => {
    if (!made || !active) {
      return undefined;
    }
    const timer = setTimeout(() => opened(made), Math.max(0, made.sentAt + OPEN_AFTER_MS - Date.now()));
    return () => clearTimeout(timer);
  }, [made, active]);

  const write = (text: string) => {
    setDraft(text);
    memory.write({ text });
  };
  const send = () => {
    // The message itself, not the state: a second press can come before the screen is drawn again.
    if (memory.read().starting || !data || sendProblem(draft) !== null) {
      return;
    }
    const next = start(draft, startOptions(agent, engine, own));
    memory.write({ text: draft, problem: null, starting: next });
    next.then(
      () => memory.write(EMPTY_NEW_CHAT),
      (error: NotStarted) => memory.write({ problem: error, starting: null }),
    );
    setProblem(null);
    setStarting(next);
  };

  return (
    <NewChatView
      state={data ? { ...state, data } : state}
      agent={agent}
      engine={engine}
      models={waiting ? "loading" : undefined}
      draft={draft}
      starting={starting !== null}
      problem={problem}
      handlers={{
        onRetry: retry,
        onBack,
        onAgent: setPicked,
        onEngine: setChosen,
        onDraft: write,
        onSend: send,
        onAgents,
      }}
    />
  );
}
