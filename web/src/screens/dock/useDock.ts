import { useEffect, useMemo, useRef, useState } from "react";
import type { HarnessChoice } from "../../design/contract/chat";
import type { ScreenState } from "../../design/contract/common";
import type { DockMessage, DockView } from "../../design/contract/workspace";
import { failedReply, type TurnReceipt } from "../chat/format";
import { withItem, type StoredItem } from "../chat/items";
import { toErrorView, useResource } from "../shared/resource";
import { loadingState } from "../shared/state";
import { HIDDEN, messageOf, type DockApi, type DockLoad } from "./client";

// The container of the Agent Dock (S-25): reads the agent and the open session when the panel is shown, sends a
// message with the page as its context, streams the reply and the rows of its turn into the transcript and keeps the
// turn going while the panel is hidden. It gets the API and the clock as props, so it never imports a mock.

export interface DockInput {
  /** The panel is shown: nothing is read while it is hidden, and a turn already running goes on. */
  open: boolean;
  bot: string;
  /** The session last open for this bot, or null for its Home. */
  stored: string | null;
  /** The switch of the context line (`sendContext` of `vt-dock`). */
  sendContext: boolean;
  /** What `--context-url` takes for the page, or null when the page cannot be sent. */
  page: string | null;
}

/** The turn this window sends: it belongs to one session of one bot; `base` is how many messages the session had. */
interface LocalTurn {
  id: number;
  bot: string;
  session: string;
  text: string;
  base: number;
  /** The address that went with the message: a turn keeps the context it was sent with. */
  page: string | null;
  /** The harness picked for it, or null for the session's own. */
  harness: string | null;
  at: string;
  state: "sending" | "streaming" | "done" | "failed" | "cancelled";
  streamed: string;
  error: string | null;
  seconds: number;
  reply: DockMessage | null;
  /** The rows the turn streamed: reasoning, tool calls, messages to other agents, notices. */
  items: StoredItem[];
}

/** The dock's view with the rows of the session's turns, and those of the turn this window runs. */
export type DockData = DockView & { items?: StoredItem[] | undefined; turn_items?: StoredItem[] | undefined; turn_at?: string | undefined };

export interface DockActions {
  /** The session of a bot changed (null is its Home): the caller keeps it, and the dock reads again. */
  onSession: (bot: string, id: string | null) => void;
  /** Renew Home asks the person first. */
  confirmRenew: (name: string) => boolean;
}

export interface DockSession {
  state: ScreenState<DockData>;
  /** The bot the panel shows: the chief when the stored one is gone. */
  bot: string;
  /** The bot whose turn runs in this window, or null. */
  busyBot: string | null;
  draft: string;
  setDraft: (text: string) => void;
  send: () => void;
  sendAgain: () => void;
  stop: () => void;
  seconds: number;
  receipts: Readonly<Record<string, TurnReceipt>>;
  harnesses: readonly HarnessChoice[];
  serverName: string | null;
  engine: string | null;
  setEngine: (value: string) => void;
  /** The reasoning level picked for the next message; "" is the harness's own. */
  reasoning: string;
  setReasoning: (value: string) => void;
  chooseSession: (id: string) => void;
  newSession: () => void;
  renew: () => void;
  notice: string | null;
}

const running = (turn: LocalTurn | null): boolean => turn?.state === "sending" || turn?.state === "streaming";

/** The view with what this window is doing laid over what the PC stored. */
export function composeDock(
  load: DockLoad,
  turn: LocalTurn | null,
  input: Pick<DockInput, "sendContext" | "page">,
  engine: string | null,
): DockData | null {
  const stored = load.view;
  if (stored === null) {
    return null;
  }
  const mine = turn !== null && turn.bot === stored.bot.id && turn.session === stored.active_session;
  const messages = [...stored.messages];
  if (mine && stored.messages.length <= turn.base) {
    messages.push({ id: `m_local_${turn.id}`, role: "user", content: turn.text, created_at: turn.at, harness: turn.harness ?? stored.bot.harness, context: turn.page ? { url: turn.page, kind: "page", summary: [], bytes: 0, truncated: false, redacted: 0, sent_to: turn.harness ?? stored.bot.harness } : null });
  }
  if (mine && turn.reply && stored.messages.length < turn.base + 2) {
    messages.push(turn.reply);
  }
  const picked = engine === null ? null : load.harnesses.find((harness) => harness.name === engine.slice(0, engine.indexOf(":")));
  const sendsWithPage = mine && running(turn) ? turn.page : input.sendContext ? input.page : null;
  return {
    ...stored,
    messages,
    harness_ready: picked ? picked.ready : stored.harness_ready,
    turn: mine && turn.state !== "done" ? { state: turn.state === "sending" ? "streaming" : turn.state, text: turn.streamed, error: turn.error } : null,
    // A turn that ended keeps its rows until the read after it has the PC's own.
    turn_items: mine && (turn.state !== "done" || stored.messages.length < turn.base + 2) ? turn.items : [],
    turn_at: mine ? turn.at : undefined,
    context_line: { on: mine && running(turn) ? turn.page !== null : input.sendContext, url: sendsWithPage ?? input.page, sent_to: picked?.name ?? stored.bot.harness },
  };
}

export function useDock(api: DockApi, input: DockInput, actions: DockActions, now: () => string): DockSession {
  const { open, bot, stored, sendContext, page } = input;
  const resource = useResource<DockLoad>(() => (open ? api.view(bot, stored) : Promise.resolve(HIDDEN)), { now });
  const { retry, refresh } = resource;
  const data = resource.state.data;
  const loaded = data?.view ?? null;
  const [draft, setDraft] = useState("");
  const [turn, setTurn] = useState<LocalTurn | null>(null);
  const [engines, setEngines] = useState<Record<string, string>>({});
  const [reasonings, setReasonings] = useState<Record<string, string>>({});
  const [receipts, setReceipts] = useState<Record<string, TurnReceipt>>({});
  const [notice, setNotice] = useState<string | null>(null);
  const counter = useRef(0);
  const controller = useRef<AbortController | null>(null);
  const turnNow = useRef<LocalTurn | null>(null);
  turnNow.current = turn;
  const openNow = useRef(open);
  openNow.current = open;

  // Another bot or session, or the panel shown again: read it (the panel is blank until then, not another bot's chat).
  const key = `${open}|${bot}|${stored ?? ""}`;
  const seen = useRef(key);
  useEffect(() => {
    if (seen.current !== key) {
      seen.current = key;
      setNotice(null);
      if (open) {
        retry();
      }
    }
  }, [key, open, retry]);

  // The client counts a turn's time from its start (Spec 16 section 18.24).
  const streams = running(turn);
  useEffect(() => {
    if (!streams) {
      return undefined;
    }
    const timer = setInterval(() => setTurn((current) => (running(current) && current ? { ...current, seconds: current.seconds + 1 } : current)), 1_000);
    return () => clearInterval(timer);
  }, [streams]);

  // A reply that was written is replaced by what the PC stored once the read has answered.
  const settled = !resource.state.stale || resource.state.error !== null;
  useEffect(() => {
    if (turn?.state === "done" && open && settled) {
      setTurn(null);
    }
  }, [turn?.state, open, settled]);

  useEffect(() => () => controller.current?.abort(), []);

  const engine = loaded?.active_session ? (engines[loaded.active_session] ?? null) : null;
  const reasoning = loaded?.active_session ? (reasonings[loaded.active_session] ?? "") : "";
  const view = useMemo(() => (data ? composeDock(data, turn, { sendContext, page }, engine) : null), [data, turn, sendContext, page, engine]);

  const deliver = (text: string, pageUrl: string | null) => {
    if (!data || !loaded || !view || !loaded.active_session || !loaded.bot.enabled || !view.harness_ready || running(turnNow.current) || text.trim() === "") {
      return;
    }
    const session = loaded.active_session;
    const id = (counter.current += 1);
    const mine: LocalTurn = { id, bot: loaded.bot.id, session, text, base: loaded.messages.length, page: pageUrl, harness: engine === null ? null : engine.slice(0, engine.indexOf(":")), at: now(), state: "sending", streamed: "", error: null, seconds: 0, reply: null, items: [] };
    const stop = new AbortController();
    controller.current = stop;
    const same = (change: (current: LocalTurn) => LocalTurn) => setTurn((current) => (current?.id === id ? change(current) : current));
    const picked = engine === null ? undefined : { harness: engine.slice(0, engine.indexOf(":")), model: engine.slice(engine.indexOf(":") + 1) };
    setNotice(null);
    setTurn(mine);
    api.send(session, text, (soFar) => same((current) => ({ ...current, state: "streaming", streamed: soFar })), stop.signal, {
      context_url: pageUrl,
      ...picked,
      ...(reasoning === "" ? {} : { reasoning }),
    }, (item) => same((current) => ({ ...current, state: current.state === "sending" ? "streaming" : current.state, items: withItem(current.items, item) }))).then(
      (result) => {
        const reply = messageOf(result.message);
        setReceipts((kept) => ({ ...kept, [result.message.id]: { seconds: turnNow.current?.id === id ? turnNow.current.seconds : 0, usage: result.usage } }));
        same((current) => ({ ...current, state: "done", reply }));
        if (openNow.current) {
          refresh();
        } else {
          setTurn((current) => (current?.id === id ? null : current));
        }
      },
      (error: unknown) => {
        const message = toErrorView(error).message;
        same((current) => (stop.signal.aborted ? { ...current, state: "cancelled" } : { ...current, state: "failed", error: message }));
        if (openNow.current) {
          refresh();
        }
      },
    );
  };

  const botId = loaded?.bot.id ?? bot;
  const home = loaded?.sessions.find((session) => session.home) ?? null;
  const fail = (error: unknown) => setNotice(toErrorView(error).message);
  return {
    state: view
      ? { ...resource.state, status: "full", data: view }
      : data
        ? loadingState<DockData>()
        : { ...resource.state, data: null },
    bot: botId,
    busyBot: running(turn) ? (turn?.bot ?? null) : null,
    draft,
    setDraft,
    send: () => {
      const text = draft.trim();
      if (text !== "" && view) {
        setDraft("");
        deliver(text, sendContext ? page : null);
      }
    },
    // The turn of this window sends its text again; after a reload there is only the stored marker, and the message before it is sent.
    sendAgain: () => {
      if (turn && view?.turn?.state === "failed") {
        deliver(turn.text, turn.page);
        return;
      }
      const ended = loaded ? failedReply(loaded.messages) : null;
      if (ended?.asked) {
        deliver(ended.asked, ended.page);
      }
    },
    stop: () => controller.current?.abort(),
    seconds: turn?.seconds ?? 0,
    receipts,
    harnesses: data?.harnesses ?? [],
    serverName: data?.server_name ?? null,
    engine,
    setEngine: (value) => {
      const session = loaded?.active_session;
      if (!session || engines[session] === value) {
        return;
      }
      setEngines((kept) => ({ ...kept, [session]: value }));
      // Another harness or model has its own levels: the level picked for the old one is not carried over.
      setReasonings(({ [session]: _gone, ...rest }) => rest);
    },
    reasoning,
    setReasoning: (value) => loaded?.active_session && setReasonings((kept) => ({ ...kept, [loaded.active_session as string]: value })),
    chooseSession: (id) => actions.onSession(botId, id),
    newSession: () => {
      setNotice(null);
      api.newSession(botId).then((id) => actions.onSession(botId, id), fail);
    },
    renew: () => {
      if (!home || !loaded || !actions.confirmRenew(loaded.bot.name)) {
        return;
      }
      setNotice(null);
      api.renew(botId, home.id).then(
        () => {
          actions.onSession(botId, null);
          retry();
        },
        (error: unknown) => {
          fail(error);
          refresh();
        },
      );
    },
    notice,
  };
}
