import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { StrategyFit, StrategySeries } from "../../design/contract/strategies";
import { Card, Columns, Notice, Skeleton, Stack, Text } from "../../design/primitives";
import { plural } from "../shared/format";
import { Charts } from "./Charts";
import type { HoldoutActions, HoldoutLook } from "./holdout";
import { HoldoutBlock, HoldoutResult } from "./HoldoutBlock";
import { MembersTable } from "./MembersTable";
import { MetricBlocks } from "./MetricBlocks";
import { WarningList } from "./WarningList";
import { periodText, warningSummary } from "./words";

// The results of a fit (Spec 16 section 18.37), used by the builder's last step and the detail's results view:
// the warnings first, the three blocks with out of sample as the result, the holdout, the charts and the
// members. It goes inside a Screen.

export interface StrategyResultsProps {
  /** A whole fit (`until` null). */
  fit: StrategyFit;
  /** The run's series, which load and fail on their own. */
  series: ScreenState<StrategySeries>;
  onRetrySeries: () => void;
  look: HoldoutLook;
  actions: HoldoutActions;
  /** The equity of the look, drawn in its result once there is one. */
  holdoutChart?: ReactNode;
  /** The point shown on every chart before anyone points at it (the gallery). */
  point?: number | undefined;
}

export function StrategyResults({ fit, series, onRetrySeries, look, actions, holdoutChart, point }: StrategyResultsProps) {
  const oos = fit.periods.oos;
  return (
    <Stack gap={3}>
      <Card title="Warnings" actions={<Text size="sm" tone="muted">{warningSummary(fit.warnings)}</Text>}>
        <WarningList warnings={fit.warnings} />
      </Card>
      {fit.metrics ? (
        <Columns
          main={
            <Card
              title="Results"
              actions={
                <Stack direction="row" gap={2} align="baseline" wrap>
                  {oos ? <Text size="sm" tone="muted">{`Out of sample ${periodText(oos)}, ${plural(fit.folds.length, "fold")}`}</Text> : null}
                  <Text size="sm" tone="muted">{`Profile ${fit.request.profile}`}</Text>
                </Stack>
              }
            >
              <MetricBlocks metrics={fit.metrics} folds={fit.folds.length} />
            </Card>
          }
          side={<HoldoutBlock fit={fit} look={look} actions={actions} />}
        />
      ) : null}
      {look.holdout ? <HoldoutResult fit={fit} holdout={look.holdout} chart={holdoutChart} /> : null}
      {series.data ? (
        series.data.equity.length > 1 ? (
          <Charts fit={fit} series={series.data} point={point} />
        ) : (
          <Card title="Charts">
            <Text tone="muted">This run has no series to draw.</Text>
          </Card>
        )
      ) : series.error ? (
        <Notice title="The charts did not load" tone="danger" action={{ label: "Try again", onPress: onRetrySeries }}>
          {series.error.message}
        </Notice>
      ) : (
        <Skeleton label="Loading the charts" shape="chart" slow={series.slow} />
      )}
      <MembersTable fit={fit} />
    </Stack>
  );
}
