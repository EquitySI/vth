import { useRef, useState } from "react";
import { listAccounts } from "../../api/connectors";
import { liveSession, unlessRefused, useOpened, useSessionTimer } from "../../api/liveSession";
import { ASKED_STOP, isDemoAccount, waitWords, type LiveSession } from "../../design/contract/liveSession";
import { Button, Card, Icon, Stack, Text, useDevice } from "../../design/primitives";
import { useFollowed } from "../account-detail/useFollow";

// One line above the message box (Spec 16 section 18.24): a live session that the agent of the open chat started waits, or
// ended without being asked. It is no part of the transcript. Closed, it stays closed until the session's state or reason
// is another one.

export interface SessionNoticeProps {
  /** The agent of the open chat. */
  bot: string;
  now: () => string;
  navigate: (address: string) => void;
}

/** What one line says; `of` names the wait or the stop it is about, so that closing it hides no later one. */
export interface SessionLine {
  account: string;
  stopped: boolean;
  head: string;
  why: string;
  of: string;
}

const lowerFirst = (text: string): string => `${text.charAt(0).toLowerCase()}${text.slice(1)}`;

/** The line of a session for the agent `bot`, or null: it is another's, or there is nothing to say. */
export function lineOf(session: LiveSession, bot: string): SessionLine | null {
  const { account, state, wait, stop } = session;
  if (session.started_by !== `bot:${bot}`) {
    return null;
  }
  if (state === "waiting" && wait) {
    const words = waitWords(wait.reason);
    return { account, stopped: false, head: `${account} waits:`, why: words ? `${lowerFirst(words)}.` : wait.message, of: [session.session, state, wait.reason, wait.since].join(" ") };
  }
  if (state === "stopped" && stop && stop.code !== ASKED_STOP) {
    return { account, stopped: true, head: `${account} stopped:`, why: stop.message, of: [session.session, state, stop.code, session.stopped_at].join(" ") };
  }
  return null;
}

// -- the closed lines, by account: they outlive the page and a reload ------------------------------------------------

const CLOSED_KEY = "vt-session-lines-closed";

function readClosed(): Record<string, string> {
  try {
    const kept: unknown = JSON.parse(window.localStorage.getItem(CLOSED_KEY) ?? "{}");
    return typeof kept === "object" && kept !== null ? (kept as Record<string, string>) : {};
  } catch {
    return {};
  }
}

function writeClosed(closed: Record<string, string>): void {
  try {
    window.localStorage.setItem(CLOSED_KEY, JSON.stringify(closed));
  } catch {
    // Without storage a closed line stays closed as long as the page is open.
  }
}

// -- the line --------------------------------------------------------------------------------------------------------

function Line({ line, onOpen, onClose }: { line: SessionLine; onOpen?: (() => void) | undefined; onClose: () => void }) {
  return (
    <Card padding={2} tone={line.stopped ? "danger" : "warning"}>
      <Stack direction="row" gap={2} align="center" justify="between">
        <Stack direction="row" gap={2} align="center" wrap>
          <Icon name="alert" size={16} />
          <Text size="sm" weight="medium" announce>{line.head}</Text>
          <Text size="sm" announce>{line.why}</Text>
          {onOpen ? <Button size="sm" variant="link" label="Open the account" context={line.account} onPress={onOpen} /> : null}
        </Stack>
        <Button size="sm" variant="ghost" icon="close" iconOnly label="Close" context={line.account} onPress={onClose} />
      </Stack>
    </Card>
  );
}

function Reading({ bot, now, navigate }: SessionNoticeProps) {
  const { platform } = useDevice();
  /** The last answer of each account: one that did not answer this time keeps it. */
  const last = useRef(new Map<string, LiveSession>());
  const [closed, setClosed] = useState(readClosed);
  const read = useFollowed(
    async () => {
      const accounts = await unlessRefused(listAccounts, "connectors accounts");
      if (accounts === null) {
        return { refused: true, sessions: [] };
      }
      const keys = accounts.map((account) => account.key).filter(isDemoAccount);
      const answers = await Promise.allSettled(keys.map(liveSession));
      if (answers.some((answer) => answer.status === "fulfilled" && answer.value === null)) {
        return { refused: true, sessions: [] };
      }
      const known = new Map<string, LiveSession>();
      keys.forEach((key, at) => {
        const answer = answers[at];
        const session = answer?.status === "fulfilled" ? answer.value : last.current.get(key);
        if (session) {
          known.set(key, session);
        }
      });
      last.current = known;
      return { refused: false, sessions: [...known.values()] };
    },
    { now },
  );
  // The PC does not let this seat ask: there is no line, and nothing asks again.
  useSessionTimer(read.reread, read.state.data?.refused !== true);
  const lines = (read.state.data?.sessions ?? []).flatMap((session) => lineOf(session, bot) ?? []).filter((line) => closed[line.account] !== line.of);
  return (
    <>
      {lines.map((line) => (
        <Line
          key={line.account}
          line={line}
          // Below 1024 px the web is Chat alone: there is no account page to open.
          onOpen={platform === "pc" ? () => navigate(`/live/accounts?account=${encodeURIComponent(line.account)}`) : undefined}
          onClose={() => {
            const next = { ...readClosed(), ...closed, [line.account]: line.of };
            writeClosed(next);
            setClosed(next);
          }}
        />
      ))}
    </>
  );
}

export function SessionNotice(props: SessionNoticeProps) {
  return useOpened() ? <Reading {...props} /> : null;
}
