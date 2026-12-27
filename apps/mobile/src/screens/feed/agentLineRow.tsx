import { own } from "../../design/i18n";
import { Avatar, NeedsBell, type GroupRow } from "../../design/primitives";
import { shortAgo } from "../chat/format";
import type { AgentLine } from "./agents";

/** An agent as a row of the app: its picture with a mark while it works, its name and time, what it does or its last chat,
 * and a bell when one of its chats waits for the person. */
export function agentLineRow({ agent, working, waiting, stopped, line, at }: AgentLine, now: Date, onOpen: (id: string) => void, current?: string): GroupRow {
  return {
    id: agent.id,
    lead: <Avatar name={agent.name} art={agent.avatar} status={stopped ? "off" : working > 0 ? "replying" : undefined} />,
    title: own(agent.name),
    second: line,
    time: at ? shortAgo(at, now) : undefined,
    mark: waiting > 0 ? <NeedsBell label={waiting === 1 ? "1 waits for you" : `${waiting} wait for you`} /> : null,
    muted: stopped,
    current: current === undefined ? undefined : agent.id === current,
    onPress: () => onOpen(agent.id),
  };
}
