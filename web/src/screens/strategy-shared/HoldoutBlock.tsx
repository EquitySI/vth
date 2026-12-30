import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { StrategyFit, StrategyHoldout } from "../../design/contract/strategies";
import { Badge, BlockTable, Button, Card, Dialog, LineChart, Notice, ProgressBar, Skeleton, Stack, Text } from "../../design/primitives";
import { formatCompact } from "../run-detail/format";
import { formatDateTime, formatMoney, formatMonth, plural } from "../shared/format";
import type { HoldoutActions, HoldoutLook } from "./holdout";
import { blockRows } from "./metrics";
import { LineKey } from "./ReturnsResults";
import { holdoutLines, type HoldoutSeries } from "./series";
import { WarningList } from "./WarningList";
import { dayText, periodText } from "./words";

/** What the confirmation says (Spec 16 section 18.37): the one look, what is recorded and what a change after it means. */
export const LOOK_ONCE = "You can look once. The look is recorded, and a later fit whose holdout overlaps these days will say it was seen.";
export const LOOK_RECORDED = (fit: string) => `What is recorded: who looked, when, and the fit ${fit}.`;
export const LOOK_TUNED = "A change you make after looking is tuned on it: the holdout is no longer clean for that change.";

/** The sentence under the card's title (Spec 40 section 5.3). */
export const kept = (months: number) =>
  `The last ${months} ${months === 1 ? "month was" : "months were"} kept out of the fit. Looking at ${months === 1 ? "it is" : "them is"} recorded and can be done once per version.`;

/** "Looked at 17 Dec 2026 10:42 by web:trader, fit r_9c1e4a7b" */
export const lookedLine = (holdout: StrategyHoldout) =>
  `Looked at ${dayText(holdout.look.at)} ${formatDateTime(holdout.look.at).slice(11)} by ${holdout.look.by}, fit ${holdout.fit_run}`;

/** The equity of the look over the holdout days with equal weight beside it, from `cash`, the start value of the fit. */
export function HoldoutEquity({ series, cash, onRetry }: { series: ScreenState<HoldoutSeries>; cash: number; onRetry: () => void }) {
  if (!series.data) {
    return series.error ? (
      <Notice title="The holdout equity did not load" tone="danger" action={{ label: "Try again", onPress: onRetry }}>
        {series.error.message}
      </Notice>
    ) : (
      <Skeleton label="Loading the holdout equity" shape="chart" slow={series.slow} />
    );
  }
  if (series.data.equity.length === 0) {
    return <Text size="sm" tone="muted">This look has no equity series.</Text>;
  }
  const lines = holdoutLines(series.data);
  const ends = lines.map((line) => `${line.label} ends at ${formatMoney(line.points.at(-1)?.v)}`).join("; ");
  return (
    <Stack gap={1}>
      <Text size="sm" tone="muted" weight="medium">Holdout equity</Text>
      <LineKey series={lines} />
      <LineChart
        label={`Holdout equity${lines.length > 1 ? " against equal weight" : ""}: ${ends}`}
        name="Holdout equity"
        series={lines}
        baseline={cash}
        yFormat={formatCompact}
        xFormat={formatMonth}
        valueFormat={(value) => formatMoney(value)}
        height={110}
      />
    </Stack>
  );
}

/** What the look found, beside the design period: full width under the results, once the look is made. `chart` is its
 * equity, which loads and fails on its own while the table stays. */
export function HoldoutResult({ fit, holdout, chart }: { fit: StrategyFit; holdout: StrategyHoldout; chart: ReactNode }) {
  const { blocks } = holdout;
  const design = fit.metrics?.out_of_sample;
  return (
    <Card title="Holdout result" actions={<Text size="sm" tone="muted">{periodText(holdout.period)}</Text>}>
      <Stack gap={2}>
        {chart}
        <BlockTable
          label="Metrics of the holdout beside the design period"
          columns={[
            { title: "Holdout", mark: "Result" },
            { title: "Equal weight", note: "holdout, same members" },
            ...(design ? [{ title: "Design period", note: "out of sample, for comparison" }] : []),
          ]}
          rows={blockRows([holdout.metrics.holdout, holdout.metrics.equal_weight, ...(design ? [design] : [])])}
        />
        <Text size="sm" tone="muted">{`${plural(blocks.length, "block")}, ending ${blocks.map((block) => dayText(block.test.end)).join(", ")}.`}</Text>
        {holdout.warnings.length > 0 ? <WarningList warnings={holdout.warnings} /> : null}
      </Stack>
    </Card>
  );
}

export function HoldoutBlock({ fit, look, actions }: { fit: StrategyFit; look: HoldoutLook; actions: HoldoutActions }) {
  const period = fit.periods.holdout;
  const percent = look.job?.percent ?? null;
  return (
    <Card title="Holdout" actions={period ? <Badge label={look.holdout ? "Looked at" : look.job || look.sending ? "Looking" : "Not looked at"} /> : null}>
      {!period ? (
        <Stack gap={2} align="start">
          <Text tone="muted">
            {fit.from_version
              ? `A refit has no holdout. This one refits ${fit.from_version}: the procedure was judged on the holdout of the version that began the line.`
              : "No holdout was kept: run a fit first"}
          </Text>
          {fit.from_version ? null : <Button label="Look at the holdout" variant="secondary" disabled onPress={() => undefined} />}
        </Stack>
      ) : (
        <Stack gap={2}>
          <Text size="sm" tone="muted">{kept(fit.request.holdout_months)}</Text>
          <Text size="sm" tone="muted">{`${periodText(period)}, kept aside from every fold.`}</Text>
          {look.holdout ? (
            <Stack gap={2} align="start">
              <Text weight="medium">{lookedLine(look.holdout)}</Text>
              <Button label="Looked at" variant="secondary" disabled onPress={() => undefined} />
            </Stack>
          ) : look.job || look.sending ? (
            <Stack gap={2} align="start">
              <Text announce>{`Looking at the holdout${percent === null ? "" : `, ${percent} %`}`}</Text>
              <ProgressBar label="Looking at the holdout" value={percent === null ? undefined : percent / 100} />
              {look.job ? <Button label="Cancel" variant="secondary" size="sm" onPress={actions.stop} /> : null}
            </Stack>
          ) : (
            <Stack gap={2} align="start">
              {look.error ? (
                <Notice title="The look did not finish" tone="danger">
                  {`${look.error.message} Nothing was recorded: look again.`}
                </Notice>
              ) : null}
              <Button label="Look at the holdout" variant="secondary" popup="dialog" onPress={actions.ask} />
            </Stack>
          )}
        </Stack>
      )}
      {look.confirming ? (
        <Dialog
          title="Look at the holdout?"
          onClose={actions.close}
          actions={
            <>
              <Button label="Cancel" variant="secondary" onPress={actions.close} />
              <Button label="Look once" onPress={actions.confirm} />
            </>
          }
        >
          <Stack gap={2}>
            <Text>{LOOK_ONCE}</Text>
            <Text>{LOOK_RECORDED(fit.run)}</Text>
            <Text>{LOOK_TUNED}</Text>
          </Stack>
        </Dialog>
      ) : null}
    </Card>
  );
}
