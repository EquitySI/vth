import type { Vault } from "../store";

// A secure store that breaks where a test says: at the step with this number, once or for good, before the step took
// effect or after it. It counts every call, reads too, and keeps what the store held after each one.

/** `dies`: the app ends there, nothing after it happens. `fails`: only this call fails, the app goes on. `lies`: a write says
 * that it is done, and nothing was kept. */
export type Break = { step: number; how: "dies" | "fails" | "lies"; done: boolean };

export const BREAKS: readonly Omit<Break, "step">[] = [
  { how: "dies", done: false },
  { how: "dies", done: true },
  { how: "fails", done: false },
  { how: "fails", done: true },
  { how: "lies", done: true },
];

export class FakeVault implements Vault {
  steps = 0;
  /** The calls that changed something. */
  changes: string[] = [];
  history: Record<string, string>[] = [];
  /** Keys whose read fails. */
  locked = new Set<string>();

  constructor(
    readonly items: Record<string, string> = {},
    private readonly broken: Break | null = null,
  ) {}

  private async step<T>(effect: () => T, write = false): Promise<T> {
    this.steps += 1;
    const at = this.broken;
    const dead = at !== null && at.how === "dies" && this.steps > at.step;
    const now = at !== null && this.steps === at.step;
    if (dead || (now && !at.done)) {
      throw new Error("the secure store failed");
    }
    if (now && at.how === "lies" && write) {
      return undefined as T;
    }
    const answer = effect();
    this.history.push({ ...this.items });
    if (now && at.how !== "lies") {
      throw new Error("the secure store failed");
    }
    return answer;
  }

  get = (key: string) =>
    this.step(() => {
      if (this.locked.has(key)) {
        throw new Error("the secure store is locked");
      }
      return this.items[key] ?? null;
    });
  set = (key: string, value: string) =>
    this.step(() => {
      this.changes.push(`set ${key}`);
      this.items[key] = value;
    }, true);
  remove = (key: string) =>
    this.step(() => {
      this.changes.push(`remove ${key}`);
      delete this.items[key];
    });
}
