import type { ChatMessageRow } from "../../design/contract/chat";
import type { TurnEnd } from "./composerModel";
import type { Turn } from "./reducer";

// The texts this device sent, beside the messages of the last read: which of them the read has, and which not yet.

/** A text of this device whose outcome the messages of the chat do not show yet. */
export interface LocalTurn {
  id: string;
  text: string;
  /** The last message this device knew when it was sent: the question comes after it. */
  after: string | null;
  turn: Turn;
  /** null while it runs. */
  end: TurnEnd | null;
}

export interface Placed {
  /** The turns by the stored question each one belongs to. */
  byQuestion: ReadonlyMap<string, LocalTurn>;
  /** The ones the messages do not have yet, in order. */
  rest: readonly LocalTurn[];
  /** The ones whose outcome is there. */
  over: ReadonlySet<LocalTurn>;
}

/** Finds the turns of this device in the messages of a read: a question has the text, in the order they were sent. */
export function placed(messages: readonly ChatMessageRow[], turns: readonly LocalTurn[]): Placed {
  const byQuestion = new Map<string, LocalTurn>();
  const rest: LocalTurn[] = [];
  const over = new Set<LocalTurn>();
  let from = 0;
  for (const local of turns) {
    const start = Math.max(from, messages.findIndex((message) => message.id === local.after) + 1);
    const at = local.end === "refused" ? -1 : messages.findIndex((message, index) => index >= start && message.role === "user" && message.content === local.text);
    const question = messages[at];
    if (!question) {
      rest.push(local);
      continue;
    }
    from = at + 1;
    byQuestion.set(question.id, local);
    if (messages[at + 1]?.role === "assistant") {
      over.add(local);
    }
  }
  return { byQuestion, rest, over };
}

/** The turns that are left after a read has the outcome of some. What was sent later comes after what is over, also when it
 * says the same words. */
export function left(messages: readonly ChatMessageRow[], turns: readonly LocalTurn[]): readonly LocalTurn[] {
  const { byQuestion, over } = placed(messages, turns);
  const questions = new Map([...byQuestion].map(([question, local]) => [local, question]));
  let after: string | null = null;
  const kept: LocalTurn[] = [];
  for (const local of turns) {
    if (over.has(local) && local.end !== null) {
      after = questions.get(local) ?? after;
    } else {
      kept.push(after === null ? local : { ...local, after });
    }
  }
  return kept.length === turns.length ? turns : kept;
}
