import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { QueueRow } from "../../design/contract/researchHome";
import { Badge, Button, Columns, FigureStrip, ProgressBar, RowList, Stack, Text, type BarStat, type IconName } from "../../design/primitives";
import { CardFrame, type CardFrameProps } from "../overview/CardFrame";

// The parts of the Research summary that are not one of its cards: a figure of the strip, the card's Open link and its
// Updated mark, the quick actions, the two columns, the Updated line and the Running and queued card.

/** One figure from its source: a placeholder while it loads, "-" when it failed. */
export function figure<T>(label: string, state: ScreenState<T>, read: (data: T) => Pick<BarStat, "value" | "note" | "tone">): BarStat {
  if (state.data !== null) {
    return { label, ...read(state.data) };
  }
  return state.status === "loading" ? { label, value: "...", loading: true } : { label, value: "-", note: "did not load" };
}

/** A figure that opens the view with the rest. */
export function opens(item: BarStat, onOpen: (address: string) => void, address: string, openLabel: string): BarStat {
  return { ...item, onPress: () => onOpen(address), openLabel };
}

export function Strip({ label, items }: { label: string; items: readonly BarStat[] }) {
  return <FigureStrip label={label} items={items} />;
}

/** The "Open" link at the end of a card's heading: it goes to the tab that has the rest. */
export function OpenLink({ context, address, onOpen }: { context: string; address: string; onOpen: (address: string) => void }) {
  return <Button label="Open" context={context} variant="ghost" size="sm" icon="arrowRight" onPress={() => onOpen(address)} />;
}

/** A card of the summary as its own source, with the Updated mark when it changed while the page was open. */
export function Frame<T>({ updated, actions, ...props }: CardFrameProps<T> & { updated?: boolean | undefined }) {
  return (
    <CardFrame
      {...props}
      actions={
        <>
          {updated ? <Badge label="Updated" tone="info" icon="refresh" /> : null}
          {actions}
        </>
      }
    />
  );
}

export interface QuickAction {
  label: string;
  icon: IconName;
  address: string;
}

/** The few things most often started from the summary, as one small group of buttons. */
export function QuickActions({ actions, onOpen, extra }: { actions: readonly QuickAction[]; onOpen: (address: string) => void; extra?: ReactNode }) {
  return (
    <Stack direction="row" gap={2} align="center" wrap>
      {actions.map((action, at) => (
        <Button key={action.address} label={action.label} icon={action.icon} size="sm" variant={at === 0 ? "primary" : "secondary"} onPress={() => onOpen(action.address)} />
      ))}
      {extra}
    </Stack>
  );
}

/** The cards in two columns where the page is wide, one column below; each column keeps its own order. */
export function TwoColumns({ left, right }: { left: ReactNode; right: ReactNode }) {
  return <Columns ratio="1:1" main={<Stack gap={3}>{left}</Stack>} side={<Stack gap={3}>{right}</Stack>} />;
}

/** One line, read out once, for every card that changed: the cards themselves carry the Updated badge. The button is
 * first and on the text's first baseline: a name that joins the line, or a second line of it, never moves the button. */
export function UpdatedLine({ names, onSeen }: { names: readonly string[]; onSeen: () => void }) {
  return (
    <Stack direction="row" gap={2} align="baseline">
      <Button label="Mark as seen" variant="ghost" size="sm" onPress={onSeen} />
      <Text announce tone="info" weight="medium">
        {`Updated: ${names.join(", ")}`}
      </Text>
    </Stack>
  );
}

const JOB_KIND: Record<string, string> = { backtest: "Backtest", optimization: "Optimize", compare: "Compare", check: "Check", download: "Download" };

/** The backtests and optimizations of this window that run or wait. */
export function QueueCard({ state, onRetry, onOpen, updated }: { state: ScreenState<QueueRow[]>; onRetry: () => void; onOpen: (address: string) => void; updated?: boolean | undefined }) {
  return (
    <Frame
      title="Running and queued"
      state={state}
      onRetry={onRetry}
      updated={updated}
      skeleton={{ shape: "rows", rows: 3 }}
      actions={<OpenLink context="Runs" address="/research/runs?state=running" onOpen={onOpen} />}
      empty={<Text tone="muted">Nothing is running. Backtests and optimizations show here while they work.</Text>}
    >
      {(jobs) => (
        <RowList
          label="Running and queued"
          items={jobs.map((job) => ({
            id: job.id,
            primary: (
              <Stack direction="row" gap={2} align="center">
                <Badge label={JOB_KIND[job.kind] ?? job.kind} tone="muted" quiet />
                <Text weight="medium" nowrap>
                  {job.label}
                </Text>
              </Stack>
            ),
            trailing: job.state === "queued" ? <Badge label="Queued" tone="muted" /> : <Text variant="mono">{`${job.progress}%`}</Text>,
            onPress: job.link ? () => onOpen(job.link ?? "/research/runs") : undefined,
            openLabel: job.link ? `Open ${job.label}` : undefined,
            below: job.state === "running" ? <ProgressBar label={`${job.label}: ${job.progress}%`} value={job.progress / 100} /> : undefined,
          }))}
        />
      )}
    </Frame>
  );
}
