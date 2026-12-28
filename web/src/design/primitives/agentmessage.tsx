import type { AvatarArt } from "../contract/agents";
import { Avatar } from "./avatar";
import { useDevice } from "./device";
import { Icon, type IconName } from "./icons";
import css from "./agentmessage.module.css";
import { openInApp } from "./richtext";

// A message that one agent sent to another (or received from one), drawn as a card with a rail so it is never taken
// for the person's words: both avatars, "Chief of staff -> Researcher", the message, where it stands (sent, read,
// replied, failed) and a link to the other agent's chat. The avatars are the shared Avatar at 24 px.

export type AgentMessageStatus = "sent" | "read" | "replied" | "failed";

const STATE_ICON: Record<AgentMessageStatus, IconName> = { sent: "arrowRight", read: "check", replied: "message", failed: "alert" };
const STATE_WORD: Record<AgentMessageStatus, string> = { sent: "Sent", read: "Read", replied: "Replied", failed: "Failed" };

export interface AgentMessageProps {
  from: string;
  to: string;
  /** The two agents' own pictures; the default of the name when left out. */
  fromArt?: AvatarArt | undefined;
  toArt?: AvatarArt | undefined;
  /** The pictures their owner gave them, as addresses; each takes the place of its mark. */
  fromSrc?: string | undefined;
  toSrc?: string | undefined;
  /** Sent by this chat's agent, or received by it. */
  incoming: boolean;
  text: string;
  status: AgentMessageStatus;
  /** The address of the other agent's chat. */
  address: string;
  /** The other agent: "Open Researcher's chat". */
  other: string;
  onOpen?: ((address: string) => void) | undefined;
}

export function AgentMessage({ from, to, fromArt, toArt, fromSrc, toSrc, incoming, text, status, address, other, onOpen }: AgentMessageProps) {
  const { platform } = useDevice();
  return (
    <article className={css.card} data-direction={incoming ? "incoming" : "outgoing"} aria-label={`${from} to ${to}, ${STATE_WORD[status].toLowerCase()}`}>
      <div className={css.head}>
        <span className={css.names}>
          <Avatar name={from} size={24} art={fromArt} src={fromSrc} />
          <span className={css.name}>{from}</span>
          <span className={css.arrow} aria-hidden="true">
            <Icon name="arrowRight" size={14} />
          </span>
          <Avatar name={to} size={24} art={toArt} src={toSrc} />
          <span className={css.name}>{to}</span>
        </span>
        <span className={css.state} data-state={status}>
          <Icon name={STATE_ICON[status]} size={14} />
          {STATE_WORD[status]}
        </span>
      </div>
      <p className={css.text} dir="auto" translate="no">
        {text}
      </p>
      <a className={css.open} data-touch={platform === "app" || undefined} href={address} onClick={openInApp(address, onOpen)}>
        {`Open ${other}'s chat`}
        <Icon name="arrowRight" size={14} />
      </a>
    </article>
  );
}
