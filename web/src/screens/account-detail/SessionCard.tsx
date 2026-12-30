import type { ReactNode } from "react";
import { liveSession, useOpened, useSessionTimer } from "../../api/liveSession";
import { ASKED_STOP, waitWords, type LiveSession, type SessionBar } from "../../design/contract/liveSession";
import { Badge, Button, KeyValue, Notice, Stack, Text, type Tone } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { EMPTY, formatClock, formatCount, formatDate, formatDateTime, plural } from "../shared/format";
import { Block } from "./Block";
import { amount } from "./format";
import { useFollowed } from "./useFollow";

// The live session of a demo account (Spec 16 section 18.19): whether it runs, waits or stopped, why, and what to do. It
// reads `live status` by itself, because the session is not part of the account's stream. It only shows: a session is
// started and stopped with `vth live start` and `vth live stop`.

export interface SessionCardProps {
  account: string;
  now: () => string;
  /** Opens the page's own sign-in; left out, no button is drawn. */
  onSignIn?: (() => void) | undefined;
  /** Counts what changed the account (a switch, a stop, a sign-in, a halt): each one reads the session again. */
  changed: number;
}

const BADGE: Readonly<Record<string, { label: string; tone: Tone }>> = {
  none: { label: "None", tone: "muted" },
  starting: { label: "Starting", tone: "info" },
  running: { label: "Running", tone: "success" },
  waiting: { label: "Waiting", tone: "warning" },
  stopping: { label: "Stopping", tone: "info" },
  stopped: { label: "Stopped", tone: "danger" },
};

const NO_SESSION = "No session. Ask an agent to start one, or run vth live start.";
const START_AGAIN = "Nothing starts it again: start it when the reason is gone.";
/** The one reason of a skipped bar that asks for a look at another block of the page. */
const ORDER_OPEN = "an earlier order is still open";

/** "10:05" for a time of today, with its day for an older one (UTC, as the whole page). */
const timeText = (iso: string, now: Date): string => (formatDate(iso) === formatDate(now.toISOString()) ? formatClock(iso).slice(0, 5) : formatDateTime(iso));

const startedBy = (by: string): string => (by === "user" ? "You" : by.replace(/^bot:/, ""));

function StateBadge({ session }: { session: LiveSession }) {
  const known = BADGE[session.state];
  const asked = session.state === "stopped" && session.stop?.code === ASKED_STOP;
  return <Badge label={known?.label ?? session.state} tone={asked ? "muted" : (known?.tone ?? "muted")} dot announce />;
}

/** The code behind a message: small, and never translated. */
const Behind = ({ codes }: { codes: readonly (string | null)[] }) => (
  <Text size="sm" variant="mono" tone="muted">{codes.filter((code) => code !== null).join(", ")}</Text>
);

/** "Last bar 10:00, skipped:" and the reason as the PC sent it; for a failed bar its message with the code behind it. */
function LastBar({ bar, now }: { bar: SessionBar | null; now: Date }) {
  if (bar === null) {
    return <Text tone="muted">No bar yet.</Text>;
  }
  const said = bar.message ?? null;
  return (
    <>
      <Text>{`Last bar ${timeText(bar.at, now)}, ${bar.state}${bar.reason === null && said === null ? "." : ":"}`}</Text>
      {said !== null ? <Text>{said}</Text> : bar.reason !== null ? <Text>{bar.reason}</Text> : null}
      {said !== null && bar.reason !== null ? <Behind codes={[bar.reason]} /> : null}
      {bar.reason === ORDER_OPEN ? <Text>Look at the open orders below.</Text> : null}
    </>
  );
}

const Line = ({ children }: { children: ReactNode }) => (
  <Stack direction="row" gap={1} align="baseline" wrap>
    {children}
  </Stack>
);

function Session({ session, onSignIn }: { session: LiveSession; onSignIn?: (() => void) | undefined }) {
  const now = useNow();
  const { state, wait, stop, back } = session;
  const counts = session.counts ?? null;
  const bar = <LastBar bar={session.bar ?? null} now={now} />;
  if (state === "none") {
    return (
      <Stack gap={3}>
        <Line><StateBadge session={session} /></Line>
        <Text tone="muted">{NO_SESSION}</Text>
      </Stack>
    );
  }
  const words = state === "waiting" && wait ? waitWords(wait.reason) : null;
  return (
    <Stack gap={3}>
      <Stack direction="row" gap={2} align="center" wrap>
        <StateBadge session={session} />
        {words ? <Text weight="medium">{words}</Text> : null}
      </Stack>
      {state === "waiting" && wait ? (
        <Stack gap={2}>
          <Text>{wait.message}</Text>
          {wait.next_try ? <Text tone="muted">{`Next try ${timeText(wait.next_try, now)}`}</Text> : null}
          {wait.reason === "SIGN_IN" && onSignIn ? (
            <Stack direction="row" gap={2} wrap>
              <Button variant="secondary" size="sm" icon="key" label="Sign in" context={session.account} popup="dialog" onPress={onSignIn} />
            </Stack>
          ) : null}
        </Stack>
      ) : null}
      {state === "stopped" && stop ? (
        <Stack gap={1}>
          <Line>
            <Text>{stop.message}</Text>
            <Behind codes={[stop.code, stop.cause]} />
          </Line>
          {session.needs_restart ? <Text weight="medium">{START_AGAIN}</Text> : null}
        </Stack>
      ) : null}
      <Line>
        {state === "running" && session.started_at ? <Text>{`Running since ${timeText(session.started_at, now)}.`}</Text> : null}
        {bar}
      </Line>
      {back && back.count > 0 ? (
        <Text size="sm" tone="muted">{`Came back ${plural(back.count, "time")}${back.last_at ? `, last ${timeText(back.last_at, now)}` : ""}`}</Text>
      ) : null}
      <KeyValue
        columns="fit"
        items={[
          ...(session.started_by ? [{ label: "Started by", value: startedBy(session.started_by) }] : []),
          { label: "Orders sent", value: formatCount(counts?.orders) },
          { label: "Skipped bars", value: formatCount(counts?.skipped) },
          { label: "Failed bars", value: formatCount(counts?.failed) },
          { label: "Largest order", value: session.max_order_value === null ? EMPTY : amount(String(session.max_order_value)) },
          { label: "Most orders of a bar", value: formatCount(session.max_orders_per_bar) },
        ]}
      />
    </Stack>
  );
}

function Reading({ account, now, onSignIn, changed }: SessionCardProps) {
  // `session` null: the PC does not let this seat ask. There is then no card, and nothing asks again.
  const read = useFollowed(() => liveSession(account).then((session) => ({ session })), { now });
  const { state, missed, reread, retry } = read;
  const refused = state.data !== null && state.data.session === null;
  useSessionTimer(reread, !refused, changed);
  if (refused) {
    return null;
  }
  return (
    <Block
      title="Live session"
      noun="the live session"
      state={state}
      shape="detail"
      rows={3}
      onRetry={retry}
      actions={() => (state.fetched_at ? <Text size="sm" tone="muted">{`As of ${formatClock(state.fetched_at)} UTC`}</Text> : null)}
    >
      {({ session }) => (
        <Stack gap={3}>
          {missed && state.fetched_at ? (
            <Notice tone="warning" title="The live session could not be read again" action={{ label: "Try again", onPress: reread }}>
              {`Showing ${formatClock(state.fetched_at)} UTC`}
            </Notice>
          ) : null}
          {session ? <Session session={session} onSignIn={onSignIn} /> : null}
        </Stack>
      )}
    </Block>
  );
}

export function SessionCard(props: SessionCardProps) {
  return useOpened() ? <Reading {...props} /> : null;
}
