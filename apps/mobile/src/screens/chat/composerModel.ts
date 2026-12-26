import type { ChatBotChoice } from "../../design/contract/chat";

// The follow-ups of a chat: what the person writes while a turn runs waits here and goes when the turn is over
// (Spec 30 section 6.10.9). The PC does not refuse a second message to a chat whose turn still runs, so this is where
// a turn keeps one sender. `step` is pure; `followUpRunner` does what it asks for through the ports of the screen.
//
// - A text goes only on the answer of a read, asked after the last turn of this app ended, that no turn runs. That
//   covers a turn of another device and one the connection was lost to.
// - A text goes once. One that may have reached the PC is set apart, and only the person sends it again.
// - The list lives in memory: after a restart of the app it is empty, and nothing is sent again.

export interface FollowUp {
  id: string;
  text: string;
}

/** Why the list waits: Stop was pressed, the last turn failed or was refused, or a text may not have arrived. */
export type QueueHold = "stopped" | "failed" | "unsure" | null;

/**
 * How the turn of a text ended for this app: `stopped` and `lost` only when the PC had taken the text; `refused` when
 * it surely did not; `unsure` when nobody can tell.
 */
export type TurnEnd = "done" | "failed" | "stopped" | "lost" | "refused" | "unsure";

export interface FollowUps {
  /** What waits, in the order it goes. */
  queue: readonly FollowUp[];
  hold: QueueHold;
  /** The one that goes next whatever the order and the hold say: Send now, or a text written while the list waits. */
  picked: string | null;
  /** The text on its way to the PC or being answered: never more than one. */
  current: FollowUp | null;
  /** Texts that may have reached the PC. The app never sends them again by itself. */
  unsure: readonly FollowUp[];
  /** The number of the read whose answer counts; `null` when no text wants to go. */
  asking: number | null;
  /** How many reads were asked for. */
  reads: number;
}

export type FollowUpAction =
  | { type: "write"; id: string; text: string }
  | { type: "edit"; id: string; text: string }
  | { type: "remove"; id: string }
  | { type: "sendNow"; id: string }
  | { type: "resume" }
  | { type: "stop" }
  /** The person sends a text again that may have arrived: it is a new one, `as`. */
  | { type: "retry"; id: string; as: string }
  /** The person has seen that a text arrived, or does not want it any more. */
  | { type: "forget"; id: string }
  /** The answer of a read; `null` when it failed. */
  | { type: "read"; ticket: number; busy: boolean | null }
  | { type: "ended"; id: string; end: TurnEnd };

export type FollowUpEffect =
  /** Ask the PC whether a turn of the chat runs; `later` after a pause, for the PC just said yes or did not answer. */
  | { type: "read"; ticket: number; later: boolean }
  | { type: "send"; item: FollowUp }
  | { type: "stop" };

export interface FollowUpStep {
  state: FollowUps;
  effects: readonly FollowUpEffect[];
}

export const NO_FOLLOW_UPS: FollowUps = { queue: [], hold: null, picked: null, current: null, unsure: [], asking: null, reads: 0 };

/** The text that goes next, or `null` when none may. */
export function nextOf(state: FollowUps): FollowUp | null {
  const id = state.picked ?? (state.hold === null ? (state.queue[0]?.id ?? null) : null);
  return state.queue.find((entry) => entry.id === id) ?? null;
}

function ask(state: FollowUps, later: boolean): FollowUpStep {
  const ticket = state.reads + 1;
  return { state: { ...state, asking: ticket, reads: ticket }, effects: [{ type: "read", ticket, later }] };
}

/** After every step: a text that wants to go has a read on its way, and no read counts when none does. */
function settle(changed: FollowUps, effects: readonly FollowUpEffect[] = []): FollowUpStep {
  const state = changed.queue.length === 0 ? { ...changed, hold: null, picked: null } : changed;
  if (state.current !== null || nextOf(state) === null) {
    return { state: { ...state, asking: null }, effects };
  }
  if (state.asking !== null) {
    return { state, effects };
  }
  const asked = ask(state, false);
  return { state: asked.state, effects: [...effects, ...asked.effects] };
}

/** A text the person sends: behind those that wait, or at once when the list is on hold and nothing runs. */
function put(state: FollowUps, item: FollowUp, first: boolean): FollowUpStep {
  const atOnce = state.hold !== null && state.current === null && state.picked === null;
  return settle({ ...state, queue: first ? [item, ...state.queue] : [...state.queue, item], picked: atOnce ? item.id : state.picked });
}

function ended(state: FollowUps, item: FollowUp, end: TurnEnd): FollowUpStep {
  const queue = end === "refused" ? [item, ...state.queue] : state.queue;
  const unsure = end === "unsure" ? [...state.unsure, item] : state.unsure;
  const why: QueueHold = end === "done" || end === "lost" ? null : end === "refused" ? "failed" : end;
  // Send now ends the turn itself: the one it picked goes on.
  const hold = state.picked === null ? (state.hold ?? why) : state.hold;
  return settle({ ...state, current: null, queue, unsure, hold });
}

export function step(state: FollowUps, action: FollowUpAction): FollowUpStep {
  const same: FollowUpStep = { state, effects: [] };
  switch (action.type) {
    case "write":
      return action.text.trim() === "" ? same : put(state, { id: action.id, text: action.text }, false);
    case "edit":
      return action.text.trim() === ""
        ? same
        : { state: { ...state, queue: state.queue.map((entry) => (entry.id === action.id ? { ...entry, text: action.text } : entry)) }, effects: [] };
    case "remove":
      return settle({
        ...state,
        queue: state.queue.filter((entry) => entry.id !== action.id),
        picked: state.picked === action.id ? null : state.picked,
      });
    case "sendNow":
      if (!state.queue.some((entry) => entry.id === action.id)) {
        return same;
      }
      return settle({ ...state, picked: action.id, hold: null }, state.current === null ? [] : [{ type: "stop" }]);
    case "resume":
      return settle({ ...state, hold: null });
    case "stop":
      return settle({ ...state, hold: "stopped", picked: null }, state.current === null ? [] : [{ type: "stop" }]);
    case "retry": {
      const item = state.unsure.find((entry) => entry.id === action.id);
      return item ? put({ ...state, unsure: state.unsure.filter((entry) => entry !== item) }, { id: action.as, text: item.text }, true) : same;
    }
    case "forget":
      return { state: { ...state, unsure: state.unsure.filter((entry) => entry.id !== action.id) }, effects: [] };
    case "read": {
      const item = nextOf(state);
      if (action.ticket !== state.asking || item === null) {
        return same; // an older read: another turn may have started since
      }
      if (action.busy !== false) {
        return ask(state, true);
      }
      const queue = state.queue.filter((entry) => entry !== item);
      return {
        state: { ...state, queue, current: item, picked: null, asking: null, hold: queue.length === 0 ? null : state.hold },
        effects: [{ type: "send", item }],
      };
    }
    case "ended":
      return state.current?.id === action.id ? ended(state, state.current, action.end) : same;
  }
}

/** What the runner needs of the screen. */
export interface FollowUpPorts {
  /** Does a turn of this chat run on the PC now, whoever started it? */
  busy: () => Promise<boolean>;
  /** Sends the text, one request, and tells how its turn ended; `signal` is Stop. */
  send: (item: FollowUp, signal: AbortSignal) => Promise<TurnEnd>;
  /** Runs `then` after the pause between two reads. */
  later: (then: () => void) => void;
}

/** A text that went out before its chat had a list: the first message of a new chat. */
export interface Begun {
  item: FollowUp;
  end: Promise<TurnEnd>;
  stop: () => void;
}

export interface FollowUpRunner {
  state: () => FollowUps;
  act: (action: FollowUpAction) => void;
  /** The app forgets the list: nothing is asked or sent after it. A turn that runs belongs to the PC and goes on. */
  close: () => void;
}

export function followUpRunner(ports: FollowUpPorts, changed: (state: FollowUps) => void, begun?: Begun): FollowUpRunner {
  let state: FollowUps = begun ? { ...NO_FOLLOW_UPS, current: begun.item } : NO_FOLLOW_UPS;
  let open = true;
  let stop = begun?.stop ?? null;

  const read = (ticket: number) => {
    if (open && state.asking === ticket) {
      ports.busy().then(
        (busy) => act({ type: "read", ticket, busy }),
        () => act({ type: "read", ticket, busy: null }),
      );
    }
  };
  const run = (effect: FollowUpEffect) => {
    if (effect.type === "read") {
      if (effect.later) {
        ports.later(() => read(effect.ticket));
      } else {
        read(effect.ticket);
      }
    } else if (effect.type === "stop") {
      stop?.();
    } else {
      const controller = new AbortController();
      stop = () => controller.abort();
      until(effect.item, ports.send(effect.item, controller.signal));
    }
  };
  const until = (item: FollowUp, end: Promise<TurnEnd>) =>
    void end.then(
      (how) => act({ type: "ended", id: item.id, end: how }),
      // Whatever broke, the text may be there.
      () => act({ type: "ended", id: item.id, end: "unsure" }),
    );
  const act = (action: FollowUpAction) => {
    if (!open) {
      return;
    }
    const next = step(state, action);
    const before = state;
    state = next.state;
    if (state !== before) {
      changed(state);
    }
    next.effects.forEach(run);
  };
  if (begun) {
    until(begun.item, begun.end);
  }
  return {
    state: () => state,
    act,
    close: () => {
      open = false;
    },
  };
}

// ---- mentions: `@` and the first letters of an agent, at the end of what is written ----

const TRAILING_MENTION = /(^|\s)@([\w-]*)$/;

/** The letters after the `@` that is being typed; null when none is. */
export function mentionQuery(draft: string): string | null {
  const found = TRAILING_MENTION.exec(draft);
  return found ? (found[2] ?? "") : null;
}

/** An agent is mentioned by its id. */
export const insertMention = (draft: string, agent: string): string => draft.replace(TRAILING_MENTION, (_whole, before: string) => `${before}@${agent} `);

/** The agents that are on and fit the letters. */
export function mentionOptions<T extends Pick<ChatBotChoice, "id" | "name" | "enabled">>(query: string, agents: readonly T[]): T[] {
  const words = query.toLowerCase();
  return agents.filter((agent) => agent.enabled && `${agent.name} ${agent.id}`.toLowerCase().includes(words));
}
