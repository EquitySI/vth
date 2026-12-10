import type { FitMetrics } from "../../design/contract/strategies";
import { BlockTable, Stack, Text } from "../../design/primitives";
import { plural } from "../shared/format";
import { blockRows } from "./metrics";

/** The three blocks side by side: out of sample first and marked as the result (Spec 16 section 18.37). */
export function MetricBlocks({ metrics, folds }: { metrics: FitMetrics; folds?: number | undefined }) {
  return (
    <Stack gap={1}>
      <BlockTable
        label="Metrics of the fit"
        columns={[
          { title: "Out of sample", mark: "Result" },
          { title: "In sample", note: folds ? `mean of ${plural(folds, "fold")}` : "training windows" },
          { title: "Equal weight", note: "same members" },
        ]}
        rows={blockRows([metrics.out_of_sample, metrics.in_sample, metrics.equal_weight])}
      />
      <Text size="sm" tone="muted">In sample is a blend of returns: it has no fees, turnover or round trips of its own.</Text>
    </Stack>
  );
}
