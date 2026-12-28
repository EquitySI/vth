import type { ReactNode } from "react";
import type { AvatarArt } from "../contract/agents";
import type { HarnessId } from "../contract/chatStream";
import { Avatar, type AvatarStatus } from "./avatar";
import { HarnessIcon } from "./harnessicon";
import css from "./agentlistcard.module.css";

// An agent of the app's list (UX-05 A2): its mark, its name and what it does in one line or two, the harness it answers
// with and its state in a word at the end. The whole card is one button that opens the agent. It is the phone's and the
// tablet's row; the PC has the data table. Its name is what it shows, so a voice command that says the name works.

export interface AgentListCardProps {
  name: string;
  /** What the agent does. */
  job: string;
  art?: AvatarArt | undefined;
  /** The picture as a data address; it stands in for the mark. */
  src?: string | undefined;
  mark?: AvatarStatus | undefined;
  /** The harness, for its icon; `null` is the chat's default. */
  harness: HarnessId | null;
  /** The model, or "Chat default". */
  engine: string;
  /** The department or "Head", under the name. */
  role?: string | undefined;
  /** The state, in words: a `StatusChip`. */
  status: ReactNode;
  /** The agent that is open beside the list (a tablet). */
  current?: boolean | undefined;
  muted?: boolean | undefined;
  onPress: () => void;
}

export function AgentListCard({ name, job, art, src, mark, harness, engine, role, status, current, muted, onPress }: AgentListCardProps) {
  return (
    <button type="button" className={css.card} data-current={current || undefined} data-muted={muted || undefined} aria-current={current ? "page" : undefined} onClick={onPress}>
      <span className={css.top}>
        <Avatar name={name} size={40} art={art} src={src} status={mark} />
        <span className={css.titles}>
          <span className={css.name} dir="auto">
            {name}
          </span>
          {role ? <span className={css.role}>{role}</span> : null}
        </span>
        {status}
      </span>
      <span className={css.job}>{job}</span>
      <span className={css.foot}>
        <span className={css.engine}>
          {harness ? <HarnessIcon harness={harness} size={16} decorative /> : null}
          <span translate="no">{engine}</span>
        </span>
      </span>
    </button>
  );
}
