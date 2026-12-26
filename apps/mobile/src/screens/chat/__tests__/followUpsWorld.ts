// The real follow-ups (composerModel.ts) in a world where everything happens at the worst moment: a PC that takes,
// refuses and ends turns, another device that writes in the same chat, answers that come late or not at all, and a
// person who presses anything. The runner is not changed for it: the world stands behind its three ports. Each move is
// one action of src/logic/tla/FollowUps.tla, so a story is also a recorded run for the model.
import { followUpRunner, type FollowUp, type FollowUpAction, type FollowUpRunner, type FollowUps, type TurnEnd } from "../composerModel";

export const RULES = ["QUEUE-R1", "QUEUE-R2", "QUEUE-R3", "QUEUE-R4", "QUEUE-R5", "QUEUE-R6"] as const;
export type Rule = (typeof RULES)[number];

/** What happened and how the app and the PC stand after it. */
export type RunEvent = Record<string, unknown>;

type Way = "none" | "out" | "up" | "seen" | "done" | "failed" | "refused";
type PendingRead = { ticket: number | null; busy: boolean; answer: (busy: boolean) => void; fail: () => void };

const MAX_TEXTS = 6;
const words = (id: number) => `text ${id}`;

/** Lets every promise that is ready run: the runner needs three turns of the queue at most. */
async function settled(): Promise<void> {
  for (let turn = 0; turn < 4; turn += 1) {
    await Promise.resolve();
  }
}

export class World {
  readonly events: RunEvent[] = [];
  readonly story: string[] = [];
  readonly broken = new Map<Rule, string>();
  private app: FollowUpRunner;
  // The request of the text on its way.
  private way: Way = "none";
  private finish: ((end: TurnEnd) => void) | null = null;
  private stopping = false;
  private pending: PendingRead[] = [];
  private pauses: { ticket: number | null; then: () => void }[] = [];
  // The PC.
  private own = 0;
  private other = false;
  private readonly took = new Set<number>();
  // What the person did and what the app did about it, for the rules.
  private written = 0;
  private readonly sent = new Map<number, number>();
  private readonly gone = new Set<number>();
  private named = 0;
  private paused = false;
  private raced = false;
  private before: FollowUps;

  constructor() {
    this.app = this.open();
    this.before = this.app.state();
  }

  private open(): FollowUpRunner {
    const app: FollowUpRunner = followUpRunner(
      {
        busy: () =>
          new Promise<boolean>((resolve, reject) => {
            this.raced = false;
            this.pending.push({ ticket: this.app.state().asking, busy: this.busy(), answer: resolve, fail: () => reject(new Error("no answer")) });
          }),
        send: (item, signal) => {
          this.sends(item);
          signal.addEventListener("abort", () => {
            this.stopping = true;
          });
          return new Promise<TurnEnd>((resolve) => {
            this.finish = resolve;
          });
        },
        later: (then) => this.pauses.push({ ticket: this.app.state().asking, then }),
      },
      () => undefined,
    );
    return app;
  }

  private busy(): boolean {
    return this.own !== 0 || this.other;
  }

  private breaks(rule: Rule, expected: string, got: string): void {
    if (!this.broken.has(rule)) {
      this.broken.set(rule, `${this.story.join(", ")}: expected ${expected}, got ${got}`);
    }
  }

  private sends(item: FollowUp): void {
    const id = Number(item.id);
    const first = Number(this.before.queue[0]?.id ?? 0);
    if (this.way !== "none") {
      this.breaks("QUEUE-R1", "one text on its way", `text ${id} beside another one`);
    }
    if (id !== first && id !== this.named) {
      this.breaks("QUEUE-R2", `text ${first}, the first of the list`, `text ${id}`);
    }
    if (this.paused && id !== this.named) {
      this.breaks("QUEUE-R4", "nothing goes from a paused list", `text ${id}`);
    }
    if (item.text !== words(id)) {
      this.breaks("QUEUE-R5", words(id), item.text);
    }
    this.sent.set(id, (this.sent.get(id) ?? 0) + 1);
    if (this.sent.get(id) !== 1) {
      this.breaks("QUEUE-R3", `text ${id} once`, `${this.sent.get(id)} times`);
    }
    this.way = "out";
    this.stopping = false;
    if (this.named === id) {
      this.named = 0;
    }
  }

  private ends(end: TurnEnd): void {
    if (end !== "done" && end !== "lost" && this.app.state().picked === null) {
      this.paused = true;
    }
    this.way = "none";
    this.stopping = false;
    const finish = this.finish;
    this.finish = null;
    finish?.(end);
  }

  private newest(): PendingRead | null {
    const { asking } = this.app.state();
    return asking === null ? null : (this.pending.find((read) => read.ticket === asking) ?? null);
  }

  /** The app is in the pause before the next read. */
  private waits(): boolean {
    const { asking } = this.app.state();
    return asking !== null && this.pauses.some((pause) => pause.ticket === asking);
  }

  private old(): PendingRead | null {
    const newest = this.newest();
    return this.pending.find((read) => read !== newest) ?? null;
  }

  private act(action: FollowUpAction): void {
    this.app.act(action);
  }

  private take(read: PendingRead): void {
    this.pending = this.pending.filter((entry) => entry !== read);
  }

  /** The moves that can happen now. A healthy one needs no person and nothing goes wrong in it. */
  moves(healthy = false): string[] {
    const { queue, hold, current, unsure } = this.app.state();
    const all: string[] = [];
    const add = (when: boolean, ...names: string[]) => {
      if (when) {
        all.push(...names);
      }
    };
    add(this.way === "out", "take");
    add(this.own !== 0, "over done");
    add(this.other, "otherOver");
    add(this.way === "done" || this.way === "failed" || this.way === "refused", "end");
    add(this.newest() !== null, "answer");
    add(this.waits(), "again");
    if (healthy) {
      return all;
    }
    add(this.written < MAX_TEXTS, "write", "write");
    add(this.written < MAX_TEXTS, ...unsure.map((entry) => `retry ${entry.id}`));
    for (const entry of queue) {
      add(true, `remove ${entry.id}`, `sendNow ${entry.id}`);
    }
    add(hold !== null, "resume");
    add(true, "stop", "restart");
    add(this.newest() !== null, "answerLost");
    add(this.old() !== null, "oldAnswer", "oldAnswer");
    add(this.way === "out", "refuse");
    add(this.way === "up", "started", "started");
    add(this.own !== 0, "over failed");
    add(!this.other, "otherStarts", "otherStarts");
    add(current !== null, "drop");
    add(current !== null && this.stopping, "stopped", "stopped");
    return all;
  }

  async play(move: string): Promise<void> {
    this.story.push(move);
    this.before = this.app.state();
    const [name = "", word = ""] = move.split(" ");
    const item = Number(word);
    const logged = this.move(name, word, item);
    await settled();
    this.check();
    if (logged) {
      this.log(name, word, item);
    }
  }

  /** Does the move; false when it is none of the model's actions, for it changes nothing there. */
  private move(name: string, word: string, item: number): boolean {
    const state = this.app.state();
    const free = state.hold !== null && state.current === null && state.picked === null;
    switch (name) {
      case "write":
      case "retry":
        this.written += 1;
        if (free) {
          this.named = this.written;
        }
        if (name === "write") {
          this.act({ type: "write", id: String(this.written), text: words(this.written) });
        } else {
          this.gone.add(item);
          this.retries(item);
        }
        return true;
      case "remove":
        this.gone.add(item);
        this.act({ type: "remove", id: word });
        return true;
      case "sendNow":
        this.named = item;
        this.paused = false;
        this.act({ type: "sendNow", id: word });
        return true;
      case "resume":
        this.paused = false;
        this.act({ type: "resume" });
        return true;
      case "stop":
        this.paused = state.queue.length > 0;
        this.named = 0;
        this.act({ type: "stop" });
        return true;
      case "restart":
        for (const entry of [...state.queue, ...state.unsure, ...(state.current ? [state.current] : [])]) {
          this.gone.add(Number(entry.id));
        }
        this.app.close();
        this.app = this.open();
        this.way = "none";
        this.stopping = false;
        this.finish = null;
        this.paused = false;
        this.named = 0;
        this.pending = [];
        this.pauses = [];
        return true;
      case "answer":
      case "answerLost": {
        const read = this.newest();
        if (read) {
          this.take(read);
          if (name === "answer") {
            read.answer(read.busy);
          } else {
            read.fail();
          }
        }
        return true;
      }
      case "oldAnswer": {
        const read = this.old();
        if (read) {
          this.take(read);
          read.answer(read.busy);
        }
        return read?.busy === false;
      }
      case "again": {
        const pauses = this.pauses;
        this.pauses = [];
        pauses.forEach((pause) => pause.then());
        return true;
      }
      case "take":
        if (this.own !== 0 || (this.other && !this.raced)) {
          this.breaks("QUEUE-R1", "no turn runs when the PC takes a text", this.own === 0 ? "one of the other device" : `the turn of text ${this.own}`);
        }
        this.way = "up";
        this.own = Number(state.current?.id);
        this.took.add(this.own);
        return true;
      case "refuse":
        this.way = "refused";
        this.sent.delete(Number(state.current?.id));
        return true;
      case "started":
        this.way = "seen";
        return true;
      case "over":
        if (this.own === Number(state.current?.id) && (this.way === "up" || this.way === "seen")) {
          this.way = word as Way;
        }
        this.own = 0;
        return true;
      case "otherStarts":
        this.other = true;
        this.raced = this.newest()?.busy === false || this.way === "out";
        return true;
      case "otherOver":
        this.other = false;
        this.raced = false;
        return true;
      case "end":
        this.ends(this.way as TurnEnd);
        return true;
      case "drop":
        this.ends(this.way === "seen" ? "lost" : "unsure");
        return true;
      case "stopped":
        this.ends(this.way === "seen" ? "stopped" : "unsure");
        return true;
      default:
        throw new Error(`no such move: ${name}`);
    }
  }

  private retries(item: number): void {
    // A text that is sent again keeps its words: the world names a text by the number in them.
    const known = this.app.state().unsure.find((entry) => entry.id === String(item));
    if (known?.text !== words(item)) {
      this.breaks("QUEUE-R5", words(item), String(known?.text));
    }
    this.act({ type: "retry", id: String(item), as: String(this.written) });
    this.act({ type: "edit", id: String(this.written), text: words(this.written) });
  }

  private check(): void {
    const { queue, unsure, current } = this.app.state();
    if (queue.length === 0) {
      this.paused = false;
    }
    const known = new Map([...queue, ...unsure, ...(current ? [current] : [])].map((entry) => [Number(entry.id), entry.text]));
    for (let id = 1; id <= this.written; id += 1) {
      const text = known.get(id);
      if ((text === undefined && !this.took.has(id) && !this.gone.has(id)) || (text !== undefined && text !== words(id))) {
        this.breaks("QUEUE-R5", `text ${id} is kept`, String(text));
      }
    }
  }

  /** Nobody presses anything and nothing breaks any more: a list that is not on hold gets empty. */
  async calm(): Promise<void> {
    for (let left = 80; left > 0; left -= 1) {
      const moves = this.moves(true);
      const move = moves[0];
      if (move === undefined) {
        break;
      }
      await this.play(move);
    }
    const { queue, hold } = this.app.state();
    if (hold === null && queue.length > 0) {
      this.breaks("QUEUE-R6", "every text goes", `${queue.length} left`);
    }
  }

  private log(event: string, word: string, item: number): void {
    const { queue, hold, picked, current, unsure, asking } = this.app.state();
    const read = this.newest();
    this.events.push({
      event,
      ...(event === "over" ? { how: word } : Number.isFinite(item) && word !== "" ? { item } : {}),
      queue: queue.map((entry) => Number(entry.id)),
      held: hold !== null,
      picked: Number(picked ?? 0),
      cur: Number(current?.id ?? 0),
      unsure: unsure.map((entry) => Number(entry.id)),
      ask: asking === null ? "no" : this.waits() ? "wait" : read?.busy ? "busy" : "idle",
      way: this.way,
      own: this.own,
      other: this.other,
    });
  }
}

/** The runs that are recorded for the model: each names the moves of its story, then the world gets calm. */
export const RUNS: Record<string, string[]> = {
  calm: ["write", "answer", "take", "started", "write", "write", "over done", "end"],
  stop_pauses: ["write", "answer", "take", "started", "write", "write", "stop", "stopped", "write", "answer", "again", "answer", "over done", "again", "answer", "take", "resume"],
  send_now: ["write", "answer", "take", "started", "write", "write", "sendNow 3", "stopped", "answer", "over done", "again"],
  other_device: ["otherStarts", "write", "write", "answer", "again", "answer", "otherOver", "again", "otherStarts", "answer", "take"],
  dropped: ["write", "answer", "take", "started", "write", "drop", "answer", "again", "over done", "answer", "again"],
  may_have_arrived: ["write", "answer", "take", "write", "drop", "over done", "retry 1", "answer", "take", "started", "over done", "end", "resume"],
  refused: ["write", "answer", "write", "refuse", "end", "sendNow 1", "answer", "take", "over failed", "end", "remove 2"],
  old_answer: ["write", "stop", "otherStarts", "resume", "oldAnswer", "answer", "otherOver", "again", "answerLost", "again"],
  restarted: ["write", "answer", "take", "started", "write", "restart", "write", "answer", "again", "over done"],
};

/** Tells one of `RUNS`. A move that the code no longer makes possible fails the test of the saved run; for the model
 * (`forModel`) it is left out, so the model is given what the changed code did and can refuse it. */
export async function recorded(name: string, forModel = false): Promise<RunEvent[]> {
  const world = new World();
  for (const move of RUNS[name] ?? []) {
    if (!world.moves().includes(move)) {
      if (forModel) {
        continue;
      }
      throw new Error(`${name}: ${move} cannot happen after ${world.story.join(", ")}`);
    }
    await world.play(move);
  }
  await world.calm();
  return world.events;
}

/** A small seeded generator (mulberry32): the same stories in every run. */
export function seeded(seed: number): () => number {
  let state = seed;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let mixed = Math.imul(state ^ (state >>> 15), 1 | state);
    mixed = (mixed + Math.imul(mixed ^ (mixed >>> 7), 61 | mixed)) ^ mixed;
    return ((mixed ^ (mixed >>> 14)) >>> 0) / 4_294_967_296;
  };
}

/** One random story of up to `length` moves, then calm. */
export async function told(seed: number, length: number): Promise<World> {
  const random = seeded(seed);
  const world = new World();
  for (let at = 0; at < length; at += 1) {
    const moves = world.moves();
    await world.play(moves[Math.floor(random() * moves.length)] as string);
  }
  await world.calm();
  return world;
}
