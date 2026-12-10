import type { StrategyFit, StrategyHoldout } from "../../design/contract/strategies";
import { Badge, BlockTable, Button, Card, Dialog, Notice, ProgressBar, Stack, Text } from "../../design/primitives";
import { formatCount, formatDateTime, plural } from "../shared/format";
import type { HoldoutActions, HoldoutLook } from "./holdout";
import { blockRows } from "./metrics";
import { WarningList } from "./WarningList";
import { dayText, periodText } from "./words";

/** The sentence of the confirmation (Spec 16 section 18.37). */
export const LOOK_ONCE = "You can look once. The look is recorded, and a later fit whose holdout overlaps these days will say it was seen.";

function Looked({ holdout }: { holdout: StrategyHoldout }) {
  const { look, blocks } = holdout;
  return (
    <Stack gap={2}>
      <Text>{`Looked at ${formatDateTime(look.at)} UTC by ${look.by} (look ${formatCount(look.number)})`}</Text>
      <BlockTable
        label="Metrics of the holdout"
        columns={[{ title: "Holdout", mark: "Result" }, { title: "Equal weight" }]}
        rows={blockRows([holdout.metrics.holdout, holdout.metrics.equal_weight])}
      />
      <Text size="sm" tone="muted">{`${plural(blocks.length, "block")}, ending ${blocks.map((block) => dayText(block.test.end)).join(", ")}.`}</Text>
      {holdout.warnings.length > 0 ? <WarningList warnings={holdout.warnings} /> : null}
    </Stack>
  );
}

export function HoldoutBlock({ fit, look, actions }: { fit: StrategyFit; look: HoldoutLook; actions: HoldoutActions }) {
  const period = fit.periods.holdout;
  const percent = look.job?.percent ?? null;
  return (
    <Card title="Holdout" actions={period && !look.holdout ? <Badge label={look.job || look.sending ? "Looking" : "Not looked at"} /> : null} padding={3}>
      {!period ? (
        <Text tone="muted">
          {fit.from_version
            ? `A refit has no holdout. This one refits ${fit.from_version}: the procedure was judged on the holdout of the version that began the line.`
            : "This fit has no holdout: it was set to 0 months."}
        </Text>
      ) : (
        <Stack gap={2}>
          <Text size="sm" tone="muted">{`${periodText(period)}, kept aside from every fold.`}</Text>
          {look.holdout ? (
            <Looked holdout={look.holdout} />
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
              <Button label="Look at the holdout" onPress={actions.confirm} />
            </>
          }
        >
          <Text>{LOOK_ONCE}</Text>
        </Dialog>
      ) : null}
    </Card>
  );
}
