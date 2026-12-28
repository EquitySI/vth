import { EmptyState, Icon, Notice, PluginFrame, Skeleton, Stack, Text } from "../../design/primitives";
import type { ViewRefusal } from "../host";
import { useT } from "./i18n";
import { nodeCount, OWN_SCROLL_NODES } from "./measure";
import { ScrollBox } from "./parts/viewparts";
import type { FrameState, ViewEvent } from "./types";
import { ViewRenderer } from "./ViewRenderer";

// The frame around a worker plugin's view (the design of PLG-49): the body of the plugin's tab. Above the frame it says what the host knows that the
// view does not: the worker is starting, has sent nothing yet, crashed, stopped answering, sent a view the host refused (the last good
// one stays, the strip names the rule and the place), or has gone quiet. Props in and no timers inside: the tab decides the state from
// its clocks (6 s to be slow, 10 s of silence to stop, 40 s to be stale). The tab's title, its badges, the plugin's own sentence and the
// LIVE banner are the page's (`JsPluginPage`).

export const LOCAL_DATA_LINE = "Runs without a page: can read system, usage and account data and cannot send it anywhere";
/** The permissions that read this computer or an account: a plugin that holds one shows the line. */
export const LOCAL_DATA: readonly string[] = ["system.read", "usage.read", "broker.read"];
export const CAPTION = "The host draws what this plugin sends: no page, no styles, no links";

export interface PluginViewFrameProps {
  frame: FrameState;
  /** The last good view: drawn in ready, rejected and stale. */
  tree: unknown;
  /** rejected: why the host did not draw the last tree. */
  refusal?: ViewRefusal | null | undefined;
  /** crashed: what the host knows of the crash, in its own words. */
  error?: string | null | undefined;
  /** slow: seconds since the worker started; stale: seconds since the last tree; unresponsive: the watchdog's seconds. */
  seconds?: number | undefined;
  /** The browser tab is hidden: the host has paused the worker's subscriptions. */
  hidden?: boolean | undefined;
  /** starting, slow: it has taken so long that the skeleton says it still works. */
  slow?: boolean | undefined;
  /** The plugin says its connection is down. */
  dimmed?: boolean | undefined;
  permissions: readonly string[];
  send: (event: ViewEvent) => void;
  pending?: ReadonlySet<string> | undefined;
  noAnswer?: ReadonlySet<string> | undefined;
  /** Start the worker again. */
  onRetry: () => void;
}

export function PluginViewFrame(props: PluginViewFrameProps) {
  const { frame, tree, hidden = false } = props;
  const t = useT();
  const stopped = frame === "crashed" || frame === "unresponsive";
  const starting = frame === "starting" || frame === "slow";
  const holds = props.permissions.some((permission) => LOCAL_DATA.includes(permission));
  const drawn = (frame === "ready" || frame === "rejected" || frame === "stale") && tree !== null;
  const seconds = props.seconds ?? 0;
  const view = drawn ? <ViewRenderer tree={tree} send={props.send} pending={props.pending} noAnswer={props.noAnswer} /> : null;
  return (
    <Stack gap={3}>
      <Stack gap={2}>
        {holds ? (
          <Stack direction="row" gap={2} align="center">
            <Icon name="lock" size={14} />
            <Text size="sm" tone="muted">
              {t(LOCAL_DATA_LINE)}
            </Text>
          </Stack>
        ) : null}
        {hidden && !stopped ? (
          <Notice tone="info" icon="pause" title={t("Paused: this tab is hidden")}>
            {t("The host pauses the plugin's data while a tab is hidden. The view below is the last one, and moves again when the tab is shown.")}
          </Notice>
        ) : null}
        {frame === "slow" ? (
          <Notice tone="info" icon="clock" title={t("Still starting")}>
            {t("The plugin has taken {n} s to start. It may be busy.", String(seconds))}
          </Notice>
        ) : null}
        {frame === "crashed" ? (
          <Notice tone="danger" title={t("The plugin crashed")} action={{ label: t("Retry"), onPress: props.onRetry }}>
            {props.error ? t("The worker threw an error and the host stopped it: {}", props.error) : t("The worker threw an error and the host stopped it.")}
          </Notice>
        ) : null}
        {frame === "unresponsive" ? (
          <Notice tone="danger" title={t("Stopped answering")} action={{ label: t("Retry"), onPress: props.onRetry }}>
            {t("The plugin did not answer the host for {n} s, so the host ended its worker.", String(seconds))}
          </Notice>
        ) : null}
        {frame === "rejected" && props.refusal ? (
          <Notice tone="warning" title={t("The last view was refused. The view before it stays.")}>
            {`${t(props.refusal.message)} - ${props.refusal.path}`}
          </Notice>
        ) : null}
        {frame === "stale" ? (
          <Notice
            tone="warning"
            icon="clock"
            title={seconds < 60 ? t("No new view for {n} s", String(seconds)) : t("No new view for {n} min {n} s", String(Math.floor(seconds / 60)), String(seconds % 60))}
          >
            {t("The view below is the last one the plugin sent.")}
          </Notice>
        ) : null}
      </Stack>
      <PluginFrame label="Plugin frame" caption={t(CAPTION)} dimmed={stopped || frame === "stale" || hidden || props.dimmed === true} busy={starting}>
        {view !== null ? (
          nodeCount(tree) > OWN_SCROLL_NODES ? (
            <ScrollBox label={t("The plugin's view")} height={520}>
              {view}
            </ScrollBox>
          ) : (
            view
          )
        ) : stopped ? (
          <Text tone="muted">{t("The worker stopped. Nothing is drawn until it starts again.")}</Text>
        ) : frame === "waiting" ? (
          <EmptyState icon="clock" title={t("Waiting for the first view")} headingLevel={2}>
            {t("The plugin has started and has not sent a view yet.")}
          </EmptyState>
        ) : starting ? (
          <Skeleton label="Starting the plugin" shape="chart" slow={props.slow} />
        ) : null}
      </PluginFrame>
    </Stack>
  );
}
