import type { ToolItem } from "../../design/contract/chatStream";
import { dayLabel, sameDay } from "./format";
import type { ChatItem } from "./items";

// The rows of a transcript, from its items: consecutive tool calls fold in one row ("4 tool calls"), a day separator
// goes where the day changes. Pure, so a test checks the folding and the gallery draws what it says.

export type Row =
  | { kind: "item"; id: string; item: ChatItem; day: string | null }
  | { kind: "tools"; id: string; calls: ToolItem[]; day: string | null; failed: number; running: boolean };

/** Calls in a row that fold: one call stays a card of its own. */
export const FOLD_FROM = 2;

export function rowsOf(items: readonly ChatItem[], now: Date): Row[] {
  const rows: Row[] = [];
  let before: string | null = null;
  for (let at = 0; at < items.length; at += 1) {
    const item = items[at];
    if (!item) {
      continue;
    }
    const day = item.at !== "" && (before === null || !sameDay(before, item.at)) ? dayLabel(item.at, now) : null;
    before = item.at === "" ? before : item.at;
    if (item.kind !== "tool") {
      rows.push({ kind: "item", id: item.id, item, day });
      continue;
    }
    const calls: ToolItem[] = [item];
    while (items[at + 1]?.kind === "tool") {
      calls.push(items[at + 1] as ToolItem);
      at += 1;
    }
    const failed = calls.filter((call) => call.status === "failed").length;
    const running = calls.some((call) => call.status === "running");
    if (calls.length >= FOLD_FROM) {
      rows.push({ kind: "tools", id: `fold-${item.id}`, calls, day, failed, running });
    } else {
      rows.push({ kind: "item", id: item.id, item, day });
    }
  }
  return rows;
}

/** What a screen reader hears once when a row is complete: an answer, a reply from another agent, a failure. */
export function announceOf(items: readonly ChatItem[], author: string): string {
  const last = items[items.length - 1];
  if (!last) {
    return "";
  }
  switch (last.kind) {
    case "assistant":
      return last.streaming || last.muted ? "" : `${author} replied`;
    case "agent":
      return last.direction === "incoming" && !last.received ? `${last.from.name} replied to ${author}` : "";
    case "error":
      return "The reply failed";
    default:
      return "";
  }
}

/** Changes whenever the transcript grows or its last row changes, so the log keeps its end in view. */
export function followOf(items: readonly ChatItem[]): string {
  const last = items[items.length - 1];
  if (!last) {
    return "0";
  }
  const size = last.kind === "assistant" || last.kind === "reasoning" ? last.text.length : last.kind === "tool" ? last.status : "";
  return `${items.length}:${last.id}:${size}`;
}
