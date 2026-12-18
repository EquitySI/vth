import type { ScreenState } from "../../design/contract/common";
import type { AssignPreview, AssignTarget, Gate, SwitchTrade } from "../../design/contract/strategies";
import { Badge, Button, Dialog, Heading, Notice, Skeleton, Stack, Table, Text, TextField, useDevice } from "../../design/primitives";
import { ModeBadge } from "../connectors/badges";
import { formatDecimalString, plural } from "../shared/format";
import { MetricBlocks } from "../strategy-shared/MetricBlocks";
import { WarningList } from "../strategy-shared/WarningList";
import { gateName, gateWord, versionName, warningSummary } from "../strategy-shared/words";
import {
  blockedText,
  canConfirm,
  doneSentence,
  effectiveText,
  fromToText,
  gatesSummary,
  needsTyping,
  switchTitle,
  type SwitchUi,
} from "./screen";

// S-42: Switch an account's version (Spec 16 section 18.39), a pure view of the preview and what happened to its
// confirm. It reads top to bottom: what changes, every gate, the orders, the target's results. The confirm sits
// under the scrolled part, so it is always in reach.

export interface SwitchViewProps {
  accountKey: string;
  target: AssignTarget;
  preview: ScreenState<AssignPreview>;
  ui: SwitchUi;
  /** The account is halted: a switch is recorded, and nothing is sent until it is resumed. */
  halted?: boolean | undefined;
  onType: (value: string) => void;
  onConfirm: () => void;
  /** Ask for the preview again: after a failed load, or a confirm that was refused. */
  onPreviewAgain: () => void;
  onMoreOrders: () => void;
  onClose: () => void;
}

export function Summary({ preview, halted }: { preview: AssignPreview; halted: boolean }) {
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={2} align="center" wrap>
        <Text variant="mono" weight="bold">{fromToText(preview)}</Text>
      </Stack>
      <Stack direction="row" gap={2} align="center" wrap>
        <Text variant="mono">{preview.account}</Text>
        <ModeBadge environment={preview.environment} />
        <Text size="sm" tone="muted">{preview.environment === "LIVE" ? "Real money" : "Test money"}</Text>
      </Stack>
      <Text>{`Takes effect at ${effectiveText(preview)}.`}</Text>
      {preview.to ? (
        <Text size="sm" tone="muted">If an order is open at that bar, the version that runs now decides once more and the next bar tries again.</Text>
      ) : (
        <Text weight="medium">The positions stay as they are. The account runs no version, so no version trades them.</Text>
      )}
      {halted ? (
        <Notice tone="warning" icon="halt" title={`${preview.account} is halted`}>
          New orders are refused until someone resumes it on the PC, so a switch sends none until then.
        </Notice>
      ) : null}
    </Stack>
  );
}

export function Gates({ preview }: { preview: AssignPreview }) {
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={2} align="baseline" wrap>
        <Heading level={3}>Gates</Heading>
        <Text size="sm" tone="muted">{gatesSummary(preview)}</Text>
      </Stack>
      <Table
        label="Gates of this switch"
        dense
        rows={preview.gates}
        rowKey={(gate: Gate) => gate.gate}
        highlight={(gate) => !gate.ok}
        columns={[
          { key: "gate", header: "Gate", primary: true, keep: true, cell: (gate: Gate) => <Text weight="medium">{gateName(gate.gate)}</Text> },
          {
            key: "result",
            header: "Result",
            cell: (gate) => (
              <Stack direction="row">
                <Badge label={gateWord(gate.ok)} tone={gate.ok ? "success" : "danger"} icon={gate.ok ? "check" : "alert"} />
              </Stack>
            ),
          },
          { key: "detail", header: "Detail", wide: true, cell: (gate) => <Text size="sm" tone={gate.ok ? "muted" : "default"}>{gate.detail}</Text> },
        ]}
      />
    </Stack>
  );
}

export function Orders({ preview, shown, onMore }: { preview: AssignPreview; shown: number; onMore: () => void }) {
  const { trades, currency } = preview;
  const rows = trades.slice(0, shown);
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={2} align="baseline" wrap>
        <Heading level={3}>Orders</Heading>
        {trades.length > 0 ? (
          <Text size="sm" tone="muted">{`${plural(trades.length, "order")}, estimated cost ${formatDecimalString(preview.est_cost)} ${currency} in total`}</Text>
        ) : null}
      </Stack>
      {trades.length === 0 ? (
        <Text>
          {preview.action === "unassign" ? "No orders. The positions stay as they are." : "No orders: the positions already match the target."}
        </Text>
      ) : (
        <>
          <Table
            label="Orders of the switch"
            dense
            rows={rows}
            rowKey={(trade: SwitchTrade) => `${trade.symbol}-${trade.side}`}
            columns={[
              { key: "symbol", header: "Symbol", primary: true, cell: (trade: SwitchTrade) => <Text weight="medium">{trade.symbol}</Text> },
              { key: "side", header: "Side", cell: (trade) => <Text>{trade.side === "BUY" ? "Buy" : "Sell"}</Text> },
              { key: "qty", header: "Quantity", align: "end", cell: (trade) => <Text variant="number">{formatDecimalString(trade.qty)}</Text> },
              { key: "value", header: `Value (${currency})`, align: "end", cell: (trade) => <Text variant="number">{formatDecimalString(trade.value)}</Text> },
              { key: "cost", header: `Est. cost (${currency})`, align: "end", cell: (trade) => <Text variant="number">{formatDecimalString(trade.est_cost)}</Text> },
            ]}
          />
          {rows.length < trades.length ? (
            <Stack direction="row" gap={2} align="center" wrap>
              <Text size="sm" tone="muted" announce>{`Showing ${rows.length} of ${trades.length} orders.`}</Text>
              <Button variant="secondary" size="sm" label={`Show ${Math.min(rows.length, trades.length - rows.length)} more`} onPress={onMore} />
            </Stack>
          ) : null}
          <Text size="sm" tone="muted">At the latest prices. The orders are sized again at the bar.</Text>
        </>
      )}
    </Stack>
  );
}

function Results({ preview }: { preview: AssignPreview }) {
  const { results, to } = preview;
  if (!results || !to) {
    return null;
  }
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={2} align="baseline" wrap>
        <Heading level={3}>{`Results of ${versionName(to.strategy, to.version)}`}</Heading>
        <Text size="sm" tone="muted">{warningSummary(results.warnings)}</Text>
      </Stack>
      <WarningList warnings={results.warnings} />
      <MetricBlocks metrics={results.metrics} />
    </Stack>
  );
}

function Footnote({ preview, ui, onType, onPreviewAgain }: { preview: AssignPreview } & Pick<SwitchViewProps, "ui" | "onType" | "onPreviewAgain">) {
  if (ui.done) {
    return null;
  }
  if (ui.failure) {
    const refused = ui.failure.code === "STRATEGY_GATE";
    return (
      <Notice
        tone="danger"
        title={refused ? "Nothing changed: the switch was refused" : "The switch was not confirmed"}
        action={{ label: "Preview again", onPress: onPreviewAgain }}
      >
        {refused ? ui.failure.message : `${ui.failure.message} It is not known whether it was recorded: preview again to see what ${preview.account} runs.`}
      </Notice>
    );
  }
  const blocked = blockedText(preview);
  if (blocked) {
    return <Text weight="medium" tone="danger">{blocked}</Text>;
  }
  return needsTyping(preview) ? (
    <TextField
      label={`Type ${preview.account} to confirm a live account`}
      value={ui.typed}
      onChange={onType}
      mono
      readOnly={ui.confirming}
      placeholder={preview.account}
    />
  ) : null;
}

export function SwitchView(props: SwitchViewProps) {
  const { accountKey, target, preview: state, ui, halted = false, onClose, onConfirm, onPreviewAgain } = props;
  const title = switchTitle(accountKey, target);
  const { platform } = useDevice();
  const preview = state.data;
  const close = <Button variant="secondary" label={ui.done ? "Done" : "Cancel"} disabled={ui.confirming} onPress={onClose} />;

  // The switch is the PC's (S-42): the tablet and the phone never get a Confirm, wherever the dialog is asked for.
  if (platform === "app") {
    return (
      <Dialog title={title} onClose={onClose} actions={<Button variant="secondary" label="Close" onPress={onClose} />}>
        <Notice tone="info" icon="monitor" title="Switch versions on the PC">
          {`Open ${accountKey} in the PC app to switch, roll back or unassign its version.`}
        </Notice>
      </Dialog>
    );
  }

  if (!preview) {
    return (
      <Dialog title={title} size="wide" onClose={onClose} actions={close}>
        {state.status === "error" ? (
          <Notice tone="danger" title="The preview did not load" action={{ label: "Try again", onPress: onPreviewAgain }}>
            {state.error?.message ?? "The PC did not answer."}
          </Notice>
        ) : (
          <Stack gap={3}>
            <Text>Checking the gates...</Text>
            <Skeleton label="Checking the gates" shape="table" rows={6} slow={state.slow} />
          </Stack>
        )}
      </Dialog>
    );
  }

  return (
    <Dialog
      title={title}
      size="wide"
      onClose={onClose}
      dismissible={!ui.confirming}
      note={ui.done ? undefined : <Footnote preview={preview} ui={ui} onType={props.onType} onPreviewAgain={onPreviewAgain} />}
      actions={
        <>
          {close}
          {ui.done ? null : (
            <Button
              variant="primary"
              label={ui.confirming ? "Switching..." : "Confirm"}
              context={preview.account}
              busy={ui.confirming}
              disabled={!canConfirm(preview, ui, accountKey, target)}
              onPress={onConfirm}
            />
          )}
        </>
      }
    >
      {ui.done ? (
        <Stack gap={3}>
          <Notice tone="success" title="Switch recorded">
            {doneSentence(ui.done)}
          </Notice>
          <Text size="sm" tone="muted">{`Confirmed by ${ui.done.confirmed?.by ?? "this PC"}. The account's history keeps the gates as they were.`}</Text>
          {halted ? <Text>{`${preview.account} is halted: it sends no order until someone resumes it on the PC.`}</Text> : null}
        </Stack>
      ) : (
        <Stack gap={4}>
          <Summary preview={preview} halted={halted} />
          <Gates preview={preview} />
          <Orders preview={preview} shown={ui.orders} onMore={props.onMoreOrders} />
          <Results preview={preview} />
        </Stack>
      )}
    </Dialog>
  );
}
