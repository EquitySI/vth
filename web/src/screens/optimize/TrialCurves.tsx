import { useEffect, useState } from "react";
import type { ChartSeries, SeriesColor } from "../../design/primitives";
import { Card, LineChart, Notice, Skeleton, Stack, Text } from "../../design/primitives";
import { toErrorView } from "../shared/resource";
import { formatDay, formatPercent, plural } from "../shared/format";
import { formatParams } from "./format";
import { curvedTrials } from "./trials";
import type { Trial } from "./types";

// The curves of the best trials of an optimization: only the best 5 keep one (Spec 12, `top_k_artifacts`). Each is read
// with `runs export ID --what equity --step RANK --variant test` (`main` when the split is off) and drawn as its
// cumulative return, on the bars the search did not see.

/** How many curves are drawn: the trials that keep one. */
export const CURVED_TRIALS = 5;

const COLORS: readonly SeriesColor[] = ["s1", "s2", "s3", "s4", "s5"];

export type CurveReader = (id: string, rank: number, variant: string) => Promise<Record<string, (string | number | null)[]>>;

/** One stored equity curve as its cumulative return over time; null when it has fewer than two points. */
export function curvePoints(table: Record<string, (string | number | null)[]>): { t: number; v: number | null }[] | null {
  const times = table.datetime ?? [];
  const equity = table.equity ?? [];
  const start = equity.find((value): value is number => typeof value === "number" && value > 0);
  if (start === undefined || times.length < 2) {
    return null;
  }
  return times.map((time, at) => {
    const value = equity[at];
    return { t: Date.parse(String(time)), v: typeof value === "number" ? value / start - 1 : null };
  });
}

type Curves = { status: "loading" } | { status: "error"; message: string } | { status: "ready"; series: ChartSeries[] };

export interface TrialCurvesProps {
  id: string;
  trials: readonly Trial[];
  /** The split is off: the curves are of every bar (`main`), not of the test side. */
  inSampleOnly: boolean;
  read: CurveReader;
  /** The point the chart reads out before anyone points at it (the gallery). */
  point?: number | undefined;
}

export function TrialCurves({ id, trials, inSampleOnly, read, point }: TrialCurvesProps) {
  const curved = curvedTrials(trials, CURVED_TRIALS);
  const ranks = curved.map((trial) => trial.rank).join(",");
  const [curves, setCurves] = useState<Curves>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (curved.length === 0) {
      return undefined;
    }
    let live = true;
    setCurves({ status: "loading" });
    const variant = inSampleOnly ? "main" : "test";
    Promise.all(
      curved.map(async (trial, at): Promise<ChartSeries | null> => {
        const points = curvePoints(await read(trial.curve_run ?? id, trial.rank ?? 0, variant));
        return points ? { id: trial.id, label: `#${trial.rank} ${formatParams(trial.params)}`, color: COLORS[at] ?? "s6", points } : null;
      }),
    ).then(
      (series) => live && setCurves({ status: "ready", series: series.filter((line): line is ChartSeries => line !== null) }),
      (error: unknown) => live && setCurves({ status: "error", message: toErrorView(error).message }),
    );
    return () => {
      live = false;
    };
    // `curved` follows `ranks`: the curves are read again only when the best trials change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, ranks, inSampleOnly, read, attempt]);

  if (curved.length === 0) {
    return null;
  }
  const side = inSampleOnly ? "on every bar (no split)" : "on the bars the search did not see";
  const title = `Curves of the best ${plural(curved.length, "trial")}`;
  return (
    <Card title={title}>
      {curves.status === "loading" ? <Skeleton label="Loading the curves" shape="chart" /> : null}
      {curves.status === "error" ? (
        <Notice tone="danger" title="The curves did not load" action={{ label: "Try again", onPress: () => setAttempt((count) => count + 1) }}>
          {curves.message}
        </Notice>
      ) : null}
      {curves.status === "ready" ? (
        curves.series.length === 0 ? (
          <Text tone="muted">No curve of these trials is stored.</Text>
        ) : (
          <Stack gap={2}>
            <LineChart
              label={`Cumulative return of the best ${plural(curves.series.length, "trial")}, ${side}.`}
              name="Cumulative return"
              series={curves.series}
              legend
              baseline={0}
              height={240}
              yFormat={(value) => formatPercent(value, { sign: true, decimals: 1 })}
              xFormat={(t) => formatDay(new Date(t).toISOString())}
              defaultPoint={point}
            />
            <Text size="sm" tone="muted">
              {`Only the best ${CURVED_TRIALS} trials keep a curve. Each is its cumulative return ${side}.`}
            </Text>
          </Stack>
        )
      ) : null}
    </Card>
  );
}
