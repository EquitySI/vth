import type { AccountHead, OpenOrder } from "../../design/contract/connectors";
import type { DryRunAnswer, Instrument } from "../../design/contract/orders";
import { Button, Dialog, KeyValue, Stack, Text } from "../../design/primitives";
import { ModeBadge } from "../connectors/badges";
import { SOURCE_WORDS, modeLine, sideWord, typeWord, withUnit } from "./format";
import type { Fields } from "./ticket";

// The two questions of the Order ticket, each in a dialog that names the account, its mode, the side, the quantity
// and the value. The mode is written out ("Live: real money"), and the button that sends says it too.

function Mode({ account }: { account: AccountHead }) {
  return (
    <Stack direction="row" gap={2} align="center" wrap>
      <ModeBadge environment={account.environment} />
      <Text weight="medium">{modeLine(account.environment)}</Text>
    </Stack>
  );
}

export interface SubmitDialogProps {
  account: AccountHead;
  fields: Fields;
  clientOrderId: string;
  instrument: Instrument | null;
  answer: DryRunAnswer;
  onDismiss: () => void;
  onConfirm: () => void;
}

export function SubmitDialog({ account, fields, clientOrderId, instrument, answer, onDismiss, onConfirm }: SubmitDialogProps) {
  const live = account.environment === "LIVE";
  const { risk } = answer.dry_run;
  const base = instrument?.base ?? fields.symbol;
  return (
    <Dialog
      title={live ? `Send a real order on ${account.key}?` : `Send a test order on ${account.key}?`}
      icon={live ? "zap" : "flask"}
      tone={live ? "danger" : "default"}
      onClose={onDismiss}
      actions={
        <>
          <Button variant="secondary" label="Go back" onPress={onDismiss} />
          <Button variant={live ? "danger" : "primary"} icon="send" label={live ? "Send real order" : "Send test order"} onPress={onConfirm} />
        </>
      }
    >
      <Stack gap={3}>
        <Mode account={account} />
        <KeyValue
          columns={1}
          items={[
            { label: "Account", value: account.key, mono: true },
            { label: "Mode", value: modeLine(account.environment) },
            { label: "Side", value: sideWord(fields.side) },
            { label: "Quantity", value: withUnit(fields.qty, base) },
            { label: "Symbol", value: fields.symbol, mono: true },
            { label: "Type", value: fields.type === "LIMIT" ? `${typeWord(fields.type)} at ${withUnit(fields.limit_price, risk.currency)}` : typeWord(fields.type) },
            {
              label: "Value",
              value: `${withUnit(risk.order_value, risk.currency)}${risk.price_source ? `, at ${SOURCE_WORDS[risk.price_source]}` : ""}`,
            },
            { label: "Client order id", value: clientOrderId, mono: true },
          ]}
        />
        <Text tone="muted" size="sm">
          {live
            ? "This sends the order to the venue now and it trades real money. An open order can be cancelled; a filled order cannot be undone. The service checks every limit again before it sends."
            : "This sends the order to the venue's test environment. No real money moves. The service checks every limit again before it sends."}
        </Text>
      </Stack>
    </Dialog>
  );
}

export interface CancelDialogProps {
  account: AccountHead;
  order: OpenOrder;
  quote: string | null;
  onDismiss: () => void;
  onConfirm: () => void;
}

export function CancelDialog({ account, order, quote, onDismiss, onConfirm }: CancelDialogProps) {
  const live = account.environment === "LIVE";
  return (
    <Dialog
      title={`Cancel the open order on ${account.key}?`}
      icon="close"
      onClose={onDismiss}
      actions={
        <>
          <Button variant="secondary" label="Keep order" onPress={onDismiss} />
          <Button variant="danger" label="Cancel order" onPress={onConfirm} />
        </>
      }
    >
      <Stack gap={3}>
        <Mode account={account} />
        <KeyValue
          columns={1}
          items={[
            { label: "Account", value: account.key, mono: true },
            { label: "Mode", value: modeLine(account.environment) },
            { label: "Side", value: sideWord(order.side) },
            { label: "Quantity", value: `${withUnit(order.qty, order.symbol)}, ${withUnit(order.filled_qty, order.symbol)} filled` },
            { label: "Type", value: order.type === "LIMIT" ? `${typeWord(order.type)} at ${withUnit(order.limit_price, quote)}` : typeWord(order.type) },
            { label: "Client order id", value: order.client_order_id, mono: true },
          ]}
        />
        <Text tone="muted" size="sm">
          {live
            ? "The order leaves the book on this live account. Anything already filled stays filled."
            : "The order leaves the book of this sandbox account. Anything already filled stays filled."}
        </Text>
      </Stack>
    </Dialog>
  );
}
