import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import { Badge, Button, EmptyState, Menu, Notice, Screen, Skeleton, Spinner, Stack, Tabs, Text, type MenuGroup } from "../../design/primitives";
import { ErrorText } from "../alphas/parts";
import { useNow } from "../shared/clock";
import { formatAgo } from "../shared/format";
import type { AlphaPageData } from "./client";
import { pageAddress, pageTabs, type PageTab } from "./pageModel";

// The alpha page (`/research/alphas/:name`), PC only: its header, and under it the tabs. Results is the page (the latest
// backtest, its three curves and the runs of the alpha); Setup and Optimize are built by the route and mounted here; Code
// (the file, its checks and the Studio's run) shows only when the address opens it. The tab is in the address.

/** The run Run started was refused, or did not start: what the engine said. */
export interface RunRefusal {
  message: string;
  checks: string[];
}

export interface AlphaPageViewProps {
  /** The alpha asked for: the title while it loads. */
  name: string;
  state: ScreenState<AlphaPageData>;
  tab: PageTab;
  /** The body of the open tab. */
  body: ReactNode;
  running: { percent: number; label: string } | null;
  refusal: RunRefusal | null;
  onTab: (tab: PageTab) => void;
  onRun: () => void;
  onMenu: (id: string) => void;
  onClearRefusal: () => void;
  onRetry: () => void;
  /** Go to an address of this app: a run, Compare, the library. */
  onAddress: (address: string) => void;
}

const MENU: MenuGroup[] = [
  {
    id: "alpha",
    items: [
      { id: "code", label: "Show the code", icon: "file" },
      { id: "copy", label: "Copy name", icon: "copy" },
    ],
  },
];

export function AlphaPageView(props: AlphaPageViewProps) {
  const { name, state, onRetry, onAddress } = props;
  if (state.status === "loading") {
    return (
      <Screen title={name} subtitle="Opening the alpha">
        <Stack gap={3}>
          <Skeleton label="Loading the header" shape="rows" rows={1} />
          <Skeleton label="Loading the metrics" shape="figures" />
          <Skeleton label="Loading the chart" shape="chart" slow={state.slow} />
          <Skeleton label="Loading the runs" shape="table" rows={5} />
        </Stack>
      </Screen>
    );
  }
  if (!state.data) {
    const missing = state.error?.code === "ALPHA_NOT_FOUND";
    return (
      <Screen title={name}>
        {missing ? (
          <EmptyState
            icon="search"
            title={`There is no alpha named ${name}`}
            action={{ label: "Back to the library", onPress: () => onAddress("/research/alphas") }}
            secondaryAction={{ label: "New alpha", onPress: () => onAddress("/research/alphas/new"), variant: "secondary" }}
          >
            <ErrorText error={state.error} />
          </EmptyState>
        ) : (
          <Notice
            tone="danger"
            title={`${name} did not load`}
            action={{ label: "Try again", onPress: onRetry }}
            secondaryAction={{ label: "Back to the library", onPress: () => onAddress("/research/alphas"), variant: "secondary" }}
          >
            <ErrorText error={state.error} />
          </Notice>
        )}
      </Screen>
    );
  }
  return <Page {...props} data={state.data} refreshing={state.stale && !state.error} stale={state.stale && state.error !== null} />;
}

function stateChip(data: AlphaPageData, running: boolean): { label: string; tone: "info" | "danger" | "success" | "default" } {
  if (running) {
    return { label: "Running", tone: "info" };
  }
  const newest = data.runs.find((run) => run.kind !== "optimization" && run.state !== "running");
  if (newest?.state === "failed") {
    return { label: "Last run failed", tone: "danger" };
  }
  return data.runs.some((run) => run.kind !== "optimization" && run.state === "succeeded") ? { label: "Backtested", tone: "success" } : { label: "Not run", tone: "default" };
}

function Page(props: AlphaPageViewProps & { data: AlphaPageData; refreshing: boolean; stale: boolean }) {
  const { data, tab, running } = props;
  const { alpha } = data;
  const now = useNow();
  const chip = stateChip(data, running !== null);
  const last = data.runs[0];
  const subtitle = [last ? `Last run ${last.id}, ${formatAgo(last.created, now)}` : "Never run", alpha.file ?? `alphas/${alpha.name}.py`].join(", ");
  const tabs = pageTabs(tab);
  return (
    <Screen
      title={alpha.name}
      subtitle={subtitle}
      aside={
        <>
          {props.refreshing ? <Spinner label="Updating the alpha" /> : null}
          <Button label="Run" icon="play" busy={running !== null} onPress={props.onRun} />
          <Button label="Optimize" icon="optimize" variant="secondary" onPress={() => props.onTab("optimize")} />
          <Menu label="More about this alpha" icon="more" iconOnly look="button" groups={MENU} onPick={props.onMenu} align="end" />
        </>
      }
    >
      <Stack gap={3}>
        {props.stale ? (
          <Notice tone="warning" title="The alpha could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
            Showing what was read before.
          </Notice>
        ) : null}
        <Stack direction="row" gap={2} align="center" wrap>
          <Badge label={chip.label} tone={chip.tone} dot announce={running !== null} />
          {alpha.tags.map((tag) => (
            <Badge key={tag} label={tag} quiet />
          ))}
          {alpha.description !== "" ? <Text size="sm" tone="muted">{alpha.description}</Text> : null}
        </Stack>
        {props.refusal ? (
          <Notice
            tone="danger"
            title="The backtest did not start"
            action={{ label: "Open Setup", onPress: () => props.onAddress(pageAddress(alpha.name, "setup")), variant: "secondary" }}
            secondaryAction={{ label: "Dismiss", onPress: props.onClearRefusal, variant: "ghost" }}
          >
            <Stack gap={1}>
              <Text>{props.refusal.message}</Text>
              {props.refusal.checks.map((check) => (
                <Text key={check} size="sm" tone="muted">
                  {check}
                </Text>
              ))}
            </Stack>
          </Notice>
        ) : null}
        <Tabs label={`${alpha.name} pages`} tabs={tabs} active={tab} onSelect={(id) => props.onTab(tabs.find((candidate) => candidate.id === id)?.id ?? "results")}>
          {props.body}
        </Tabs>
      </Stack>
    </Screen>
  );
}
