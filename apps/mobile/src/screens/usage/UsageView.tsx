import type { ScreenState } from "../../design/contract/common";
import { own } from "../../design/i18n";
import { Grid, GroupCard, HarnessBadge, Heading, Notice, PaneHint, Screen, Section, Segmented, SideScroll, Skeleton, Stack, StatBar, Text } from "../../design/primitives";
import { usePlaceName } from "../app-shell/places";
import { plural } from "../shared/format";
import { PERIODS, figuresOf, type HarnessUse, type Usage, type UsagePeriod } from "./usage";

// Usage on the phone and the tablet: three figures for a period, then a card for each harness that answered. No harness tells
// the computer its limits, so a card says that and draws no bar. It changes nothing, so it has no page behind it.

export interface UsageViewProps {
  state: ScreenState<Usage>;
  period: UsagePeriod;
  onPeriod: (period: UsagePeriod) => void;
  onRetry: () => void;
}

function HarnessCard({ harness, turnsToday }: HarnessUse) {
  return (
    <GroupCard>
      <Stack gap={1}>
        <Stack direction="row" gap={2} align="center" wrap>
          {harness === null ? null : <HarnessBadge harness={harness} />}
          <Heading level={3}>{harness === null ? "Harness not known" : own(harness)}</Heading>
        </Stack>
        <Text size="sm" tone="muted">{`${plural(turnsToday, "turn")} today`}</Text>
      </Stack>
      <Text size="sm" tone="muted">The harness did not say how much is used</Text>
    </GroupCard>
  );
}

function Content({ state, period, onPeriod, onRetry }: UsageViewProps) {
  const usage = state.data;
  if (!usage) {
    return state.status === "error" ? (
      <Notice tone="danger" title="The usage did not load" action={{ label: "Try again", onPress: onRetry }}>
        {state.error?.message ?? "The PC did not answer."}
      </Notice>
    ) : (
      <Stack gap={4}>
        <Skeleton label="Loading the usage" shape="figures" rows={3} />
        <Skeleton label="Loading the harnesses" shape="cards" rows={3} slow={state.slow} />
      </Stack>
    );
  }
  if (state.status === "empty") {
    return (
      <PaneHint icon="chart" title="Nothing is used yet">
        Cost, tokens and turns show here after the first answer of an agent.
      </PaneHint>
    );
  }
  return (
    <Stack gap={5}>
      {state.stale && state.error ? (
        <Notice tone="warning" title="Could not refresh. These are old numbers." action={{ label: "Try again", onPress: onRetry }}>
          {state.error.message}
        </Notice>
      ) : null}
      <Stack gap={3}>
        <SideScroll>
          <Segmented label="Period" value={period} options={PERIODS} onChange={(value) => onPeriod(value as UsagePeriod)} />
        </SideScroll>
        <StatBar label="Usage of the period" items={figuresOf(usage.totals[period])} />
      </Stack>
      {usage.harnesses.length > 0 ? (
        <Section label="Harnesses" count={usage.harnesses.length}>
          <Grid min={320} gap={3}>
            {usage.harnesses.map((use) => (
              <HarnessCard key={use.harness ?? ""} {...use} />
            ))}
          </Grid>
        </Section>
      ) : null}
    </Stack>
  );
}

export function UsageView(props: UsageViewProps) {
  const title = usePlaceName()("usage");
  return (
    <Screen title={title} large host>
      <Content {...props} />
    </Screen>
  );
}
