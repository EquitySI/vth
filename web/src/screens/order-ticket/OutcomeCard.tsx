import type { ReactNode } from "react";
import type { AccountHead } from "../../design/contract/connectors";
import type { AuditLine } from "../../design/contract/orders";
import { Badge, Button, Card, KeyValue, Notice, Stack, Text } from "../../design/primitives";
import { filledOf, orderStatusWords } from "../account-detail/format";
import { formatClock } from "../shared/format";
import { SOURCE_WORDS, modeLine, orderLine, withUnit } from "./format";
import type { OpenOrdersView } from "./openOrders";
import { OrdersLink } from "./OrdersLink";
import { Reason } from "./reason";
import type { Outcome } from "./ticket";

// What came back from the last thing the person sent: the order and its audit line, the guard's refusal with its
// code and field, a cancelled order, or a cancel the venue refused. The mode is in every one of them.

function auditItems(audit: AuditLine): { label: string; value: string }[] {
  const sent = audit.sent ? "sent" : "nothing sent";
  const value = audit.order_value ? `, value ${withUnit(audit.order_value, audit.currency)}` : "";
  const price = audit.price_source ? ` at ${SOURCE_WORDS[audit.price_source]}` : "";
  return [
    { label: "Audit row", value: `${audit.action === "cancel" ? "Cancel" : "Submit"}, ${sent}${value}${price}, ${formatClock(audit.at)} UTC` },
    { label: "Audit file", value: audit.file },
  ];
}

/** How the sent order stands: from the open orders once they were read after it. An order that left them is not said to be
 * filled, and nor is one by the venue's acknowledgement: only the fills say that, and Orders reads them. */
function statusItems(outcome: Extract<Outcome, { kind: "sent" }>, account: AccountHead | null, orders: OpenOrdersView): { label: string; value: ReactNode }[] {
  const { status } = outcome.answer.result;
  const order = orders.current ? orders.state.data?.find((item) => item.client_order_id === outcome.clientOrderId) : undefined;
  if (order) {
    return [
      { label: "Status", value: <Badge label={orderStatusWords(order.status)} tone="info" /> },
      { label: "Filled of quantity", value: filledOf(order) },
    ];
  }
  if (orders.current && account !== null) {
    return [
      {
        label: "Status",
        value: (
          <Stack gap={1}>
            <Text>No longer open.</Text>
            <OrdersLink label="See Orders for the result." account={account.key} clientOrderId={outcome.clientOrderId} />
          </Stack>
        ),
      },
    ];
  }
  const filled = status === "FILLED" || status === "PARTIALLY_FILLED";
  return [{ label: "Status", value: <Badge label={filled ? "Sent" : orderStatusWords(status)} tone={status === "NEW" ? "info" : "muted"} /> }];
}

export interface OutcomeCardProps {
  outcome: Outcome;
  account: AccountHead | null;
  orders: OpenOrdersView;
  onAnother: () => void;
  onClose: () => void;
}

export function OutcomeCard({ outcome, account, orders, onAnother, onClose }: OutcomeCardProps) {
  const live = account?.environment === "LIVE";
  switch (outcome.kind) {
    case "sent": {
      const { answer, fields } = outcome;
      const { result, audit } = answer;
      const quote = audit.currency;
      return (
        <Card title={result.duplicate ? "Already sent: nothing was sent again" : live ? "Real order sent" : "Test order sent"} tone={result.duplicate ? "info" : "success"}>
          <Stack gap={4}>
            <Text weight="medium">{orderLine({ ...fields, limit_price: fields.type === "LIMIT" ? fields.limit_price : null }, quote)}</Text>
            {result.duplicate ? (
              <Text>
                The venue already has this order under the same id, so the service answered from its audit and sent nothing again. There is one order, not two.
              </Text>
            ) : null}
            <KeyValue
              items={[
                ...statusItems(outcome, account, orders),
                { label: "Venue order id", value: result.venue_order_id ?? "-", mono: true },
                { label: "Client order id", value: outcome.clientOrderId, mono: true },
                { label: "Account", value: account ? `${account.key}, ${modeLine(account.environment)}` : "-" },
                ...auditItems(audit),
              ]}
            />
            <Stack direction="row" gap={2} wrap>
              <Button variant="secondary" icon="plus" label="New order" onPress={onAnother} />
            </Stack>
          </Stack>
        </Card>
      );
    }
    case "refused": {
      const field = outcome.error.problems[0]?.field;
      return (
        <Notice
          tone="danger"
          title={`The order was refused: ${outcome.error.code}${field ? `, ${field}` : ""}`}
          action={{ label: "Dismiss", onPress: onClose }}
        >
          <Reason text={outcome.error.message} />
          {outcome.error.problems[0] ? <> (<Reason text={outcome.error.problems[0].message} />)</> : null}
        </Notice>
      );
    }
    case "cancelled":
      return (
        <Notice tone="success" title="Order cancelled" action={{ label: "Dismiss", onPress: onClose }}>
          {`${outcome.answer.client_order_id} left the open orders. ${auditItems(outcome.answer.audit)[0]?.value ?? ""}. Audit file ${outcome.answer.audit.file}.`}
        </Notice>
      );
    case "cancel-refused": {
      const field = outcome.error.problems[0]?.field;
      return (
        <Notice tone="danger" title={`The order was not cancelled: ${outcome.error.code}${field ? `, ${field}` : ""}`} action={{ label: "Dismiss", onPress: onClose }}>
          {outcome.error.message}
        </Notice>
      );
    }
  }
}
