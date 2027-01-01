import type { ReactNode } from "react";
import { Avatar, Icon, type AgentMessageProps, type AgentMessageStatus, type IconName, type SentFile } from "../../design/primitives";
import card from "../../design/primitives/agentmessage.module.css";
import bubble from "../../design/primitives/message.module.css";
import css from "./AgentCards.module.css";

// What a card between two agents needs beside `AgentMessage` (FINAL-79): the card of a sender this PC does not know,
// which has no chat to open, and the files of a question under its card. Both wear the primitives' own styles.

const STATES: Record<AgentMessageStatus, readonly [IconName, string]> = { sent: ["arrowRight", "Sent"], read: ["check", "Read"], replied: ["message", "Replied"], failed: ["alert", "Failed"] };

/** `AgentMessage` without "Open <agent>'s chat". */
export function UnknownSenderMessage({ from, to, fromArt, toArt, fromSrc, toSrc, incoming, text, status }: Omit<AgentMessageProps, "address" | "other" | "onOpen">) {
  const [icon, word] = STATES[status];
  return (
    <article className={card.card} data-direction={incoming ? "incoming" : "outgoing"} aria-label={`${from} to ${to}, ${word.toLowerCase()}`}>
      <div className={card.head}>
        <span className={card.names}>
          <Avatar name={from} size={24} art={fromArt} src={fromSrc} />
          <span className={card.name}>{from}</span>
          <span className={card.arrow} aria-hidden="true">
            <Icon name="arrowRight" size={14} />
          </span>
          <Avatar name={to} size={24} art={toArt} src={toSrc} />
          <span className={card.name}>{to}</span>
        </span>
        <span className={card.state} data-state={status}>
          <Icon name={icon} size={14} />
          {word}
        </span>
      </div>
      <p className={card.text} dir="auto" translate="no">
        {text}
      </p>
    </article>
  );
}

/** A card with the files sent with its question under it, at the card's start. */
export function WithFiles({ files, children }: { files: readonly SentFile[]; children: ReactNode }) {
  return (
    <div className={css.asked}>
      {children}
      <ul className={`${bubble.files} ${css.files}`} aria-label="Files">
        {files.map((file) => (
          <li key={file.id} className={bubble.file}>
            <Icon name={file.kind === "data" ? "database" : "file"} size={14} />
            <span className={bubble.fileName} translate="no">
              {file.name}
            </span>
            <span className={bubble.fileSize}>{file.size}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
