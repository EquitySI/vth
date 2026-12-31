import type { ChangePrepared } from "../../api/plugins";
import { plural } from "../shared/format";

// What the card "Widened" says and asks a yes for (CCR-41-31, CCR-41-40): the names that the installed version does not
// have. A chat harness has three lists of its own and the words on what is sent. A manifest that cannot be compared lists
// all of it, and nothing of that is called new.

/** What a version asks for beyond the installed one; with `compared` false all that it asks for. */
export interface Widened {
  permissions: string[];
  hosts: string[];
  credentials: string[];
  /** A chat harness: the programs it starts, the variables it sets for them, and each file with the field that is read. */
  programs: string[];
  environment: string[];
  reads: string[];
  /** Other words on what is sent; `old` is null when those of the installed version are not known. */
  sends: { old: string | null; new: string } | null;
  compared: boolean;
}

/** The lists with the word for one of their names. The first three are of every kind, the others of a chat harness. */
const WORDS = [
  ["permissions", "permission"],
  ["hosts", "host"],
  ["credentials", "credential"],
  ["programs", "program"],
  ["environment", "variable"],
  ["reads", "field"],
] as const;

const joined = (parts: readonly string[]): string => [parts.slice(0, -1).join(", "), parts.at(-1)].filter(Boolean).join(" and ");

/** What the review names as widened; null for a first install and when nothing is new. */
export function widenedOf(review: ChangePrepared["review"]): Widened | null {
  const found = review.widened;
  if (found === null || review.from_version === null) {
    return null;
  }
  const lists = Object.fromEntries(WORDS.map(([list]) => [list, [...(found[list] ?? [])]])) as Record<(typeof WORDS)[number][0], string[]>;
  const added: Widened = { ...lists, sends: found.sends ?? null, compared: review.compared !== false };
  return added.sends !== null || WORDS.some(([list]) => added[list].length > 0) ? added : null;
}

/** Whether the server compares what a chat harness starts, sets and reads: an older one sends no such lists, which is not
 *  the same as an empty one. */
export const comparesHarness = (review: ChangePrepared["review"]): boolean =>
  review.widened !== null && [review.widened.programs, review.widened.environment, review.widened.reads].every(Array.isArray);

/** "1 program and 2 fields"; empty when only the words on what is sent are new. */
export const addedText = (added: Widened): string => joined(WORDS.flatMap(([list, word]) => (added[list].length > 0 ? [plural(added[list].length, word)] : [])));

export const SENDS_CHANGED = "the changed text on what is sent";

/** The words of the box: what the person says yes to. */
export function acceptText(added: Widened): string {
  if (!added.compared) {
    return "I accept all that this version asks for";
  }
  const names = WORDS.flatMap(([list, word]) => (added[list].length > 0 ? [`${word}s`] : []));
  if (added.sends === null && added.programs.length + added.environment.length + added.reads.length === 0) {
    return added.credentials.length > 0 ? "I accept the added permissions, hosts and credentials" : "I accept the added permissions and hosts";
  }
  const parts = names.length > 0 ? [`the added ${joined(names)}`] : [];
  return `I accept ${[...parts, ...(added.sends === null ? [] : [SENDS_CHANGED])].join(", and ")}`;
}

/** The title of the card. */
export function widenedTitle(added: Widened): string {
  if (!added.compared) {
    return "vth cannot compare with the installed version";
  }
  return addedText(added) === "" ? "This update changes what it says is sent" : "Widened: this update asks for more";
}
