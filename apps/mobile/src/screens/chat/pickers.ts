import type { ChatSession as SessionInfo } from "../../api/types";
import type { ChatBotChoice } from "../../design/contract/chat";
import { own } from "../../design/i18n/own";
import { plural } from "../shared/format";
import { SEARCH_MIN, searchWanted, type ChatSearch } from "./chat";

// The chats of the switch sheet as data: in groups by agent, the one that spoke last first, plain chats last and Home at the
// top of its agent. The search looks through the titles and the messages.

const PLAIN = "Plain chats";
const OLDER = "Older chats";

/** One row of the sheet. */
export interface SwitchRow {
  id: string;
  title: string;
  /** What is under the title: the line of the message that was found, else how many messages there are. */
  second?: string | undefined;
  /** null: the list of the newest chats does not have it. */
  session: SessionInfo | null;
}

export interface SwitchGroup {
  label: string;
  rows: SwitchRow[];
}

export interface ChatSwitch {
  groups: SwitchGroup[];
  /** The line under the search field. */
  note?: string | undefined;
  /** In place of the rows. */
  empty?: string | undefined;
}

/** The heading of an agent's chats, as drawn; an agent that is off says so. */
export function groupName(agents: readonly ChatBotChoice[], id: string | null): string {
  if (id === null) {
    return PLAIN;
  }
  const agent = agents.find((entry) => entry.id === id);
  return agent && !agent.enabled ? `${own(agent.name)} (off)` : own(agent?.name ?? id);
}

function inGroups(rows: readonly SwitchRow[], agents: readonly ChatBotChoice[]): SwitchGroup[] {
  const time = (row: SwitchRow) => (row.session ? Date.parse(row.session.updated_at) : 0);
  const groups = new Map<string | null | undefined, SwitchRow[]>();
  for (const row of [...rows].sort((a, b) => Number(b.session?.home ?? false) - Number(a.session?.home ?? false) || time(b) - time(a))) {
    const key = row.session ? row.session.bot_id : undefined;
    groups.set(key, [...(groups.get(key) ?? []), row]);
  }
  const rank = (key: string | null | undefined) => (key === undefined ? -2 : key === null ? -1 : Math.max(...(groups.get(key) ?? []).map(time)));
  return [...groups.keys()].sort((a, b) => rank(b) - rank(a)).map((key) => ({ label: key === undefined ? OLDER : groupName(agents, key), rows: groups.get(key) ?? [] }));
}

const rowOf = (session: SessionInfo): SwitchRow => ({ id: session.id, title: session.title, second: plural(session.message_count, "message"), session });

/** What the sheet shows for the words in its search field. */
export function chatSwitch({ query, found }: ChatSearch, sessions: readonly SessionInfo[], agents: readonly ChatBotChoice[]): ChatSwitch {
  if (!searchWanted(query)) {
    return { groups: inGroups(sessions.map(rowOf), agents), note: query.trim() === "" ? undefined : `Type at least ${SEARCH_MIN} characters to search.` };
  }
  const words = query.trim();
  if (found?.query !== words) {
    return { groups: [], empty: "Searching the chats…" };
  }
  if ("error" in found) {
    return { groups: [], empty: `The search did not finish. ${found.error} Change the words to search again.` };
  }
  if (found.hits.length === 0) {
    return { groups: [], empty: `No chat has "${words}" in its title or messages.` };
  }
  const rows = found.hits.map((hit): SwitchRow => {
    const session = sessions.find((entry) => entry.id === hit.session_id) ?? null;
    return { ...(session ? rowOf(session) : { id: hit.session_id, title: hit.title, session }), ...(hit.snippet === "" ? {} : { second: own(hit.snippet) }) };
  });
  return { groups: inGroups(rows, agents), note: `${plural(rows.length, "chat")} with "${words}"` };
}
